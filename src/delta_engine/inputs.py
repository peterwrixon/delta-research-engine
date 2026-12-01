"""Translate and validate versioned records, synthetic facts and policy TOML."""

from dataclasses import dataclass
from datetime import date
import re

from .retained import Cap, Capital, Joint, Maintenance, Pay, Payroll, Provision, ProvisionRules, Trade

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


def read_provision(facts):
    f = facts["provision"]
    if not isinstance(f, dict):
        raise ValueError("provision requires a table")
    kind = f.get("kind")
    common = ("kind", "matched_comparison_id")
    match = label(f.get("matched_comparison_id"), "matched_comparison_id")
    if not label(facts["case_id"], "case_id").startswith("T09-"):
        raise ValueError("new synthetic cases require a distinct T09- case ID")
    if kind == "joint":
        fields(f, (*common, "partner_age", "claimant_net_gbp", "partner_net_gbp", "partner_lcw"))
        if type(f["partner_age"]) is not int or not 25 <= f["partner_age"] <= 65 or f["partner_lcw"] is not False:
            raise ValueError("joint path requires partner aged 25-65 with no LCW")
        detail = Joint(f["partner_age"], pence(f["claimant_net_gbp"]), pence(f["partner_net_gbp"]))
    elif kind == "capital":
        fields(f, (*common, "fully_assessable_ordinary_gbp"))
        detail = Capital(pence(f["fully_assessable_ordinary_gbp"]))
    elif kind == "monthly_spousal_maintenance":
        fields(f, (*common, "monthly_agreement_gbp", "received_gbp", "received_on"))
        if type(f["received_on"]) is not date or not facts["ap_start"] <= f["received_on"] <= facts["ap_end"]:
            raise ValueError("monthly spousal maintenance must be received in the AP")
        detail = Maintenance(pence(f["monthly_agreement_gbp"]), pence(f["received_gbp"]), f["received_on"])
        if detail.monthly != detail.received:
            raise ValueError("only a full regular monthly maintenance payment is supported")
    elif kind == "cap":
        fields(f, (*common, "residence", "other_counted_benefits_gbp"), ("grace_period", "other_exemptions"))
        if f["residence"] not in ("greater_london", "outside_london"):
            raise ValueError("cap requires established Greater London residence or outside London")
        other_exemptions = f.get("other_exemptions", "unknown")
        if other_exemptions not in ("none_confirmed", "unknown") or pence(f["other_counted_benefits_gbp"]) != 0:
            raise ValueError("cap path requires other exemptions assessed and no other counted benefits")
        grace = f.get("grace_period", "unknown")
        if grace not in ("none_confirmed", "established", "unknown"):
            raise ValueError("invalid cap grace period determination")
        detail = Cap(f["residence"], grace, other_exemptions)
    elif kind == "trade":
        fields(f, (*common, "gainful_determination", "otherwise_all_work_requirements", "startup_overlaps_ap",
                   "weekly_expected_hours", "receipts_gbp", "permitted_expenses_paid_gbp",
                   "appropriate_threshold_tax_ni_gbp", "other_profit_deductions_gbp", "trade_basis"))
        if f["trade_basis"] != "sole_non_apprentice_no_losses_or_surplus":
            raise ValueError("trade path requires one non-apprentice sole trader with no losses or surplus earnings")
        if (f["gainful_determination"] is not True or f["otherwise_all_work_requirements"] is not True
                or type(f["startup_overlaps_ap"]) is not bool or type(f["weekly_expected_hours"]) is not int
                or not 1 <= f["weekly_expected_hours"] <= 35):
            raise ValueError("trade requires established gainful status, work requirements, hours and start-up status")
        if any(pence(f[k]) for k in ("appropriate_threshold_tax_ni_gbp", "other_profit_deductions_gbp")):
            raise ValueError("only zero determined threshold tax/NI and zero further profit deductions supported")
        detail = Trade(pence(f["receipts_gbp"]), pence(f["permitted_expenses_paid_gbp"]),
                       f["weekly_expected_hours"], f["startup_overlaps_ap"])
        if detail.expenses > detail.receipts:
            raise ValueError("trade losses outside this slice")
    elif kind == "payroll":
        fields(f, (*common, "rti_basis", "payments"))
        if f["rti_basis"] != "accurate_no_exception_or_reallocation" or not isinstance(f["payments"], list):
            raise ValueError("payroll requires a complete RTI schedule with no exception or reallocation")
        pays = []
        for p in f["payments"]:
            fields(p, ("reference", "net_gbp", "received_on", "dwp_received_rti_on"))
            if any(type(p[k]) is not date for k in ("received_on", "dwp_received_rti_on")):
                raise ValueError("payroll dates must be local dates")
            pays.append(Pay(label(p["reference"], "pay reference"), pence(p["net_gbp"]),
                            p["received_on"], p["dwp_received_rti_on"]))
        if len({p.reference for p in pays}) != len(pays):
            raise ValueError("duplicate payroll reference")
        detail = Payroll(tuple(pays))
    else:
        raise ValueError("unsupported retained provision")
    return Provision(match, detail)


def read_case(item, common):
    fields(item, CASE_FIELDS, (*COMMON_FIELDS, "nominal_weight", "external_carers_allowance_received", "hub", "provision"))
    facts = common | item
    if facts["specialist_elements"] is not False and "external_carers_allowance_received" not in facts:
        raise ValueError("specialist cases require explicit external_carers_allowance_received")
    if facts.get("external_carers_allowance_received", False) is not False:
        raise ValueError("external Carer's Allowance receipt is unsupported (A-026, regulation 66)")
    provision = read_provision(facts) if "provision" in facts else None
    detail = provision.facts if provision else None
    assessed_flags = {Capital: "capital_above_disregard", Maintenance: "other_assessed_income",
                      Payroll: "timing_changes", Cap: "cap_reduction"}
    assessed_key = assessed_flags.get(type(detail))
    if assessed_key and facts[assessed_key] != "assess_from_provision":
        raise ValueError(f"{assessed_key} must be assessed from provision")
    for key in FALSE_ASSUMPTIONS:
        if key == assessed_key:
            continue
        if facts[key] is not False:
            raise ValueError(f"unsupported {key}: requires false")
    if isinstance(detail, Capital):
        if facts["eligible_throughout"] != "subject_to_capital":
            raise ValueError("capital eligibility must be subject_to_capital")
    elif facts["eligible_throughout"] is not True and not (
            provision and facts["eligible_throughout"] == "subject_to_income"):
        raise ValueError("unsupported eligible_throughout: requires true")
    if "nominal_weight" in facts and (type(facts["nominal_weight"]) is not int or facts["nominal_weight"] < 0):
        raise ValueError("nominal_weight requires a non-negative integer")
    years = facts["qualifying_child_birth_years"]
    if not isinstance(years, list):
        raise ValueError("qualifying_child_birth_years must be an array")
    group, recipient = read_specialist(facts["specialist_elements"])
    ceiling = None
    if facts["cap_reduction"] is not False and assessed_key != "cap_reduction":
        fields(facts["cap_reduction"], ("synthetic_uc_ceiling_gbp",))
        ceiling = pence(facts["cap_reduction"]["synthetic_uc_ceiling_gbp"])
    earnings = facts["assessed_earnings_gbp"]
    if isinstance(detail, (Joint, Trade, Payroll)):
        if earnings != "from_provision":
            raise ValueError("derived earnings must come exclusively from provision")
        earnings = "0"
    household = Household(
        jurisdiction=label(facts["jurisdiction"], "jurisdiction"), adults=facts["adults"],
        age=facts["age"], qualifying_child_birth_years=tuple(years),
        limited_capability_for_work=facts["limited_capability_for_work"],
        eligible_housing=read_housing(facts["eligible_housing"]), ap_start=facts["ap_start"], ap_end=facts["ap_end"],
        earnings=pence(earnings), provision=provision,
        childcare=read_childcare(facts["childcare_cost"]), lcwra_group=group, qualifying_care_for=recipient,
        participant=read_participant(facts["hub"]) if "hub" in facts else None, synthetic_uc_ceiling=ceiling,
    )
    household.validate()
    return Case(label(item["case_id"], "case_id"), label(item["unit_id"], "unit_id"),
                evidence_source(item["source"], "household", (
                    "P3-H_Stage4_technical_handoff.md#GB UC and household comparator",
                ) if provision else HOUSEHOLD_SOURCES), household)


def read_cases(data):
    fields(data, ("common", "case"))
    fields(data["common"], COMMON_FIELDS, ("external_carers_allowance_received", "provision"))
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
    payments_by_unit_ref = {}
    for case in cases:
        provision = case.household.provision
        if provision is None or not isinstance(provision.facts, Payroll):
            continue
        for payment in provision.facts.payments:
            key = (case.unit_id, payment.reference)
            if payments_by_unit_ref.setdefault(key, payment) != payment:
                raise ValueError(f"conflicting payroll record for unit {case.unit_id!r}, "
                                 f"payment reference {payment.reference!r}")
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
    units.update({"A-004": "GBP per assessment period", "A-017": "GBP/AP", "A-019": "GBP stock",
                  "A-020": "GBP stock", "A-021": "GBP/AP"})
    cap_ids = ("A-067", "A-068", "A-069", "A-070")
    for key in cap_ids:
        if (records[key]["units"], records[key]["period"], records[key]["geography"]) != (
                "GBP per year", "FY 2026/27, law checked 23 November 2026", "GB"):
            raise ValueError(f"inconsistent cap vintage or units for {key}")
    fields(records, (*units, *cap_ids, "A-027", "A-023", "A-024", "A-025", "A-026", "A-029", "A-034", "A-035"))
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
    oct_rules = data["october_provisions"]
    payroll = data["november_payroll"]
    provision = ProvisionRules(date.fromisoformat(oct_rules["ap_start"]), date.fromisoformat(oct_rules["ap_end"]),
                               (date.fromisoformat(payroll["ap_start"]), date.fromisoformat(payroll["ap_end"])),
                               pence(oct_rules["minimum_payable_gbp"]), money("A-004"), money("A-019"),
                               money("A-020"), pence(oct_rules["capital_band_gbp"]),
                               money("A-021"), pence(oct_rules["adult_hourly_rate_gbp"]),
                               {"greater_london": money("A-067"), "outside_london": money("A-069")})
    if provision.band_width == 0 or provision.disregard > provision.capital_limit:
        raise ValueError("invalid capital band or limits")
    return Rules(data["jurisdiction"], date.fromisoformat(data["supported_ap_starts_from"]),
                 date.fromisoformat(data["supported_ap_starts_before"]),
                 standard=money("A-002"), child=money("A-005"), allowance=money("A-018"),
                 taper_percent=percent("A-016"), childcare_percent=percent("A-013"),
                 childcare_maximum=money("A-014"), lcwra_lower=money("A-009"),
                 lcwra_higher=money("A-010"), carer=money("A-011"), housing=housing, provision=provision)
