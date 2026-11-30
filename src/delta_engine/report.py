"""Build case rows once and render the reviewer-facing table from those rows."""

import csv
from dataclasses import asdict, replace
from io import StringIO

from .model import Policy, calculate


def gbp(pence):
    whole, pennies = divmod(abs(pence), 100)
    return f"{'-' if pence < 0 else ''}{whole}.{pennies:02d}"


def award_columns(award):
    columns = asdict(award)
    del columns["housing"]
    del columns["hub"]
    decisions = {key: columns.pop(key) for key in ("allowance_basis", "specialist_decision")}
    columns.update(claimant_payable_cash=award.claimant_payable_cash, payable_uc=award.payable_uc,
                   dwp_direct_transfer=award.dwp_direct_transfer)
    return {**decisions, **{f"{k}_gbp": gbp(v) for k, v in columns.items()}}


def compare(cases, rules, vintage, policy, scenario):
    rows, traces = [], []
    cases = tuple(cases)
    includes_rent = any(case.household.eligible_housing for case in cases)
    includes_hub = any(case.household.participant for case in cases)
    for case in cases:
        h = case.household
        current = calculate(h, rules)
        alternative = calculate(h, rules, policy)
        row = dict(case_id=case.case_id, unit_id=case.unit_id, ap_start=h.ap_start.isoformat(),
                   ap_end=h.ap_end.isoformat(), vintage=vintage, scenario=scenario["id"],
                   assessed_earnings_gbp=gbp(h.earnings))
        bill = h.childcare.paid if h.childcare else 0
        row.update(lcwra_group=h.lcwra_group or "none",
                   childcare_paid_gbp=gbp(bill),
                   eligible_attributable_childcare_gbp=gbp(h.childcare.eligible_attributable if h.childcare else 0))
        housing = h.eligible_housing
        rent = housing.rent if housing else 0
        unresolved_ctr = policy.hub and policy.hub.ctr == "unknown" and alternative.hub.gross > 0
        if includes_hub:
            row["participant_id"] = h.participant.person_id if h.participant else ""
            row["net_gain_unresolved_reason"] = "applicable local CTR treatment unknown" if unresolved_ctr else ""
        if includes_rent:
            row.update(tenure=housing.tenure if housing else "none", actual_rent_gbp=gbp(rent),
                       eligible_liability_gbp=gbp(housing.liability if housing else 0),
                       relief_payer=housing.relief_payer if housing else "none")
        for side, award, side_policy in (("current", current, Policy()), ("scenario", alternative, policy)):
            row.update({f"{side}_{k}": v for k, v in award_columns(award).items()})
            without = calculate(replace(h, childcare=None), rules, side_policy) if h.childcare else award
            increase = award.payable_uc - without.payable_uc
            row[f"{side}_payable_uc_without_childcare_gbp"] = gbp(without.payable_uc)
            row[f"{side}_payable_uc_increase_from_childcare_gbp"] = gbp(increase)
            row[f"{side}_childcare_bill_less_payable_uc_increase_gbp"] = gbp(bill - increase)
            if includes_hub:
                row[f"{side}_qualifying_sessions"] = str(award.hub.qualifying_sessions)
                row[f"{side}_sessions_within_frequency"] = str(award.hub.sessions_within_frequency)
                for key, value in (("hub_payment", award.hub.gross), ("expense_reimbursement", award.hub.reimbursement),
                                   ("participation_cost", award.hub.cost), ("landlord_payment", award.housing.landlord_payment)):
                    row[f"{side}_{key}_gbp"] = gbp(value)
            if includes_rent:
                amounts = award.housing
                rent_due = rent - amounts.landlord_payment
                resources = (h.earnings + award.claimant_payable_cash + amounts.relief - rent_due
                             + award.hub.gross + award.hub.reimbursement - award.hub.cost)
                for key, value in (("housing_element", amounts.element), ("size_reduction", amounts.size_reduction),
                                   ("shortfall_before_relief", rent - amounts.element), ("relief_paid", amounts.relief),
                                   ("landlord_payment", amounts.landlord_payment), ("rent_due_from_claimant", rent_due),
                                   ("resources_after_rent", resources)):
                    row[f"{side}_{key}_gbp"] = gbp(value)
                row[f"{side}_monthly_ceiling_gbp"] = "" if amounts.ceiling is None else gbp(amounts.ceiling)
                if side == "scenario" and unresolved_ctr:
                    row[f"{side}_resources_after_rent_gbp"] = None
        relief_change = alternative.housing.relief - current.housing.relief
        known_gain = (alternative.dwp_direct_transfer - current.dwp_direct_transfer + relief_change
                      - (alternative.hub.cost - current.hub.cost))
        final_gain = None if unresolved_ctr else gbp(known_gain)
        if includes_hub:
            row["delta_resources_before_ctr_gbp"] = gbp(known_gain)
            row["delta_household_resources_gbp"] = final_gain
        if includes_rent:
            row["delta_relief_paid_gbp"] = gbp(relief_change)
            row["delta_resources_after_rent_gbp"] = final_gain
        for name in ("entitlement", "claimant_payable_cash", "dwp_direct_transfer"):
            row[f"delta_{name}_gbp"] = gbp(getattr(alternative, name) - getattr(current, name))
        rows.append(row)
        claims = ["A-029", "A-002", "A-016"]
        if housing:
            claims.append("A-034" if housing.tenure == "private" else "A-035")
        else:
            claims.append("A-018")
        if h.qualifying_child_birth_years:
            claims.extend(["A-023", "A-005"])
        if h.childcare:
            claims.extend(["A-013", "A-014"])
        if h.lcwra_group in ("established_lower", "established_higher"):
            claims.extend(["A-024", "A-009" if h.lcwra_group == "established_lower" else "A-010"])
        if h.qualifying_care_for:
            claims.extend(["A-011", "A-025", "A-026"])
        traces.append({
            "result": row, "household_source": case.source, "policy_source": scenario["source"],
            "rule_claim_ids": claims, "age": h.age, "adults": h.adults,
            "qualifying_child_birth_years": h.qualifying_child_birth_years,
            "limited_capability_for_work": h.limited_capability_for_work,
            "eligible_housing": bool(housing),
            "qualifying_care_for": h.qualifying_care_for,
            "statutory_allowance_eligible": current.allowance_basis == "statutory",
            "taper_percent": rules.taper_percent,
        })
        if housing and housing.tenure == "private":
            traces[-1]["current_ceiling_source"] = "statutory.monthly_lha"
            traces[-1]["scenario_ceiling_source"] = ("scenario.amount_gbp" if policy.mode == "private_ceiling"
                                                    else "statutory.monthly_lha")
        if h.participant:
            traces[-1]["hub_mechanism"] = "HUB-01"
            traces[-1]["hub_evidence"] = "evidence.hub_context"
            traces[-1]["synthetic_cap_uc_ceiling_gbp"] = (
                gbp(h.synthetic_uc_ceiling) if h.synthetic_uc_ceiling is not None else None)
    return rows, traces


def component_ledger(rows):
    """Keep award components, payer transfers and household expenses on separate lines."""
    ledger = []
    for r in rows:
        housing = r.get("tenure", "none") != "none"
        person = r.get("participant_id")
        if not housing and not person:
            continue
        lines = [("award component", "standard allowance", "", "", "standard_element"),
                 ("AP transfer", "UC to claimant", "DWP", "claimant", "claimant_payable_cash"),
                 ("AP transfer", "managed UC to landlord", "DWP", "landlord", "landlord_payment")]
        if housing:
            lines.extend([("award component", "housing element", "", "", "housing_element"),
                          ("AP transfer", "separate rent relief", r["relief_payer"], "claimant", "relief_paid"),
                          ("liability", "outstanding rent", "claimant", "landlord", "rent_due_from_claimant")])
        if person:
            for item, key in (("child element", "child_element"), ("childcare element", "childcare_element"),
                              ("LCWRA element", "lcwra_element"), ("carer element", "carer_element")):
                if any(r[f"{side}_{key}_gbp"] != "0.00" for side in ("current", "scenario")):
                    lines.append(("award component", item, "", "", key))
            lines.extend([("award deduction", "earnings reduction", "", "", "earnings_reduction"),
                          ("award deduction", "Hub income offset", "", "", "hub_uc_offset"),
                          ("award deduction", "household benefit cap", "", "", "benefit_cap_reduction"),
                          ("AP transfer", "unrestricted Hub payment", "DWP", person, "hub_payment"),
                          ("AP transfer", "participation expense reimbursement", "DWP", person, "expense_reimbursement"),
                          ("participation expense", "additional actual cost", person, "provider", "participation_cost")])
        for side in ("current", "scenario"):
            for kind, item, payer, payee, key in lines:
                ledger.append({**{k: r[k] for k in ("case_id", "unit_id", "ap_start", "ap_end", "scenario")},
                               "side": side, "kind": kind, "item": item, "payer": payer, "payee": payee,
                               "amount_gbp": r[f"{side}_{key}_gbp"]})
    return ledger


def csv_report(rows):
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def comparison_report(rows):
    lines = ["# Modelled case-period transfers", "",
             f"{rows[0]['vintage']} · {rows[0]['scenario']} · illustrative scenario · GBP per AP", "",
             "DWP direct transfer includes UC to each payee and any separate Hub payment and expense reimbursement. "
             "The change is the scenario DWP direct "
             "transfer less the current-law transfer for the same unit and period.", "",
             "| Case | Unit | Assessment period | Earnings | Current award | Scenario award | DWP change |",
             "|---|---|---|---:|---:|---:|---:|"]
    for row in rows:
        lines.append("| {case_id} | {unit_id} | {ap_start} – {ap_end} | {assessed_earnings_gbp} | "
                     "{current_entitlement_gbp} | {scenario_entitlement_gbp} | "
                     "{delta_dwp_direct_transfer_gbp} |".format(**row))
    if any(r["current_specialist_decision"] != "none" or r["childcare_paid_gbp"] != "0.00" for r in rows):
        lines.extend(["", "### Current-law components and childcare costs (GBP)", "",
                      "| Case | Standard | Child | Childcare paid | Eligible | Childcare element | "
                      "Childcare bill less element, before earnings deduction | "
                      "LCWRA group | LCWRA | Carer | Decision | Earnings deduction |",
                      "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---:|"])
        for r in rows:
            lines.append(("| {case_id} | {current_standard_element_gbp} | {current_child_element_gbp} | "
                          "{childcare_paid_gbp} | {eligible_attributable_childcare_gbp} | "
                          "{current_childcare_element_gbp} | {current_residual_childcare_cost_gbp} | "
                          "{lcwra_group} | {current_lcwra_element_gbp} | {current_carer_element_gbp} | "
                          "{current_specialist_decision} | {current_earnings_reduction_gbp} |").format(**r))
    childcare_rows = [r for r in rows if r["childcare_paid_gbp"] != "0.00"]
    if childcare_rows:
        lines.extend(["", "### Childcare affordability (GBP)", "",
                      "Each row compares the same household and period under the same policy. "
                      "Only the childcare cost changes.", "",
                      "| Case | Policy | Assessed earnings | Childcare bill | Payable UC without childcare | Payable UC with childcare | "
                      "Increase in payable UC | Childcare bill less increase in payable UC |",
                      "|---|---|---:|---:|---:|---:|---:|---:|"])
        for r in childcare_rows:
            for side, policy_label in (("current", "Current law"), ("scenario", r["scenario"])):
                lines.append(f"| {r['case_id']} | {policy_label} | {r['assessed_earnings_gbp']} | {r['childcare_paid_gbp']} | "
                             f"{r[side + '_payable_uc_without_childcare_gbp']} | "
                             f"{r[side + '_payable_uc_gbp']} | "
                             f"{r[side + '_payable_uc_increase_from_childcare_gbp']} | "
                             f"{r[side + '_childcare_bill_less_payable_uc_increase_gbp']} |")
    if "tenure" in rows[0]:
        lines.extend(["", "### Rent and assessment-period transfers (GBP)", "",
                      "| Case | Policy | Rent | Housing element | Shortfall before relief | Claimant UC | "
                      "Landlord UC | Rent due from claimant | Relief payer | Relief to claimant | Resources after rent |",
                      "|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|"])
        for r in rows:
            if r["tenure"] != "none":
                for side, label in (("current", "Current law"), ("scenario", r["scenario"])):
                    amounts = [r[f"{side}_{k}_gbp"] for k in ("housing_element", "shortfall_before_relief",
                               "claimant_payable_cash", "landlord_payment", "rent_due_from_claimant")]
                    cells = [r["case_id"], label, r["actual_rent_gbp"], *amounts, r["relief_payer"],
                             r[f"{side}_relief_paid_gbp"], r[f"{side}_resources_after_rent_gbp"] or "Unresolved"]
                    lines.append("| " + " | ".join(cells) + " |")
    if "participant_id" in rows[0]:
        lines.extend(["", "### Hub payments and household resources (GBP per AP)", "",
                      "| Case | Hub paid | UC change | Reimbursement | Additional cost | Total scenario DWP | Net household gain |",
                      "|---|---:|---:|---:|---:|---:|---:|"])
        for r in rows:
            if r["participant_id"]:
                cells = [r[k] for k in ("case_id", "scenario_hub_payment_gbp", "delta_entitlement_gbp",
                         "scenario_expense_reimbursement_gbp", "scenario_participation_cost_gbp",
                         "scenario_dwp_direct_transfer_gbp")]
                cells.append(r["delta_household_resources_gbp"] or r["net_gain_unresolved_reason"])
                lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"
