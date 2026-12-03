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
from .hub_service import advice_population, earned, schedule, service_inputs, settings
from .inputs import fields, pence, read_cases, read_policy, read_rules
from .model import calculate, national_transfer
from .payment_schedule import AwardPeriod, Period, require
from .report import csv_report, gbp


def obligation_changes(lines, cutoff, opening):
    """Every date of earning, due or settlement is a cutoff. Closing stock is end-of-day."""
    earned = sum(line["earned"] for line in lines if line["earned_on"] == cutoff)
    settled = sum(line["paid"] for line in lines if line["settled"] == cutoff)
    closing = opening + earned - settled
    unpaid_due = sum(
        line["earned"]
        for line in lines
        if line["due"] <= cutoff and (line["settled"] is None or line["settled"] > cutoff)
    )
    require(0 <= unpaid_due <= closing, "invalid outstanding obligation")
    return dict(opening=opening, awarded=earned, settled=settled, closing=closing, due_unpaid=unpaid_due)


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
        ledger_start = len(lifecycle)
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
                    obligation="reward",
                    milestone_verified_on=completed if purpose.startswith("milestone ") else None,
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
        if facts["household"] is not None:
            account.event("ordinary UC", period.payment, "DWP", person, ordinary)
        for row in appointments:
            if row["person"] != person or row["result"] != "completed":
                continue
            cost = requests[row["request"]]["expense"]
            if not cost or s.get("participant_location") == "home":
                continue
            when = row["booked_date"]
            direct = facts["expenses_eligible"] and s["expenses"] == "direct"
            account.event(
                row["request"] + " travel fare", when, "DWP" if direct else person, "travel provider", cost
            )
            totals["direct" if direct else "cost"] += cost
            if direct or (facts["expenses_eligible"] and s["expenses"] == "reimburse"):
                settlement = when if direct else when + timedelta(days=s["expense_lag_days"])
                lifecycle.append(
                    dict(
                        person=person,
                        request=row["request"],
                        purpose="direct fare" if direct else "expense reimbursement",
                        obligation="expense",
                        payee="travel provider" if direct else person,
                        eligibility_verified=row["eligible_from"],
                        activity_agreed=row["eligible_from"],
                        completed=when,
                        earned_on=when,
                        due=when,
                        settled=settlement,
                        earned=cost,
                        paid=cost,
                    )
                )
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
        has_exposure = bool(gross or totals["direct"] or totals["cost"] or totals["reimbursed"])
        other_unknowns = list(facts.get("unresolved_interactions", [])) if has_exposure else []
        reasons = other_unknowns.copy()
        late_assessment = (
            s["legal"] != "preferred"
            and totals["paid"] > totals["paid_in_ap"]
            and (terms.uc != "disregard" or terms.benefit_cap == "count")
        )
        if late_assessment:
            reasons.append("subsequent assessment period needed for income paid after October")
        unknown_ctr = terms.ctr == "unknown" and bool(gross or totals["reimbursed"] or totals["direct"])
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
                gross_uc_maximum=maximum if facts["household"] is not None else None,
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
                other_interactions=None if other_unknowns else 0,
                treatment=terms.uc,
                cap_treatment=terms.benefit_cap,
                local_ctr_treatment=terms.ctr,
                tax_ni_basis="illustrative exemption; no separate PAYE or status determination",
                population=facts["household"] or "non-claimant",
                employment_status="assumed non-worker",
                ordinary_earnings=examples[facts["household"]].earnings if facts["household"] else None,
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
                essential_floor_change_assumption=0,
                essential_social_participation_change=None,
                social_participation_status="unmeasured",
            )
        )
        dates = {period.end, period.payment, *(date.fromisoformat(e["cash_date"]) for e in account.events)}
        obligations = lifecycle[ledger_start:]
        dates.update(
            line[k] for line in obligations for k in ("earned_on", "due", "settled") if line[k] is not None
        )
        balances = {"reward": 0, "expense": 0}
        for cutoff in sorted(dates):
            balance_fields = {}
            for category in balances:
                changes = obligation_changes(
                    [line for line in obligations if line["obligation"] == category],
                    cutoff,
                    balances[category],
                )
                balances[category] = changes["closing"]
                balance_fields.update({category + "_" + k: v for k, v in changes.items()})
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
                    **balance_fields,
                    known_change_before_other_interactions=cash - baseline_cash,
                    change_after_interactions=None
                    if other_unknowns
                    or unknown_ctr
                    or (
                        late_assessment
                        and any(
                            line["obligation"] == "reward"
                            and line["settled"]
                            and period.end < line["settled"] <= cutoff
                            for line in obligations
                        )
                    )
                    else cash - baseline_cash,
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
        dwp_increment=increment - delivery,
        central_delivery_funder_increment=grant,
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


def reader_report(rows, households):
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
    lines += [
        "",
        "## Household cash in the preferred comparison",
        "",
        "| Participant | Ordinary UC paid | Reward earned | Reward paid | Fare paid directly | Gain after costs |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for h in households:
        if h["comparison"] == "preferred":
            cells = [
                h["person"],
                *(
                    gbp(h[k]) if h[k] is not None else "unresolved"
                    for k in (
                        "payable_ordinary_uc",
                        "reward_earned",
                        "reward_settled",
                        "direct_to_provider",
                        "household_gain",
                    )
                ),
            ]
            lines.append("| " + " | ".join(cells) + " |")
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
    fields(cfg, ("settings", "comparisons"), ("input_vintage",))
    vintage = cfg.get("input_vintage", "October-2026-Brent/1")
    require(
        vintage == "October-2026-Brent/1" and (data["nation"], data["authority"]) == ("England", "Brent"),
        "no reviewed service and local-rule input vintage for requested jurisdiction",
    )
    require(json.loads(raw["rules"])["vintage"] == "GB-UC-2026-27", "unmatched UC rules vintage")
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
    for name, overrides in sorted(
        cfg["comparisons"].items(), key=lambda item: (item[0] != "preferred", item[0])
    ):
        s = cfg["settings"] | overrides
        settings(s)
        appointments, capacity = schedule(data, service, s)
        rewards = earned(appointments, requests, data["people"], s)
        hh, events, lifecycle, cutoffs = household_accounts(
            name, data, s, appointments, requests, rewards, examples, rules, preferred
        )
        completed = [r for r in appointments if r["result"] == "completed"]
        fiscal, cost = cost_accounts(s, service[0], hh, len(completed))
        admitted = advice_population(data, s["access"])
        eligible_spells = [(p, a, b) for p, a, b in service[1].values() if p in admitted]
        outcomes = Counter(r["result"] for r in appointments)
        require(len({e["event_id"] for e in events}) == len(events), "duplicate settlement event ID")
        summary = dict(
            provider=s["provider"],
            access=s["access"],
            mechanism=s["mechanism"],
            staff=s["staff"],
            common_people=len(data["people"]),
            common_spells=len(service[1]),
            advice_eligible_people=len(admitted),
            unique_enrolled=len({p for p, _, _ in eligible_spells}),
            spells=len(eligible_spells),
            active_person_days=sum((b - a).days + 1 for _, a, b in eligible_spells),
            stock_denominator_days=(date.fromisoformat(data["end"]) - date.fromisoformat(data["start"])).days
            + 1,
            outcome_unit="one completed one-to-one contact; employment outcome unmeasured",
            requests=len(requests),
            outside_access=outcomes["outside advice access"],
            declined=outcomes["declined"],
            entered_queue=sum(r["admitted_to_queue"] for r in appointments),
            unable=outcomes["unable"],
            staff_days=s["staff"] * len(capacity),
            requested_minutes=sum(r["minutes_requested"] for r in appointments),
            completed_minutes=sum(r["completed_minutes"] for r in appointments),
            unit_cost_denominator_completions=len(completed),
            unit_cost_status="derived synthetic operating cost"
            if completed
            else "undefined: zero completed contacts",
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
        formula_version="hub-service/2",
        code_file_sha256=code,
        sha256_code_fingerprint=digest(json_text(code).encode()),
        input_sha256={k: digest(v) for k, v in raw.items()},
        evidence=meta,
        effective_designs=cfg,
        input_vintage=vintage,
        service_facts=data,
        settlement_dates="synthetic, including ordinary UC; October UC sensitivity assesses reward settled in the AP; assume same-day reporting",
        units="integer pence unless GBP explicitly labelled",
    )
    status = dict(
        comparisons=len(cfg["comparisons"]),
        national_dwp_transfer=national_transfer(),
        external_assurance="pending",
        budget_classification="provisional; HMT and ONS determination required",
        national_accounts="transfer versus purchase/compensation requires legal delivery form and ONS review; no ESA score",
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
    files["comparison.md"] = reader_report(tables["service"], tables["households"]).encode()
    files["sha256.json"] = json_text({k: digest(v) for k, v in files.items()}).encode()
    publish(args.output, files)
    return status
