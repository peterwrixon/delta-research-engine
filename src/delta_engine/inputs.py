"""Translate and validate versioned records, synthetic facts and policy TOML."""

from dataclasses import dataclass
from datetime import date
import re

from .model import Household, Policy, Rules


def fields(record, required, optional=()):
    if not isinstance(record, dict):
        raise ValueError("expected a table")
    missing = sorted(set(required) - record.keys())
    unknown = sorted(record.keys() - set(required) - set(optional))
    if missing or unknown:
        raise ValueError(f"missing fields {missing}, unknown fields {unknown}")


def pence(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError(f"expected non-negative GBP string with at most two decimals, got {value!r}")
    whole, _, fraction = value.partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def label(value, field):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n|"):
        raise ValueError(f"invalid {field}")
    return value


# Exact row and table locators verified against the Stage 3 Pass 3 v0.1 members
# identified by digest in data/evidence.json. Synthetic case IDs may differ.
HOUSEHOLD_SOURCES = frozenset((
    "3D_household_cases.csv#C01",
    "3D_household_cases.csv#C02a",
    "3D_household_cases.csv#C02b",
    "3D_additional_cases.csv#P2-C10",
))
SCENARIO_SOURCES = frozenset((
    "3D_additional_cases.csv#P2-C10",
    "3D_additional_cases.csv#P2-C02",
    "P3-H_Stage4_technical_handoff.md#GB UC and household comparator",
))


def evidence_source(value, kind, allowed):
    if label(value, "source") not in allowed:
        raise ValueError(f"unknown {kind} evidence reference: {value!r}")
    return value


@dataclass(frozen=True)
class Case:
    case_id: str
    unit_id: str
    source: str
    household: Household


FALSE_ASSUMPTIONS = (
    "childcare_cost", "capital_above_disregard", "other_assessed_income", "sanction", "deductions",
    "specialist_elements", "transition", "cap_reduction", "alternative_routing",
    "timing_changes", "non_dependants",
)
COMMON_FIELDS = ("jurisdiction", "adults", "limited_capability_for_work", "eligible_housing",
                 "eligible_throughout", *FALSE_ASSUMPTIONS)
CASE_FIELDS = ("case_id", "unit_id", "source", "age", "qualifying_child_birth_years",
               "ap_start", "ap_end", "assessed_earnings_gbp")


def read_case(item, common):
    fields(item, CASE_FIELDS, (*COMMON_FIELDS, "nominal_weight"))
    facts = common | item
    for key in FALSE_ASSUMPTIONS:
        if facts[key] is not False:
            raise ValueError(f"unsupported {key}: requires false")
    if facts["eligible_throughout"] is not True:
        raise ValueError("unsupported eligible_throughout: requires true")
    if "nominal_weight" in facts and (type(facts["nominal_weight"]) is not int or facts["nominal_weight"] < 0):
        raise ValueError("nominal_weight requires a non-negative integer")
    years = facts["qualifying_child_birth_years"]
    if not isinstance(years, list):
        raise ValueError("qualifying_child_birth_years must be an array")
    household = Household(
        jurisdiction=label(facts["jurisdiction"], "jurisdiction"), adults=facts["adults"],
        age=facts["age"], qualifying_child_birth_years=tuple(years),
        limited_capability_for_work=facts["limited_capability_for_work"],
        eligible_housing=facts["eligible_housing"], ap_start=facts["ap_start"], ap_end=facts["ap_end"],
        earnings=pence(facts["assessed_earnings_gbp"]),
    )
    household.validate()
    return Case(label(item["case_id"], "case_id"), label(item["unit_id"], "unit_id"),
                evidence_source(item["source"], "household", HOUSEHOLD_SOURCES), household)


def read_cases(data):
    fields(data, ("common", "case"))
    fields(data["common"], COMMON_FIELDS)
    if not isinstance(data["case"], list) or not data["case"]:
        raise ValueError("expected at least one case table")
    cases = []
    for i, item in enumerate(data["case"], start=1):
        try:
            cases.append(read_case(item, data["common"]))
        except ValueError as exc:
            raise ValueError(f"case {i}: {exc}") from exc
    if len({c.case_id for c in cases}) != len(cases):
        raise ValueError("duplicate case_id")
    if len({(c.unit_id, c.household.ap_start) for c in cases}) != len(cases):
        raise ValueError("duplicate unit and AP")
    return sorted(cases, key=lambda c: c.case_id)


def read_policy(data):
    fields(data, ("id", "source", "status", "mode"), ("amount_gbp",))
    for key in ("id", "mode"):
        label(data[key], key)
    if data["status"] != "illustrative":
        raise ValueError("research scenario status must be illustrative")
    if data["mode"] == "identity":
        fields(data, ("id", "source", "status", "mode"))
    else:
        fields(data, ("id", "source", "status", "mode", "amount_gbp"))
    evidence_source(data["source"], "scenario", SCENARIO_SOURCES)
    return Policy(data["mode"], pence(data.get("amount_gbp", "0")))


def read_rules(data):
    records = data["records"]
    fields(records, ("A-002", "A-005", "A-016", "A-018", "A-023", "A-029"))
    units = {"A-002": "GBP per assessment period", "A-005": "GBP per assessment period",
             "A-018": "GBP/AP", "A-016": "percent"}
    for key, unit in units.items():
        r = records[key]
        if (r["units"], r["geography"], r["period"]) != (unit, data["jurisdiction"], "2026/27"):
            raise ValueError(f"inconsistent unit or vintage for {key}")
    taper = records["A-016"]["value"]
    if not isinstance(taper, str) or not taper.isdecimal() or not 0 <= int(taper) <= 100:
        raise ValueError("A-016 must be a whole percentage from 0 to 100")
    return Rules(data["jurisdiction"], date.fromisoformat(data["supported_ap_starts_from"]),
                 date.fromisoformat(data["supported_ap_starts_before"]),
                 pence(records["A-002"]["value"]), pence(records["A-005"]["value"]),
                 pence(records["A-018"]["value"]), int(taper))
