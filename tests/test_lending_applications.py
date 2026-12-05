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
