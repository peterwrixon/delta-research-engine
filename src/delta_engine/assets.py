"""Independent dated asset needs, supplier quotes and grant/advance origination."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import tomllib

from .bundle import digest, require_checkout
from .hub import check_integer
from .inputs import fields, label, read_cases, read_rules
from .local_comparison import read_input, save_comparison
from .model import calculate
from .payment_schedule import require
from .report import gbp

COSTS = (
    "item",
    "diagnosis",
    "parts",
    "labour",
    "delivery",
    "installation",
    "removal",
    "warranty",
    "administration",
)
TERMS = ("life_months", "safety", "availability", "accessible", "warranty_months")
EVENT_KEYS = (
    "household",
    "item",
    "need",
    "day",
    "issue",
    "attempt",
    "eligible",
    "eligibility_basis",
    "prior_usable",
    "other_responsibility",
    "prior_help",
    "contribution",
    "ordinary_claim",
    "baseline_quote",
    "baseline_delay",
    "replacement",
    "refurb",
    "repair",
    "repairable",
    "supplied",
    "take_up",
    "shipment",
    "success_delay",
    "replace_delay",
    "refurb_delay",
    "previous_event",
    "locality",
    "functional_need",
    "prior_reference",
    "contribution_reference",
    "access_required",
)


def rounded(value):
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def quote_lines(quotes, ref, when, payee, parts=True):
    quote = quotes[ref]
    fields(quote, COSTS + TERMS)
    check_integer("remaining life in synthetic quote", quote["life_months"])
    check_integer("warranty months", quote["warranty_months"])
    require(type(quote["accessible"]) is bool, "invalid quote accessibility")
    for k in ("safety", "availability"):
        label(quote[k], k)
    lines = []
    for component in COSTS:
        value = quote[component]
        if component == "parts" and not parts:
            value = "excluded"
        if value is None:
            basis, amount = "unpriced", None
        elif isinstance(value, str):
            require(value in {"included", "excluded", "shared shipment"}, "unknown quote coverage")
            require(
                value != "shared shipment" or component == "delivery",
                "only delivery can use a shared shipment",
            )
            basis, amount = value, 0
        else:
            check_integer(component, value)
            basis, amount = "quoted", value
        lines.append(dict(date=when, quote=ref, component=component, basis=basis, amount=amount, payee=payee))
    return lines


def validate_event(e):
    fields(e, EVENT_KEYS)
    for k in ("household", "item", "eligibility_basis", "locality", "functional_need"):
        label(e[k], k)
    need, issue, attempt = (date.fromisoformat(e[k]) for k in ("day", "issue", "attempt"))
    require(need <= issue <= attempt, "asset dates out of order")
    require(e["need"] in {"incident failure", "first furnishing", "existing backlog"}, "invalid need type")
    require(
        e["other_responsibility"]
        in {"none confirmed", "warranty confirmed", "landlord confirmed", "unknown"},
        "unknown responsibility code",
    )
    for k in ("eligible", "prior_usable", "repairable", "supplied", "take_up", "access_required"):
        require(type(e[k]) is bool, "invalid asset fact")
    for k in ("contribution", "baseline_delay", "success_delay", "replace_delay", "refurb_delay"):
        check_integer(k, e[k])
    if e["prior_help"] is not None:
        check_integer("prior assistance", e["prior_help"])
    for value, reference in (("prior_help", "prior_reference"), ("contribution", "contribution_reference")):
        if e[value]:
            label(e[reference], reference)
    return need, issue, attempt


def supplier_option(e, route, side, quotes):
    need, issue, attempt = validate_event(e)
    if e["prior_usable"]:
        return "usable provision", [], need, None
    if e["other_responsibility"] == "unknown":
        return "responsibility unresolved", [], None, None
    if e["other_responsibility"] != "none confirmed":
        # The provider covers an in-warranty repair or landlord remedy. No scheme invoice is issued.
        return e["other_responsibility"], [], need + timedelta(days=e["baseline_delay"]), None
    if side == "baseline" or not (e["eligible"] and e["take_up"]):
        ref = e["baseline_quote"]
        return (
            "existing purchase",
            quote_lines(quotes, ref, issue, "retailer"),
            issue + timedelta(days=e["baseline_delay"]),
            ref,
        )
    if not e["supplied"]:
        return "selected local provision unavailable", [], None, None
    if not e["repairable"] and route.startswith("repair"):
        route = "replace"
    if route.startswith("repair"):
        success = route == "repair-success"
        report = quote_lines(quotes, e["repair"], attempt, "repairer", parts=success)
        if success:
            return route, report, attempt + timedelta(days=e["success_delay"]), e["repair"]
        ref = e["replacement"]
        report += quote_lines(quotes, ref, attempt, "installer")
        return route, report, attempt + timedelta(days=e["replace_delay"]), ref
    ref = e["replacement"] if route == "replace" else e["refurb"]
    delay = e["replace_delay"] if route == "replace" else e["refurb_delay"]
    return route, quote_lines(quotes, ref, issue, "installer"), issue + timedelta(days=delay), ref


def settle(lines, e, side, option, advance_limit):
    """Allocate the same delivered invoice once, in quote order, to its actual funders."""
    known = sum(line["amount"] or 0 for line in lines)
    reason = ""
    if option in {"responsibility unresolved", "selected local provision unavailable"}:
        reason = option
    elif any(line["amount"] is None for line in lines):
        reason = "unpriced " + ", ".join(line["component"] for line in lines if line["amount"] is None)
    total = None if reason else known
    if total != 0 and e["prior_help"] is None:
        reason = "; ".join(filter(None, (reason, "other award entitlement or amount unknown")))
    if reason:
        return dict(
            known_quote_subtotal=known,
            invoice_total=total,
            prior_applied=None,
            personal_paid=None,
            grant=None,
            advance=None,
            public_paid=None,
            reason=reason,
        ), []
    prior = min(e["prior_help"] or 0, total)
    active = side == "scheme" and option not in {
        "existing purchase",
        "usable provision",
        "warranty confirmed",
        "landlord confirmed",
    }
    own = min(e["contribution"], total - prior) if active else total - prior
    debt = min(advance_limit, total - prior - own) if active else 0
    grant = total - prior - own - debt
    funds = [
        ["existing award", "council", prior],
        ["household contribution", e["household"], own],
        ["grant", "asset fund", grant],
        ["advance origination", "asset fund", debt],
    ]
    cash = []
    for line in lines:
        balance = line["amount"]
        for fund in funds:
            draw = min(balance, fund[2])
            if draw:
                cash.append(
                    dict(
                        date=line["date"],
                        payer=fund[1],
                        payee=line["payee"],
                        purpose=fund[0],
                        component=line["component"],
                        quote=line["quote"],
                        amount=draw,
                    )
                )
                fund[2] -= draw
                balance -= draw
        require(balance == 0, "unfunded invoice")
    require(not any(fund[2] for fund in funds), "unreconciled asset funding")
    return dict(
        known_quote_subtotal=known,
        invoice_total=total,
        prior_applied=prior,
        personal_paid=own,
        grant=grant,
        advance=debt,
        public_paid=prior + grant + debt,
        reason="",
    ), cash


def repairs(cfg):
    design = cfg["repair_sensitivity"]
    fields(design, ("event", "probability_percent"))
    e = cfg["defaults"] | cfg["events"][design["event"]]
    endpoints = []
    for route in ("repair-success", "repair-failure", "replace"):
        option, lines, _, _ = supplier_option(e, route, "scheme", cfg["quotes"])
        require(
            option == route and lines and all(line["amount"] is not None for line in lines),
            "repair sensitivity needs three complete comparable quotes",
        )
        require(
            all(
                line["basis"] != "shared shipment"
                and (not e["access_required"] or cfg["quotes"][line["quote"]]["accessible"])
                for line in lines
            ),
            "repair sensitivity needs accessible standalone delivered quotes",
        )
        endpoints.append(sum(line["amount"] for line in lines))
    success, failure, replacement = endpoints
    difference = failure - success
    threshold = Decimal(100) * (failure - replacement) / difference if difference else None
    rates = design["probability_percent"]
    require(
        isinstance(rates, list) and rates and len(set(rates)) == len(rates),
        "invalid or duplicate success scenarios",
    )
    rows = []
    for rate in sorted(rates):
        check_integer("repair success percentage", rate)
        require(rate <= 100, "success exceeds 100%")
        rows.append(
            dict(
                success_percent=rate,
                success_invoice=success,
                failure_invoice=failure,
                direct_invoice=replacement,
                expected_immediate=rounded(Decimal(rate * success + (100 - rate) * failure) / 100),
                break_even_percent=None
                if threshold is None or not 0 <= threshold <= 100
                else str(threshold.quantize(Decimal(".1"), rounding=ROUND_HALF_UP)),
                basis="one attempt; parts only on success; replacement on failure",
            )
        )
    return rows


def run_assets(args, root):
    require_checkout(root)
    cfg, input_hash = read_input(args.cases)
    fields(cfg, ("defaults", "events", "quotes", "shipments", "comparisons", "repair_sensitivity"))
    evidence, evidence_hash = read_input(root / "data/rules/asset-evidence.json")
    rules, rules_hash = read_input(root / "data/rules/gb-2026-27.json")
    raw = (root / "data/fixtures/households.toml").read_bytes()
    base_cases = {c.case_id: c.household for c in read_cases(tomllib.loads(raw.decode()))}
    uc_rules = read_rules(rules)
    rows, cash, priced, balances, totals = [], [], [], [], []
    require(cfg["comparisons"], "missing asset comparisons")
    for arm, s in sorted(cfg["comparisons"].items()):
        fields(s, ("events", "route"), ("advance_limit", "facts"))
        ids = s["events"]
        require(isinstance(ids, list) and ids and len(set(ids)) == len(ids), "duplicate or empty event list")
        route = s["route"]
        require(
            route in {"repair-success", "repair-failure", "replace", "refurbished"}, "unknown asset option"
        )
        limit = s.get("advance_limit", 0)
        check_integer("advance limit", limit)
        events = {i: cfg["defaults"] | cfg["events"][i] | s.get("facts", {}) for i in ids}
        seen = set()
        assistance = set()
        deliveries = {}
        for i, e in events.items():
            need, _, _ = validate_event(e)
            key = (e["household"], e["item"], need)
            require(key not in seen, "duplicate household/item/event date")
            seen.add(key)
            for field in ("prior_reference", "contribution_reference"):
                reference = e[field]
                if reference is not None:
                    require((field, reference) not in assistance, "duplicate award or contribution reference")
                    assistance.add((field, reference))
            if e["shipment"] is not None:
                shipment_key = (e["household"], e["issue"])
                require(
                    deliveries.setdefault(shipment_key, e["shipment"]) == e["shipment"],
                    "split or duplicate delivery for same move",
                )
            previous = e["previous_event"]
            if previous is not None:
                p = events.get(previous)
                require(
                    p is not None
                    and (p["household"], p["item"]) == key[:2]
                    and p["day"] < e["day"]
                    and e["need"] == "incident failure",
                    "invalid repeat-failure link",
                )
        cohort = []
        used_shipments = set()
        outcomes = {}
        for i, e in sorted(events.items(), key=lambda pair: (pair[1]["day"], pair[0])):
            need = date.fromisoformat(e["day"])
            claim = e["ordinary_claim"]
            ordinary = 0
            if claim is not None:
                h = base_cases[claim]
                require(h.ap_start <= need <= h.ap_end, "ordinary UC reference outside the event AP")
                ordinary = calculate(h, uc_rules).payable_uc
            group = dict(comparison=arm, event=i, household=e["household"], item=e["item"])
            sides = {}
            for side in ("baseline", "scheme"):
                key = group | dict(side=side)
                option, lines, restored, ref = supplier_option(e, route, side, cfg["quotes"])
                if e["access_required"] and any(
                    not cfg["quotes"][line["quote"]]["accessible"] for line in lines
                ):
                    option, lines, restored, ref = "selected local provision unavailable", [], None, None
                if e["previous_event"] is not None:
                    prior_restore = outcomes[side, e["previous_event"]]
                    require(
                        prior_restore is not None and prior_restore < need,
                        "repeat failure precedes restored use",
                    )
                shipment = e["shipment"]
                shared = any(line["basis"] == "shared shipment" for line in lines)
                require(not lines or shared == (shipment is not None), "missing or duplicated delivery scope")
                if shared:
                    sh = cfg["shipments"][shipment]
                    fields(sh, ("household", "day", "amount"))
                    require(
                        sh["household"] == e["household"] and sh["day"] == e["issue"],
                        "invalid shared delivery owner or date",
                    )
                    check_integer("delivery", sh["amount"])
                    if (side, shipment) not in used_shipments:
                        used_shipments.add((side, shipment))
                        lines.append(
                            dict(
                                date=date.fromisoformat(sh["day"]),
                                quote=shipment,
                                component="shared delivery",
                                basis="quoted",
                                amount=sh["amount"],
                                payee="delivery operator",
                            )
                        )
                account, moves = settle(lines, e, side, option, limit)
                quoted_ready = restored
                if account["reason"]:
                    restored = None
                outcomes[side, i] = restored
                cash.extend(key | m for m in moves)
                priced.extend(key | line for line in lines)
                debt = account["advance"]
                advance_dates = {m["date"] for m in moves if m["purpose"] == "advance origination"}
                require(len(advance_dates) <= 1, "only single-date asset origination supported")
                origination_date = next(iter(advance_dates), date.fromisoformat(e["issue"]))
                balances.append(
                    key
                    | dict(
                        issue_date=origination_date,
                        debt_before=0,
                        advance_originated=debt,
                        opening_borrower_debt_after_issue=debt,
                        future_recoveries=None,
                        recovery_status="T14 cohort and T15 recovery terms deferred",
                    )
                )
                sides[side] = account | dict(
                    option=option,
                    restored=restored,
                    quoted_ready_if_funded=quoted_ready,
                    days_without_use=(restored - need).days if restored else None,
                    safety=cfg["quotes"][ref]["safety"] if ref else None,
                    remaining_life_months=cfg["quotes"][ref]["life_months"] if ref else None,
                    warranty_months=cfg["quotes"][ref]["warranty_months"] if ref else None,
                    local_supply=cfg["quotes"][ref]["availability"] if ref else None,
                )
            b, a = sides["baseline"], sides["scheme"]
            increment = (
                None
                if a["public_paid"] is None or b["public_paid"] is None
                else a["public_paid"] - b["public_paid"]
            )
            row = group | dict(
                need=e["need"],
                need_date=need,
                functional_need=e["functional_need"],
                locality=e["locality"],
                eligibility=e["eligible"],
                eligibility_basis=e["eligibility_basis"],
                uc_received=claim is not None,
                ordinary_uc_each_side=ordinary,
                uc_change=0,
                baseline_option=b["option"],
                baseline_invoice=b["invoice_total"],
                baseline_public=b["public_paid"],
                baseline_household=b["personal_paid"],
                baseline_restored=b["restored"],
                baseline_days_without_use=b["days_without_use"],
                baseline_reason=b["reason"],
                incremental_public=increment,
                prior_usable=e["prior_usable"],
                prior_reference=e["prior_reference"],
                contribution_reference=e["contribution_reference"],
                other_responsibility=e["other_responsibility"],
                **a,
            )
            rows.append(row)
            cohort.append(row)
        totals.append(
            dict(
                comparison=arm,
                events=len(cohort),
                gross_public=None
                if any(r["public_paid"] is None for r in cohort)
                else sum(r["public_paid"] for r in cohort),
                incremental_public=None
                if any(r["incremental_public"] is None for r in cohort)
                else sum(r["incremental_public"] for r in cohort),
                known_quote_subtotal=sum(r["known_quote_subtotal"] for r in cohort),
            )
        )
    sensitivities = repairs(cfg)
    cell = evidence["washing_machine"]
    mean = rounded(Decimal(cell["GBP"]) * 100 / Decimal(cell["quantity"]))
    benchmark = dict(
        **cell,
        calculated_mean_pence=mean,
        geography="Scotland",
        unit="recorded GBP per item; published count rounded",
    )
    md = [
        "# Essential household assets",
        "",
        "Pounds per dated event. Opening debt is the amount owed immediately after issue. Unknown funding or an unpriced installation leaves the affected total open.",
        "",
        "| Option / household / item | Restored | Days without use | Known price | Household pays | New debt | Public increment | Reason |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]

    def money(value):
        return "unknown" if value is None else gbp(value)

    for r in rows:
        md.append(
            f"| {r['comparison']} / {r['household']} / {r['item']} | {r['restored'] or 'unknown'} | {r['days_without_use'] if r['days_without_use'] is not None else 'unknown'} | {money(r['known_quote_subtotal'])} | {money(r['personal_paid'])} | {money(r['advance'])} | {money(r['incremental_public'])} | {r['reason']} |"
        )
    md.extend(
        [
            "",
            "| Success chance | Successful invoice | Unsuccessful invoice | Expected immediate cash | Direct replacement |",
            "|---:|---:|---:|---:|---:|",
        ]
    )
    for r in sensitivities:
        md.append(
            f"| {r['success_percent']}% | {gbp(r['success_invoice'])} | {gbp(r['failure_invoice'])} | {gbp(r['expected_immediate'])} | {gbp(r['direct_invoice'])} |"
        )
    save_comparison(
        root,
        args.output,
        dict(
            events=rows,
            quote_components=priced,
            cash=cash,
            origination=balances,
            service_cost=totals,
            repair_sensitivity=sensitivities,
            benchmark=[benchmark],
        ),
        "\n".join(md) + "\n",
        dict(
            inputs={
                "cases": input_hash,
                "evidence": evidence_hash,
                "rules": rules_hash,
                "households": digest(raw),
            },
            effective_inputs=cfg,
            evidence=evidence,
            units="integer pence unless marked GBP; round half up",
            allocation="Separate counterfactuals. Events ordered by need date then stable ID. Shared shipment charged once per side. Existing award, personal contribution, grant and advance allocated once in component order.",
        ),
    )
