"""Local family-basket comparison bundle, using the same publisher as the statutory CLI."""

import json
import tomllib

from .baskets import evaluate, family_cases, require
from .bundle import code_fingerprint, digest, json_text, publish, require_checkout
from .inputs import fields, read_rules
from .model import national_transfer
from .report import csv_report, gbp


def amount(value):
    if value is None:
        return "unresolved"
    return "−£" + value[1:] if value.startswith("-") else "£" + value


def parent_report(rows, windows):
    by_key = {(r["case_id"], r["comparison"]): r for r in rows}
    same = by_key.get(("P3-HH-06", "integrated"))
    lower = by_key.get(("P3-HH-06", "lower-payment"))
    top_up = by_key.get(("P3-HH-06", "visible-plus-top-up"))
    if same and lower:
        first = (f"In P3-HH-06, integration changes the parent’s weekly money by {amount(same['change_household_receipts_gbp'])}. "
                 f"The explicit lower payment changes it by {amount(lower['change_household_receipts_gbp'])}.")
        if top_up:
            first += f" The matched top-up adds {amount(top_up['needs_top_up_gbp'])}."
    else:
        first = "Weekly family resources and costs for the selected constructed comparisons."
    lines = [first, "", "These are constructed household examples. The £ amounts below are weekly equivalents. "
             f"The hypothetical adult income of {amount(rows[0]['hypothetical_adult_income_gbp'])} covers the matched adult "
             "basket and is excluded from DWP and HMRC transfers.",
             "", "| Family / comparison | Weekly change in money | Money after separate bills | Costs still to cover | When available |",
             "|---|---:|---:|---:|---|"]
    windows = {(w["case_id"], w["comparison"]): w for w in windows}
    for row in rows:
        when = "Payment date unspecified"
        window = windows.get((row["case_id"], row["comparison"]))
        if window:
            when = (f"{window['due']}, {amount(window['available_before_purchase_gbp'])} available for "
                    f"{amount(window['bill_gbp'])} shoes")
            if window["unresolved_reason"]:
                when = f"{window['due']}, {window['unresolved_reason']}"
        gap = amount(row["shortfall_gbp"])
        if row["unresolved_reason"]:
            gap += " (" + row["unresolved_reason"] + ")"
        lines.append(f"| {row['case_id']} / {row['comparison']} | {amount(row['change_household_receipts_gbp'])} | "
                     f"{amount(row['comparable_resources_gbp'])} | {gap} | {when} |")
    core = [r for r in rows if r["case_id"] == "P3-HH-06" and
            r["comparison"] in ("identity", "integrated", "priced-family", "visible-plus-top-up")]
    if core:
        lines.extend(["", "### What the parent sees on the statement (weekly equivalents)", "",
                      "| Design | Visible child line | In family award | Needs top-up | External Child Benefit |",
                      "|---|---:|---:|---:|---:|"])
        for r in core:
            cells = [r["comparison"], *(amount(r[k + "_gbp"]) for k in
                                        ("visible_child", "integrated_child", "needs_top_up", "child_benefit"))]
            lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Changes compare each family with separate child provision at reference prices. "
              "DWP funds any child supplement or top-up. HMRC pays Child Benefit once. The benchmark-priced "
              "supplement and the visible child amount plus the matched top-up close the P3-HH-06 gap by construction. "
              "A disability payment adds to the parent’s receipts. Uncovered rent remains a separate bill.",
              "", "The daily shoe examples assume one weekly Child Benefit receipt, available before purchase if it "
              "arrives that day, and no other cash movements in the window. Buying the shoes uses an existing basket provision.",
              "", "Parent consultation, national incidence and child-poverty outcomes require separate evidence."]
    return "\n".join(lines) + "\n"


def run_baskets(args, root):
    require_checkout(root)
    paths = {"cases": args.cases, "scenario": args.scenario, "prices": args.prices,
             "statutory": root / "data/rules/gb-2026-27.json", "evidence": root / "data/evidence.json",
             "lock": root / "uv.lock"}
    raw = {k: p.read_bytes() for k, p in paths.items()}
    data, config, prices = (tomllib.loads(raw[k].decode()) for k in ("cases", "scenario", "prices"))
    fields(config, ("comparison",), ("price_sets",))
    scenarios = config["comparison"]
    price_sets = config.get("price_sets", {})
    statutory = json.loads(raw["statutory"])
    child_rate = read_rules(statutory).child
    evidence = json.loads(raw["evidence"])
    bench, cb = prices["benchmark"], prices["child_benefit"]
    require((bench["source"], bench["price_month"], bench["units"], bench["excluded"], cb["vintage"]) ==
            ("P2-MIS", "2026-04", "GBP/week", ["rent", "childcare", "Council Tax", "water"], "2026/27"),
            "unsupported benchmark perimeter, units or benefit vintage")
    rows, ledger, items, windows, traces = [], [], [], [], []
    for f in family_cases(data, scenarios):
        for name in f["comparisons"]:
            key = dict(case_id=f["id"], comparison=name, period=f["period"])
            options = scenarios[name]
            fields(options, ("design",), ("weekly_cut_gbp", "price_set"))
            overrides = price_sets[options["price_set"]] if "price_set" in options else {}
            row, transfers, budget, cash = evaluate(f, options, prices, child_rate, overrides)
            rows.append({**key, **row})
            ledger.extend({**key, **entry} for entry in transfers)
            items.extend({**key, **entry} for entry in budget)
            if cash:
                windows.append({**key, **cash})
            traces.append({**key, "facts": f, "switches": options, "price_overrides_gbp": overrides, "result": row,
                           "evidence_case": "P3-HH-06", "claim_id": "P3-N-032", "figure_id": "P3-F-032",
                           "ordinary_element": {"claims": ["A-023", "A-005"], "figure": "FIG-A-005",
                                                "monthly_per_child_gbp": gbp(child_rate), "children": len(f["children_ages"])},
                           "cash_window": cash})
    code = code_fingerprint(root)
    provenance = {
        "formula_version": "matched-family-budget/2", "input_sha256": {k: digest(v) for k, v in raw.items()},
        "code_file_sha256": code, "sha256_code_fingerprint": digest(json_text(code).encode()),
        "benchmark_and_prices": prices, "statutory_child_records": {k: statutory["records"][k] for k in ("A-005", "A-023")},
        "statutory_sources": {k: evidence["sources"][k] for k in ("REG", "RATES", "KIDS")},
        "evidence_archive_sha256": evidence["zip_sha256"], "member_sha256": evidence["member_sha256"],
        "worked_example": "3D_additional_cases.csv#P3-HH-06 and DELTA_Child_Adequacy_and_Hub_Payments.md sections 1–2",
        "mapping": ["UC-01", "MAC-04", "MAC-04.01", "ELS-05"],
        "option_source": "3C_parameter_options.csv#CH-1, #CH-2, #CH-3; illustrative settings only",
        "family_design_status": "Constructed comparisons. Benchmark, ordinary child floor, top-up and transition open.",
        "evidence_classification": "P3-N-032 and P3-F-032: scenario / scenario-only; original P3-HH-06 comparison",
        "figure_disposition": "P3-F-032: downgrade to explicit sensitivity / reproduce fixture only",
        "units": "GBP/week unless explicitly monthly, a unit price, or a dated cash-window amount",
        "rounding": "Round each extended line to nearest penny, half up, after multiplying quantity and annual frequency / 52.",
        "ordinary_top_up": "Take the repriced within-aggregate family basket less the matched adult benchmark, "
                           "ordinary child elements and external Child Benefit, with a minimum of zero. "
                           "Other receipts, separate bills and exceptional needs enter the affordability comparison.",
        "perimeter": "Subtract actual uncovered rent, net council tax, net water and childcare cost once. "
                     "List childcare reimbursement separately as cash. The published aggregate includes other housing costs.",
        "item_coverage": "Within-aggregate lines are credited at reference prices. Carry the unitemised balance unchanged. "
                         "Food, remaining clothing, transport, fuel, other goods and participation are not independently priced.",
        "cash_assumptions": "The synthetic window starts with freely available cash and contains one weekly HMRC receipt. "
                            "No other inflows or outgoings before the bill. Same-day receipt precedes the purchase.",
        "traces": traces,
    }
    status = dict(measure="matched weekly child provision and family affordability", full_statutory_award_verified=False,
                  external_assurance="pending", national_dwp_transfer=national_transfer(), comparisons=len(rows))
    files = {"cases.csv": csv_report(rows), "basket_items.csv": csv_report(items), "component_ledger.csv": csv_report(ledger),
             "comparison.md": parent_report(rows, windows), "provenance.json": json_text(provenance),
             "status.json": json_text(status)}
    if windows:
        files["cash_dates.csv"] = csv_report(windows)
    encoded = {k: v.encode() for k, v in files.items()}
    encoded["sha256.json"] = json_text({k: digest(v) for k, v in encoded.items()}).encode()
    publish(args.output, encoded)
    return status
