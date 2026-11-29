from dataclasses import replace
from datetime import date
import json
from pathlib import Path
import tomllib

from hypothesis import given, settings, strategies as st
import pytest

from delta_engine.inputs import pence, read_cases, read_policy, read_rules
from delta_engine.model import Policy, calculate

RULES = read_rules(json.loads(Path("data/rules/gb-2026-27.json").read_text()))
CASES = Path("data/fixtures/households.toml")
SINGLE, PARENT, *_ = [case.household for case in read_cases(tomllib.loads(CASES.read_text()))]


@pytest.mark.parametrize("household,policy,earnings,reduction,award", [
    (SINGLE, Policy(), 0, 0, 42490),
    (PARENT, Policy(), 70999, 0, 72884),
    (PARENT, Policy(), 71000, 0, 72884),
    (PARENT, Policy(), 71001, 1, 72883),
    (SINGLE, Policy("extend", 45000), 44999, 0, 42490),
    (SINGLE, Policy("extend", 45000), 45000, 0, 42490),
    (SINGLE, Policy("extend", 45000), 45001, 1, 42489),
    (SINGLE, Policy(), 10, 6, 42484),
    (SINGLE, Policy(), 100000, 55000, 0),
])
def test_pence_arithmetic(household, policy, earnings, reduction, award):
    result = calculate(replace(household, earnings=earnings), RULES, policy)
    assert result.earnings_reduction == reduction
    assert result.entitlement == result.claimant_payable_cash == result.dwp_direct_transfer == award


@settings(derandomize=True, max_examples=200)
@given(parent=st.booleans(), earnings=st.integers(0, 200000), increase=st.integers(0, 200000),
       amount=st.integers(0, 100000), mode=st.sampled_from(["identity", "extend", "replace_eligible"]))
def test_more_earnings_cannot_raise_uc(parent, earnings, increase, amount, mode):
    household = replace(PARENT if parent else SINGLE, earnings=earnings)
    policy = Policy(mode, 0 if mode == "identity" else amount)
    first = calculate(household, RULES, policy)
    second = calculate(replace(household, earnings=earnings + increase), RULES, policy)
    assert 0 <= second.entitlement <= first.entitlement <= first.maximum


@pytest.mark.parametrize("key,value", [
    ("age", 24), ("age", 66), ("adults", 2), ("adults", True), ("eligible_housing", True),
    ("limited_capability_for_work", True), ("qualifying_child_birth_years", [2016]),
    ("qualifying_child_birth_years", [2019, 2019]), ("deductions", True),
    ("other_assessed_income", True), ("childcare_cost", 0), ("specialist_elements", True),
    ("transition", True), ("cap_reduction", True), ("capital_above_disregard", True),
    ("eligible_throughout", False), ("ap_end", date(2026, 11, 1)), ("unmodelled", 0),
])
def test_unsupported_inputs(key, value):
    data = tomllib.loads(CASES.read_text())
    data["case"][0][key] = value
    with pytest.raises(ValueError):
        read_cases(data)


def test_missing_fields_duplicates_unknown_scenario():
    data = tomllib.loads(CASES.read_text())
    data["case"].append(data["case"][0].copy())
    with pytest.raises(ValueError, match="duplicate case_id"):
        read_cases(data)
    data["case"][-1]["case_id"] = "other"
    with pytest.raises(ValueError, match="duplicate unit and AP"):
        read_cases(data)
    del data["common"]["eligible_housing"]
    with pytest.raises(ValueError, match="missing fields.*eligible_housing"):
        read_cases(data)
    with pytest.raises(ValueError, match="missing fields.*amount_gbp"):
        read_policy(dict(id="research", source="fixture", mode="extend", status="illustrative"))
    with pytest.raises(ValueError, match="unknown scenario mode"):
        Policy("other")


@pytest.mark.parametrize("invalid", [2.0, True, "-0.01", "9.999", "NaN", "1e3"])
def test_invalid_money(invalid):
    with pytest.raises(ValueError, match="GBP"):
        pence(invalid)


@pytest.mark.parametrize("changes", [
    {"jurisdiction": "NI"},
    {"ap_start": date(2026, 9, 1), "ap_end": date(2026, 9, 30)},
    {"ap_start": date(2027, 4, 1), "ap_end": date(2027, 4, 30)},
])
def test_no_vintage_fallback(changes):
    with pytest.raises(ValueError, match="no supported rule vintage"):
        calculate(replace(SINGLE, **changes), RULES)


def test_vintage_records_supply_values_and_units():
    data = json.loads(Path("data/rules/gb-2026-27.json").read_text())
    data["records"]["A-016"]["value"] = "50"
    data["records"]["A-018"]["value"] = "700"
    assert calculate(PARENT, read_rules(data)).entitlement == 62884
    data["records"]["A-016"]["units"] = "GBP/AP"
    with pytest.raises(ValueError, match="inconsistent unit or vintage for A-016"):
        read_rules(data)
