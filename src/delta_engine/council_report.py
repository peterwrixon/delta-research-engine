"""Installed T11 comparator and household/public funding reconciliation."""

from datetime import date
import json
import tomllib

from .baskets import evaluate, family_cases, require, weekly
from .bundle import code_fingerprint, digest, json_text, publish, require_checkout
from .council_tax import ROUTES, comparisons, money
from .housing_events import event_ledger, event_summaries
from .inputs import fields, pence, read_cases, read_policy, read_rules
from .model import national_transfer
from .report import compare, csv_report, gbp


def existing_example(data, cases, policy, case_id):
    statutory = data["statutory"]
    rows, _ = compare(read_cases(data[cases]), read_rules(statutory), statutory["vintage"],
                      read_policy(policy), policy)
    return next(r for r in rows if r["case_id"] == case_id)


def matched_household(f, row, data):
    match = f.get("integration")
    if match is None:
        return
    require(f["period"] == "month" and f["start"] == "2026-10-01" and f["end"] == "2026-10-31",
            "matched example requires complete October billing month")
    if match == "C05p":
        rent = existing_example(data, "housing", data["routing"], match)
        for key in ("payable_uc", "claimant_payable_cash", "landlord_payment", "rent_due_from_claimant"):
            row[key] = pence(rent["scenario_" + key + "_gbp"])
        row["cash_received_in_period"] = row["claimant_payable_cash"]
        row["receipts_basis"] = "modelled claimant AP transfer, settlement date unspecified"
        for side in ("baseline", "option"):
            row[side + "_ordinary_uc"] = row["payable_uc"]
            bill = row[side + "_bill"]
            row[side + "_resources_after_tax"] = None if bill is None else pence(rent["scenario_resources_after_rent_gbp"]) - bill
    elif match == "P3-HH-06":
        families = family_cases(data["families"], data["family_policy"]["comparison"])
        family = next(x for x in families if x["id"] == match)
        for side in ("baseline", "option"):
            bill = row[side + "_bill"]
            if bill is None:
                continue
            equivalent = weekly(bill, 1, "monthly")
            facts = family | {"net_council_tax_gbp": gbp(equivalent)}
            result, *_ = evaluate(facts, {"design": "recalculate"}, data["prices"],
                                  read_rules(data["statutory"]).child, {})
            for key in ("net_council_tax", "needs_top_up", "comparable_resources", "shortfall"):
                row[side + "_weekly_" + key] = pence(result[key + "_gbp"])
    else:
        raise ValueError(f"unknown household integration {match}")


def bill_ledger(row, option):
    key = {k: row[k] for k in ("case_id", "option", "start", "end")}
    entries = []

    def entry(side, kind, basis, payer, payee, amount, day=None):
        entries.append(dict(**key, side=side, component=kind, basis=basis, payer=payer,
                            payee=payee, amount=amount, settlement_date=day))

    for side in ("baseline", "option"):
        entry(side, "CTR applied", "bill credit", "council", "liable account", row[side + "_credit"])
        entry(side, "other relief", "bill credit", "other relief fund", "liable account", row["other_relief"])
        if "landlord_payment" in row:
            for payee, field in (("claimant", "claimant_payable_cash"), ("landlord", "landlord_payment")):
                entry(side, "ordinary UC", "AP transfer", "DWP", payee, row[field])
    if option.get("central_percent"):
        entry("option", "incremental reimbursement", "intergovernmental grant", "central government",
              "council", row["central_grant"], option.get("grant_date"))
    return entries


def billing_records(facts, row):
    """An explicitly complete period schedule can establish zero. An absent record cannot."""
    ledger = []
    schedules = facts.get("billing_records", {})
    require(set(schedules) <= {"baseline", *facts["options"]}, "unknown billing record policy")
    for side, policy in (("baseline", "baseline"), ("option", row["option"])):
        records = schedules.get(policy, {})
        fields(records, (), ("instalments", "payments"))
        for name, basis in (("instalments", "scheduled instalment"), ("payments", "dated cash")):
            total = None
            if name in records:
                total = 0
                references = set()
                for item in records[name]:
                    fields(item, ("date", "amount", "ref"))
                    when = date.fromisoformat(item["date"])
                    require(date.fromisoformat(row["start"]) <= when <= date.fromisoformat(row["end"]),
                            "cash or instalment date outside billing window")
                    require(item["ref"] and item["ref"] not in references, "duplicate billing reference")
                    references.add(item["ref"])
                    total += money(item["amount"])
                    ledger.append(dict(case_id=row["case_id"], option=row["option"], side=side,
                                       component="Council Tax " + name, basis=basis, payer="household", payee="council",
                                       amount=item["amount"], settlement_date=item["date"], reference=item["ref"]))
            row[side + "_" + name + "_in_period"] = total
    return ledger


def claimant_report(rows):
    lines = ["# Council Tax bill comparison", "",
             "Amounts below are pounds for the dates shown. Credits reduce the bill. "
             "Blank instalments or payments mean that dated records were unavailable.", "",
             "| Household and option | Period from | Eligible charge | Already credited | Bill before | Bill after | Gain after Council Tax | Central funding | Left locally |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        def pounds(k):
            if r[k] is None:
                return "unresolved"
            return ("−£" if r[k] < 0 else "£") + gbp(abs(r[k]))
        cells = [r["case_id"] + " / " + r["option"], r["start"] + " (" + r["period"] + ")",
                 *(pounds(k) for k in ("eligible_liability", "baseline_credit", "baseline_bill",
                                        "option_bill", "change_resources_after_tax", "central_grant", "local_increment"))]
        lines.append("| " + " | ".join(cells) + " |")
        if r["unresolved"]:
            lines[-1] = lines[-1][:-1] + " " + r["unresolved"] + " |"
    selected = next((r for r in rows if r["case_id"] == "P2-C09" and r["option"] == "full-local"), None)
    if selected and selected["additional_credit"] is not None:
        lines[2:2] = [f"The council already credits £{gbp(selected['baseline_credit'])} of your "
                      f"£{gbp(selected['eligible_liability'])} bill. Under local full relief, the council "
                      f"covers another £{gbp(selected['local_increment'])} and you owe £{gbp(selected['option_bill'])}.", ""]
    lines += ["", "Public funding measures accrued relief. Collections, arrears savings and administration "
              "have no estimated cash impact in this exercise. A dated grant is a synthetic settlement between public bodies.",
              "", "The family columns in cases.csv show the same weekly child provision with each Council Tax bill. "
              "The matched tenant columns include the rent still payable after the DWP landlord transfer."]
    return "\n".join(lines) + "\n"


def distinct_fields(pairs):
    record = {}
    for key, value in pairs:
        require(key not in record, f"duplicate JSON field {key}")
        record[key] = value
    return record


def run_council(args, root):
    require_checkout(root)
    paths = {"cases": args.cases, "config": args.scenario, "events": args.events,
             "schemes": root / "data/rules/council-tax-2026.json",
             "statutory": root / "data/rules/gb-2026-27.json", "lock": root / "uv.lock",
             "families": root / "data/fixtures/family_baskets.toml", "prices": root / "data/rules/family-basket-2026.toml",
             "family_policy": root / "config/scenarios/t10-baskets.toml",
             "housing": root / "data/fixtures/households_t05.toml", "routing": root / "config/scenarios/managed_housing_payment.toml",
             "hub_cases": root / "data/fixtures/households_t06.toml", "hub_policy": root / "config/scenarios/hub_preferred.toml"}
    raw = {k: p.read_bytes() for k, p in paths.items()}
    data = {k: (tomllib.loads(v.decode()) if paths[k].suffix == ".toml" else json.loads(v, object_pairs_hook=distinct_fields))
            for k, v in raw.items() if k != "lock"}
    rows, ledger, traces = [], [], []
    for facts, policy, row in comparisons(data["cases"], data["config"], data["schemes"]):
        ledger.extend(billing_records(facts, row))
        matched_household(facts, row, data)
        rows.append(row)
        ledger.extend(bill_ledger(row, policy))
        route = ROUTES.get((facts.get("nation"), facts.get("authority")), ())
        traces.append(dict(case_id=row["case_id"], option=row["option"], facts=facts, policy=policy,
                           source_ids=route or [facts.get("source", "no indexed scheme")]))
    events = event_ledger(data["events"])
    hub = data["hub_policy"]
    hub_rows = []
    for treatment in ("disregard", "unknown"):
        alternative = hub | {"hub": hub["hub"] | {"ctr": treatment}}
        case = existing_example(data, "hub_cases", alternative, "C06")
        hub_rows.append(dict(treatment=treatment, case_id="C06", hub_payment_gbp=case["scenario_hub_payment_gbp"],
                             change_uc_gbp=case["delta_entitlement_gbp"], net_gain_gbp=case["delta_household_resources_gbp"],
                             reason=case["net_gain_unresolved_reason"]))
    code = code_fingerprint(root)
    provenance = dict(formula_version="council-tax/1", input_sha256={k: digest(v) for k, v in raw.items()},
                      code_file_sha256=code, sha256_code_fingerprint=digest(json_text(code).encode()),
                      rules=data["schemes"], traces=traces, dated_event_terms=data["events"]["terms"],
                      event_cutoff=data["events"]["as_of"], money_unit="integer pence except labelled GBP",
                      supplied_month="Synthetic month with zero arrears, administration and change in ordinary UC. Absolute UC and other cash unspecified unless matched.",
                      annual_bill_basis="Synthetic bill amounts for the liable dwelling, not council tariff lookups. Single adult discount already shown on annual notice.",
                      credit_basis="Supplied amount or established claim with entire calculated entitlement posted by assumption.",
                      grant_basis="Positive increment only. Synthetic settlement on grant_date where supplied.",
                      assessment_basis="Single resident throughout, no transitional capping, immigration or absence issue, no student or other adult.",
                      monthly_family_conversion="Monthly bill × 12/52 once, nearest penny half up.")
    status = dict(comparisons=len(rows), national_dwp_transfer=national_transfer(), external_assurance="pending",
                  unresolved_cases={r["case_id"]: r["unresolved"] for r in rows if r["unresolved"]},
                  conditional=["Collection, arrears, administration and actual instalments require billing records.",
                               "ELS-07.02 retrofit requires works, funding terms and dated cost evidence.",
                               "Guarantee enforceability, expected loss and landlord collection law unresolved.",
                               "Unpriced Hub local treatment, population incidence and four open T09 branches."])
    files = dict(zip(("cases.csv", "component_ledger.csv", "housing_events.csv", "hub.csv"),
                     (csv_report(x) for x in (rows, ledger, events, hub_rows))))
    files["housing_balances.csv"] = csv_report(event_summaries(events))
    files.update({"comparison.md": claimant_report(rows), "provenance.json": json_text(provenance),
                  "status.json": json_text(status)})
    encoded = {k: v.encode() for k, v in files.items()}
    encoded["sha256.json"] = json_text({k: digest(v) for k, v in encoded.items()}).encode()
    publish(args.output, encoded)
    return status
