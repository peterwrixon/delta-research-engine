"""Installed CLI checks against fixed reviewer amounts, with no imports from the engine."""

import csv
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

import pytest


CASES = Path("data/fixtures/households_t09.toml")
IDENTITY = Path("config/scenarios/identity.toml")
CLI = Path(sys.executable).with_name("delta-engine")
CONTROLS = Path("tests/fixtures/t09_awards.csv")


def invoke(cases, out, scenario=IDENTITY, check=True):
    return subprocess.run([CLI, "compare", "--cases", cases, "--scenario", scenario, "--output", out],
                          capture_output=True, text=True, check=check)


def records(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def index_rows(bundle):
    return {r["case_id"]: r for r in records(bundle / "cases.csv")}


def changed(tmp, replacements):
    text = CASES.read_text()
    for old, new in replacements:
        assert old in text
        text = text.replace(old, new, 1)
    path = tmp / "changed.toml"
    path.write_text(text)
    return path


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("retained") / "identity"
    invoke(CASES, out)
    return out


def test_frozen_awards_and_all_payees(bundle):
    rows = index_rows(bundle)
    controls = records(CONTROLS)
    assert len(rows) == len(controls) == len({c["case_id"] for c in controls})
    ledger = records(bundle / "component_ledger.csv")
    for c in controls:
        r = rows[c["case_id"]]
        assert r["assessed_earnings_gbp"] == c["earnings"]
        for side in ("current", "scenario"):
            def obs(key):
                return r[f"{side}_{key}"]

            for field in ("unearned", "tariff", "payable_uc", "earnings_reduction", "other_net_cash",
                          "resources_before_rent"):
                assert obs(field + "_gbp") == c[field], (c["case_id"], field)
            assert obs("benefit_cap_reduction_gbp") == c["cap_reduction"]
            assert obs("capital_bands") == c["bands"]
            assert obs("eligibility") == c["eligibility"]
            cash = [e for e in ledger if e["case_id"] == c["case_id"] and e["side"] == side
                    and e["kind"] == "AP transfer"]
            assert all((e["matched_comparison_id"], e["ap_start"], e["ap_end"]) ==
                       (r["matched_comparison_id"], r["ap_start"], r["ap_end"]) for e in cash)
            dwp = [(e["item"], e["payee"], e["amount_gbp"]) for e in cash if e["payer"] == "DWP"]
            expected = [("UC to claimant", "claimant", c["payable_uc"])]
            if r["tenure"] != "none":
                expected.append(("managed UC to landlord", "landlord", "0.00"))
            assert dwp == expected
            if c["payable_uc"]:
                assert sum(Decimal(amount) for _, _, amount in dwp) == Decimal(obs("dwp_direct_transfer_gbp"))
            else:
                assert obs("dwp_direct_transfer_gbp") == ""
            other = [e for e in cash if e["payer"] != "DWP"]
            assert sum(Decimal(e["amount_gbp"]) * (-1 if e["payer"] == "claimant" else 1)
                       for e in other) == Decimal(c["other_net_cash"])
        assert r["delta_dwp_direct_transfer_gbp"] == "0.00"
    assert [(e["payer"], e["payee"], e["amount_gbp"]) for e in ledger if
            e["case_id"] == "T09-floor" and e["side"] == "current" and e["kind"] == "AP transfer"] == [
                ("DWP", "claimant", "61.90"), ("customers", "claimant", "300.00"), ("claimant", "supplier", "100.00")]
    assert rows["T09-cap"]["current_resources_after_rent_gbp"] == "29.42"
    assert rows["T09-cap-grace"]["current_resources_after_rent_gbp"] == "256.90"
    assert rows["T09-capital-16000.01"]["current_income_condition"] == ""
    unknown = rows["T09-cap-unknown"]
    assert unknown["current_income_condition"] == "met" and unknown["current_eligibility"] == "unresolved"
    assert unknown["current_before_cap_gbp"] == "1456.90" and unknown["current_resources_after_rent_gbp"] == ""
    assert unknown["current_unresolved_reason"] == "regulation 82 grace period unresolved"
    assert json.loads((bundle / "status.json").read_text())["national_dwp_transfer"] == {
        "amount_gbp": None, "reason": "representative GB population inputs unavailable"}


def test_fact_propagation_and_unrelated_households(tmp_path, bundle):
    new = changed(tmp_path, [('partner_net_gbp = "400.00"', 'partner_net_gbp = "500.00"')])
    out = tmp_path / "higher"
    invoke(new, out)
    old, new_rows = index_rows(bundle), index_rows(out)
    assert {k for k in old if old[k] != new_rows[k]} == {"T09-parents"}
    assert new_rows["T09-parents"]["current_payable_uc_gbp"] == "811.41"
    assert "| T09-parents | synthetic-parents |" in (out / "comparison.md").read_text()
    assert "811.41" in (out / "comparison.md").read_text()
    assert any(e["case_id"] == "T09-parents" and e["item"] == "UC to claimant" and e["amount_gbp"] == "811.41"
               for e in records(out / "component_ledger.csv"))


@pytest.mark.parametrize("net,award", [("209.99", "970.91"), ("210.00", "970.91"), ("210.01", "970.90")])
def test_single_joint_allowance(tmp_path, net, award):
    path = changed(tmp_path, [('partner_net_gbp = "400.00"', f'partner_net_gbp = "{net}"')])
    out = tmp_path / "wa"
    invoke(path, out)
    assert index_rows(out)["T09-parents"]["current_payable_uc_gbp"] == award


@pytest.mark.parametrize("receipts,assessed,award", [
    ("759.99", "660.00", "61.90"), ("760.00", "660.00", "61.90"), ("760.01", "660.01", "61.89")])
def test_floor_crossing(tmp_path, receipts, assessed, award):
    path = changed(tmp_path, [('receipts_gbp = "300.00"', f'receipts_gbp = "{receipts}"')])
    out = tmp_path / "mif"
    invoke(path, out)
    r = index_rows(out)["T09-floor"]
    assert (r["assessed_earnings_gbp"], r["current_payable_uc_gbp"]) == (assessed, award)


@pytest.mark.parametrize("rent,uc,cut", [("935.48", "1229.41", "0.00"), ("935.49", "1229.42", "0.00"),
                                          ("935.50", "1229.42", "0.01")])
def test_cap_boundary(tmp_path, rent, uc, cut):
    path = changed(tmp_path, [(f'{k} = "1200.00"', f'{k} = "{rent}"') for k in
                              ("actual_rent_gbp", "eligible_liability_gbp")])
    out = tmp_path / "cap"
    invoke(path, out)
    r = index_rows(out)["T09-cap"]
    assert (r["current_payable_uc_gbp"], r["current_benefit_cap_reduction_gbp"]) == (uc, cut)


@pytest.mark.parametrize("amount,award,condition,status", [
    ("424.89", "0.01", "met", "eligible"),
    ("424.90", "0.00", "failed", "income ineligible"),
    ("424.91", "0.00", "failed", "income ineligible"),
])
def test_maintenance_boundary(tmp_path, amount, award, condition, status):
    path = changed(tmp_path, [(f'{k} = "120.00"', f'{k} = "{amount}"') for k in
                              ("monthly_agreement_gbp", "received_gbp")])
    out = tmp_path / "maintenance"
    invoke(path, out)
    r = index_rows(out)["T09-maintenance"]
    for side in ("current", "scenario"):
        assert (r[f"{side}_payable_uc_gbp"], r[f"{side}_income_condition"],
                r[f"{side}_eligibility"]) == (award, condition, status)


@pytest.mark.parametrize("delayed,assessed,awards", [
    (False, ["500.00", "400.00"], ["149.90", "204.90"]),
    (True, ["200.00", "700.00"], ["314.90", "39.90"]),
])
def test_two_period_payroll(tmp_path, delayed, assessed, awards):
    path = CASES.with_name("payroll_t09.toml")
    if delayed:
        text = path.read_text()
        old = "dwp_received_rti_on = 2026-10-31"
        assert text.count(old) == 1
        path = tmp_path / "delayed.toml"
        path.write_text(text.replace(old, "dwp_received_rti_on = 2026-11-01"))
    out = tmp_path / "payroll"
    invoke(path, out)
    rows = sorted(records(out / "cases.csv"), key=lambda r: r["ap_start"])
    assert [r["ap_start"] for r in rows] == ["2026-10-01", "2026-11-01"]
    assert {r["unit_id"] for r in rows} == {"synthetic-payroll"}
    assert [r["assessed_earnings_gbp"] for r in rows] == assessed
    ledger = records(out / "component_ledger.csv")
    for side in ("current", "scenario"):
        assert [r[f"{side}_payable_uc_gbp"] for r in rows] == awards
        assert [r[f"{side}_other_net_cash_gbp"] for r in rows] == ["500.00", "400.00"]
        transfers = [e for e in ledger if e["side"] == side and e["kind"] == "AP transfer"]
        wages = [e for e in transfers if e["payer"] == "employer"]
        assert sorted((e["ap_start"], e["item"], e["amount_gbp"]) for e in wages) == [
            ("2026-10-01", "net pay oct-first", "200.00"), ("2026-10-01", "net pay oct-last", "300.00"),
            ("2026-11-01", "net pay nov", "400.00")]
        assert sum(Decimal(e["amount_gbp"]) for e in wages) == Decimal("900.00")
        uc = sorted((e["ap_start"], e["amount_gbp"]) for e in transfers if e["payer"] == "DWP")
        assert [amt for _, amt in uc] == awards
        assert sum(Decimal(amt) for _, amt in uc) == Decimal("354.80")
    traces = json.loads((out / "provenance.json").read_text())["traces"]
    nov = next(t for t in traces if t["result"]["ap_start"] == "2026-11-01")
    assert "2026-11-30" in nov["provision_sources"]["REG-closing"]["url"]


def payroll_override(tmp_path, old, new, *, change_october=False, separate_unit=False):
    text = CASES.with_name("payroll_t09.toml").read_text()
    schedule = text.split("[common.provision]\n", 1)[1].split("[[case]]", 1)[0]
    assert schedule.count(old) == 1
    if change_october:
        text = text.replace(old, new)
    else:
        schedule = schedule.replace(old, new)
    if separate_unit:
        text = text.replace('case_id = "T09-payroll-nov"\nunit_id = "synthetic-payroll"',
                            'case_id = "T09-payroll-nov"\nunit_id = "second-unit"')
    path = tmp_path / "override.toml"
    path.write_text(text + "\n[case.provision]\n" + schedule)
    return path


@pytest.mark.parametrize("old,new,change_october", [
    ("dwp_received_rti_on = 2026-10-31", "dwp_received_rti_on = 2026-11-01", False),
    ("dwp_received_rti_on = 2026-10-31", "dwp_received_rti_on = 2026-11-01", True),
    ("received_on = 2026-10-31", "received_on = 2026-11-01", False),
    ('net_gbp = "300"', 'net_gbp = "300.01"', False),
], ids=["double-counted", "missed", "wage-date", "amount"])
def test_conflicting_payroll_reference_fails_before_publish(tmp_path, old, new, change_october):
    path = payroll_override(tmp_path, old, new, change_october=change_october)
    out = tmp_path / "bundle"
    result = invoke(path, out, check=False)
    assert result.returncode == 2
    assert "synthetic-payroll" in result.stderr and "oct-last" in result.stderr
    assert not out.exists()


def test_payroll_reference_is_local_to_benefit_unit(tmp_path):
    path = payroll_override(tmp_path, 'net_gbp = "300"', 'net_gbp = "301"', separate_unit=True)
    out = tmp_path / "bundle"
    invoke(path, out)
    assert {r["unit_id"] for r in records(out / "cases.csv")} == {"synthetic-payroll", "second-unit"}


def test_floor_rounding_locator(bundle):
    trace = next(t for t in json.loads((bundle / "provenance.json").read_text())["traces"]
                 if t["result"]["case_id"] == "T09-floor")
    locators = " ".join(trace["provision_locators"])
    assert "6(1A)(a)" in locators and "6(1A)(b)" not in locators
    assert (trace["result"]["current_applied_floor_gbp"], trace["result"]["current_payable_uc_gbp"]) == (
        "660.00", "61.90")


def test_missing_exemption_is_unknown_only_if_it_matters(tmp_path):
    path = changed(tmp_path, [('other_exemptions = "none_confirmed"', '')])
    out = tmp_path / "unknown"
    invoke(path, out)
    r = index_rows(out)["T09-cap"]
    assert (r["current_before_cap_gbp"], r["current_unresolved_reason"], r["current_payable_uc_gbp"]) == (
        "1456.90", "regulation 83 exemption status unresolved", "")
    path.write_text(path.read_text().replace('"1200.00"', '"900.00"'))
    invoke(path, tmp_path / "below")
    assert index_rows(tmp_path / "below")["T09-cap"]["current_payable_uc_gbp"] == "1198.90"


@pytest.mark.parametrize("old,new,message", [
    ('partner_net_gbp = "400.00"', '', "partner_net_gbp"),
    ('ap_start = 2026-10-01\nap_end = 2026-10-31', 'ap_start = 2026-11-01\nap_end = 2026-11-30',
     "November 2026 for payroll only"),
    ('adults = 2', 'adults = 1', "unsupported adults"),
    ('partner_lcw = false', 'partner_lcw = true', "no LCW"),
    ('fully_assessable_ordinary_gbp = "5999.99"', 'fully_assessable_ordinary_gbp = "5999.999"', "GBP"),
    ('eligible_throughout = "subject_to_capital"', 'eligible_throughout = true', "capital eligibility"),
    ('capital_above_disregard = "assess_from_provision"', 'capital_above_disregard = false', "assessed"),
    ('received_on = 2026-10-15', 'received_on = 2026-11-01', "received in the AP"),
    ('residence = "outside_london"', 'residence = "unknown"', "residence"),
    ('startup_overlaps_ap = false', 'startup_overlaps_ap = "unknown"', "start-up"),
    ('permitted_expenses_paid_gbp = "100.00"', 'permitted_expenses_paid_gbp = "300.01"', "losses"),
    ('reference = "nov"', 'reference = "oct-first"', "duplicate payroll"),
    ('assessed_earnings_gbp = "from_provision"', 'assessed_earnings_gbp = "100"', "from provision"),
])
def test_invalid_facts_fail_before_publish(tmp_path, old, new, message):
    path = changed(tmp_path, [(old, new)])
    out = tmp_path / "invalid"
    result = invoke(path, out, check=False)
    assert result.returncode == 2 and message in result.stderr
    assert not out.exists()


def test_new_cases_do_not_extend_scenario_eligibility(tmp_path):
    out = tmp_path / "extension"
    result = invoke(CASES, out, IDENTITY.with_name("extend_work_allowance.toml"), check=False)
    assert result.returncode == 2 and "identity" in result.stderr and not out.exists()


def test_london_cap_uses_its_own_annual_cell(tmp_path):
    path = changed(tmp_path, [('residence = "outside_london"', 'residence = "greater_london"')])
    out = tmp_path / "london"
    invoke(path, out)
    r = index_rows(out)["T09-cap"]
    assert (r["current_cap_limit_gbp"], r["current_benefit_cap_reduction_gbp"]) == ("1413.92", "42.98")
    traces = json.loads((out / "provenance.json").read_text())["traces"]
    cap = next(t for t in traces if t["result"]["case_id"] == "T09-cap")
    assert "A-067" in cap["rule_claim_ids"] and "A-069" not in cap["rule_claim_ids"]
    assert "REG-closing" in cap["provision_sources"]
