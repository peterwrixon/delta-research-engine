import csv
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

from delta_engine.hub import Sessions
from delta_engine.inputs import read_cases, read_policy, read_rules
from delta_engine.model import calculate

CASES = Path("data/fixtures/households_t06.toml")
SCENARIOS = Path("config/scenarios")
PREFERRED = SCENARIOS / "hub_preferred.toml"
POLICY = read_policy(tomllib.loads(PREFERRED.read_text()))
RULES = read_rules(json.loads(Path("data/rules/gb-2026-27.json").read_text()))
C06 = read_cases(tomllib.loads(CASES.read_text()))[0].household


def run(out, scenario=PREFERRED, cases=CASES):
    cmd = [Path(sys.executable).with_name("delta-engine"), "compare", "--cases", cases,
           "--scenario", scenario, "--output", out, "--national-total"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
    with (out / "cases.csv").open() as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def variant(tmp_path, old, new):
    p = tmp_path / "variant.toml"
    config = PREFERRED.read_text()
    assert config.count(old) == 1
    p.write_text(config.replace(old, new))
    return p


@pytest.mark.parametrize("mode,uc,gain,transfer", [
    ("preferred", "424.90", "60.00", "484.90"),
    ("earnings", "391.90", "27.00", "451.90"),
    ("offset", "364.90", "0.00", "424.90"),
])
def test_worked_examples_and_payees(tmp_path, mode, uc, gain, transfer):
    out = tmp_path / "bundle"
    rows = run(out, SCENARIOS / f"hub_{mode}.toml")
    for case in ("C06", "P2-C07"):
        r = rows[case]
        assert r["current_entitlement_gbp"] == "424.90"
        assert r["scenario_entitlement_gbp"] == r["scenario_claimant_payable_cash_gbp"] == uc
        assert r["scenario_hub_payment_gbp"] == "60.00"
        assert r["scenario_dwp_direct_transfer_gbp"] == transfer
        assert r["delta_household_resources_gbp"] == gain
        assert r["scenario_payable_uc_without_childcare_gbp"] == uc
    declined = rows["SYN-no-sessions"]
    assert declined["scenario_entitlement_gbp"] == "424.90"
    assert declined["scenario_hub_payment_gbp"] == declined["delta_entitlement_gbp"] == "0.00"
    with (out / "component_ledger.csv").open() as f:
        ledger = [line for line in csv.DictReader(f) if line["case_id"] == "P2-C07" and line["side"] == "scenario"]
    transfers = [line for line in ledger if line["payer"] == "DWP" and line["kind"] == "AP transfer"]
    assert sum(Decimal(line["amount_gbp"]) for line in transfers) == Decimal(transfer)
    incentive = next(line for line in transfers if line["item"] == "unrestricted Hub payment")
    assert (incentive["payee"], incentive["amount_gbp"]) == (rows["P2-C07"]["participant_id"], "60.00")
    prov = json.loads((out / "provenance.json").read_text())
    assert set(prov["hub_assumptions"]["treatments"]) == {"uc", "income_tax", "national_insurance", "ctr", "benefit_cap"}
    assert prov["evidence"]["hub_context"]["records"]["B-007"]["classification"] == "illustration"


def test_configurable_rate_and_limit_per_person_per_ap(tmp_path):
    rate = variant(tmp_path, 'session_rate_gbp = "15.00"', 'session_rate_gbp = "20.00"')
    # Two people in October and one of them again in November, each completing eight sessions.
    source = CASES.read_text()
    common, *cases = source.split("[[case]]")
    original = next(c for c in cases if 'case_id = "SYN-eight"' in c)
    people = [original, original.replace("SYN-eight", "second-person"),
              original.replace('case_id = "SYN-eight"', 'case_id = "same-person-next-AP"')
              .replace("2026-10-01", "2026-11-01").replace("2026-10-31", "2026-11-30")]
    fixture = tmp_path / "people.toml"
    fixture.write_text("[[case]]".join([common, *people]))
    out = tmp_path / "bundle"
    rows = run(out, rate, fixture)
    assert len(rows) == 3
    assert all(r["scenario_hub_payment_gbp"] == "150.00" for r in rows.values())
    assert sum(Decimal(r["scenario_hub_payment_gbp"]) for r in rows.values()) == 450
    with (out / "component_ledger.csv").open() as f:
        assert [r["amount_gbp"] for r in csv.DictReader(f) if r["item"] == "unrestricted Hub payment"
                and r["side"] == "scenario"] == ["150.00"] * 3
    assert json.loads((out / "provenance.json").read_text())["input_sha256"]["scenario"] == sha256(rate.read_bytes()).hexdigest()


@pytest.mark.parametrize("reimburse,reimbursement,dwp_gain,net", [
    ("none", "0.00", "60.00", "48.00"), ("full_actual", "12.00", "72.00", "60.00"),
])
def test_actual_travel_is_separate(tmp_path, reimburse, reimbursement, dwp_gain, net):
    policy = variant(tmp_path, 'expenses = "full_actual"', f'expenses = "{reimburse}"')
    r = run(tmp_path / "run", policy)["SYN-travel"]
    assert r["scenario_hub_payment_gbp"] == "60.00"
    assert r["scenario_participation_cost_gbp"] == "12.00" and r["current_participation_cost_gbp"] == "0.00"
    assert (r["scenario_expense_reimbursement_gbp"], r["delta_dwp_direct_transfer_gbp"],
            r["delta_household_resources_gbp"]) == (reimbursement, dwp_gain, net)


@pytest.mark.parametrize("treatment,cap,uc,gain", [
    ("disregard", "50.00", "374.90", "60.00"), ("count", "110.00", "314.90", "0.00"),
])
def test_synthetic_already_binding_benefit_cap(tmp_path, treatment, cap, uc, gain):
    scenario = variant(tmp_path, 'benefit_cap = "disregard"', f'benefit_cap = "{treatment}"')
    r = run(tmp_path / "bundle", scenario)["SYN-binding-cap"]
    assert r["current_benefit_cap_reduction_gbp"] == "50.00" and r["current_entitlement_gbp"] == "374.90"
    assert (r["scenario_benefit_cap_reduction_gbp"], r["scenario_hub_payment_gbp"],
            r["scenario_entitlement_gbp"], r["delta_household_resources_gbp"]) == (cap, "60.00", uc, gain)


@pytest.mark.parametrize("local_rule", ['ctr = "unknown"', ""])
def test_local_ctr_unknown_withholds_only_unresolved_result(tmp_path, local_rule):
    scenario = tmp_path / "earnings-unknown.toml"
    scenario.write_text((SCENARIOS / "hub_earnings.toml").read_text().replace('ctr = "disregard"', local_rule))
    out = tmp_path / "run"
    r = run(out, scenario)["P2-C07"]
    assert (r["scenario_hub_payment_gbp"], r["delta_entitlement_gbp"], r["delta_resources_before_ctr_gbp"]) == (
        "60.00", "-33.00", "27.00")
    assert r["delta_household_resources_gbp"] == ""
    assert "local CTR" in r["net_gain_unresolved_reason"]
    trace = next(t for t in json.loads((out / "provenance.json").read_text())["traces"] if t["result"]["case_id"] == "P2-C07")
    assert trace["result"]["delta_household_resources_gbp"] is None
    assert r["net_gain_unresolved_reason"] in (out / "comparison.md").read_text()
    assert json.loads((out / "status.json").read_text())["unresolved_net_gains"]["P2-C07"] == r["net_gain_unresolved_reason"]


def test_session_duration_frequency_and_eligibility():
    person = replace(C06.participant, sessions=(Sessions("coach_approved_training", 3, 120),
                                               Sessions("voluntary_job_search", 2, 60),
                                               Sessions("unapproved_training", 5, 240)))
    h = replace(C06, participant=person)
    terms = replace(POLICY.hub, session_minutes=120, max_sessions_per_ap=2)
    award = calculate(h, RULES, replace(POLICY, hub=terms))
    assert (award.hub.qualifying_sessions, award.hub.sessions_within_frequency, award.hub.gross) == (3, 2, 3000)
    assert calculate(replace(h, participant=replace(person, eligible=False)), RULES, POLICY).hub.gross == 0


def test_earnings_crossing_allowance_and_limited_uc_headroom():
    policy = read_policy(tomllib.loads((SCENARIOS / "hub_earnings.toml").read_text()))
    parent = replace(C06, qualifying_child_birth_years=(2019,), earnings=68000)
    assert calculate(parent, RULES, policy).entitlement - calculate(parent, RULES).entitlement == -1650
    low_award = replace(C06, earnings=76000)
    offset = read_policy(tomllib.loads((SCENARIOS / "hub_offset.toml").read_text()))
    assert calculate(low_award, RULES).entitlement == 690
    adjusted = calculate(low_award, RULES, offset)
    assert (adjusted.hub_uc_offset, adjusted.entitlement, adjusted.dwp_direct_transfer) == (690, 0, 6000)


def test_reject_duplicate_participant_and_bad_terms():
    facts = tomllib.loads(CASES.read_text())
    facts["case"][1]["hub"]["person_id"] = facts["case"][0]["hub"]["person_id"]
    with pytest.raises(ValueError, match="duplicate Hub participant and AP"):
        read_cases(facts)
    terms = tomllib.loads(PREFERRED.read_text())
    terms["hub"]["session_minutes"] = True
    with pytest.raises(ValueError, match="session_minutes"):
        read_policy(terms)
