"""One synthetic return trip per counterfactual, with cash tested at boarding."""

from datetime import date, datetime, time, timedelta
import tomllib

from .bundle import digest, require_checkout
from .hub import check_integer
from .hub_service import earned, schedule, service_inputs
from .hub_service_report import household_accounts
from .inputs import fields, pence, read_cases, read_policy, read_rules
from .local_comparison import read_input, save_comparison
from .payment_schedule import require
from .report import gbp


def covered(trip, day, access):
    cover = trip["cover"]
    if cover == "unknown":
        return None
    if cover is None:
        return 0
    fields(
        cover,
        (
            "beneficiary",
            "start",
            "end",
            "zone",
            "purpose",
            "accessible",
            "amount",
            "price",
            "payer",
            "existing",
        ),
    )
    for key in ("price", "amount"):
        check_integer(key, cover[key])
    start, end = (date.fromisoformat(cover[k]) for k in ("start", "end"))
    require(start <= end and cover["payer"] in ("DWP", "council"), "invalid pass terms")
    require(type(cover["existing"]) is bool and type(cover["accessible"]) is bool, "invalid pass status")
    require(not cover["existing"] or cover["price"] == 0, "existing cover must carry zero incremental price")
    valid = (
        cover["beneficiary"] == trip["person"]
        and start <= day <= end
        and cover["zone"] == trip["zone"]
        and cover["purpose"] in trip["linked_purposes"]
        and (not access or cover["accessible"])
    )
    return cover["amount"] if valid else 0


def journey(trip, access):
    fields(
        trip,
        (
            "journey",
            "person",
            "appointment",
            "service_arm",
            "linked_purposes",
            "date",
            "location",
            "mode",
            "zone",
            "route",
            "accessible",
            "can_use_remote",
            "fare",
            "opening_cash",
            "instrument",
            "ticket_usable",
            "issue_time",
            "departure",
            "return_time",
            "outcome",
            "cover",
            "payer",
            "claim_cancelled_travel",
        ),
    )
    for k in ("journey", "mode", "zone"):
        require(isinstance(trip[k], str) and trip[k].strip(), "missing journey identifier, mode or zone")
    purposes = trip["linked_purposes"]
    require(
        isinstance(purposes, list)
        and purposes
        and len(set(purposes)) == len(purposes)
        and all(isinstance(p, str) and p.strip() for p in purposes),
        "duplicate or invalid journey purpose",
    )
    for k in ("accessible", "can_use_remote", "ticket_usable", "claim_cancelled_travel"):
        require(type(trip[k]) is bool, "invalid journey boolean")
    person, payer = trip["person"], trip["payer"]
    require(payer in ("DWP", "council"), "unknown travel payer")
    day = date.fromisoformat(trip["date"])
    issue, board, back = (time.fromisoformat(trip[k]) for k in ("issue_time", "departure", "return_time"))
    require(board < back, "return must follow departure")
    opening = trip["opening_cash"]
    check_integer("opening cash", opening)
    fare = trip["fare"]
    if fare is not None:
        check_integer("return fare", fare)
    inst, outcome = trip["instrument"], trip["outcome"]
    require(inst in ("direct", "prepaid", "advance", "reimburse", "self"), "unknown travel instrument")
    require(
        outcome in ("conditional", "observed-completed", "cancelled-after-trip", "declined", "unable"),
        "unknown attendance",
    )
    require(
        trip["route"] in ("available", "unavailable", "unknown") and trip["location"] in ("home", "spoke"),
        "unknown route or location code",
    )
    usable_cover = covered(trip, day, access)
    feasible = trip["route"] == "available" and (not access or trip["accessible"])
    home = trip["location"] == "home" or (not feasible and trip["can_use_remote"])
    require(trip["location"] != "home" or trip["can_use_remote"], "participant cannot use home option")
    absent = outcome in ("declined", "unable")
    no_trip = home or absent
    residual = (
        0
        if no_trip
        else (None if not feasible or fare is None or usable_cover is None else max(0, fare - usable_cover))
    )
    reason = ""
    if not no_trip and not feasible:
        reason = (
            "route availability unknown"
            if trip["route"] == "unknown"
            else "no usable accessible return route"
        )
    elif residual is None:
        reason = "return fare unknown" if fare is None else "usable cover for this journey unknown"
    cash_rows = []

    def pay(when, clock, kind, source, dest, amount):
        if amount:
            cash_rows.append(
                dict(
                    at=datetime.combine(when, clock).isoformat(timespec="seconds"),
                    purpose=kind,
                    payer=source,
                    payee=dest,
                    amount=amount,
                )
            )

    # Booking and boarding at the same clock time do not establish prior availability.
    timely = issue < board
    cover = trip["cover"]
    if not no_trip and isinstance(cover, dict) and not cover["existing"]:
        require(timely, "new pass must be issued before boarding")
        pay(day, issue, "new pass", cover["payer"], "travel provider", cover["price"])
    issued = feasible and not no_trip and residual is not None
    ticket = issued and inst in ("direct", "prepaid")
    advance = residual if issued and inst == "advance" else 0
    if ticket:
        pay(day, issue, "return ticket", payer, "travel provider", residual)
    if advance:
        pay(day, issue, "travel advance", payer, person, advance)
    valid_ticket = ticket and timely and trip["ticket_usable"]
    required = 0 if no_trip or valid_ticket else residual
    available = opening + (advance if timely else 0)
    shortfall = None if required is None else max(0, required - available)
    if no_trip:
        can_travel = False
    elif not feasible:
        can_travel = None if trip["route"] == "unknown" else False
    elif shortfall is None:
        can_travel = None
    else:
        can_travel = shortfall == 0
    if not no_trip and feasible and shortfall:
        reason = "insufficient spendable cash before departure"
    if ticket and residual and not valid_ticket and not can_travel:
        reason = "ticket unusable at boarding"
    if outcome == "observed-completed":
        require(can_travel is not False or home, "confirmed attendance contradicts known access facts")
    if outcome == "cancelled-after-trip":
        require(can_travel is True, "cancelled-after-trip requires an actual feasible journey")
    completed = (
        not absent
        and outcome != "cancelled-after-trip"
        and (home or can_travel is True or outcome == "observed-completed")
    )
    unknown_completion = not no_trip and can_travel is None and outcome == "conditional"
    actual = not no_trip and (can_travel is True or outcome == "observed-completed")
    outlay = (None if can_travel is None else required) if actual else 0
    if outlay is not None:
        pay(day, board, "personal fare", person, "travel provider", outlay)
    if advance and (not actual or not timely):
        # Unused advance is returned at the end of the issue day.
        pay(day, time(23, 59, 59), "return unused advance", person, payer, advance)
    refund = (
        actual
        and inst == "reimburse"
        and (outcome != "cancelled-after-trip" or trip["claim_cancelled_travel"])
    )
    if refund and outlay is not None:
        pay(day + timedelta(days=30), time(12), "reimbursement", payer, person, outlay)
    return dict(
        location="home" if home else "spoke",
        eligible_cover=usable_cover,
        residual=residual,
        required_upfront=required,
        cash_at_departure=available,
        boarding_shortfall=shortfall,
        can_make_trip=can_travel,
        can_participate=None if unknown_completion else completed,
        actual_journey=actual if not unknown_completion else None,
        personal_outlay=outlay,
        reason=reason,
        usable_ticket_at_boarding=bool(valid_ticket),
        outcome=outcome,
    ), cash_rows


def run_travel(args, root):
    require_checkout(root)
    paths = dict(
        journeys=args.cases,
        service=root / "data/fixtures/hub-service.json",
        design=root / "config/scenarios/t12-service.json",
        rules=root / "data/rules/gb-2026-27.json",
        evidence=root / "data/rules/travel-evidence.json",
    )
    inputs, hashes = {}, {}
    for k, path in paths.items():
        inputs[k], hashes[k] = read_input(path)
    policy_inputs = {}
    for k, path in (
        ("households", "data/fixtures/households_t06.toml"),
        ("policy", "config/scenarios/hub_preferred.toml"),
    ):
        raw = (root / path).read_bytes()
        policy_inputs[k] = tomllib.loads(raw.decode())
        hashes[k] = digest(raw)
    examples = {c.case_id: c.household for c in read_cases(policy_inputs["households"])}
    policy = read_policy(policy_inputs["policy"])
    rules = read_rules(inputs["rules"])
    data = inputs["service"]
    service = service_inputs(data)
    requests = {r["id"]: r for r in data["requests"]}
    cfg = inputs["journeys"]
    fields(cfg, ("defaults", "comparisons"))
    require(cfg["comparisons"], "empty journey comparison")
    rows, ledger, obligations = [], [], []
    for name, overrides in sorted(cfg["comparisons"].items()):
        t = cfg["defaults"] | overrides
        design = inputs["design"]["settings"] | inputs["design"]["comparisons"][t["service_arm"]]
        require(design["legal"] == "preferred", "journey module supports preferred retention only")
        appointments, _ = schedule(data, service, design)
        booked = {r["request"]: r for r in appointments}
        a = booked[t["appointment"]].copy()
        require(
            a["person"] == t["person"] and str(a["booked_date"]) == t["date"] and a["result"] == "completed",
            "journey must match a booked service participant and date",
        )
        person = t["person"]
        j, cash = journey(t, a["accessible_required"])
        if not data["people"][person]["expenses_eligible"]:
            require(
                not any(e["payer"] in {"DWP", "council"} for e in cash),
                "participant ineligible for new travel support",
            )
        if not j["can_participate"]:
            a.update(result="unable", completed_minutes=0)
        rewards = earned([a], requests, data["people"], design)
        households, events, life, _ = household_accounts(
            name,
            data,
            design | {"participant_location": "home"},
            [a],
            requests,
            rewards,
            examples,
            rules,
            policy,
        )
        h = next(r for r in households if r["person"] == person)
        for ev in events:
            if ev["unit_id"] == person:
                cash.append(
                    dict(
                        at=ev["cash_date"] + "T18:00:00",
                        purpose=ev["purpose"],
                        payer=ev["payer"],
                        payee=ev["payee"],
                        amount=pence(ev["amount_gbp"]),
                    )
                )
        key = dict(comparison=name, journey=t["journey"], person=person)
        require(
            len({(e["payer"], e["payee"], e["purpose"]) for e in cash}) == len(cash),
            "duplicate journey transfer",
        )
        net = 0
        by_payer = {"council": 0, "DWP": 0}
        for event in sorted(cash, key=lambda r: r["at"]):
            amount = event["amount"]
            net += amount * (int(event["payee"] == person) - int(event["payer"] == person))
            for body in by_payer:
                by_payer[body] += amount * (int(event["payer"] == body) - int(event["payee"] == body))
            ledger.append(key | event | dict(known_closing_cash=t["opening_cash"] + net))
        gain = net - h["ordinary_baseline"]
        unknown = (
            j["can_participate"] is None
            or j["personal_outlay"] is None
            or (j["actual_journey"] and bool(j["reason"]) and j["can_make_trip"] is None)
        )
        by_payer["DWP"] -= h["ordinary_baseline"]
        row = (
            key
            | {
                k: t[k]
                for k in (
                    "date",
                    "appointment",
                    "service_arm",
                    "mode",
                    "zone",
                    "fare",
                    "instrument",
                    "opening_cash",
                    "departure",
                    "issue_time",
                    "return_time",
                    "payer",
                )
            }
            | j
        )
        row.update(
            existing_cover_status=(
                "unknown"
                if t["cover"] == "unknown"
                else "pre-existing"
                if isinstance(t["cover"], dict) and t["cover"]["existing"]
                else "new purchase"
                if isinstance(t["cover"], dict)
                else "none"
            ),
            accessible_required=a["accessible_required"],
            accessible_route=t["accessible"],
            ticket_usable=t["ticket_usable"],
            provider=design["provider"],
            provider_cash=sum(
                e["amount"] for e in cash if e["payee"] == "travel provider" and e["payer"] != person
            ),
            advance_paid=sum(e["amount"] for e in cash if e["purpose"] == "travel advance"),
            returned_advance=sum(e["amount"] for e in cash if e["purpose"] == "return unused advance"),
            reimbursed=sum(e["amount"] for e in cash if e["purpose"] == "reimbursement"),
            linked_purposes=" / ".join(t["linked_purposes"]),
            ordinary_uc=h["ordinary_baseline"],
            reward_earned=h["reward_earned"] if j["can_participate"] is not None else None,
            reward_paid=h["reward_settled"] if j["can_participate"] is not None else None,
            final_cash=None if unknown else t["opening_cash"] + net,
            net_gain=None if unknown else gain,
            full_reward_retained=None if unknown or not h["reward_earned"] else gain == h["reward_earned"],
            council_known_increment=by_payer["council"],
            dwp_known_increment=by_payer["DWP"],
            consolidated_increment=None if unknown else sum(by_payer.values()),
            social_participation="unmeasured",
        )
        rows.append(row)
        for line in life:
            obligations.append(key | line)
        for ev in cash:
            if ev["purpose"] in {
                "travel advance",
                "return unused advance",
                "reimbursement",
                "new pass",
                "return ticket",
            }:
                obligations.append(
                    key
                    | dict(
                        purpose=ev["purpose"],
                        earned_on=t["date"],
                        due=ev["at"][:10],
                        settled=ev["at"][:10],
                        earned=ev["amount"],
                        paid=ev["amount"],
                        payee=ev["payee"],
                        payer=ev["payer"],
                    )
                )
    money = lambda x: "unknown" if x is None else gbp(x)
    md = [
        "# Return travel for the October Hub appointment",
        "",
        "Amounts are pounds. Opening cash is spendable before boarding. Final cash includes ordinary UC on its payment date. Gain is relative to ordinary UC alone.",
        "",
        "| Option | At home or spoke | Can attend | Cash needed upfront | Reward paid | Final gain | Access or evidence gap |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for r in rows:
        md.append(
            f"| {r['comparison']} | {r['location']} | {r['can_participate']} | {money(r['required_upfront'])} | {money(r['reward_paid'])} | {money(r['net_gain'])} | {r['reason']} |"
        )
    save_comparison(
        root,
        args.output,
        dict(journeys=rows, cash=ledger, obligations=obligations),
        "\n".join(md) + "\n",
        dict(
            inputs=hashes,
            scenarios=cfg,
            evidence=inputs["evidence"],
            legal="preferred T06 disregard",
            units="integer pence; local synthetic times",
        ),
    )
