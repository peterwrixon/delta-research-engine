"""Build case rows once and render the reviewer-facing table from those rows."""

import csv
from dataclasses import asdict
from io import StringIO

from .model import calculate


def gbp(pence):
    whole, pennies = divmod(abs(pence), 100)
    return f"{'-' if pence < 0 else ''}{whole}.{pennies:02d}"


def award_columns(award):
    columns = asdict(award)
    decisions = {key: columns.pop(key) for key in ("allowance_basis", "specialist_decision")}
    columns.update(claimant_payable_cash=award.claimant_payable_cash,
                   dwp_direct_transfer=award.dwp_direct_transfer)
    return {**decisions, **{f"{k}_gbp": gbp(v) for k, v in columns.items()}}


def compare(cases, rules, vintage, policy, scenario):
    rows, traces = [], []
    for case in cases:
        h = case.household
        current = calculate(h, rules)
        alternative = calculate(h, rules, policy)
        row = dict(case_id=case.case_id, unit_id=case.unit_id, ap_start=h.ap_start.isoformat(),
                   ap_end=h.ap_end.isoformat(), vintage=vintage, scenario=scenario["id"],
                   assessed_earnings_gbp=gbp(h.earnings))
        row.update(lcwra_group=h.lcwra_group or "none",
                   childcare_paid_gbp=gbp(h.childcare.paid if h.childcare else 0),
                   eligible_attributable_childcare_gbp=gbp(h.childcare.eligible_attributable if h.childcare else 0))
        for side, award in (("current", current), ("scenario", alternative)):
            row.update({f"{side}_{k}": v for k, v in award_columns(award).items()})
        for name in ("entitlement", "claimant_payable_cash", "dwp_direct_transfer"):
            row[f"delta_{name}_gbp"] = gbp(getattr(alternative, name) - getattr(current, name))
        rows.append(row)
        claims = ["A-029", "A-002", "A-018", "A-016"]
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
            "eligible_housing": h.eligible_housing,
            "qualifying_care_for": h.qualifying_care_for,
            "statutory_allowance_eligible": current.allowance_basis == "statutory",
            "taper_percent": rules.taper_percent,
        })
    return rows, traces


def csv_report(rows):
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def comparison_report(rows):
    lines = ["# Modelled case-period transfers", "",
             f"{rows[0]['vintage']} · {rows[0]['scenario']} · illustrative scenario · GBP per AP", "",
             "Each award is payable to the claimant in full. The change is the scenario DWP direct "
             "transfer less the current-law transfer for the same unit and period.", "",
             "| Case | Unit | Assessment period | Earnings | Current award | Scenario award | DWP change |",
             "|---|---|---|---:|---:|---:|---:|"]
    for row in rows:
        lines.append("| {case_id} | {unit_id} | {ap_start} – {ap_end} | {assessed_earnings_gbp} | "
                     "{current_entitlement_gbp} | {scenario_entitlement_gbp} | "
                     "{delta_dwp_direct_transfer_gbp} |".format(**row))
    if any(r["current_specialist_decision"] != "none" or r["childcare_paid_gbp"] != "0.00" for r in rows):
        lines.extend(["", "### Current-law components and childcare costs (GBP)", "",
                      "| Case | Standard | Child | Childcare paid | Eligible | Childcare element | Residual cost | "
                      "LCWRA group | LCWRA | Carer | Decision | Earnings deduction |",
                      "|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---|---:|"])
        for r in rows:
            lines.append(("| {case_id} | {current_standard_element_gbp} | {current_child_element_gbp} | "
                          "{childcare_paid_gbp} | {eligible_attributable_childcare_gbp} | "
                          "{current_childcare_element_gbp} | {current_residual_childcare_cost_gbp} | "
                          "{lcwra_group} | {current_lcwra_element_gbp} | {current_carer_element_gbp} | "
                          "{current_specialist_decision} | {current_earnings_reduction_gbp} |").format(**r))
    return "\n".join(lines) + "\n"
