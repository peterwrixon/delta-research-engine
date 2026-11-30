"""Audit actual cash rows against settlement instructions and project them onto common dates."""

from collections import Counter, defaultdict
from datetime import date, timedelta

from .inputs import pence
from .report import gbp

GROUP = ("case_id", "unit_id", "ap_start", "ap_end", "scenario", "side")


def key(row):
    return tuple(row[k] for k in GROUP)


def signed(value):
    return -pence(value[1:]) if value.startswith("-") else pence(value)


def reconcile(awards, actual):
    expected = {e["event_id"]: e for a in awards for e in a.events}
    if len(expected) != sum(len(a.events) for a in awards):
        raise ValueError("duplicate settlement instruction")
    errors = []
    seen = set()
    totals = defaultdict(Counter)
    for row in actual:
        eid = row["event_id"]
        if eid in seen:
            errors.append(f"duplicate event {eid}")
        seen.add(eid)
        if eid not in expected:
            errors.append(f"unexpected event {eid}")
        elif row != expected[eid]:
            errors.append(
                f"changed event {eid}: "
                + ", ".join(
                    k for k in sorted(set(row) | set(expected[eid])) if row.get(k) != expected[eid].get(k)
                )
            )
        if row["kind"] == "transfer":
            totals[key(row)][row["payer"]] += signed(row["amount_gbp"])
    errors.extend("missing event " + eid for eid in sorted(expected.keys() - seen))
    for a in awards:
        k = key(a.events[0])
        payer_totals = totals.pop(k, Counter())
        # Even if protection is unknown, the known transfers must reconcile.
        expected_totals = Counter({"DWP": a.ordinary + a.grant + (a.protection or 0)})
        if a.bill is not None:
            provider_credit = sum(
                pence(e["amount_gbp"]) for e in a.events if e["purpose"] == "provider UC credit"
            )
            expected_totals["claimant"] = a.bill - provider_credit
        for payer in sorted(payer_totals.keys() | expected_totals.keys()):
            obs, want = payer_totals[payer], expected_totals[payer]
            if obs != want:
                errors.append(
                    f"{'/'.join(k)} {payer} transfer total: {gbp(obs)} ledger, {gbp(want)} scheduled"
                )
    if totals:
        errors.append(f"unexpected payment groups: {list(totals)}")
    if errors:
        raise ValueError("; ".join(errors))


def money(value):
    return None if value is None else gbp(value)


def scope(award):
    return {k: award.events[0][k] for k in GROUP}


def flows(rows):
    transfers = [e for e in rows if e["kind"] == "transfer"]
    paid = Counter()
    received = Counter()
    for e in transfers:
        n = pence(e["amount_gbp"])
        paid[e["payer"]] += n
        received[e["payee"]] += n
    return paid, received


def balances(rows, initial):
    result = initial.copy()
    for e in rows:
        book = e["balance"]
        if book:
            opening, closing = pence(e["opening_gbp"]), pence(e["closing_gbp"])
            change = pence(e["amount_gbp"]) * (1 if e["kind"] == "liability" else -1)
            if result[book] != opening or opening + change != closing:
                raise ValueError(f"{e['event_id']}: {book} balance does not close")
            result[book] = closing
    return result


def period_rows(awards, ledger):
    periods = []
    for a in awards:
        rows = ledger[key(a.events[0])]
        paid, received = flows(rows)
        third_party = paid["DWP"] - received["claimant"]
        book_events = [e for e in rows if e["balance"]]
        periods.append(
            dict(
                **scope(a),
                payment_date=str(a.period.payment),
                ordinary_uc_gbp=gbp(a.ordinary),
                reference_award_gbp=money(a.reference),
                protection_remaining_gbp=money(a.remaining),
                protection_paid_gbp=money(a.protection),
                grant_gbp=gbp(a.grant),
                known_dwp_gbp=gbp(paid["DWP"]),
                entitlement_including_protection_gbp=money(
                    None if a.unresolved else a.ordinary + a.protection
                ),
                dwp_total_gbp=money(None if a.unresolved else paid["DWP"]),
                claimant_cash_gbp=money(None if a.unresolved else received["claimant"]),
                dwp_to_third_party_gbp=gbp(third_party),
                claimant_paid_gbp=gbp(paid["claimant"]),
                balance=book_events[0]["balance"] if book_events else "",
                opening_gbp=book_events[0]["opening_gbp"] if book_events else "",
                closing_gbp=book_events[-1]["closing_gbp"] if book_events else "",
                decision=a.decision,
                unresolved=a.unresolved,
                childcare_bill_gbp=money(a.bill),
                childcare_element_gbp=money(a.childcare_element),
                payable_uc_without_childcare_gbp=money(a.without_childcare),
                bill_less_payable_uc_increase_gbp=money(
                    None if a.bill is None else a.bill - (a.ordinary - a.without_childcare)
                ),
            )
        )
    comparator = {(r["unit_id"], r["ap_start"]): r for r in periods if r["side"] == "current"}
    for r in periods:
        base = comparator[r["unit_id"], r["ap_start"]]
        cash = r["claimant_cash_gbp"]
        r["delta_claimant_cash_for_ap_gbp"] = money(
            None if cash is None else signed(cash) - signed(base["claimant_cash_gbp"])
        )
    return periods


def cutoff_rows(awards, ledger, events, f):
    cutoffs = []
    for unit in sorted({a.unit for a in awards}):
        unit_awards = [a for a in awards if a.unit == unit]
        dates = {a.period.end for a in unit_awards} | {
            a.period.payment - timedelta(days=1) for a in unit_awards
        }
        dates.update(date.fromisoformat(e["cash_date"]) for e in events if e["unit_id"] == unit)
        initial = {}
        if "opening_debt_gbp" in f:
            initial["debt"] = pence(f["opening_debt_gbp"])
        if "invoice_date" in f:
            initial["invoice"] = 0
        for cutoff in sorted(dates):
            row = dict(
                case_id=f["case_id"], unit_id=unit, scenario=unit_awards[0].scenario, cutoff=str(cutoff)
            )
            for side in ("current", "scenario"):
                group = [a for a in unit_awards if a.side == side]
                rows = [e for a in group for e in ledger[key(a.events[0])] if e["cash_date"] <= str(cutoff)]
                rows.sort(key=lambda e: e["cash_date"])
                paid, received = flows(rows)
                books = balances(rows, initial)
                earned = sum(a.ordinary for a in group if a.period.end <= cutoff)
                unknown = next(
                    (a.unresolved for a in group if a.period.payment <= cutoff and a.unresolved), ""
                )
                accrued = [a.protection for a in group if a.period.end <= cutoff]
                entitlement = None if None in accrued else earned + sum(accrued)
                cash = received["claimant"]
                amounts = dict(
                    ordinary_earned=earned,
                    entitlement_including_protection=entitlement,
                    known_dwp=paid["DWP"],
                    dwp_total=None if unknown else paid["DWP"],
                    claimant_cash=None if unknown else cash,
                    claimant_outflow=paid["claimant"],
                    net_claimant_cash=None if unknown else cash - paid["claimant"],
                    dwp_third_party=paid["DWP"] - cash,
                    debt=books.get("debt"),
                    unpaid_invoice=books.get("invoice"),
                )
                for k, v in amounts.items():
                    row[f"{side}_{k}_gbp"] = money(v)
                row[side + "_unresolved"] = next(
                    (a.unresolved for a in group if a.period.end <= cutoff and a.unresolved), ""
                )
            for k in ("claimant_cash", "net_claimant_cash", "dwp_total"):
                left, right = (row[f"{s}_{k}_gbp"] for s in ("current", "scenario"))
                row[f"delta_{k}_gbp"] = money(
                    None if left is None or right is None else signed(right) - signed(left)
                )
            cutoffs.append(row)
    return cutoffs


def reports(awards, events, facts):
    reconcile(awards, events)
    ledger = defaultdict(list)
    for event in events:
        ledger[key(event)].append(event)
    return period_rows(awards, ledger), cutoff_rows(awards, ledger, events, facts)


def comparison(case, config, periods, cutoffs, coverage):
    lines = [
        f"# {case} · {config['id']}",
        "",
        coverage,
        "",
        "Amounts are GBP. The payment date below is the ordinary settlement date. Receipts in this table cover the entire AP, including separate instalments. Dates and settlement rules are illustrative.",
        "",
        "| Unit | AP start | Side | Payment date | Ordinary UC | Protection | Claimant receipt | AP cash delta | DWP to third party | DWP total | Decision |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in periods:
        cols = [
            "unit_id",
            "ap_start",
            "side",
            "payment_date",
            "ordinary_uc_gbp",
            "protection_paid_gbp",
            "claimant_cash_gbp",
            "delta_claimant_cash_for_ap_gbp",
            "dwp_to_third_party_gbp",
            "dwp_total_gbp",
            "decision",
        ]
        lines.append("| " + " | ".join(str(r[c] if r[c] is not None else "unresolved") for c in cols) + " |")
    if case == "P2-C08":
        lines += [
            "",
            "### Protection by assessment period",
            "",
            "Remaining is the recurring monthly protection rate after the AP event.",
            "",
            "| Unit | AP start | Old reference | Ordinary reform award | Remaining | Paid |",
            "|---|---|---:|---:|---:|---:|",
        ]
        for r in periods:
            if r["side"] == "scenario":
                lines.append(
                    "| "
                    + " | ".join(
                        str(r[k] if r[k] is not None else "—")
                        for k in (
                            "unit_id",
                            "ap_start",
                            "reference_award_gbp",
                            "ordinary_uc_gbp",
                            "protection_remaining_gbp",
                            "protection_paid_gbp",
                        )
                    )
                    + " |"
                )
    lines += [
        "",
        "Cumulative through end of day. Cash delta includes parent invoice payments. Balance is outstanding debt or childcare liability.",
        "",
        "| Unit | Cutoff | Comparator cash after costs | Scenario cash after costs | Cash delta | Comparator / scenario balance | Comparator / scenario DWP |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in cutoffs:

        def pair(k):
            return " / ".join(r[f"{s}_{k}_gbp"] or "—" for s in ("current", "scenario"))

        book = "debt" if case == "P2-C01" else "unpaid_invoice"
        lines.append(
            "| "
            + " | ".join(
                (
                    r["unit_id"],
                    r["cutoff"],
                    r["current_net_claimant_cash_gbp"] or "unresolved",
                    r["scenario_net_claimant_cash_gbp"] or "unresolved",
                    r["delta_net_claimant_cash_gbp"] or "unresolved",
                    pair(book),
                    pair("dwp_total"),
                )
            )
            + " |"
        )
    return "\n".join(lines) + "\n"
