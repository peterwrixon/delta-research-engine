import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from delta_engine.cli import main
from delta_engine.lending import Appraisal, Contract, replay


CASES = {c["borrower"]: c for c in json.loads(Path("data/fixtures/loan-events.json").read_text())}
TERMS = json.loads(Path("config/scenarios/t14-lending.json").read_text())["contracts"]
APPRAISAL = Appraisal(date(2027, 1, 1), Decimal("0.05"))


def event(id, kind, on="2027-01-31", **payload):
    return dict(id=id, kind=kind, date=on, **payload)


def advance():
    return event("advance", "advance", "2027-01-01", amount=40000)


def assessed(earnings, hardship=False, resources=97000):
    return [
        event("earn", "income", amount=earnings, period="ap"),
        event("ap", "assess", start="2027-01-01", end="2027-01-31",
              sequence=1, rule="pay_period", hardship=hardship, resources=resources),
        event("pay", "collect", sequence=2, assessment="ap", amount=0),
    ]


def run(events, contract="unsecured"):
    return replay(Contract.read(TERMS[contract]), events, APPRAISAL)


def check_reconciliation(row):
    assert row["opening_balance"] + row["advance"] + row["interest"] + row["indexation"] == (
        row["closing_balance"] + row["net_receipts"] + row["remission"]
    )
    assert row["gross_receipts"] - row["refunds"] - row["advance"] == row["cash_to_lender"]
    assert row["net_receipts"] == row["principal_receipts"] + row["interest_receipts"]
    assert row["closing_principal"] == (
        row["opening_principal"] + row["advance"] + row["indexation"]
        - row["principal_receipts"] - row["principal_remission"]
    )
    assert row["closing_interest"] == (
        row["opening_interest"] + row["interest"] - row["interest_receipts"] - row["interest_remission"]
    )


@pytest.mark.parametrize("proceeds, equity, recovered, residual", [
    (12000000, 200000, 200000, 336250),
    (11800000, 0, 0, 536250),
    (11700000, 0, 0, 536250),
    (11810000, 10000, 10000, 526250),
    (12800000, 1000000, 536250, 0),
])
def test_p3_hh_02_sale_waterfall(proceeds, equity, recovered, residual):
    original = CASES["P3-HH-02"]["events"]
    events = [*original[:-1], dict(original[-1], proceeds=proceeds, amount=1000000)]
    rows = run(list(reversed(events)), "hybrid")
    income, sale = rows[-2:]
    assert (income["assessed"], income["gross_receipts"], income["closing_balance"]) == (13750, 13750, 536250)
    assert (sale["available_equity"], sale["collectible"], sale["gross_receipts"]) == (equity, recovered, recovered)
    assert sale["closing_balance"] == residual
    for row in rows:
        check_reconciliation(row)


def test_voluntary_and_early_settlement_cap_cash_and_survive_a_later_sale():
    sale = CASES["P3-HH-02"]["events"][-1]
    events = [advance(), event("extra", "voluntary", amount=5000),
              event("early", "settle", "2027-02-01", amount=50000), sale]
    rows = run(events, "hybrid")
    assert rows[1]["gross_receipts"] == 5000
    assert (rows[2]["gross_receipts"], rows[2]["unapplied_cash"], rows[2]["status"]) == (35000, 15000, "settled")
    assert (rows[-1]["available_equity"], rows[-1]["gross_receipts"], rows[-1]["closing_balance"]) == (200000, 0, 0)


@pytest.mark.parametrize("earnings, hardship, resources, liability, collectible, outcome", [
    (0, False, 97000, 0, 0, "no_liability"),
    (99999, False, 97000, 0, 0, "no_liability"),
    (100000, False, 97000, 0, 0, "no_liability"),
    (190005, False, 97000, 9001, 7000, "missed"),
    (190000, True, 97000, 9000, 0, "hardship_pause"),
    (190000, False, 89000, 9000, 0, "nothing_collectible"),
    (190000, False, None, 9000, None, "assessment_or_protection_unknown"),
    (None, False, 97000, None, None, "assessment_or_protection_unknown"),
])
def test_assessment_protection_and_missed_collection(earnings, hardship, resources, liability, collectible, outcome):
    row = run([advance(), *assessed(earnings, hardship, resources)])[-1]
    assert (row["assessed"], row["collectible"], row["unpaid_collectible"], row["status"]) == (
        liability, collectible, collectible, outcome
    )
    assert row["gross_receipts"] == 0
    check_reconciliation(row)


def test_no_advance_and_no_overcollection():
    events = assessed(200000)
    events[-1]["amount"] = 500000
    row = run(events)[-1]
    assert row["collectible"] == row["principal_receipts"] == row["closing_balance"] == 0


def test_multiple_earnings_annual_credit_refund_allocation_and_death():
    rows = {row["event_id"]: row for row in run(CASES["protected-history"]["events"])}
    assert (rows["posted"]["interest"], rows["posted"]["indexation"]) == (3500, 1400)
    assert (rows["january"]["income"], rows["january"]["assessed"], rows["january"]["collectible"]) == (
        195000, 9500, 7000
    )
    assert (rows["partial-collection"]["unpaid_collectible"], rows["partial-collection"]["status"]) == (2000, "part_paid")
    assert (rows["annual"]["credited_receipts"], rows["annual"]["refund_due"],
            rows["annual"]["total_unpaid_collectible"]) == (5000, 2000, 0)
    refund = rows["refund"]
    assert (refund["refunds"], refund["net_receipts"], refund["principal_receipts"],
            refund["interest_receipts"], refund["credited_receipts"], refund["refund_due"]) == (
        2000, -2000, -1500, -500, 3000, 0
    )
    assert (rows["estate"]["gross_receipts"], rows["estate"]["remission"], rows["estate"]["closing_balance"]) == (
        10000, 61900, 0
    )
    for row in rows.values():
        check_reconciliation(row)


def test_annual_shortfall_compares_with_paid_amount_and_supersedes_prior_unpaid():
    events = CASES["protected-history"]["events"][:-2]
    events = [dict(e, amount=280000) if e["id"] == "year-income" else e for e in events]
    events.append(event("sa", "collect", "2028-02-05", assessment="annual", amount=5000))
    true_up, collection = run(events)[-2:]
    assert (true_up["assessed"], true_up["credited_receipts"], true_up["collectible"],
            true_up["total_unpaid_collectible"]) == (8000, 5000, 3000, 3000)
    assert (collection["gross_receipts"], collection["unapplied_cash"], collection["total_unpaid_collectible"]) == (
        3000, 2000, 0
    )


def test_annual_protected_floor_counts_net_provisional_receipts():
    provisional = assessed(200000)
    provisional[-1]["amount"] = 7000
    year_end = "2027-12-31"
    rows = run([
        dict(advance(), amount=100000),
        *provisional,
        event("full-year", "income", year_end, period="annual", amount=350000),
        event("annual", "true_up", year_end, sequence=1, start="2027-01-01", end=year_end,
              rule="annual", hardship=False, resources=188000, replaces=["ap"]),
        event("top-up", "collect", year_end, sequence=2, assessment="annual", amount=20000),
        event("refund", "refund", "2028-01-02", receipt="pay", amount=2000),
        event("new-top-up", "collect", "2028-01-03", assessment="annual", amount=20000),
    ])
    annual, top_up, refund, new_top_up = rows[-4:]
    assert (annual["assessed"], annual["credited_receipts"], annual["collectible"]) == (15000, 7000, 1000)
    assert (top_up["gross_receipts"], top_up["unapplied_cash"], top_up["unpaid_collectible"]) == (1000, 19000, 0)
    assert (refund["credited_receipts"], refund["unpaid_collectible"]) == (5000, 2000)
    assert new_top_up["gross_receipts"] == 2000
    assert 188000 - sum(row["net_receipts"] for row in rows) == 180000
    for row in rows:
        check_reconciliation(row)


def test_unknown_sale_withholds_dependent_balance_and_keeps_no_cash_sale_distinct():
    original = CASES["P3-HH-02"]["events"]
    sale = dict(original[-1], prior_charges=None)
    term = event("term", "term_end", "2028-01-01")
    unknown, blocked = run([*original[:-1], sale, term], "hybrid")[-2:]
    assert unknown["available_equity"] is unknown["gross_receipts"] is unknown["closing_balance"] is None
    assert blocked["status"] == "blocked_by_unknown_cash"
    assert blocked["remission"] is None
    no_cash = run([*original[:-1], dict(sale, amount=0)], "hybrid")[-1]
    assert no_cash["available_equity"] is None
    assert (no_cash["gross_receipts"], no_cash["closing_balance"]) == (0, 536250)


@pytest.mark.parametrize("kind", ["death", "term_end"])
def test_terminal_write_off(kind):
    terminal = event("terminate", kind, **({"amount": None} if kind == "death" else {}))
    row = run([advance(), terminal], "hybrid")[-1]
    assert (row["gross_receipts"], row["remission"], row["closing_balance"]) == (0, 40000, 0)
    check_reconciliation(row)


def test_timing_keeps_nominal_unchanged_and_reduces_pv():
    early, late = (run(CASES[key]["events"])[-1] for key in ("early", "late"))
    assert early["net_receipts"] == late["net_receipts"] == 100000
    assert early["pv_net_receipts"] == 95251
    assert late["pv_net_receipts"] == 90703


def test_cli_reconciles_event_period_borrower_and_cohort_outputs(tmp_path):
    main(["lending", "--output", str(tmp_path / "bundle")])
    nrows = {}
    for table in ("events", "periods", "borrowers", "cohorts"):
        with (tmp_path / "bundle" / f"{table}.csv").open() as f:
            rows = list(csv.DictReader(f))
        nrows[table] = len(rows)
        for row in rows:
            check_reconciliation({key: int(value) for key, value in row.items() if value.lstrip("-").isdigit()})
    assert nrows["events"] > nrows["periods"] > nrows["borrowers"] > nrows["cohorts"]
