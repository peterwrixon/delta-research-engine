"""Connect the finite service ledger to T06 awards, T08 dated transfers and a consolidated public account."""

from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import json
import tomllib

from .bundle import code_fingerprint, digest, json_text, publish, require_checkout
from .council_report import distinct_fields
from .council_tax import percent
from .hub import Participation
from .hub_service import earned, schedule, service_inputs, settings
from .inputs import fields, pence, read_cases, read_policy, read_rules
from .model import calculate, national_transfer
from .payment_schedule import AwardPeriod, Period, require
from .report import csv_report, gbp


def household_accounts(name, data, s, appointments, requests, rewards, examples, rules, preferred):
    period = Period(*(date.fromisoformat(data[k]) for k in ("start", "end", "ordinary_payment")))
    terms = replace(
        preferred.hub,
        uc={
            "earnings": "assessed_earnings",
            "earnings-unknown-ctr": "assessed_earnings",
            "offset": "pound_for_pound",
        }.get(s["legal"], "disregard"),
        benefit_cap="count" if s["legal"] == "cap-count" else "disregard",
        ctr="unknown" if s["legal"] == "earnings-unknown-ctr" else "disregard",
    )
    policy = replace(preferred, hub=terms)
    households, events, lifecycle, cutoffs = [], [], [], []
    for person, facts in data["people"].items():
        totals = Counter()
        credits = [(r, purpose, amount) for r, purpose, amount in rewards if r["person"] == person]
        gross = sum(amount for _, _, amount in credits)
        account = AwardPeriod(data["name"], person, name, "service", period, 0)
        for row, purpose, amount in credits:
            completed = row["booked_date"]
            due = completed + timedelta(days=s["due_days"])
            lag = s["settlement_lag_days"]
            settled = due + timedelta(days=lag) if lag is not None else None
            lifecycle.append(
                dict(
                    person=person,
                    request=row["request"],
                    purpose=purpose,
                    eligibility_verified=row["eligible_from"],
                    activity_agreed=row["eligible_from"],
                    completed=completed,
                    earned_on=completed,
                    due=due,
                    settled=settled,
                    earned=amount,
                    paid=amount if settled else 0,
                    payee=person,
                )
            )
            if settled:
                account.event(row["request"] + " " + purpose, settled, "DWP", person, amount)
                totals["paid"] += amount
                if settled <= period.end:
                    totals["paid_in_ap"] += amount
        before = ordinary = cap_change = maximum = 0
        if facts["household"] is not None:
            h = replace(
                examples[facts["household"]], participant=Participation(person, facts["pay_eligible"], (), 0)
            )
            require((period.start, period.end) == (h.ap_start, h.ap_end), "household and service AP mismatch")
            base = calculate(h, rules)
            alt = calculate(h, rules, policy, hub_payment_pence=totals["paid_in_ap"])
            before, ordinary, maximum = base.payable_uc, alt.payable_uc, alt.maximum
            cap_change = alt.benefit_cap_reduction - base.benefit_cap_reduction
        delta_uc = ordinary - before
        account.ordinary = ordinary
        account.event("ordinary UC", period.payment, "DWP", person, ordinary)
        for row in appointments:
            if row["person"] != person or row["result"] != "completed":
                continue
            cost = requests[row["request"]]["expense"]
            if not cost:
                continue
            when = row["booked_date"]
            direct = facts["expenses_eligible"] and s["expenses"] == "direct"
            account.event(
                row["request"] + " travel fare", when, "DWP" if direct else person, "travel provider", cost
            )
            totals["direct" if direct else "cost"] += cost
            if facts["expenses_eligible"] and s["expenses"] == "reimburse":
                account.event(
                    row["request"] + " expense reimbursement",
                    when + timedelta(days=s["expense_lag_days"]),
                    "DWP",
                    person,
                    cost,
                )
                totals["reimbursed"] += cost
        events.extend(account.events)
        reasons = list(facts.get("unresolved_interactions", [])) if gross else []
        late_assessment = (
            s["legal"] != "preferred"
            and totals["paid"] > totals["paid_in_ap"]
            and (terms.uc != "disregard" or terms.benefit_cap == "count")
        )
        if late_assessment:
            reasons.append("subsequent assessment period needed for income paid after October")
        unknown_ctr = terms.ctr == "unknown" and gross > 0
        if unknown_ctr:
            reasons.append(f"{data['authority']} Hub income treatment missing for {period.start}")
        net = delta_uc + totals["paid"] + totals["reimbursed"] - totals["cost"]
        households.append(
            dict(
                person=person,
                claimant=facts["household"] is not None,
                pay_eligible=facts["pay_eligible"],
                expenses_eligible=facts["expenses_eligible"],
                ordinary_baseline=before,
                gross_uc_maximum=maximum,
                payable_ordinary_uc=ordinary,
                change_uc=delta_uc,
                change_in_cap_reduction=cap_change,
                reward_earned=gross,
                paid_in_earning_ap=totals["paid_in_ap"],
                reward_settled=totals["paid"],
                reward_outstanding=gross - totals["paid"],
                incurred_by_person=totals["cost"],
                reimbursed=totals["reimbursed"],
                direct_to_provider=totals["direct"],
                tax_change=0,
                employee_ni_change=0,
                employer_ni_change=0,
                ctr_change=None if unknown_ctr else 0,
                other_interactions=None if facts.get("unresolved_interactions") and gross else 0,
                treatment=terms.uc,
                cap_treatment=terms.benefit_cap,
                local_ctr_treatment=terms.ctr,
                tax_ni_basis="illustrative exemption; no separate PAYE or status determination",
                population=facts["household"] or "non-claimant",
                employment_status="assumed non-worker",
                ordinary_earnings=examples[facts["household"]].earnings if facts["household"] else 0,
                resources_after_rent_and_expenses=None
                if reasons or facts["household"] is None
                else ordinary
                + totals["paid"]
                + totals["reimbursed"]
                - totals["cost"]
                + examples[facts["household"]].earnings,
                rent_and_bill_change=0 if not unknown_ctr else None,
                household_gain=None if reasons else net,
                reason="; ".join(reasons),
                essential_social_participation_change=0,
            )
        )
        dates = {period.end, period.payment, *(date.fromisoformat(e["cash_date"]) for e in account.events)}
        for cutoff in sorted(dates):
            cash = 0
            for e in account.events:
                if date.fromisoformat(e["cash_date"]) <= cutoff:
                    cash += pence(e["amount_gbp"]) * (int(e["payee"] == person) - int(e["payer"] == person))
            baseline_cash = before if cutoff >= period.payment else 0
            cutoffs.append(
                dict(
                    person=person,
                    cutoff=cutoff,
                    baseline_cash=baseline_cash,
                    service_cash=cash,
                    known_change_before_other_interactions=cash - baseline_cash,
                    change_after_interactions=None if reasons else cash - baseline_cash,
                )
            )
    return households, events, lifecycle, cutoffs


def cost_accounts(s, days, households, completed):
    fiscal = []

    def line(category, item, payer, payee, amount, basis):
        classification = {
            "setup": "capital candidate",
            "transition": "transition resource candidate",
            "operations": "recurring resource candidate",
            "extension": "resource candidate",
            "reward": "transfer; entitlement or commissioned resource unresolved",
            "expenses": "transfer or in-kind support unresolved",
            "ordinary UC": "ordinary UC transfer change",
            "internal": "eliminated on consolidation",
        }
        fiscal.append(
            dict(
                provisional_budget_treatment=classification[category],
                category=category,
                item=item,
                payer=payer,
                payee=payee,
                amount=amount,
                basis=basis,
            )
        )

    council = "council"
    line("setup", "estate and equipment", council, "supplier", s["setup"], "one-off")
    line("transition", "mobilisation", council, "provider", s["transition"], "one-off")
    line("operations", "staff", council, s["provider"], s["staff"] * s["staff_day"] * len(days), "recurring")
    line("operations", "premises and digital", council, "supplier", s["estate_day"] * len(days), "recurring")
    modules = ["core", *sorted(s["extensions"])]
    share, remainder = divmod(s["common_admin"], len(modules))
    for i, module in enumerate(modules):
        line(
            "operations",
            "common administration / " + module,
            council,
            "provider",
            share + int(i < remainder),
            "recurring",
        )
        if module != "core":
            line("extension", module, council, "provider", s["extension_costs"][module], "incremental")
    delivery = sum(r["amount"] for r in fiscal)
    recurring = sum(r["amount"] for r in fiscal if r["category"] in ("operations", "extension"))
    for h in households:
        person = h["person"]
        line("reward", "earned", "DWP", person, h["reward_earned"], "accrued")
        line("expenses", "reimbursement", "DWP", person, h["reimbursed"], "expense support")
        line("expenses", "direct fare", "DWP", "travel provider", h["direct_to_provider"], "expense support")
        line("ordinary UC", "change", "DWP", person, h["change_uc"], "increment on same AP")
    gross = sum(r["amount"] for r in fiscal if r["category"] != "ordinary UC")
    increment = sum(r["amount"] for r in fiscal)
    grant = percent(delivery, s["central_share_percent"])
    line(
        "internal",
        "delivery reimbursement",
        "central government",
        council,
        grant,
        "intergovernmental funding",
    )
    return fiscal, dict(
        gross_hub_cost=gross,
        current_service=s["current_service"],
        replaced_spending=0,
        dynamic_feedback=0,
        ordinary_uc_change=increment - gross,
        public_spending_with_service=s["current_service"] + increment,
        consolidated_increment=increment,
        council_increment=delivery - grant,
        central_increment=increment - delivery + grant,
        central_reimbursement=grant,
        operating_cost=recurring,
        operating_pence_per_completion=(
            int((Decimal(recurring) / completed).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            if completed
            else None
        ),
    )


def public_cash(data, fiscal, events, households):
    """Incremental dated cash movements; intergovernmental reimbursements are identified separately."""
    movements = []

    def move(day, item, payer, payee, amount):
        movements.append(dict(day=day, item=item, payer=payer, payee=payee, amount=amount))

    for line in fiscal:
        if line["category"] in ("setup", "transition", "operations", "extension", "internal"):
            day = data["start"] if line["category"] == "setup" else data["end"]
            move(day, line["item"], line["payer"], line["payee"], line["amount"])
    baseline = {h["person"]: h["ordinary_baseline"] for h in households}
    for e in events:
        if e["payer"] != "DWP":
            continue
        amount = pence(e["amount_gbp"])
        if e["purpose"] == "ordinary UC":
            amount -= baseline[e["unit_id"]]
        move(e["cash_date"], e["purpose"], e["payer"], e["payee"], amount)
    return sorted(movements, key=lambda r: r["day"])


def reader_report(rows):
    lines = [
        "# October Hub service comparison",
        "",
        "The same requested activities are offered under each design. Monetary values in this table are pounds. "
        "The lead account assumes zero displaced spending and zero employment or tax feedback.",
        "",
        "| Delivery or payment option | Offered | Booked | Completed | Unmet | Rewards earned | Gross Hub cost | Increment including ordinary UC |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        values = [
            r["comparison"],
            r["offered"],
            r["booked"],
            r["completed"],
            r["unmet"],
            *(gbp(r[key]) for key in ("reward_earned", "gross_hub_cost", "consolidated_increment")),
        ]
        lines.append("| " + " | ".join(map(str, values)) + " |")
    lines += [
        "",
        "The household table gives ordinary UC, the reward earned, cash settled, costs and the final change. "
        "The cash cutoffs show how much was available by each date. The fixture assumes no rent, net council bill "
        "or further household deductions for its four single-adult claimant examples. A missing Hub income rule "
        "leaves the final gain unresolved.",
        "",
        "Setup and operations are synthetic service purchases. The budget ledger is provisional. "
        "The public cash ledger dates setup at opening, delivery invoices and any internal reimbursement at month end. "
        "An intergovernmental transfer shifts the payer burden and cancels on consolidation. "
        "The R02 annual offset sensitivity has a different population and price year.",
    ]
    return "\n".join(lines) + "\n"


def run_service(args, root):
    require_checkout(root)
    paths = dict(
        cases=args.cases,
        scenario=args.scenario,
        evidence=root / "data/rules/hub-service-evidence.json",
        households=root / "data/fixtures/households_t06.toml",
        preferred=root / "config/scenarios/hub_preferred.toml",
        rules=root / "data/rules/gb-2026-27.json",
        lock=root / "uv.lock",
    )
    raw = {k: p.read_bytes() for k, p in paths.items()}
    data, cfg, meta = [
        json.loads(raw[k], object_pairs_hook=distinct_fields) for k in ("cases", "scenario", "evidence")
    ]
    examples = {c.case_id: c.household for c in read_cases(tomllib.loads(raw["households"].decode()))}
    preferred = read_policy(tomllib.loads(raw["preferred"].decode()))
    rules = read_rules(json.loads(raw["rules"]))
    service = service_inputs(data)
    requests = {r["id"]: r for r in data["requests"]}
    fields(cfg, ("settings", "comparisons"))
    require(cfg["comparisons"], "expected at least one comparison")
    tables = {
        k: []
        for k in (
            "service",
            "capacity",
            "appointments",
            "households",
            "settlements",
            "lifecycle",
            "cash_cutoffs",
            "fiscal",
            "public_cash",
        )
    }
    for name, overrides in cfg["comparisons"].items():
        s = cfg["settings"] | overrides
        settings(s)
        appointments, capacity = schedule(data, service, s)
        rewards = earned(appointments, requests, data["people"], s)
        hh, events, lifecycle, cutoffs = household_accounts(
            name, data, s, appointments, requests, rewards, examples, rules, preferred
        )
        completed = [r for r in appointments if r["result"] == "completed"]
        fiscal, cost = cost_accounts(s, service[0], hh, len(completed))
        summary = dict(
            provider=s["provider"],
            access=s["access"],
            mechanism=s["mechanism"],
            staff=s["staff"],
            unique_enrolled=len({p for p, _, _ in service[1].values()}),
            spells=len(service[1]),
            active_person_days=sum((b - a).days + 1 for _, a, b in service[1].values()),
            stock_denominator_days=(date.fromisoformat(data["end"]) - date.fromisoformat(data["start"])).days
            + 1,
            outcome_unit="one completed one-to-one contact; employment outcome unmeasured",
            requests=len(requests),
            offered=sum(x["offered"] for x in capacity),
            booked=sum(x["booked"] for x in capacity),
            completed=len(completed),
            unique_attendees=len({r["person"] for r in completed}),
            unmet=sum(r["result"] == "unmet by spell end" for r in appointments),
            payable_activities=len({r["request"] for r, _, _ in rewards}),
            reward_earned=sum(h["reward_earned"] for h in hh),
            **cost,
        )
        for table, rows in (
            ("service", [summary]),
            ("capacity", capacity),
            ("appointments", appointments),
            ("households", hh),
            ("settlements", events),
            ("lifecycle", lifecycle),
            ("cash_cutoffs", cutoffs),
            ("fiscal", fiscal),
            ("public_cash", public_cash(data, fiscal, events, hh)),
        ):
            tables[table].extend(
                dict(
                    comparison=name,
                    nation=data["nation"],
                    authority=data["authority"],
                    service_from=data["start"],
                    service_to=data["end"],
                    **r,
                )
                for r in rows
            )
    code = code_fingerprint(root)
    provenance = dict(
        formula_version="hub-service/1",
        code_file_sha256=code,
        sha256_code_fingerprint=digest(json_text(code).encode()),
        input_sha256={k: digest(v) for k, v in raw.items()},
        evidence=meta,
        effective_designs=cfg,
        service_facts=data,
        settlement_dates="synthetic, including ordinary UC; October UC sensitivity assesses reward settled in the AP; assume same-day reporting",
        units="integer pence unless GBP explicitly labelled",
    )
    status = dict(
        comparisons=len(cfg["comparisons"]),
        national_dwp_transfer=national_transfer(),
        external_assurance="pending",
        budget_classification="provisional; HMT and ONS determination required",
        social_appraisal="no priced outcome, employment effect, VAT, QALY or displacement estimate",
        review_scope="named October service only; see T12 review in README",
    )
    offsets = meta["offset_components"]
    bridge = dict(
        components=offsets,
        candidate_gbp_m=sum(Decimal(x["candidate_gbp_m"]) for x in offsets),
        accepted_cash_offset_gbp_m=0,
        applied_to_named_service=0,
    )
    bridge["candidate_gbp_m"] = str(bridge["candidate_gbp_m"])
    files = {k + ".csv": csv_report(v).encode() for k, v in tables.items()}
    for k, v in (("status", status), ("provenance", provenance), ("offset_sensitivity", bridge)):
        files[k + ".json"] = json_text(v).encode()
    files["comparison.md"] = reader_report(tables["service"]).encode()
    files["sha256.json"] = json_text({k: digest(v) for k, v in files.items()}).encode()
    publish(args.output, files)
    return status
