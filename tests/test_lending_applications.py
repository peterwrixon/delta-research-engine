import csv
import json
from pathlib import Path

import pytest

from delta_engine.cli import main


@pytest.fixture(scope="module")
def bundles(tmp_path_factory):
    root = tmp_path_factory.mktemp("T15")
    main(["assets", "--output", str(root / "t13")])
    main(["lending-applications", "--assets", str(root / "t13"), "--output", str(root / "t15")])
    return root / "t15"


def read(bundles, application, table, case=None):
    with (bundles / application / f"{table}.csv").open() as stream:
        return [row for row in csv.DictReader(stream) if case is None or row.get("case") == case]


def ints(row, *keys):
    return tuple(int(row[key]) for key in keys)


def test_mortgage_smi_and_voluntary_sale_waterfall(bundles):
    smi, = read(bundles, "mortgage", "mortgage_periods", "HH-01")
    assert ints(smi, "public_to_current", "public_to_arrears", "arrears_after_period") == (45750, 0, 550000)
    smi_case, = read(bundles, "mortgage", "cases", "HH-01")
    assert smi_case["last_observed_debt"] == "45750"
    assert smi_case["closing_debt"] == ""
    payroll = next(r for r in read(bundles, "mortgage", "loan_events", "HH-02") if r["event_id"] == "payroll-cash")
    assert ints(payroll, "cash_offered", "assessed", "gross_receipts") == (600000, 13750, 13750)
    cases = {
        "HH-02": (200000, 200000, 336250),
        "insufficient": (50000, 50000, 486250),
        "zero-equity": (0, 0, 536250),
        "joint-equity": (100000, 100000, 436250),
        "early-payoff": (200000, 0, 0),
    }
    for name, expected in cases.items():
        sale, = read(bundles, "mortgage", "sales", name)
        assert ints(sale, "borrower_equity_available_for_charge", "public_recovery", "debt_after_sale") == expected
        sold = [r for r in read(bundles, "mortgage", "cash", name) if r["date"] == sale["date"]]
        assert sum(int(r["amount"]) for r in sold if r["payer"] == "sale solicitor") == int(sale["proceeds"])
    unresolved, = read(bundles, "mortgage", "sales", "joint-unresolved")
    assert unresolved["free_equity"] == "200000"
    assert unresolved["public_recovery"] == unresolved["debt_after_sale"] == ""


def test_shared_headroom_and_refund_through_application_adapter(bundles):
    mortgage = {r["event_id"]: r for r in read(bundles, "mortgage", "loan_events", "combined-mortgage")}
    assert ints(mortgage["annual"], "assessed", "credited_receipts", "collectible") == (15000, 7000, 1000)
    assert ints(mortgage["annual-cash"], "gross_receipts", "unapplied_cash") == (1000, 19000)
    assert ints(mortgage["refund"], "net_receipts", "unpaid_collectible") == (-2000, 2000)
    assert mortgage["restored-headroom"]["gross_receipts"] == "2000"
    asset, = read(bundles, "assets", "cases", "combined-asset")
    assert asset["net_public_receipts"] == "0"
    assert 188000 - int(asset["net_public_receipts"]) - sum(int(r["net_receipts"]) for r in mortgage.values()) == 180000


def test_asset_assessment_pooling_deficit_and_unknown(bundles):
    asset = {r["case"]: r for r in read(bundles, "assets", "cases")}
    assert asset["separate-jobs"]["net_public_receipts"] == "0"
    assert asset["pooled-jobs"]["net_public_receipts"] == "8000"
    pooled, = read(bundles, "assets", "affordability", "pooled-jobs")
    assert pooled["pooling"] == "True"
    no_cash, = read(bundles, "assets", "affordability", "deficit")
    assert ints(no_cash, "signed_resources", "resources_to_t14", "headroom") == (-100, 0, 0)
    assert asset["deficit"]["net_public_receipts"] == "0"
    unknown, = read(bundles, "assets", "affordability", "unknown-resources")
    assert unknown["resources_to_t14"] == asset["unknown-resources"]["net_public_receipts"] == ""
    assert asset["unknown-resources"]["supplier_and_delivery_cash"] == "30000"


def test_unknown_receipt_preserves_later_application_cash_only(bundles):
    cash = read(bundles, "mortgage", "cash", "unknown-cash")
    later = next(r for r in cash if r["date"] == "2026-12-23" and r["purpose"] == "advance")
    assert later["amount"] == "40000"
    case, = read(bundles, "mortgage", "cases", "unknown-cash")
    assert case["gross_public_out"] == "80000"
    assert case["closing_debt"] == case["net_public_receipts"] == ""
    assert (case["last_observed_debt"], case["last_observed_debt_date"]) == ("40000", "2026-11-23")
    ledger = read(bundles, "mortgage", "loan_events", "unknown-cash")
    assert ledger[-1]["advance"] == ""
    assert ledger[-1]["status"] == "blocked_by_unknown_cash"


def test_asset_supplier_cash_and_opening_debt_match_t13(bundles):
    expected = {"HH-04-grant": (30000, 0, 0, 0), "HH-04-mixed": (20000, 10000, 3000, 7000)}
    for case, (grant, advance, net, closing) in expected.items():
        orig, = read(bundles, "assets", "t13_origination", case)
        assert ints(orig, "advance_originated", "opening_borrower_debt_after_issue") == (advance, advance)
        summary, = read(bundles, "assets", "cases", case)
        assert ints(summary, "known_public_grant", "known_public_advance", "net_public_receipts", "closing_debt") == (
            grant, advance, net, closing
        )
        cash = read(bundles, "assets", "cash", case)
        assert sum(int(r["amount"]) for r in cash if r["payee"] == "installer") == 30000
        assert sum(int(r["amount"]) for r in cash if r["payer"] == "new-home" or r["payer"] == "household") == net
    repair = next(r for r in read(bundles, "assets", "repair_sensitivity") if r["success_percent"] == "40")
    assert ints(repair, "expected_immediate", "direct_invoice") == (27900, 25000)
    t13 = read(bundles, "assets", "t13_events", "bundle")
    assert {r["need"] for r in t13} == {"first furnishing"}


def test_complete_cases_reconcile_cash_and_contractual_debt_independently(bundles):
    for name in ("mortgage", "assets"):
        for table in ("loan_events", "loan_periods"):
            for row in read(bundles, name, table):
                if row["closing_balance"] == "":
                    continue
                opening, advance, interest, indexation, receipts, remission, closing = ints(
                    row, "opening_balance", "advance", "interest", "indexation", "net_receipts", "remission",
                    "closing_balance",
                )
                assert opening + advance + interest + indexation - receipts - remission == closing
        for row in read(bundles, name, "cases"):
            if row["net_public_cash"] == "":
                continue
            cash = read(bundles, name, "cash", row["case"])
            public = row["public_payer"]
            receipts = sum(int(r["amount"]) for r in cash if r["payee"] == public)
            payments = sum(int(r["amount"]) for r in cash if r["payer"] == public)
            assert receipts - payments == int(row["net_public_cash"])
        assert {row["observation_date"] for row in read(bundles, name, "cases")} == {"2028-12-31"}
        status = json.loads((bundles / name / "status.json").read_text())
        assert status["independent_assurance"] == "pending"


def run_variant(bundles, tmp_path, fixtures):
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps(fixtures))
    output = tmp_path / "variant"
    main(["lending-applications", "--cases", str(cases), "--assets", str(bundles.parent / "t13"),
          "--output", str(output)])
    return output


@pytest.fixture
def fixtures():
    return json.loads(Path("data/fixtures/t15-cases.json").read_text())


@pytest.mark.parametrize("change", ["no allocations", "different budget"])
def test_shared_resource_period_requires_one_allocated_budget(bundles, tmp_path, fixtures, capsys, change):
    yearly_mortgage = next(event for event in fixtures["repayment"]["combined"] if event["id"] == "annual")
    yearly_asset = next(event for event in fixtures["repayment"]["combined_asset"] if event["kind"] == "assess")
    if change == "no allocations":
        fixtures["budgets"]["combined"].pop("allocations")
        yearly_mortgage.pop("allocation")
        yearly_asset.pop("allocation")
    else:
        fixtures["budgets"]["duplicate"] = fixtures["budgets"]["combined"]
        yearly_asset["budget"] = "duplicate"
    with pytest.raises(SystemExit, match="2"):
        run_variant(bundles, tmp_path, fixtures)
    error = ("shared resource period requires one budget with explicit allocations" if change == "no allocations"
             else "overlapping resource periods")
    assert error in capsys.readouterr().err


def test_cross_application_budget_reuse_requires_a_declared_household(bundles, tmp_path, fixtures, capsys):
    for application in ("mortgage", "assets"):
        case = next(row for row in fixtures[application] if row.get("household_scenario") == "combined-household")
        case.pop("household_scenario")
    with pytest.raises(SystemExit, match="2"):
        run_variant(bundles, tmp_path, fixtures)
    assert "cross-application budget reuse requires explicit household scenarios" in capsys.readouterr().err


def test_alternative_households_can_reuse_an_allocation_name(bundles, tmp_path, fixtures):
    case = next(row for row in fixtures["assets"] if row["id"] == "combined-asset")
    case["household_scenario"] = "independent-asset-alternative"
    event = next(row for row in fixtures["repayment"]["combined_asset"] if row["kind"] == "assess")
    event["allocation"] = "mortgage"
    output = run_variant(bundles, tmp_path, fixtures)
    asset, = read(output, "assets", "cases", "combined-asset")
    mortgage, = read(output, "mortgage", "cases", "combined-mortgage")
    assert (asset["net_public_receipts"], mortgage["net_public_receipts"]) == ("6000", "8000")


def test_stock_requires_explicit_coverage(bundles, tmp_path, fixtures):
    smi = next(case for case in fixtures["mortgage"] if case["id"] == "HH-01")
    smi.pop("balance_observed_through")
    output = run_variant(bundles, tmp_path, fixtures)
    summary, = read(output, "mortgage", "cases", "HH-01")
    assert summary["closing_debt"] == summary["net_public_receipts"] == summary["observed_through"] == ""
    assert (summary["last_observed_debt"], summary["last_observed_debt_date"]) == ("45750", "2026-11-23")


@pytest.mark.parametrize("cutoff, error", [
    ("2026-11-23", "loan history extends beyond its coverage date"),
    ("2029-01-01", "loan coverage date is after the common observation date"),
])
def test_stock_cutoff_must_agree_with_loan_history(bundles, tmp_path, fixtures, capsys, cutoff, error):
    case = next(row for row in fixtures["mortgage"] if row["id"] == "HH-02")
    case["balance_observed_through"] = cutoff
    with pytest.raises(SystemExit, match="2"):
        run_variant(bundles, tmp_path, fixtures)
    assert error in capsys.readouterr().err


def test_mortgage_schedule_posts_cure_in_chronological_order(bundles, tmp_path, fixtures):
    fixtures["mortgage_histories"]["persistent"]["periods"].reverse()
    output = run_variant(bundles, tmp_path, fixtures)
    assert read(output, "mortgage", "mortgage_periods", "prolonged") == read(
        bundles, "mortgage", "mortgage_periods", "prolonged"
    )
    case, = read(output, "mortgage", "cases", "prolonged")
    public = [row for row in read(output, "mortgage", "cash", "prolonged") if row["purpose"] == "advance"]
    assert [(row["date"], row["amount"]) for row in public] == [("2026-11-23", "400000")]
    assert case["last_lender_period"] == "2028-12-23"


def test_sale_costs_exhaust_proceeds_with_priority_open(bundles, tmp_path, fixtures):
    sale = fixtures["sales"]["hh02"]
    sale.update(costs=sale["proceeds"], priority="unresolved", senior_charges=None)
    output = run_variant(bundles, tmp_path, fixtures)
    row, = read(output, "mortgage", "sales", "HH-02")
    assert row["priority"] == "unresolved"
    assert row["senior_charges"] == row["senior_unpaid"] == ""
    assert ints(row, "senior_paid", "free_equity", "public_recovery", "debt_after_sale") == (0, 0, 0, 536250)


@pytest.mark.parametrize("resource_start", ["2027-01-01", "2027-01-02"])
def test_overlapping_resource_budgets_cannot_claim_the_same_headroom(
    bundles, tmp_path, fixtures, capsys, resource_start,
):
    fixtures["budgets"]["pooled"]["period_start"] = resource_start
    assessment = next(row for row in fixtures["repayment"]["combined_asset"] if row["kind"] == "assess")
    assessment.update(start="2027-01-02", budget="pooled")
    assessment.pop("allocation")
    with pytest.raises(SystemExit, match="2"):
        run_variant(bundles, tmp_path, fixtures)
    assert "overlapping resource periods" in capsys.readouterr().err


def test_repeated_employer_assessments_require_allocations_on_one_loan(bundles, tmp_path, fixtures, capsys):
    fixtures["budgets"]["two_sources"].pop("allocations")
    for row in fixtures["repayment"]["two_sources"]:
        if row["kind"] == "income":
            row["amount"] = 160000
        if row["kind"] == "assess":
            row.pop("allocation")
    with pytest.raises(SystemExit, match="2"):
        run_variant(bundles, tmp_path, fixtures)
    assert "shared resource period requires one budget with explicit allocations" in capsys.readouterr().err


def test_shifted_assessment_can_use_its_share_of_the_same_resource_period(bundles, tmp_path, fixtures):
    assessment = next(row for row in fixtures["repayment"]["combined_asset"] if row["kind"] == "assess")
    assessment["start"] = "2027-01-02"
    fixtures["budgets"]["combined"]["allocations"] = {"mortgage": 7000, "asset": 1000}
    output = run_variant(bundles, tmp_path, fixtures)
    mortgage, = read(output, "mortgage", "cases", "combined-mortgage")
    asset, = read(output, "assets", "cases", "combined-asset")
    assert (mortgage["net_public_receipts"], asset["net_public_receipts"]) == ("7000", "1000")


def test_employer_allocations_cap_total_collection_on_one_loan(bundles, tmp_path, fixtures):
    for row in fixtures["repayment"]["two_sources"]:
        if row["kind"] == "income":
            row["amount"] = 160000
    output = run_variant(bundles, tmp_path, fixtures)
    deductions = [row for row in read(output, "assets", "loan_events", "separate-jobs")
                  if row["kind"] == "collect"]
    assert [int(row["gross_receipts"]) for row in deductions] == [4000, 4000]


def test_shared_true_up_reserves_headroom_for_provisional_collection(bundles, tmp_path, fixtures, capsys):
    fixtures["budgets"]["combined"]["allocations"] = {"mortgage": 6000, "asset": 2000}
    with pytest.raises(SystemExit, match="2"):
        run_variant(bundles, tmp_path, fixtures)
    assert "shared true-up allocation must cover the provisional collection headroom" in capsys.readouterr().err
