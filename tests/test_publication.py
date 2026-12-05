from copy import deepcopy
import json

import pytest

from delta_engine.bundle import digest
from delta_engine.fiscal import reviewed_payloads
from delta_engine.publication import (
    ASSET, CONTROLS, MORTGAGE, REPAIR, Row, accounting_rows, asset_finance_rows, assurance_rows, claim_mapping,
    display, figure, historical_rows, mortgage_rows, publication_report, repair_rows,
)


def synthetic_asset_arms():
    def case(key, *, advance, cash, debt):
        return dict(case=key, comparator="synthetic other arm", gross_public_out="30000",
                    known_public_advance=advance, net_public_cash=cash, closing_debt=debt,
                    observation_date="2028-12-31", observed_through="2028-12-31",
                    closing_debt_status="reconciled")

    def tx(key, category, pence, day, payee):
        return dict(case=key, category=category, boundary_status="external", payee=payee, date=day, amount=pence)

    data = {
        "cases.csv": [
            case("HH-04-grant", advance="0", cash="-30000", debt="0"),
            case("HH-04-mixed", advance="10000", cash="-27000", debt="7000"),
        ],
        "cash_transactions.csv": [
            tx("HH-04-grant", "grant", "30000", "2026-10-05", "installer"),
            tx("HH-04-mixed", "grant", "20000", "2026-10-05", "installer"),
            tx("HH-04-mixed", "advance", "10000", "2026-10-05", "installer"),
            tx("HH-04-mixed", "income collection", "3000", "2027-12-31", "test fund"),
        ],
        "counterfactual_comparison.csv": [
            dict(comparison="HH-04 mixed minus all-grant", coverage_date="2028-12-31", difference_public_net_cash="3000"),
        ],
    }
    return {("fixtures", name): [Row("fixtures", name, i, row) for i, row in enumerate(values, start=2)]
            for name, values in data.items()}


def test_synthetic_source_change_reaches_asset_table_and_leaves_unrelated_rows_intact():
    baseline = synthetic_asset_arms()
    changed = deepcopy(baseline)
    changed["fixtures", "cash_transactions.csv"][3].values["amount"] = "3100"
    changed["fixtures", "cases.csv"][1].values.update(net_public_cash="-26900", closing_debt="6900")
    changed["fixtures", "counterfactual_comparison.csv"][0].values["difference_public_net_cash"] = "3100"

    old = {row["row_id"]: row for row in asset_finance_rows(baseline)}
    new = {row["row_id"]: row for row in asset_finance_rows(changed)}
    assert {key: row["value"] for key, row in new.items() if old[key] != row} == {
        f"{ASSET}/HH-04-mixed/receipt": "31.00",
        f"{ASSET}/HH-04-mixed/net_public_cash": "-269.00",
        f"{ASSET}/HH-04-mixed/closing_debt": "69.00",
        f"{ASSET}/cash-difference": "31.00",
    }
    assert all(old[k]["evidence_status"] == r["evidence_status"] and old[k]["value_status"] == r["value_status"]
               for k, r in new.items())
    report = publication_report([], list(new.values()), [], [])
    assert "Later income receipt | 2027-12-31 | 31.00 | GBP" in report
    receipt = new[f"{ASSET}/HH-04-mixed/receipt"]
    assert receipt["source_locator"] == "fixtures/cash_transactions.csv:5#amount"
    assert (receipt["unit"], receipt["price_basis"], receipt["source_unit"]) == ("GBP", "nominal GBP", "GBP pence")


def test_missing_coverage_cannot_publish_a_closing_stock():
    rows = synthetic_asset_arms()
    rows["fixtures", "cases.csv"][1].values["observed_through"] = ""
    with pytest.raises(ValueError, match="closing stock lacks full coverage"):
        asset_finance_rows(rows)


def test_historical_arithmetic_rejects_a_current_forecast_label():
    ledger = Row("historical", "reconciliation.csv", 2,
                 dict(scope="historical national DELTA model, as printed", period="current forecast"))
    with pytest.raises(ValueError, match="historical period"):
        historical_rows({("historical", "reconciliation.csv"): [ledger]})


def test_hypothetical_control_requires_its_source_treatment():
    source = Row("fixtures", "financial_reporting_sensitivities.csv", 2,
                 dict(case="control-loan", basis="amortised cost", status="official household measurement"))
    with pytest.raises(ValueError, match="source status does not support"):
        accounting_rows({("fixtures", "financial_reporting_sensitivities.csv"): [source]})


def test_numeric_zero_open_and_inapplicable_have_distinct_semantics():
    kwargs = dict(scenario="Synthetic", comparator="Synthetic", period="2028-12-31", caveat="Synthetic test only")
    source = Row("fixtures", "synthetic.csv", 2, dict(unknown="", zero="0"))
    values = [figure(ASSET, key, name, source, key, status=status, **kwargs)
              for key, name, status in (("zero", "zero", None), ("unknown", "open", None),
                                        ("unknown", "inapplicable", "inapplicable"))]
    assert [r["value_status"] for r in values] == ["reported", "open", "inapplicable"]
    assert [display(r["value"], r["value_status"]) for r in values] == ["0.00", "open", "n/a"]
    with pytest.raises(ValueError, match="inconsistent value and status"):
        figure(ASSET, "false-open", "False open", source, "zero", status="open", **kwargs)


def test_source_bundle_substitution_is_rejected_even_when_self_consistent(tmp_path):
    csv = tmp_path / "cases.csv"
    csv.write_text("synthetic,source\noriginal,0\n")
    manifest = tmp_path / "sha256.json"
    manifest.write_text(json.dumps({"cases.csv": digest(csv.read_bytes())}))
    pinned = digest(manifest.read_bytes())
    reviewed_payloads(tmp_path, pinned, checkpoint="T16")
    csv.write_text("synthetic,source\nreplacement,1\n")
    manifest.write_text(json.dumps({"cases.csv": digest(csv.read_bytes())}))
    with pytest.raises(ValueError, match="T16 manifest differs"):
        reviewed_payloads(tmp_path, pinned, checkpoint="T16")


def test_producer_pending_and_later_independent_review_are_separate():
    rows = assurance_rows({"fixtures": {"independent_assurance": "pending"}})
    assert rows[0]["status"] == "pending"
    reviews = [r for r in rows if r["stage"] == "Independent review"]
    assert [r["status"] for r in reviews] == ["cleared for bounded reuse", "pending"]


def standalone_table(report, key):
    return report.split(f"## {key} ·", 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize("key", [ASSET, MORTGAGE, CONTROLS])
def test_standalone_cash_caption_explains_units_signs_and_summaries(key):
    section = standalone_table(publication_report([], [], [], []), key)
    assert "nominal pounds (GBP)" in section
    assert "Public inflows are positive and payments are negative." in section
    assert "summarise" in section


def test_repair_price_basis_and_assumptions_travel_with_standalone_table():
    key = ("fixtures", "repair_sensitivity.csv")
    source = Row(*key, 2, dict(case="HH-03", success_percent="40", direct_invoice="25000",
                               expected_immediate="27900", booked_cash="0", period="immediate route-cost illustration",
                               price_basis="nominal GBP pence at posting date"))
    rate, expected, direct, booked = repair_rows({key: [source]})
    assert (rate["price_basis"], rate["source_unit"], rate["source_price_basis"]) == ("inapplicable", "%", None)
    assert expected["price_basis"] == direct["price_basis"] == "immediate scenario cost in nominal GBP"
    assert expected["source_price_basis"] == direct["source_price_basis"] == source.values["price_basis"]
    assert booked["value"] == "0.00"
    section = standalone_table(publication_report([], [rate, expected, direct, booked], [], []), REPAIR)
    assert "£109.00 call-out and labour charge comes from P3-PRICEX §15 and applies outside the M25" in section
    assert "£50.00 parts on success, £250.00 installed replacement on failure and success probability are illustrative" in section


def test_smi_fixture_and_frozen_terms_are_visible_beside_the_dated_balance():
    common = dict(comparator="test comparator", observation_date="2028-12-31", rule_vintage="T15 illustration",
                  observed_through="2028-12-31", closing_debt_status="reconciled")
    hh02 = dict(common, case="HH-02", net_public_cash="-336250", closing_debt="336250")
    hh01 = dict(common, case="HH-01", last_balance_date="2026-11-23", last_observed_debt="45750",
                supported_cash_status="open", net_public_receipts="", rule_vintage="Pass 3 frozen 2026-11-23, monthly equivalent")
    year = dict(case="HH-01", fiscal_year="2026/27", last_event="2026-11-23", last_event_balance="45750",
                coverage_through="2026-11-23", closing_stock_status="open", closing_stock="", closing_principal="",
                closing_interest="", total_unpaid_collectible="")
    transactions = [
        dict(case=case, category=category, amount=amount, date=day, boundary_status="external")
        for case, category, amount, day in (
            ("HH-01", "advance", "45750", "2026-11-23"), ("HH-02", "advance", "550000", "2026-11-23"),
            ("HH-02", "income collection", "13750", "2027-12-31"), ("HH-02", "sale recovery", "200000", "2027-12-31"),
        )
    ]
    data = {"cases.csv": [hh01, hh02], "contractual_fiscal_years.csv": [year], "cash_transactions.csv": transactions}
    records = {("fixtures", file): [Row("fixtures", file, i, row) for i, row in enumerate(entries, start=2)]
               for file, entries in data.items()}
    figures = mortgage_rows(records)
    assert sum(r["value_status"] == "open" for r in figures) == 5
    section = standalone_table(publication_report([], figures, [], []), MORTGAGE)
    assert "Illustrative SMI monthly-equivalent payment | 2026-11-23 | -457.50" in section
    assert "Invented monthly equivalent. SMI terms are from Pass 3 frozen 2026-11-23" in section
    mapping = next(row for row in claim_mapping() if row["manuscript_locator"].startswith("§3"))
    assert "illustrative monthly equivalent under Pass 3 SMI terms frozen on 23 November 2026" in mapping["supported_scope"]
