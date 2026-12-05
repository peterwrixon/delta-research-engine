"""Bounded mortgage and essential asset applications of the T14 ledger."""

import csv
from collections import defaultdict
from decimal import Decimal
from io import StringIO
from itertools import combinations, groupby

from .assets import rounded
from .bundle import digest, require_checkout
from .lending import Appraisal, Contract, capped, dated, known_sum, money, rate, replay
from .lending_report import period_totals
from .local_comparison import read_input, save_comparison
from .payment_schedule import require
from .report import gbp


ASSET_TABLES = ("events", "origination", "cash", "quote_components", "repair_sensitivity")
RECEIPT_EVENTS = {"collect", "refund", "sale", "settle", "voluntary", "death"}


def event(key, day, kind, **values):
    return dict(id=key, date=day, kind=kind, **values)


def cash(day, payer, payee, purpose, amount, source):
    return dict(date=day, payer=payer, payee=payee, purpose=purpose, amount=amount, source=source)


def asset_inputs(path):
    manifest, _ = read_input(path / "sha256.json")
    tables, inputs = {}, {}
    for name in ASSET_TABLES:
        file = name + ".csv"
        raw = (path / file).read_bytes()
        inputs[file] = digest(raw)
        require(inputs[file] == manifest[file], f"T13 asset hash mismatch: {file}")
        tables[name] = list(csv.DictReader(StringIO(raw.decode())))
    return tables, inputs


def budget_resources(budget, floor, allocation):
    resources, committed = budget["resources"], budget["committed"]
    require(resources is None or type(resources) is int, "resources require signed integer pence")
    money(committed, "other commitments")
    signed = None if resources is None else resources - committed
    headroom = None if signed is None or floor is None else max(0, signed - floor)
    translated = None if signed is None else max(0, signed)
    if allocation is not None:
        require(floor is not None and headroom is not None, "shared budget requires known protected headroom")
        caps = budget["allocations"]
        for cap in caps.values():
            money(cap, "shared resource allocation")
        require(sum(caps.values()) <= headroom, "shared allocations exceed protected headroom")
        headroom = caps[allocation]
        translated = min(translated, floor + headroom)
    return signed, translated, headroom


def household_scenario(application, case):
    return case.get("household_scenario", f"{application}:{case['id']}")


def resource_period(budget):
    require("period_start" in budget and "period_end" in budget,
            "affordability budget requires a dated resource period")
    start, end = dated(budget["period_start"]), dated(budget["period_end"])
    require(start <= end, "reversed household resource period")
    return start, end


def validate_shared_budgets(fixtures, terms):
    budgets = fixtures["budgets"]
    scenarios = defaultdict(lambda: defaultdict(list))
    cross_application_uses = defaultdict(list)
    for application in ("mortgage", "assets"):
        for case in fixtures[application]:
            scenario = household_scenario(application, case)
            sleeve = (application, case["id"])
            contract = terms["contracts"][terms["policies"][case["policy"]]["contract"]]
            for entry in fixtures["repayment"][case["repayment"]]:
                if entry["kind"] in ("assess", "true_up"):
                    key = entry["budget"]
                    floor = contract["assessments"][entry["rule"]]["protected_floor"]
                    scenarios[scenario][key].append((sleeve, entry, floor))
                    cross_application_uses[key].append((application, case.get("household_scenario")))
    for uses in cross_application_uses.values():
        if len({application for application, _ in uses}) > 1:
            require(all(scenario for _, scenario in uses),
                    "cross-application budget reuse requires explicit household scenarios")

    for claims in scenarios.values():
        windows = {key: resource_period(budgets[key]) for key in claims}
        for key, uses in claims.items():
            if len(uses) > 1:
                require(budgets[key].get("allocations") and all(entry.get("allocation") is not None for _, entry, _ in uses),
                        "shared resource period requires one budget with explicit allocations")

        # Only a true-up that credits every overlapping provisional assessment may span two budgets.
        provisional = defaultdict(list)
        for first, second in combinations(claims, 2):
            outer, inner = sorted((first, second), key=lambda key: windows[key][1] - windows[key][0], reverse=True)
            start, end = windows[outer]
            earlier, later = windows[inner]
            if max(start, earlier) > min(end, later):
                continue
            require(start <= earlier <= later <= end and windows[outer] != windows[inner],
                    "overlapping resource periods require one budget")
            replaced_by = {(sleeve, target): entry["id"]
                           for sleeve, entry, _ in claims[outer] if entry["kind"] == "true_up"
                           for target in entry["replaces"]}
            for sleeve, entry, floor in claims[inner]:
                replacement = replaced_by.get((sleeve, entry["id"]))
                require(replacement is not None,
                        "overlapping resource periods require a same-loan true-up crediting provisional assessments")
                provisional[(outer, sleeve, replacement)].append((inner, entry, floor))

        for key, uses in claims.items():
            if len(uses) < 2:
                continue
            for sleeve, entry, floor in uses:
                earlier_claims = provisional.get((key, sleeve, entry["id"]))
                if earlier_claims:
                    reserved = budget_resources(budgets[key], floor, entry.get("allocation"))[2]
                    exposure = known_sum(budget_resources(budgets[inner], earlier_floor, earlier.get("allocation"))[2]
                                         for inner, earlier, earlier_floor in earlier_claims)
                    require(exposure is not None and reserved is not None and exposure <= reserved,
                            "shared true-up allocation must cover the provisional collection headroom")


def repayment_events(specs, budgets, contract, pooling, scenario, used_allocations):
    """Translate dated earnings and externally allocated resources into T14 events."""
    periods = defaultdict(set)
    for spec in specs:
        if spec["kind"] == "income":
            periods[spec["period"]].add(spec["source"])
    adapted, evidence = [], []
    for spec in specs:
        row = dict(spec)
        row["sequence"] = row.get("sequence", 0) + 10
        if row["kind"] == "income":
            row.pop("source")
        if row["kind"] in ("assess", "true_up"):
            budget_id = row.pop("budget")
            allocation = row.pop("allocation", None)
            budget = budgets[budget_id]
            floor = contract.assessments[row["rule"]].protected_floor
            sources = periods[row["id"]]
            require(pooling[row["rule"]] or len(sources) <= 1, "per-source rule requires separate assessment IDs")
            if budget.get("allocations"):
                require(allocation is not None, "shared budget requires an explicit allocation")
            if allocation is not None:
                token = (scenario, budget_id, allocation)
                require(token not in used_allocations, "protected headroom allocation already used")
                used_allocations.add(token)
            signed, row["resources"], headroom = budget_resources(budget, floor, allocation)
            evidence.append(dict(
                assessment=row["id"], date=row["date"], budget=budget_id,
                resource_start=budget["period_start"], resource_end=budget["period_end"],
                pooling=pooling[row["rule"]], earnings_sources=", ".join(sorted(sources)),
                resources_before_other_commitments=budget["resources"], other_committed=budget["committed"],
                signed_resources=signed, resources_to_t14=row["resources"], protected_floor=floor,
                headroom=headroom, allocation=allocation, hardship=row["hardship"],
            ))
        adapted.append(row)
    return adapted, evidence


def mortgage_origination(history, policy, terms):
    """Calculate support and payments against an invented lender schedule."""
    arrears = history["arrears"]
    periods, cash_rows, advances = [], [], []
    public = "mortgage fund"
    schedule = sorted(history["periods"], key=lambda period: dated(period["date"]))
    require(schedule and len({period["date"] for period in schedule}) == len(schedule),
            "lender schedule requires distinct dated periods")
    for index, period in enumerate(schedule):
        day, due, interest, resources = (period[k] for k in ("date", "due", "interest", "resources"))
        require(0 <= interest <= due, "mortgage interest outside contractual payment")
        support = policy["cover"]
        opening_arrears = arrears
        to_arrears = arrears_due = 0
        revised_due = due
        if support == "forbearance":
            revised_due, agreed_instalment = period["forbearance"]
            require(0 <= revised_due <= due, "invalid lender concession")
            arrears_due = None if arrears is None else min(arrears, agreed_instalment)
        affordable = None if resources is None else max(0, resources - terms["mortgage_floor"])
        eligibility = history["eligibility"]
        verified = history["verification"]
        payment = 0
        if support == "smi":
            eligibility = history["smi_eligible"]
        if eligibility is True and verified is True:
            if support == "arrears" and index == 0:
                to_arrears = payment = arrears
            elif support in ("current", "interest") and affordable is not None:
                gap = max(0, due - affordable)
                payment = min(gap, interest) if support == "interest" else gap
            elif support == "smi":
                smi = terms["smi"]
                payment = rounded(Decimal(min(history["smi_principal"], smi["eligible_limit"])) *
                                  rate(smi["annual_support_rate"], 0) / 12)
                require(payment <= due, "frozen SMI witness requires a contractual payment covering the equivalent")
        to_current = payment - to_arrears
        household_due = None if arrears_due is None else revised_due - to_current + arrears_due
        household_paid = None if None in (affordable, household_due) else min(affordable, household_due)
        current_unpaid = None
        if household_paid is not None:
            current_unpaid = max(0, revised_due - to_current - household_paid)
            paid_arrears = max(0, household_paid - (revised_due - to_current))
            arrears = None if arrears is None else arrears - to_arrears - paid_arrears + current_unpaid
        else:
            arrears = None
        if payment:
            cash_rows.append(cash(day, public, "mortgage lender", policy["funding"], payment, "lender schedule"))
            if policy["funding"] == "advance":
                advances.append(event(f"advance-{index}", day, "advance", amount=payment))
        cash_rows.append(cash(day, "household", "mortgage lender", "mortgage instalment", household_paid,
                              "lender schedule and household budget"))
        periods.append(dict(
            date=day, ordinary_due=due, contractual_interest=interest, protected_floor=terms["mortgage_floor"],
            lender_revised_due=revised_due, regular_payment_deferred=due - revised_due, due_towards_arrears=arrears_due,
            arrears_opening=opening_arrears, public_to_arrears=to_arrears, public_to_current=to_current,
            household_due=household_due, household_paid=household_paid, regular_payment_unpaid=current_unpaid,
            arrears_after_period=arrears, signed_resources_before_mortgage=resources,
            resources_after_mortgage=None if household_paid is None else resources - household_paid,
            eligible_in_fixture=eligibility, lender_verification=verified,
        ))
    return periods, cash_rows, advances


def mortgage_sale(sale, contract):
    basis = sale["date"]
    gross, costs, prior = (sale[k] for k in ("proceeds", "costs", "senior_charges"))
    for value in (gross, costs, prior):
        money(value, "sale input", nullable=True)
    paid_costs = capped(gross, costs)
    after_costs = None if None in (gross, paid_costs) else gross - paid_costs
    paid_senior = capped(after_costs, prior)
    equity = None if None in (after_costs, paid_senior) else after_costs - paid_senior
    share = sale["borrower_share_bps"]
    require(share is None or type(share) is int and 0 <= share <= 10000, "invalid borrower equity share")
    confirmed = sale["consent"] == sale["priority"] == "assumed for fixture"
    available = None
    if after_costs == 0:
        available = 0
    elif equity is not None and share is not None and confirmed:
        available = equity * share // 10000
    ledger = event("sale", basis, "sale", sequence=50, proceeds=available, costs=0, prior_charges=0,
                   amount=sale["public_cash_offer"])
    if confirmed and share == 10000 and after_costs != 0:
        ledger.update(proceeds=gross, costs=costs, prior_charges=prior)
    cash_rows = [
        cash(basis, "buyer", "sale solicitor", "sale proceeds", gross, "voluntary sale fixture"),
        cash(basis, "sale solicitor", "sale services", "sale costs", paid_costs, "voluntary sale fixture"),
        cash(basis, "sale solicitor", "senior lenders", "senior settlement", paid_senior, "voluntary sale fixture"),
    ]
    return ledger, cash_rows, dict(
        **sale, sale_costs_paid=paid_costs, senior_paid=paid_senior,
        senior_unpaid=None if None in (prior, paid_senior) else prior - paid_senior,
        free_equity=equity, borrower_equity_available_for_charge=available,
        residual_rule=contract.sale_residual,
    )


def asset_origination(case, asset):
    selected = case["t13"]
    events = [r for r in asset["events"] if r["comparison"] == selected]
    require(events, f"missing T13 case {selected}")
    origination = {r["event"]: r for r in asset["origination"] if r["comparison"] == selected and r["side"] == "scheme"}
    settlements = [r for r in asset["cash"] if r["comparison"] == selected and r["side"] == "scheme"]
    cash_rows, advances = [], []
    for r in settlements:
        purpose = {"advance origination": "advance"}.get(r["purpose"], r["purpose"])
        cash_rows.append(dict(**cash(r["date"], r["payer"], r["payee"], purpose, int(r["amount"]),
                                     f"T13 cash.csv#{selected}/{r['event']}"), t13_event=r["event"],
                              component=r["component"], quote=r["quote"]))
    for row in events:
        orig = origination[row["event"]]
        if orig["advance_originated"] == "":
            require(row["advance"] == "", "T13 missing origination disagrees with event")
            continue
        amount = int(orig["advance_originated"])
        payment = [r for r in cash_rows if r["t13_event"] == row["event"]]
        require(amount == int(row["advance"]) == int(orig["opening_borrower_debt_after_issue"]) - int(orig["debt_before"]),
                "T13 origination does not reconcile")
        require(sum(r["amount"] for r in payment if r["purpose"] == "advance") == amount,
                "T13 supplier advance cash does not match origination")
        require(all(r["date"] == orig["issue_date"] for r in payment if r["purpose"] == "advance"),
                "T13 advance and supplier settlement dates differ")
        require(sum(r["amount"] for r in payment) == int(row["invoice_total"]), "T13 supplier invoice does not reconcile")
        if amount:
            advances.append(event(f"t13-{row['event']}", orig["issue_date"], "advance", amount=amount))
    quotes = [r for r in asset["quote_components"] if r["comparison"] == selected and r["side"] == "scheme"]
    return events, list(origination.values()), quotes, cash_rows, advances


def loan_cash(ledger, public):
    output = []
    for row in ledger:
        if row["kind"] not in RECEIPT_EVENTS:
            continue
        payer = {"sale": "sale solicitor", "death": "estate"}.get(row["kind"], "household")
        kind = row["kind"]
        if kind == "refund":
            amount = row["refunds"]
            payer, payee = public, "household"
        else:
            amount, payee = row["gross_receipts"], public
        output.append(cash(row["date"], payer, payee, kind, amount, f"T14 event {row['event_id']}"))
    return output


def summarize_cash(cash_rows, ledger, public, appraisal, observation, origination_unknown=False):
    for row in cash_rows:
        day = row["date"]
        row["date"] = dated(day) if isinstance(day, str) else day
        require(row["date"] <= observation, "cash occurs after common observation date")
        row["pv_amount"] = appraisal.pv(row["amount"], row["date"])
    out = [r for r in cash_rows if r["payer"] == public and r["purpose"] != "refund"]
    receipts = [r for r in cash_rows if r["payee"] == public]
    refunds = [r for r in cash_rows if r["payer"] == public and r["purpose"] == "refund"]
    advance = sum(r["amount"] for r in out if r["purpose"] == "advance")
    grant = sum(r["amount"] for r in out if r["purpose"] == "grant")
    ledger_advances = known_sum(r["advance"] for r in ledger)
    if ledger_advances is not None:
        require(ledger_advances == advance, "advance cash and contractual origination differ")
    cash_net = known_sum([r["amount"] for r in receipts] +
                         [None if r["amount"] is None else -r["amount"] for r in refunds])
    recovered = None if origination_unknown else known_sum(r["net_receipts"] for r in ledger)
    if recovered is not None:
        require(recovered == cash_net, "application cash receipts and ledger disagree")
    balance = None if origination_unknown else ledger[-1]["closing_balance"] if ledger else 0
    return dict(
        known_public_advance=advance, known_public_grant=grant,
        known_public_out=sum(r["amount"] for r in out), gross_public_out=None if origination_unknown else advance + grant,
        net_public_receipts=recovered,
        net_public_cash=None if origination_unknown or recovered is None else recovered - advance - grant,
        closing_debt=balance, remission=None if origination_unknown else known_sum(r["remission"] for r in ledger),
        pv_known_public_out=sum(r["pv_amount"] for r in out),
        pv_net_receipts=None if recovered is None else (
            sum(r["pv_amount"] for r in receipts) - sum(r["pv_amount"] for r in refunds)
        ),
        cash_or_balance_unresolved=recovered is None or balance is None,
    )


def attach(tables, name, case_id, rows):
    tables[name].extend(dict(case=case_id, **row) for row in rows)


def run_cases(name, terms, fixtures, asset, appraisal, observation, used_allocations):
    tables = defaultdict(list)
    for case in fixtures[name]:
        public = "mortgage fund" if name == "mortgage" else "asset fund"
        policy = terms["policies"][case["policy"]]
        contract = Contract.read(terms["contracts"][policy["contract"]])
        scenario = household_scenario(name, case)
        repayment, affordability = repayment_events(
            fixtures["repayment"][case["repayment"]], fixtures["budgets"], contract, terms["pool_income"],
            scenario, used_allocations,
        )
        extra = {}
        sales = None
        unresolved_origination = False
        if name == "mortgage":
            history = fixtures["mortgage_histories"][case["history"]]
            periods, cash_rows, advances = mortgage_origination(history, policy, terms)
            attach(tables, "mortgage_periods", case["id"], periods)
            extra = dict(
                lender_period_receipts=known_sum(r["amount"] for r in cash_rows),
                remaining_regular_due=periods[-1]["regular_payment_unpaid"],
                remaining_arrears_at_last_period=periods[-1]["arrears_after_period"],
                household_resources_after_last_mortgage=periods[-1]["resources_after_mortgage"],
                last_lender_period=periods[-1]["date"], sub_options=case["sub_options"],
                housing_aim=case["housing_aim"],
                guarantee=case.get("guarantee"),
            )
            if "sale" in case:
                sale, transfers, sales = mortgage_sale(fixtures["sales"][case["sale"]], contract)
                repayment.append(sale)
                cash_rows.extend(transfers)
        else:
            events, orig, quotes, cash_rows, advances = asset_origination(case, asset)
            attach(tables, "t13_events", case["id"], events)
            attach(tables, "t13_origination", case["id"], orig)
            attach(tables, "t13_quote_components", case["id"], quotes)
            unresolved_origination = any(row["advance"] == "" for row in events)
            extra = dict(need=", ".join(sorted({r["need"] for r in events})),
                         restored=", ".join(f"{r['item']} {r['restored'] or 'unknown'}" for r in events),
                         supplier_and_delivery_cash=None if unresolved_origination else sum(r["amount"] for r in cash_rows),
                         household_contribution=None if unresolved_origination else
                         sum(r["amount"] for r in cash_rows if r["purpose"] == "household contribution"),
                         existing_provision=None if unresolved_origination else
                         sum(int(r["prior_applied"]) for r in events),
                         t13_comparison=case["t13"])
        events = advances + repayment
        last_event = max((dated(row["date"]) for row in events), default=None)
        require(last_event is None or last_event <= observation, "loan event after common observation date")
        coverage = case.get("balance_observed_through")
        observed_through = dated(coverage) if coverage is not None else None
        if observed_through is not None:
            require(observed_through <= observation, "loan coverage date is after the common observation date")
            require(last_event is None or last_event <= observed_through, "loan history extends beyond its coverage date")
        ledger = replay(contract, events, appraisal) if events and not unresolved_origination else []
        if sales:
            row = next(row for row in ledger if row["event_id"] == "sale")
            sale_debt, applied = row["closing_balance"], row["gross_receipts"]
            free = sales["free_equity"]
            share = sales["borrower_equity_available_for_charge"]
            owners_equity = None if free is None or applied is None else free - applied
            borrower_equity = None if share is None or applied is None else share - applied
            co_owner_equity = None if share is None else free - share
            attach(tables, "sales", case["id"], [dict(
                **sales, public_recovery_cap=row["collectible"], public_recovery=applied, debt_after_sale=sale_debt,
                equity_retained_by_owners=owners_equity, borrower_retained=borrower_equity,
                co_owners_retained=co_owner_equity,
            )])
            if share is None:
                distributions = [("property owners", owners_equity)]
            else:
                distributions = [("household", borrower_equity), ("co-owners", co_owner_equity)]
            cash_rows.extend(cash(sales["date"], "sale solicitor", owner, "residual equity", amount,
                                  "voluntary sale fixture") for owner, amount in distributions)
        cash_rows.extend(loan_cash(ledger, public))
        totals = summarize_cash(cash_rows, ledger, public, appraisal, observation, unresolved_origination)
        last_known = next((row for row in reversed(ledger) if row["closing_balance"] is not None), None)
        totals.update(
            last_observed_debt=last_known["closing_balance"] if last_known else None,
            last_observed_debt_date=last_known["date"] if last_known else None,
        )
        if not events and not unresolved_origination and observed_through is not None:
            totals.update(last_observed_debt=0, last_observed_debt_date=observed_through)
        if observed_through != observation:
            totals.update(net_public_receipts=None, net_public_cash=None, pv_net_receipts=None,
                          closing_debt=None, remission=None, cash_or_balance_unresolved=True)
        initial = [r for r in cash_rows if r["purpose"] not in RECEIPT_EVENTS]
        payees = ", ".join(sorted({r["payee"] for r in initial if r["payer"] == public}))
        earliest = min((r["date"] for r in initial), default=None)
        latest = max((r["date"] for r in cash_rows), default=None)
        last_affordability = affordability[-1] if affordability else {}
        attach(tables, "cases", case["id"], [dict(
            comparison=case["label"], comparator=case["comparator"], source=case["source"],
            first_cash_date=earliest, last_cash_date=latest, public_payer=public, support_payees=payees,
            latest_assessment_resources=last_affordability.get("signed_resources"),
            latest_assessment_headroom=last_affordability.get("headroom"),
            rule_vintage=policy["vintage"], household_scenario=scenario,
            observation_date=observation, observed_through=observed_through,
            withhold=case["withhold"],
            **totals, **extra,
        )])
        attach(tables, "loan_events", case["id"], ledger)
        for year, rows in groupby(ledger, key=lambda row: row["date"].year):
            attach(tables, "loan_periods", case["id"], [dict(year=year, **period_totals(list(rows)))])
        attach(tables, "affordability", case["id"], affordability)
        attach(tables, "cash", case["id"], sorted(cash_rows, key=lambda row: row["date"]))
    if name == "assets":
        tables["repair_sensitivity"] = asset["repair_sensitivity"]
    return tables


def report(name, tables, appraisal):
    rows = tables["cases"]
    lines = [
        "# PUB-005 mortgage arrears" if name == "mortgage" else "# PUB-004 essential household assets",
        "",
        "Invented cases under dated assumptions. Amounts in GBP. Actual cash here means cash posted in a fixture.",
        f"Closing public loan debt observed on {rows[0]['observation_date']}. Appraisal PV uses the nominal annual "
        f"rate {appraisal.discount_rate} from {appraisal.base}, ACT/365.",
        "",
        "| Case and comparator | Cash dates / support payee | Household resources | Advance / grant | Net public receipts | Closing public debt | Evidence and open issues |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for row in rows:
        amounts = (row[k] for k in ("known_public_advance", "known_public_grant", "net_public_receipts", "closing_debt"))
        amounts = ["open" if value is None or
                   (row["gross_public_out"] is None and index < 2) else gbp(value)
                   for index, value in enumerate(amounts)]
        if row["closing_debt"] is None and row["last_observed_debt"] is not None:
            amounts[-1] = f"open (last £{gbp(row['last_observed_debt'])} on {row['last_observed_debt_date']})"
        dates = row["first_cash_date"]
        span = (f"{dates} to {row['last_cash_date']}" if dates and dates != row["last_cash_date"]
                else str(dates or "open"))
        household = row.get("household_resources_after_last_mortgage")
        resource = "open" if household is None else f"£{gbp(household)} after last mortgage payment"
        if name == "assets" and row["household_contribution"] is not None:
            resource = f"£{gbp(row['household_contribution'])} contribution"
        headroom = row["latest_assessment_headroom"]
        if headroom is not None:
            resource += f", £{gbp(headroom)} assessment headroom"
        label = f"{row['comparison']} vs {row['comparator']}"
        payee = row["support_payees"]
        route = f"{row['public_payer']} → {payee}" if payee else "no recorded scheme payment"
        lines.append("| " + " | ".join([
            label, f"{span}, {route}", resource, f"{amounts[0]} / {amounts[1]}", *amounts[2:],
            f"{row['source']} ({row['rule_vintage']}). {row['withhold']}",
        ]) + " |")
    if name == "assets":
        repair = next(row for row in tables["repair_sensitivity"] if row["success_percent"] == "40")
        lines.extend(["", f"HH-03 expected immediate repair-route cash at 40% success is "
                           f"£{gbp(int(repair['expected_immediate']))}, versus £{gbp(int(repair['direct_invoice']))} "
                           "for direct replacement. Expected cash is a sensitivity. The dated success and failure "
                           "transactions are separate cases."])
    return "\n".join(lines) + "\n"


def run_applications(args, root):
    require_checkout(root)
    terms, terms_hash = read_input(args.terms)
    fixtures, cases_hash = read_input(args.cases)
    asset, asset_hashes = asset_inputs(args.assets)
    appraisal = Appraisal(dated(terms["valuation_date"]), rate(terms["nominal_annual_discount"], 0))
    observation = dated(terms["observation_date"])
    validate_shared_budgets(fixtures, terms)
    used_allocations = set()
    results = {name: run_cases(name, terms, fixtures, asset, appraisal, observation, used_allocations)
               for name in ("mortgage", "assets")}
    for name, tables in results.items():
        save_comparison(root, args.output / name, tables, report(name, tables, appraisal), dict(
            inputs=dict(terms=terms_hash, cases=cases_hash, t13_asset_payloads=asset_hashes),
            effective_inputs=dict(terms=terms, cases=fixtures), status="illustrative unweighted cases",
            unit="integer nominal GBP pence; discounted columns in valuation-date GBP",
            frozen_pass3_sha256="2afb45aee6c218210db7f19a0837ff805901b31ff097d2058a379288d36c2fb3",
        ))
