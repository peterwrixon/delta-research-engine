from copy import deepcopy
import json

import pytest

from delta_engine.bundle import digest
from delta_engine.fiscal import reviewed_payloads
from delta_engine.publication import (
    ASSET, Row, accounting_rows, asset_finance_rows, assurance_rows, display, figure, historical_rows,
    publication_report,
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
    assert new[f"{ASSET}/HH-04-mixed/receipt"]["source_locator"] == "fixtures/cash_transactions.csv:5#amount"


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
