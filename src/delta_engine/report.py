"""Build case rows once and render the reviewer-facing table from those rows."""

import csv
from dataclasses import asdict, replace
from io import StringIO

from .model import Policy, calculate
from .retained import LOCATORS, Cap, Capital, Maintenance


def gbp(pence):
    if pence is None:
        return None
    whole, pennies = divmod(abs(pence), 100)
    return f"{'-' if pence < 0 else ''}{whole}.{pennies:02d}"


def award_columns(award):
    columns = asdict(award)
    del columns["housing"]
    del columns["hub"]
    del columns["assessment"]
    del columns["before_cap"]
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
                   assessed_earnings_gbp=gbp(current.assessment.earnings if current.assessment else h.earnings))
        if h.provision:
            row["matched_comparison_id"] = h.provision.match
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
            increase = award.payable_uc - without.payable_uc if h.childcare else 0
            if award.assessment:
                a = award.assessment
                reason = a.cap_unknown if award.entitlement is None else ""
                if not a.capital_eligible:
                    condition, status = None, "capital ineligible"
                elif award.before_cap < rules.provision.minimum_payable:
                    condition, status = "failed", "income ineligible"
                else:
                    condition, status = "met", "unresolved" if reason else "eligible"
                values = dict(eligibility=status, income_condition=condition, unresolved_reason=reason, capital_bands=a.bands,
                              tariff_gbp=gbp(a.tariff) if a.capital_eligible else None,
                              unearned_gbp=gbp(a.unearned), applied_floor_gbp=gbp(a.floor),
                              before_cap_gbp=gbp(award.before_cap),
                              cap_limit_gbp=gbp(a.cap_limit), other_net_cash_gbp=gbp(a.other_cash),
                              resources_before_rent_gbp=gbp(None if award.entitlement is None else
                                                            award.entitlement + a.other_cash))
                row.update({f"{side}_{key}": value for key, value in values.items()})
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
                net_cash = award.assessment.other_cash if award.assessment else h.earnings
                resources = (None if award.entitlement is None else net_cash + award.claimant_payable_cash
                             + amounts.relief - rent_due + award.hub.gross + award.hub.reimbursement - award.hub.cost)
                for key, value in (("housing_element", amounts.element), ("size_reduction", amounts.size_reduction),
                                   ("shortfall_before_relief", rent - amounts.element), ("relief_paid", amounts.relief),
                                   ("landlord_payment", amounts.landlord_payment), ("rent_due_from_claimant", rent_due),
                                   ("resources_after_rent", resources)):
                    row[f"{side}_{key}_gbp"] = gbp(value)
                row[f"{side}_monthly_ceiling_gbp"] = "" if amounts.ceiling is None else gbp(amounts.ceiling)
                if side == "scenario" and unresolved_ctr:
                    row[f"{side}_resources_after_rent_gbp"] = None
        relief_change = alternative.housing.relief - current.housing.relief
        known_gain = (None if current.entitlement is None or alternative.entitlement is None else
                      alternative.dwp_direct_transfer - current.dwp_direct_transfer + relief_change
                      - (alternative.hub.cost - current.hub.cost))
        if policy.mode == "identity":
            known_gain = 0
        final_gain = None if unresolved_ctr else gbp(known_gain)
        if includes_hub:
            row["delta_resources_before_ctr_gbp"] = gbp(known_gain)
            row["delta_household_resources_gbp"] = final_gain
        if includes_rent:
            row["delta_relief_paid_gbp"] = gbp(relief_change)
            row["delta_resources_after_rent_gbp"] = final_gain
        for name in ("entitlement", "claimant_payable_cash", "dwp_direct_transfer"):
            row[f"delta_{name}_gbp"] = gbp(0 if policy.mode == "identity" else
                                            getattr(alternative, name) - getattr(current, name))
        rows.append(row)
        claims = ["A-029", "A-004" if h.adults == 2 else "A-002", "A-016"]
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
        if h.provision:
            detail = h.provision.facts
            if isinstance(detail, Capital):
                claims.extend(("A-019", "A-020", "A-021"))
            if isinstance(detail, Maintenance):
                claims.append("A-026")
            if isinstance(detail, Cap):
                claims.extend(("A-027", "A-067" if detail.residence == "greater_london" else "A-069"))
            traces[-1]["provision_locators"] = [
                "REG 6(1), 17, 22(1), 36(1)", "ACT section 5(2)(b)" if h.adults == 2 else "ACT section 5(1)(b)",
                *LOCATORS[type(detail)]]
            traces[-1]["cash_by_side"] = {side: [asdict(c) for c in award.assessment.cash]
                                          for side, award in (("current", current), ("scenario", alternative))}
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


def component_ledger(rows, traces=()):
    """Keep award components, payer transfers and household expenses on separate lines."""
    ledger = []
    provision_cash = {t["result"]["case_id"]: t["cash_by_side"] for t in traces if "cash_by_side" in t}
    for r in rows:
        housing = r.get("tenure", "none") != "none"
        person = r.get("participant_id")
        if "matched_comparison_id" in r and r["case_id"] not in provision_cash:
            raise ValueError("missing cash trace for " + r["case_id"])
        if not housing and not person and r["case_id"] not in provision_cash:
            continue
        lines = [("award component", "standard allowance", "", "", "standard_element"),
                 ("AP transfer", "UC to claimant", "DWP", "claimant", "claimant_payable_cash")]
        if housing or person:
            lines.append(("AP transfer", "managed UC to landlord", "DWP", "landlord", "landlord_payment"))
        if r["case_id"] in provision_cash:
            lines.extend([("award component", "child element", "", "", "child_element"),
                          ("award deduction", "earnings reduction", "", "", "earnings_reduction"),
                          ("award deduction", "assessed unearned income", "", "", "unearned"),
                          ("award deduction", "capital tariff", "", "", "tariff"),
                          ("award deduction", "benefit cap", "", "", "benefit_cap_reduction")])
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
        identifiers = {k: r[k] for k in ("case_id", "unit_id", "ap_start", "ap_end", "scenario")}
        if "matched_comparison_id" in r:
            identifiers["matched_comparison_id"] = r["matched_comparison_id"]
        for side in ("current", "scenario"):
            for kind, item, payer, payee, key in lines:
                ledger.append({**identifiers,
                               "side": side, "kind": kind, "item": item, "payer": payer, "payee": payee,
                               "amount_gbp": r[f"{side}_{key}_gbp"]})
            for cash in provision_cash.get(r["case_id"], {}).get(side, []):
                ledger.append({**identifiers,
                               "side": side, "kind": "AP transfer", "item": cash["item"],
                               "payer": cash["payer"], "payee": cash["payee"], "amount_gbp": gbp(cash["amount_pence"])})
    return ledger


def csv_report(rows):
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=dict.fromkeys(key for row in rows for key in row), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def comparison_report(rows, ledger=()):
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
                     "{delta_dwp_direct_transfer_gbp} |".format(**{k: "unresolved" if v is None else v for k, v in row.items()}))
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
                    lines.append("| " + " | ".join("unresolved" if cell is None else cell for cell in cells) + " |")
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
    retained = [r for r in rows if "matched_comparison_id" in r]
    if retained:
        lines.extend(["", "### Retained provision · current law (GBP per AP)", "",
                      "| Case | Maximum | Assessed earnings | Earnings deduction | Other income | Tariff | Cap deduction | UC | Other net cash | Resources before rent | Decision |",
                      "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"])
        for r in retained:
            keys = ("case_id", "current_maximum_gbp", "assessed_earnings_gbp", "current_earnings_reduction_gbp",
                    "current_unearned_gbp", "current_tariff_gbp", "current_benefit_cap_reduction_gbp",
                    "current_payable_uc_gbp", "current_other_net_cash_gbp", "current_resources_before_rent_gbp")
            cells = [r[k] if r[k] is not None else "—" for k in keys]
            cells.append(r["current_unresolved_reason"] or r["current_eligibility"])
            lines.append("| " + " | ".join(cells) + " |")
        lines.extend(["", "### Cash by payer and recipient · current law (GBP per AP)", "",
                      "| Case | Cash item | Payer | Recipient | Amount |", "|---|---|---|---|---:|"])
        for entry in ledger:
            if entry.get("matched_comparison_id") and entry["kind"] == "AP transfer" and entry["side"] == "current":
                amount = entry["amount_gbp"]
                if amount != "0.00":
                    lines.append(f"| {entry['case_id']} | {entry['item']} | {entry['payer']} | {entry['payee']} | "
                                 f"{amount if amount is not None else 'unresolved'} |")
    return "\n".join(lines) + "\n"
