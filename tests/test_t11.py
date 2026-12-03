"""Independent bill, funding and transaction controls through the installed command."""

import csv
import json
from pathlib import Path
import subprocess
import sys

import pytest

from delta_engine.council_tax import compare_bill
from delta_engine.housing_events import event_ledger

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((ROOT / path).read_bytes())


def run(out, *flags, check=True):
    return subprocess.run([str(Path(sys.executable).with_name("delta-engine")), "council-tax",
                           "--output", str(out), *map(str, flags)], cwd=ROOT, text=True, capture_output=True, check=check)


def csv_rows(out, name):
    with (out / name).open() as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("t11") / "main"
    run(out)
    return out


@pytest.fixture(scope="module")
def cases(bundle):
    return {(r["case_id"], r["option"]): r for r in csv_rows(bundle, "cases.csv")}


@pytest.mark.parametrize("case,option,old,due,gain", [
    ("P2-C09", "identity", 3000, 3000, 0), ("P2-C09", "full-local", 3000, 0, 3000),
    ("P2-C09", "minimum", 3000, 1000, 2000), ("P2-C09", "replacement", 3000, 4000, -1000),
    ("review-80", "full-local", 2000, 0, 2000), ("fully-credited", "full-local", 0, 0, 0),
    ("zero-liability", "full-local", 0, 0, 0), ("last-penny", "full-local", 1, 0, 1)])
def test_supplied_controls(cases, case, option, old, due, gain):
    r = cases[case, option]
    assert r["baseline_calculated_ctr"] == r["baseline_payments_in_period"] == ""
    assert [int(r[k]) for k in ("baseline_bill", "option_bill", "change_resources_after_tax",
                                "change_ordinary_uc", "change_household_cash_receipts")] == [old, due, gain, 0, 0]


def test_funding_and_consolidation(cases, bundle):
    local, central = (cases["P2-C09", k] for k in ("full-local", "full-central"))
    for r, funding in ((local, 0), (central, 3000)):
        assert int(r["central_grant"]) == funding
        assert int(r["local_increment"]) == 3000 - funding
        assert int(r["additional_credit"]) == int(r["consolidated_increment"]) == 3000
        assert r["option_bill"] == "0"
    entries = [r for r in csv_rows(bundle, "component_ledger.csv") if r["case_id"] == "P2-C09"
               and r["option"] == "full-central" and r["basis"] == "intergovernmental grant"]
    assert [(r["payer"], r["payee"], r["settlement_date"], r["amount"]) for r in entries] == [
        ("central government", "council", "2026-10-31", "3000")]


@pytest.mark.parametrize("case,option,award,new", [
    ("Ealing-15417", "smooth", 1680, 1680), ("Ealing-15418", "smooth", 1680, 1680),
    ("Ealing-15419", "smooth", 1260, 1680), ("Ealing-15518", "smooth", 1260, 1660),
    ("Glasgow", "identity", 2100, 2100), ("Denbighshire", "identity", 2100, 2100)])
def test_adopted_rules(cases, case, option, award, new):
    # £1,460 less £365 ordinary discount = £3 per day. Seven days = £21.
    r = cases[case, option]
    assert [int(r[k]) for k in ("eligible_liability", "baseline_calculated_ctr", "baseline_credit",
                                "option_credit", "option_bill")] == [2100, award, award, new, 2100-new]
    assert int(r["option_resources_after_tax"]) == int(r["cash_received_in_period"]) - (2100-new)


def test_integrations(cases, bundle):
    r = cases["C05p-managed", "full-local"]
    assert [int(r[k]) for k in ("payable_uc", "claimant_payable_cash", "landlord_payment",
                                "baseline_resources_after_tax", "option_resources_after_tax")] == [117490,42490,75000,29490,32490]
    f = cases["family", "full-local"]
    for side, cost, resources in (("baseline", 692, 62802), ("option", 0, 63494)):
        assert int(f[side + "_weekly_needs_top_up"]) == 13946
        assert int(f[side + "_weekly_net_council_tax"]) == cost
        assert int(f[side + "_weekly_comparable_resources"]) == resources
    disregard, unknown = csv_rows(bundle, "hub.csv")
    assert disregard["net_gain_gbp"] == "60.00"
    assert (unknown["hub_payment_gbp"], unknown["change_uc_gbp"], unknown["net_gain_gbp"]) == ("60.00", "0.00", "")
    assert "unknown" in unknown["reason"]


def test_events(bundle):
    rows = csv_rows(bundle, "housing_events.csv")
    def amounts(case, field):
        return [int(x[field]) for x in rows if x["case_id"] == case]
    assert amounts("guarantee-no-call", "gross_cash") == [0,0]
    assert amounts("guarantee-called", "guarantee_exposure") == [50000,40000,0]
    assert amounts("guarantee-called", "gross_cash") == [0,10000,0]
    assert amounts("cash-advance", "advance_owed") == [50000,40000,40000]
    assert [(r["date"],r["payer"],r["payee"],r["amount"]) for r in rows if r["event"] == "repayment"] == [
        ("2026-10-22","tenant","council","10000")]
    assert amounts("cash-advance","gross_cash") == [50000,10000,4500]
    s = {r["case_id"]:r for r in csv_rows(bundle,"housing_balances.csv")}
    for case, collection in (("energy-zero-collection",0),("energy-partial-collection",2000)):
        assert [int(s[case][k]) for k in ("household_energy_support","landlord_assessed","landlord_collected",
                                         "landlord_unpaid")] == [9000,6000,collection,6000-collection]
        assert s[case]["retrofit_amount"] == ""


@pytest.mark.parametrize("edit,reason", [
    ({"current_credit":10001}, "credits exceed"), ({"annual_discount":100}, "unknown fields"),
    ({"options":["full-local","full-local"]}, "duplicate")])
def test_invalid_before_publication(tmp_path, edit, reason):
    data = read("data/fixtures/council-tax.json")
    data["cases"][0].update(edit)
    inp, out = tmp_path/"input", tmp_path/"result"
    inp.write_text(json.dumps(data))
    result = run(out, "--cases", inp, check=False)
    assert result.returncode and reason in result.stderr and not out.exists()


@pytest.mark.parametrize("edit,reason", [
    ({"authority":"Brent"}, "authority"), ({"start":"2026-10-12","end":"2026-10-18"},"October"),
    ({"assessed_weekly":None},"income"), ({"non_dependants":1},"non_dependants")])
def test_missing_rules_leave_charge(edit, reason):
    data = read("data/fixtures/council-tax.json")
    f = data["defaults"]["annual-charge"] | {"nation":"England","authority":"Ealing","id":"x"} | edit
    row = compare_bill(f, "identity", {"method":"identity"}, read("data/rules/council-tax-2026.json"))
    assert row["eligible_liability"] == 2100 and row["baseline_credit"] is None
    assert reason in row["unresolved"]


def test_sensitive_input_and_dated_cash(tmp_path, cases):
    data = read("data/fixtures/council-tax.json")
    data["cases"][0].update(current_credit=8000,billing_records={"baseline":{
        "instalments":[{"ref":"I1","date":"2026-10-15","amount":2100}],
        "payments":[{"ref":"P1","date":"2026-10-16","amount":900}]}})
    inp, out = tmp_path/"case.json", tmp_path/"out"
    inp.write_text(json.dumps(data))
    run(out,"--cases",inp)
    r = {(x["case_id"],x["option"]):x for x in csv_rows(out,"cases.csv")}
    changed = r["P2-C09","full-local"]
    assert [int(changed[k]) for k in ("additional_credit","baseline_instalments_in_period",
                                      "baseline_payments_in_period")] == [2000,2100,900]
    assert r["Glasgow","identity"] == cases["Glasgow","identity"]
    assert changed["option_payments_in_period"] == ""


def test_duplicate_recovery_rejected():
    data = read("data/fixtures/housing-events.json")
    events = data["cases"]["cash-advance"]
    events.insert(2,events[1])
    with pytest.raises(ValueError, match="duplicate"):
        event_ledger(data)


def test_extra_relief_limits_supplement_and_unknown_cash(tmp_path):
    data = read("data/fixtures/council-tax.json")
    data["cases"][0]["other_relief"] = 2999
    inp, out = tmp_path/"cases.json", tmp_path/"out"
    inp.write_text(json.dumps(data))
    run(out,"--cases",inp)
    r = next(x for x in csv_rows(out,"cases.csv") if x["case_id"]=="P2-C09" and x["option"]=="full-local")
    assert (r["additional_credit"],r["option_credit"],r["option_bill"]) == ("1","7001","0")


def test_minimum_weekly_award():
    data = read("data/fixtures/council-tax.json")
    f = data["defaults"]["annual-charge"] | {"nation":"England","authority":"Ealing","id":"small",
          "annual_charge":14600,"annual_discount":3650,"income_type":"net employment","assessed_weekly":10000}
    r = compare_bill(f,"identity",{"method":"identity"},read("data/rules/council-tax-2026.json"))
    assert r["eligible_liability"] == 210 and r["baseline_calculated_ctr"] == 0


def test_duplicate_credit_field(tmp_path):
    inp, out = tmp_path/"cases.json", tmp_path/"out"
    inp.write_text((ROOT/"data/fixtures/council-tax.json").read_text().replace('"current_credit": 7000',
                  '"current_credit": 10000, "current_credit": 7000', 1))
    result = run(out,"--cases",inp, check=False)
    assert result.returncode and "duplicate JSON field current_credit" in result.stderr and not out.exists()


@pytest.mark.parametrize("call_pence", [50000, 50001])
def test_guarantee_call_at_limit_and_one_penny_over(tmp_path, call_pence):
    data = read("data/fixtures/housing-events.json")
    events = data["cases"]["guarantee-called"]
    call = next(event for event in events if event[1] == "verified-call")
    call[2] = call_pence
    inp, out = tmp_path / "events.json", tmp_path / "result"
    inp.write_text(json.dumps(data))
    result = run(out, "--events", inp, check=False)

    if call_pence > 50000:
        assert result.returncode != 0
        assert "payment exceeds outstanding balance" in result.stderr
        assert not out.exists()
        return

    assert result.returncode == 0, result.stderr
    ledger = [r for r in csv_rows(out, "housing_events.csv") if r["case_id"] == "guarantee-called"]
    assert [(r["event"], r["amount"], r["gross_cash"], r["guarantee_exposure"]) for r in ledger] == [
        ("commit", "50000", "0", "50000"),
        ("verified-call", "50000", "50000", "0"),
        ("expire", "0", "0", "0"),
    ]


def test_brent_full_local_funding(cases):
    row = cases["other-authority", "full-local"]
    assert (row["authority"], row["eligible_liability"], row["central_grant"]) == ("Brent", "2100", "0")
    for key in ("baseline_calculated_ctr", "additional_credit", "local_increment", "consolidated_increment"):
        assert row[key] == ""
    assert row["unresolved"] == "no adopted rule indexed for this nation and authority"
