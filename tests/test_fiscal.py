from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
from pathlib import Path

import pytest

from delta_engine.bundle import digest
from delta_engine.fiscal import (
    accounts_control, cash_years, contract_years, controls, fiscal_year, framework_rows, reconcile_case,
    reviewed_payloads, split_cash,
)
from delta_engine.fiscal_history import historical
from delta_engine.lending import Appraisal


APPRAISAL = Appraisal(date(2026, 10, 1), Decimal("0.05"))


def control_loan():
    tx, ledger, _ = controls(APPRAISAL)
    case = dict(
        case="control-loan", public_payer="test department", comparator="none", source="test",
        rule_vintage="test", observation_date="2027-09-30", observed_through="2027-09-30", withhold="",
        known_public_advance="10000", known_public_grant="0", gross_public_out="10000", net_public_receipts="0",
        net_public_cash="-10000", closing_debt="0", last_observed_debt="0", last_observed_debt_date="2027-09-30",
    )
    tx = [row for row in tx if row["case"] == "control-loan"]
    split_cash(tx)
    return case, tx, ledger


def test_cash_eliminates_funding_once_and_only_posts_a_guarantee_call():
    transactions, _, tables = controls(APPRAISAL)
    rows = split_cash(transactions)
    transfer = [r for r in rows if r["transaction_id"] == "control-transfer"]
    assert [(r["scope"], r["reporting_entity"], r["cash"]) for r in transfer] == [
        ("entity", "test department", -8000), ("entity", "test council", 8000),
        ("consolidated", "consolidated public bodies", 0),
    ]
    settled = [r["cash"] for r in rows if r["scope"] == "consolidated" and r["case"] == "control-consolidation"]
    assert sorted(settled) == [-8000, -500, 0]
    uncalled, called = tables["guarantees"]
    assert uncalled["cash_paid"] == 0 and uncalled["accounting_value"] is None
    assert not any(r["case"] == uncalled["case"] for r in rows)
    assert next(r["cash"] for r in rows if r["case"] == called["case"] and r["scope"] == "consolidated") == -5000
    with pytest.raises(ValueError, match="duplicate cash"):
        split_cash(transactions + [transactions[0]])


def test_noncash_controls_reconcile_and_preserve_fiscal_calendar():
    case, transactions, ledger = control_loan()
    summary, _ = reconcile_case(case, transactions, ledger)
    assert (summary["net_public_cash"], summary["closing_debt"]) == (-10000, 0)
    assert (ledger[1]["interest"], ledger[1]["closing_balance"], ledger[1]["cash_to_lender"]) == (1000, 11000, 0)
    assert (ledger[2]["remission"], ledger[2]["closing_balance"], ledger[2]["cash_to_lender"]) == (11000, 0, 0)
    assert fiscal_year(date(2027, 3, 31)) == "2026/27"
    assert fiscal_year(date(2027, 4, 1)) == "2027/28"
    first, second = contract_years(case["case"], ledger, summary["observed_through"])
    assert (first["closing_stock"], first["closing_principal"], first["closing_interest"]) == (10000, 10000, 0)
    assert second["last_event_balance"] == 0
    for field in ("closing_stock", "closing_principal", "closing_interest", "total_unpaid_collectible"):
        assert second[field] is None
    partial, = contract_years(case["case"], ledger[:1], date(2026, 11, 23))
    assert (partial["last_event"], partial["last_event_principal"], partial["last_event_interest"]) == (
        date(2026, 11, 23), 10000, 0,
    )
    assert partial["closing_principal"] is partial["closing_interest"] is None
    by_year = cash_years(split_cash(transactions), {case["case"]: date(2026, 11, 23)})
    assert all(row["complete_fiscal_period_cash"] is None for row in by_year)


@pytest.mark.parametrize("change, message", [
    ("earlier cutoff", "contractual event after cutoff"),
    ("duplicate cash", "cash and contract differ"),
    ("wrong sign", "contractual receipt sign"),
])
def test_invalid_coverage_and_inconsistent_cash_are_rejected(change, message):
    case, transactions, ledger = control_loan()
    if change == "earlier cutoff":
        case["observed_through"] = "2026-11-23"
    elif change == "duplicate cash":
        transactions.append(dict(transactions[0], transaction_id="second-advance"))
    else:
        ledger[0]["cash_to_lender"] = 10000
    with pytest.raises(ValueError, match=message):
        reconcile_case(case, transactions, ledger)


def test_hypothetical_framework_treatments_preserve_cash_and_exclude_double_loss():
    _, control_ledger, tables = controls(APPRAISAL)
    treatments = tables["statistical_sensitivities"]
    assert {r["posted_public_cash"] for r in treatments} == {-10000}
    assert [r["inception_psnb_increase"] for r in treatments] == [0, 4000, 10000]
    for row in tables["financial_reporting_sensitivities"]:
        assert (row["day_one_policy_loss"], row["recognised_loss_before_remission"],
                row["carrying_amount_before_remission"]) == (2000, 2500, 7500)
        assert (row["derecognition_event_id"], row["derecognition_date"], row["contractual_remission"]) == (
            control_ledger[-1]["event_id"], control_ledger[-1]["date"], 11000,
        )
        assert (row["derecognition_loss"], row["derecognition_cash"], row["closing_carrying_amount"],
                row["total_recognised_loss"]) == (7500, 0, 0, 10000)
    with pytest.raises(ValueError, match="either incremental ECL or subsequent fair-value"):
        accounts_control("FVTPL", 10000, 8000, ecl=500, fv_loss=500)
    case, tx, ledger = control_loan()
    summary, _ = reconcile_case(case, tx, ledger)
    views = framework_rows(summary, APPRAISAL)
    assert all(row["amount"] is None for row in views if row["framework"] in {
        "departmental budget", "National Accounts", "financial reporting"
    })
    assert [r["amount"] for r in views if r["status"] == "zero credit by convention"] == [0]
    grant_views = framework_rows(dict(summary, case="HH-04-grant"), APPRAISAL)
    assert all(r["status"] == "inapplicable" for r in grant_views if r["framework"] == "financial reporting")


def test_reviewed_manifest_is_pinned_and_payload_mutation_is_rejected(tmp_path):
    cash = tmp_path / "cash.csv"
    cash.write_bytes(b"original")
    manifest = tmp_path / "sha256.json"
    manifest.write_text(json.dumps({"cash.csv": digest(cash.read_bytes())}))
    expected = digest(manifest.read_bytes())
    assert reviewed_payloads(tmp_path, expected)["cash.csv"] == b"original"
    cash.write_bytes(b"amended")
    with pytest.raises(ValueError, match="payload digest mismatch"):
        reviewed_payloads(tmp_path, expected)
    manifest.write_text(json.dumps({"cash.csv": digest(cash.read_bytes())}))
    with pytest.raises(ValueError, match="manifest differs"):
        reviewed_payloads(tmp_path, expected)


def test_unknown_receipt_cannot_be_promoted_to_a_zero_aggregate():
    case, transactions, ledger = control_loan()
    opening = ledger[:1]
    variants = deepcopy(case)
    variants.update(observed_through="2026-11-23", closing_debt="", net_public_cash="", net_public_receipts="",
                    last_observed_debt="10000", last_observed_debt_date="2026-11-23")
    summary, _ = reconcile_case(variants, transactions, opening)
    assert summary["net_public_cash"] is summary["closing_debt"] is None
    assert summary["known_public_advance"] == summary["last_observed_debt"] == 10000


def test_gross_scope_and_revised_component_sources_are_kept():
    pinned = Path("legacy/L01/pinned/replayed_stdout.md").read_bytes()
    upload = Path("legacy/L01/upload/uc_welfare_engine_outputs.md").read_bytes()
    cells = {}
    for variant, source, first, year_one in (("pinned-main", pinned, 34, 52), ("upload", upload, 35, 55)):
        lines = source.decode().splitlines()
        for number, columns in [(row, (3, 4, 5)) for row in range(1, 12)] + [(0, (2,))]:
            lineno = first + number - 1 if number else year_one
            for column in columns:
                key = f"{variant}-T3R{number}C{column}" if number else f"{variant}-T4R1C{column}"
                cells[key] = dict(id=key, displayed_cell=lines[lineno - 1].split("|")[column].strip(),
                                  line=str(lineno), sha256=digest(source))

    tables, report = historical(cells, [], pinned)
    gross = [r for r in tables["reconciliation"] if r["presentation"] == "Annual gross less comparator"]
    assert [r["printed_gbp_bn"] for r in gross] == ["36.0", "39.1"]
    assert {r["printed_scope_qualifier"] for r in gross} == {"Incl. Yr 1 DHSC"}
    assert all("unresolved" in r["qualification"] for r in gross)
    assert "Incl. Yr 1 DHSC" in report
    revised = {r["presentation"]: r for r in tables["reconciliation"] if r["vintage"] == "revised pinned main"}
    direct = revised["Core living package subtotal from printed components"]
    fine = revised["Core living package subtotal from derivation note"]
    assert (direct["calculated_gbp_bn"], fine["calculated_gbp_bn"]) == ("66.1", "66.08")
    assert "lines 34–38" in direct["source"] and "line 46" in fine["source"]
    assert {f"pinned-main-T3R{row}C3" for row in range(1, 5)} <= {r["id"] for r in tables["printed_cells"]}
