import csv
from dataclasses import replace
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

from delta_engine.inputs import read_cases, read_rules
from delta_engine.model import Policy, calculate

FIXTURE = Path("data/fixtures/households_t04.toml")
RULES = read_rules(json.loads(Path("data/rules/gb-2026-27.json").read_text()))
PARENT, LOWER, HIGHER, CARER = [c.household for c in read_cases(tomllib.loads(FIXTURE.read_text()))]


@pytest.mark.parametrize("paid,eligible,reimbursed,residual", [
    (0, 0, 0, 0), (10, 10, 9, 1), (40000, 30000, 25500, 14500),
    (126009, 126009, 107108, 18901), (126010, 126010, 107109, 18901),
    (126012, 126012, 107109, 18903), (200000, 200000, 107109, 92891),
])
def test_childcare_share_rounding_and_cap(paid, eligible, reimbursed, residual):
    costs = replace(PARENT.childcare, paid=paid, eligible_attributable=eligible)
    award = calculate(replace(PARENT, childcare=costs), RULES)
    assert award.childcare_element == reimbursed
    assert award.residual_childcare_cost == residual
    assert award.dwp_direct_transfer == 62434 + reimbursed


@pytest.mark.parametrize("changes", [
    {"paid_on": date(2026, 9, 30)}, {"care_end": date(2026, 11, 1)},
    {"care_start": date(2026, 9, 1), "care_end": date(2026, 9, 30)},
    {"eligible_attributable_gbp": "401.00"}, {"registered_provider": False},
    {"work_related": False}, {"reported_in_time": False},
])
def test_reject_unsupported_costs(changes):
    data = tomllib.loads(FIXTURE.read_text())
    data["case"][0]["childcare_cost"].update(changes)
    with pytest.raises(ValueError, match="childcare"):
        read_cases(data)


@pytest.mark.parametrize("key", ["registered_provider", "work_related", "reported_in_time",
                                 "eligible_attributable_gbp", "paid_on", "care_start", "care_end"])
def test_require_childcare_facts(key):
    data = tomllib.loads(FIXTURE.read_text())
    del data["case"][0]["childcare_cost"][key]
    with pytest.raises(ValueError, match=f"missing fields.*{key}"):
        read_cases(data)


@pytest.mark.parametrize("changes,expected", [
    ({"external_carers_allowance_received": True}, "external Carer's Allowance"),
    ({"limited_capability_for_work": False}, "requires limited capability"),
    ({"specialist_elements": {"qualifying_care": False, "lcwra_group": "awaiting_assessment"}}, "LCWRA group"),
    ({"specialist_elements": {"qualifying_care": True, "lcwra_group": "none"}}, "cared_for_id"),
])
def test_unresolved_health_or_caring_facts(changes, expected):
    data = tomllib.loads(FIXTURE.read_text())
    data["case"][1].update(changes)
    with pytest.raises(ValueError, match=expected):
        read_cases(data)


@pytest.mark.parametrize("household,statutory,extension,adverse", [
    (PARENT, 71000, 71000, 45000), (LOWER, 71000, 71000, 71000),
    (HIGHER, 71000, 71000, 71000), (CARER, 0, 45000, 0),
])
def test_earnings_expose_allowance_eligibility(household, statutory, extension, adverse):
    h = replace(household, earnings=90000)
    for policy, allowance in [(Policy(), statutory), (Policy("extend", 45000), extension),
                              (Policy("replace_eligible", 45000), adverse)]:
        award = calculate(h, RULES, policy)
        assert award.allowance == allowance
        assert award.earnings_reduction == (90000 - allowance) * 55 // 100


def test_lcw_alone_does_not_establish_lcwra():
    h = replace(LOWER, lcwra_group="none", earnings=90000)
    award = calculate(h, RULES)
    assert (award.allowance, award.lcwra_element, award.entitlement) == (71000, 0, 32040)


def test_overlap_uses_the_payable_group_even_if_carer_rate_is_higher():
    for case, component in ((LOWER, 21726), (HIGHER, 42980)):
        both = replace(case, qualifying_care_for="recipient")
        award = calculate(both, replace(RULES, carer=50000))
        assert (award.lcwra_element, award.carer_element, award.entitlement) == (component, 0, 42490 + component)


def run_cli(output, cases=FIXTURE, scenario="identity"):
    cli = Path(sys.executable).with_name("delta-engine")
    subprocess.run([cli, "compare", "--cases", cases, "--scenario", f"config/scenarios/{scenario}.toml",
                    "--output", output], check=True)
    with (output / "cases.csv").open() as f:
        rows = {r["case_id"]: r for r in csv.DictReader(f)}
    provenance = json.loads((output / "provenance.json").read_text())
    return rows, {t["result"]["case_id"]: t for t in provenance["traces"]}


@pytest.mark.parametrize("scenario", ["identity", "extend_work_allowance"])
def test_t04_generated_rows(tmp_path, scenario):
    out = tmp_path / "first"
    rows, traces = run_cli(out, scenario=scenario)
    assert {r["unit_id"] for r in rows.values()}.isdisjoint({"parent-01"})
    assert len({r["unit_id"] for r in rows.values()}) == 4
    for cid, award in {"C03": "964.34", "C04a": "642.16", "C04b": "854.70", "C04c": "634.24"}.items():
        row = rows[cid]
        assert row == traces[cid]["result"]
        for side in ("current", "scenario"):
            for measure in ("entitlement", "claimant_payable_cash", "dwp_direct_transfer"):
                assert row[f"{side}_{measure}_gbp"] == award
        assert row["delta_dwp_direct_transfer_gbp"] == "0.00"
    assert rows["C03"]["current_maximum_gbp"] == "1068.84"
    assert rows["C03"]["current_earnings_reduction_gbp"] == "104.50"
    assert rows["C03"]["current_residual_childcare_cost_gbp"] == "60.00"
    assert {"A-013", "A-014"} <= set(traces["C03"]["rule_claim_ids"])
    status = json.loads((out / "status.json").read_text())
    assert status["national_dwp_transfer"] == {
        "amount_gbp": None, "reason": "representative GB population inputs unavailable"}
    repeat = tmp_path / "repeat"
    run_cli(repeat, scenario=scenario)
    assert len(list(out.iterdir())) == 5
    assert {p.name: p.read_bytes() for p in out.iterdir()} == {p.name: p.read_bytes() for p in repeat.iterdir()}


def test_cli_transmits_changed_facts_to_outputs_and_traces(tmp_path):
    fixture = tmp_path / "changed.toml"
    original = FIXTURE.read_text()
    fixture.write_text(original.replace('"400.00"', '"500.00"'))
    rows, traces = run_cli(tmp_path / "sensitivity", cases=fixture)
    assert rows["C03"]["current_childcare_element_gbp"] == "425.00"
    assert rows["C03"]["current_dwp_direct_transfer_gbp"] == "1049.34"
    assert traces["C03"]["fixture_facts"]["childcare_cost"]["eligible_attributable_gbp"] == "500.00"
    fixture.write_text(original.replace('qualifying_care = false', 'qualifying_care = true\ncared_for_id = "recipient"', 1))
    rows, traces = run_cli(tmp_path / "overlap", cases=fixture)
    r = rows["C04a"]
    assert (r["current_lcwra_element_gbp"], r["current_carer_element_gbp"],
            r["current_entitlement_gbp"]) == ("217.26", "0.00", "642.16")
    assert "29(4)" in r["current_specialist_decision"]
    assert {"A-009", "A-011", "A-024", "A-025", "A-026"} <= set(traces["C04a"]["rule_claim_ids"])


@pytest.mark.parametrize("earnings,current,adverse", [
    ("900.00", ("624.34", "964.34", "340.00", "60.00"), ("481.34", "821.34", "340.00", "60.00")),
    ("2400.00", ("0.00", "139.34", "139.34", "260.66"), ("0.00", "0.00", "0.00", "400.00")),
    ("2500.00", ("0.00", "84.34", "84.34", "315.66"), ("0.00", "0.00", "0.00", "400.00")),
])
def test_childcare_affordability_from_payable_uc(tmp_path, earnings, current, adverse):
    fixture = tmp_path / "households.toml"
    fixture.write_text(FIXTURE.read_text().replace('assessed_earnings_gbp = "900.00"',
                                                  f'assessed_earnings_gbp = "{earnings}"'))
    out = tmp_path / "comparison"
    rows, traces = run_cli(out, cases=fixture, scenario="adverse_work_allowance")
    row = rows["C03"]
    assert traces["C03"]["result"] == row
    report = (out / "comparison.md").read_text()
    assert "Childcare bill less element, before earnings deduction" in report
    for side, expected, label in (("current", current, "Current law"), ("scenario", adverse, row["scenario"])):
        assert row[f"{side}_residual_childcare_cost_gbp"] == "60.00"
        assert tuple(row[f"{side}_{field}_gbp"] for field in (
            "payable_uc_without_childcare", "claimant_payable_cash", "payable_uc_increase_from_childcare",
            "childcare_bill_less_payable_uc_increase",
        )) == expected
        assert f"| C03 | {label} | {earnings} | 400.00 | " + " | ".join(expected) + " |" in report
