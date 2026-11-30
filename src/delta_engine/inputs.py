"""Translate and validate versioned records, synthetic facts and policy TOML."""

from dataclasses import dataclass
from datetime import date
import re

from .model import Childcare, Household, Policy, Rules
from .housing import Housing, HousingRules
from .hub import HubTerms, Participation, Sessions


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
    "3D_household_cases.csv#C03",
    "3D_household_cases.csv#C04a",
    "3D_household_cases.csv#C04b",
    "3D_household_cases.csv#C04c",
    "3D_household_cases.csv#C05s",
    "3D_household_cases.csv#C05p",
    "3D_household_cases.csv#C06",
    "3D_additional_cases.csv#P2-C07",
    "3D_additional_cases.csv#P2-C05",
    "3D_additional_cases.csv#P2-C10",
))
SCENARIO_SOURCES = frozenset((
    "DELTA_Child_Adequacy_and_Hub_Payments.md#3. A Hub payment the participant can keep",
    "3D_additional_cases.csv#P2-C07",
    "3D_additional_cases.csv#P2-C10",
    "3D_additional_cases.csv#P2-C02",
    "3D_additional_cases.csv#P2-C05",
    "3D_additional_cases.csv#P2-C06",
    "3D_comparator.md#Common case assumptions",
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
    "capital_above_disregard", "other_assessed_income", "sanction", "deductions",
    "transition", "alternative_routing",
    "timing_changes", "non_dependants",
)
COMMON_FIELDS = ("jurisdiction", "adults", "limited_capability_for_work", "eligible_housing",
                 "eligible_throughout", "childcare_cost", "specialist_elements", "cap_reduction", *FALSE_ASSUMPTIONS)
CASE_FIELDS = ("case_id", "unit_id", "source", "age", "qualifying_child_birth_years",
               "ap_start", "ap_end", "assessed_earnings_gbp")


def read_childcare(data):
    if data is False:
        return None
    fields(data, ("paid_gbp", "eligible_attributable_gbp", "paid_on", "care_start", "care_end",
                  "registered_provider", "work_related", "reported_in_time"))
    return Childcare(pence(data["paid_gbp"]), pence(data["eligible_attributable_gbp"]),
                     data["paid_on"], data["care_start"], data["care_end"],
                     data["registered_provider"], data["work_related"], data["reported_in_time"])


def read_specialist(data):
    if data is False:
        return None, None
    fields(data, ("lcwra_group", "qualifying_care"), ("cared_for_id",))
    care = data["qualifying_care"]
    if type(care) is not bool or care != ("cared_for_id" in data):
        raise ValueError("qualifying_care must be boolean and qualifying care requires a cared_for_id")
    recipient = label(data["cared_for_id"], "cared_for_id") if care else None
    return label(data["lcwra_group"], "lcwra_group"), recipient


def read_housing(data):
    if data is False:
        return False
    if not isinstance(data, dict) or data.get("tenure") not in ("social", "private"):
        raise ValueError("eligible housing requires a supported tenure and rental facts")
    geography = ("spare_bedrooms",) if data["tenure"] == "social" else ("brma", "bedroom_entitlement")
    fields(data, ("tenure", "nation", "actual_rent_gbp", "eligible_liability_gbp", "exemption",
                  "relief_paid_gbp", "relief_payer", "uc_destination", *geography))
    return Housing(tenure=data["tenure"], nation=data["nation"], rent=pence(data["actual_rent_gbp"]),
                   liability=pence(data["eligible_liability_gbp"]), exemption=data["exemption"],
                   relief=pence(data["relief_paid_gbp"]), relief_payer=label(data["relief_payer"], "relief_payer"),
                   uc_destination=data["uc_destination"], spare_bedrooms=data.get("spare_bedrooms"),
                   brma=data.get("brma"), bedrooms=data.get("bedroom_entitlement"))


def read_participant(data):
    fields(data, ("person_id", "eligible", "sessions", "additional_cost_gbp"))
    if not isinstance(data["sessions"], list):
        raise ValueError("Hub sessions must be an array")
    sessions = []
    for group in data["sessions"]:
        fields(group, ("activity", "completed", "minutes_each"))
        sessions.append(Sessions(group["activity"], group["completed"], group["minutes_each"]))
    return Participation(label(data["person_id"], "person_id"), data["eligible"], tuple(sessions),
                         pence(data["additional_cost_gbp"]))


def read_hub_terms(data):
    fields(data, ("session_rate_gbp", "session_minutes", "max_sessions_per_ap", "payment_limit_gbp",
                  "uc", "benefit_cap", "income_tax", "national_insurance", "expenses", "spending"), ("ctr",))
    for name, supported in (("income_tax", "exempt"), ("national_insurance", "exempt"), ("spending", "unrestricted")):
        if data[name] != supported:
            raise ValueError(f"unsupported Hub {name} assumption")
    return HubTerms(pence(data["session_rate_gbp"]), data["session_minutes"],
                    data["max_sessions_per_ap"], pence(data["payment_limit_gbp"]),
                    data["uc"], data["benefit_cap"], data.get("ctr", "unknown"), data["expenses"])


def read_case(item, common):
    fields(item, CASE_FIELDS, (*COMMON_FIELDS, "nominal_weight", "external_carers_allowance_received", "hub"))
    facts = common | item
    if facts["specialist_elements"] is not False and "external_carers_allowance_received" not in facts:
        raise ValueError("specialist cases require explicit external_carers_allowance_received")
    if facts.get("external_carers_allowance_received", False) is not False:
        raise ValueError("external Carer's Allowance receipt is unsupported (A-026, regulation 66)")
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
    group, recipient = read_specialist(facts["specialist_elements"])
    ceiling = None
    if facts["cap_reduction"] is not False:
        fields(facts["cap_reduction"], ("synthetic_uc_ceiling_gbp",))
        ceiling = pence(facts["cap_reduction"]["synthetic_uc_ceiling_gbp"])
    household = Household(
        jurisdiction=label(facts["jurisdiction"], "jurisdiction"), adults=facts["adults"],
        age=facts["age"], qualifying_child_birth_years=tuple(years),
        limited_capability_for_work=facts["limited_capability_for_work"],
        eligible_housing=read_housing(facts["eligible_housing"]), ap_start=facts["ap_start"], ap_end=facts["ap_end"],
        earnings=pence(facts["assessed_earnings_gbp"]),
        childcare=read_childcare(facts["childcare_cost"]), lcwra_group=group, qualifying_care_for=recipient,
        participant=read_participant(facts["hub"]) if "hub" in facts else None, synthetic_uc_ceiling=ceiling,
    )
    household.validate()
    return Case(label(item["case_id"], "case_id"), label(item["unit_id"], "unit_id"),
                evidence_source(item["source"], "household", HOUSEHOLD_SOURCES), household)


def read_cases(data):
    fields(data, ("common", "case"))
    fields(data["common"], COMMON_FIELDS, ("external_carers_allowance_received",))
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
    person_periods = [(c.household.participant.person_id, c.household.ap_start)
                      for c in cases if c.household.participant]
    if len(set(person_periods)) != len(person_periods):
        raise ValueError("duplicate Hub participant and AP")
    return sorted(cases, key=lambda c: c.case_id)


def read_policy(data):
    fields(data, ("id", "source", "status", "mode"), ("amount_gbp", "hub"))
    for key in ("id", "mode"):
        label(data[key], key)
    if data["status"] != "illustrative":
        raise ValueError("research scenario status must be illustrative")
    if data["mode"] == "hub":
        fields(data, ("id", "source", "status", "mode", "hub"))
        evidence_source(data["source"], "Hub scenario", (
            "DELTA_Child_Adequacy_and_Hub_Payments.md#3. A Hub payment the participant can keep",
            "3D_additional_cases.csv#P2-C07"))
        return Policy("hub", hub=read_hub_terms(data["hub"]))
    if data["mode"] in ("extend", "replace_eligible", "private_ceiling"):
        fields(data, ("id", "source", "status", "mode", "amount_gbp"))
    else:
        fields(data, ("id", "source", "status", "mode"))
    evidence_source(data["source"], "scenario", SCENARIO_SOURCES)
    housing_sources = {"remove_size_reduction": "3D_additional_cases.csv#P2-C05",
                       "remove_size_reduction_end_relief": "3D_additional_cases.csv#P2-C05",
                       "private_ceiling": "3D_additional_cases.csv#P2-C06",
                       "managed_private_housing": "3D_comparator.md#Common case assumptions"}
    if data["mode"] in housing_sources and data["source"] != housing_sources[data["mode"]]:
        raise ValueError("housing scenario source does not match its mechanism")
    return Policy(data["mode"], pence(data.get("amount_gbp", "0")))


def read_rules(data):
    records = data["records"]
    units = dict.fromkeys(("A-002", "A-005", "A-009", "A-010", "A-011"), "GBP per assessment period")
    units.update({"A-013": "percent", "A-014": "GBP/AP", "A-016": "percent", "A-018": "GBP/AP"})
    fields(records, (*units, "A-023", "A-024", "A-025", "A-026", "A-029", "A-034", "A-035"))
    for key, unit in units.items():
        r = records[key]
        if (r["units"], r["geography"], r["period"]) != (unit, data["jurisdiction"], "2026/27"):
            raise ValueError(f"inconsistent unit or vintage for {key}")

    def percent(key, field="value"):
        value = records[key][field]
        if not isinstance(value, str) or not value.isdecimal() or not 0 <= int(value) <= 100:
            raise ValueError(f"{key} must be a whole percentage from 0 to 100")
        return int(value)

    def money(key):
        return pence(records[key]["value"])

    lha = data["monthly_lha"]
    cell = {"source_id": "LHAE", "member_locator": "00_sources.csv#LHAE", "geography": "England",
            "period": "2026/27", "units": "GBP per month", "csv_row": "Ashford",
            "csv_column": "1 Bed 2026 to 2027", "bedrooms": 1,
            "source_locator": "England monthly LHA, Ashford BRMA, one-bedroom column"}
    for key, expected in cell.items():
        if type(lha.get(key)) is not type(expected) or lha[key] != expected:
            raise ValueError(f"invalid LHAE {key}: expected {expected!r}")
    housing = HousingRules(percent("A-035", "one_spare_bedroom_percent"), lha["geography"],
                           lha["csv_row"], lha["bedrooms"], pence(lha["value"]))
    return Rules(data["jurisdiction"], date.fromisoformat(data["supported_ap_starts_from"]),
                 date.fromisoformat(data["supported_ap_starts_before"]),
                 standard=money("A-002"), child=money("A-005"), allowance=money("A-018"),
                 taper_percent=percent("A-016"), childcare_percent=percent("A-013"),
                 childcare_maximum=money("A-014"), lcwra_lower=money("A-009"),
                 lcwra_higher=money("A-010"), carer=money("A-011"), housing=housing)
