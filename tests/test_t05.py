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

from delta_engine.inputs import read_cases, read_policy, read_rules
from delta_engine.model import Policy, calculate

CASES = Path("data/fixtures/households_t05.toml")
RELIEF = Path("data/fixtures/households_t05_relief.toml")
STATUTORY = Path("data/rules/gb-2026-27.json")
SCENARIOS = Path("config/scenarios")
RULES = read_rules(json.loads(STATUTORY.read_text()))
PRIVATE, SOCIAL = [c.household for c in read_cases(tomllib.loads(CASES.read_text()))]


def run_cli(out, scenario, cases=CASES):
    cmd = [Path(sys.executable).with_name("delta-engine"), "compare", "--cases", cases, "--scenario", scenario,
           "--output", out, "--national-total"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
    with (out / "cases.csv").open() as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def test_identity_ledger_provenance_and_determinism(tmp_path):
    first = tmp_path / "first"
    rows = run_cli(first, SCENARIOS / "identity.toml")
    repeat = tmp_path / "repeat"
    run_cli(repeat, SCENARIOS / "identity.toml")
    names = {"cases.csv", "comparison.md", "component_ledger.csv", "provenance.json", "status.json"}
    digests = json.loads((first / "sha256.json").read_text())
    assert digests.keys() == names
    for name in names | {"sha256.json"}:
        content = (first / name).read_bytes()
        assert content == (repeat / name).read_bytes()
        if name in names:
            assert sha256(content).hexdigest() == digests[name]
    assert set(rows) == {"C05s", "C05p"}
    for cid, expected in (("C05s", ("430.00", "854.90", "70.00", "354.90")),
                          ("C05p", ("750.00", "1174.90", "100.00", "324.90"))):
        assert tuple(rows[cid][f"current_{k}_gbp"] for k in
                     ("housing_element", "entitlement", "shortfall_before_relief", "resources_after_rent")) == expected
        assert rows[cid]["delta_dwp_direct_transfer_gbp"] == "0.00"
    prov = json.loads((first / "provenance.json").read_text())
    private = next(t for t in prov["traces"] if t["result"]["case_id"] == "C05p")
    assert private["result"] == rows["C05p"]
    assert private["current_ceiling_source"] == "statutory.monthly_lha"
    assert private["rule_claim_ids"] == ["A-029", "A-002", "A-016", "A-034"]
    assert prov["statutory"]["monthly_lha"]["csv_column"] == "1 Bed 2026 to 2027"
    assert prov["statutory"]["records"]["A-035"]["classification"] == "rule/guidance"
    assert prov["input_sha256"]["cases"] == sha256(CASES.read_bytes()).hexdigest()


@pytest.mark.parametrize("rent,element,shortfall", [(60000, 60000, 0), (75000, 75000, 0), (85000, 75000, 10000)])
def test_private_rent_bounds(rent, element, shortfall):
    h = replace(PRIVATE, eligible_housing=replace(PRIVATE.eligible_housing, rent=rent, liability=rent))
    award = calculate(h, RULES)
    assert award.housing.element == element
    assert rent - award.housing.element == shortfall


def test_rent_different_from_eligible_liability_and_relief_persists():
    h = replace(SOCIAL, eligible_housing=replace(SOCIAL.eligible_housing, rent=55000, relief=7000, relief_payer="Council"))
    current = calculate(h, RULES)
    changed = calculate(h, RULES, Policy("remove_size_reduction_end_relief"))
    assert current.housing.element == 43000
    assert changed.housing.element == 50000
    assert changed.housing.relief == current.housing.relief == 7000


def test_established_exemption_is_a_uc_rule():
    exempt = replace(SOCIAL, eligible_housing=replace(SOCIAL.eligible_housing, exemption="established"))
    award = calculate(exempt, RULES)
    assert (award.housing.size_reduction, award.housing.relief, award.entitlement) == (0, 0, 92490)


@pytest.mark.parametrize("case_index,field,value", [
    (0, "exemption", "unknown"), (0, "spare_bedrooms", True), (0, "spare_bedrooms", 2),
    (0, "relief_paid_gbp", "70.00"), (0, "eligible_liability_gbp", "501.00"),
    (1, "brma", "Ashford council"), (1, "bedroom_entitlement", 2), (1, "nation", "Wales"),
    (1, "exemption", "unknown"), (1, "uc_destination", "unknown"),
])
def test_refuse_unsupported_rental_facts(case_index, field, value):
    data = tomllib.loads(CASES.read_text())
    data["case"][case_index]["eligible_housing"][field] = value
    with pytest.raises(ValueError):
        for case in read_cases(data):
            calculate(case.household, RULES, Policy("private_ceiling", 80000))


def test_missing_geography_wrong_source_and_wrong_vintage():
    data = tomllib.loads(CASES.read_text())
    del data["case"][1]["eligible_housing"]["brma"]
    with pytest.raises(ValueError, match="missing fields.*brma"):
        read_cases(data)
    policy = tomllib.loads((SCENARIOS / "private_ceiling.toml").read_text())
    policy["source"] = "3D_additional_cases.csv#P2-C05"
    with pytest.raises(ValueError, match="source"):
        read_policy(policy)
    rates = json.loads(STATUTORY.read_text())
    rates["monthly_lha"]["period"] = "2025/26"
    with pytest.raises(ValueError, match="LHAE"):
        read_rules(rates)


def test_prices_come_from_dated_records():
    data = json.loads(STATUTORY.read_text())
    data["records"]["A-035"]["one_spare_bedroom_percent"] = "15"
    data["monthly_lha"]["value"] = "720.00"
    rules = read_rules(data)
    assert calculate(SOCIAL, rules).housing.element == 42500
    assert calculate(PRIVATE, rules).housing.element == 72000


def test_housing_cannot_receive_no_housing_allowances():
    assert calculate(PRIVATE, RULES, Policy("extend", 45000)).allowance == 0
    for changes in ({"qualifying_child_birth_years": (2019,)}, {"limited_capability_for_work": True}):
        with pytest.raises(ValueError, match="A-017"):
            calculate(replace(PRIVATE, **changes), RULES)
    with pytest.raises(ValueError, match="zero earnings"):
        calculate(replace(SOCIAL, earnings=90000), RULES)
    with pytest.raises(ValueError, match="under 35"):
        calculate(replace(PRIVATE, age=30), RULES)


def test_separate_social_relief_and_size_scenarios(tmp_path):
    remove = SCENARIOS / "remove_size_reduction.toml"
    social = run_cli(tmp_path / "no-relief", remove)["C05s"]
    assert (social["scenario_entitlement_gbp"], social["delta_resources_after_rent_gbp"]) == ("924.90", "70.00")
    retained = run_cli(tmp_path / "retained", remove, RELIEF)["C05s"]
    assert (retained["scenario_relief_paid_gbp"], retained["delta_resources_after_rent_gbp"]) == ("70.00", "70.00")
    out = tmp_path / "ended"
    social = run_cli(out, SCENARIOS / "remove_size_reduction_end_relief.toml", RELIEF)["C05s"]
    assert (social["delta_dwp_direct_transfer_gbp"], social["delta_relief_paid_gbp"],
            social["delta_resources_after_rent_gbp"]) == ("70.00", "-70.00", "0.00")
    assert social["current_resources_after_rent_gbp"] == social["scenario_resources_after_rent_gbp"] == "424.90"
    with (out / "component_ledger.csv").open() as f:
        relief = [r for r in csv.DictReader(f) if r["item"] == "separate rent relief"]
    assert [(r["side"], r["payer"], r["payee"], r["amount_gbp"]) for r in relief] == [
        ("current", "Synthetic English local authority", "claimant", "70.00"),
        ("scenario", "Synthetic English local authority", "claimant", "0.00")]


@pytest.mark.parametrize("amount,entitlement,shortfall", [
    ("800.00", "1224.90", "50.00"), ("775.00", "1199.90", "75.00"),
])
def test_private_ceiling_sensitivity(tmp_path, amount, entitlement, shortfall):
    config = tmp_path / "ceiling.toml"
    config.write_text((SCENARIOS / "private_ceiling.toml").read_text().replace('"800.00"', f'"{amount}"'))
    rows = run_cli(tmp_path / "bundle", config)
    assert (rows["C05p"]["scenario_entitlement_gbp"], rows["C05p"]["scenario_shortfall_before_relief_gbp"]) == (
        entitlement, shortfall)
    assert rows["C05p"]["current_monthly_ceiling_gbp"] == "750.00"
    assert rows["C05p"]["scenario_monthly_ceiling_gbp"] == amount
    assert rows["C05s"]["delta_dwp_direct_transfer_gbp"] == "0.00"


def test_managed_payment_reconciles_ledger(tmp_path):
    out = tmp_path / "managed"
    r = run_cli(out, SCENARIOS / "managed_housing_payment.toml")["C05p"]
    assert (r["scenario_payable_uc_without_childcare_gbp"], r["scenario_claimant_payable_cash_gbp"],
            r["scenario_landlord_payment_gbp"]) == ("1174.90", "424.90", "750.00")
    assert r["scenario_rent_due_from_claimant_gbp"] == "100.00"
    assert r["current_dwp_direct_transfer_gbp"] == r["scenario_dwp_direct_transfer_gbp"] == "1174.90"
    assert r["current_resources_after_rent_gbp"] == r["scenario_resources_after_rent_gbp"] == "324.90"
    with (out / "component_ledger.csv").open() as f:
        lines = [x for x in csv.DictReader(f) if x["case_id"] == "C05p" and x["side"] == "scenario"]
    transfers = {x["payee"]: Decimal(x["amount_gbp"]) for x in lines if x["kind"] == "AP transfer" and x["payer"] == "DWP"}
    assert transfers == {"claimant": Decimal("424.90"), "landlord": Decimal("750.00")}
    assert sum(transfers.values()) == Decimal(r["scenario_entitlement_gbp"])
