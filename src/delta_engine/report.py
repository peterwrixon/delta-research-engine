"""Build case rows once and render the reviewer-facing table from those rows."""

import csv
from dataclasses import asdict
from io import StringIO

from .model import calculate


def gbp(pence):
    whole, pennies = divmod(abs(pence), 100)
    return f"{'-' if pence < 0 else ''}{whole}.{pennies:02d}"


def award_columns(award):
    columns = {key: gbp(value) for key, value in asdict(award).items() if key != "allowance_basis"}
    columns.update(claimant_payable_cash=gbp(award.claimant_payable_cash),
                   dwp_direct_transfer=gbp(award.dwp_direct_transfer))
    return {"allowance_basis": award.allowance_basis, **{f"{k}_gbp": v for k, v in columns.items()}}


def compare(cases, rules, vintage, policy, scenario):
    rows, traces = [], []
    for case in cases:
        h = case.household
        current = calculate(h, rules)
        alternative = calculate(h, rules, policy)
        row = dict(case_id=case.case_id, unit_id=case.unit_id, ap_start=h.ap_start.isoformat(),
                   ap_end=h.ap_end.isoformat(), vintage=vintage, scenario=scenario["id"],
                   assessed_earnings_gbp=gbp(h.earnings))
        for side, award in (("current", current), ("scenario", alternative)):
            row.update({f"{side}_{k}": v for k, v in award_columns(award).items()})
        for name in ("entitlement", "claimant_payable_cash", "dwp_direct_transfer"):
            row[f"delta_{name}_gbp"] = gbp(getattr(alternative, name) - getattr(current, name))
        rows.append(row)
        claims = ["A-029", "A-002", "A-018", "A-016"]
        if h.qualifying_child_birth_years:
            claims.extend(["A-023", "A-005"])
        traces.append({
            "result": row, "household_source": case.source, "policy_source": scenario["source"],
            "rule_claim_ids": claims, "age": h.age, "adults": h.adults,
            "qualifying_child_birth_years": h.qualifying_child_birth_years,
            "limited_capability_for_work": h.limited_capability_for_work,
            "eligible_housing": h.eligible_housing,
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
    return "\n".join(lines) + "\n"
