"""Dated synthetic commitments, outlays and collections. Each case is a separate contract."""

from datetime import date

from .baskets import require
from .council_tax import money
from .inputs import fields

# Option, account basis, payer and recipient for the fixture terms.
EVENTS = {
    "commit": ("HOU-04.01", "commitment", "council", "landlord"),
    "expire": ("HOU-04.01", "release", "council", "landlord"),
    "verified-call": ("HOU-04.01", "cash", "council", "landlord"),
    "advance": ("HOU-04.01", "cash", "council", "deposit holder"),
    "repayment": ("HOU-04.01", "cash", "tenant", "council"),
    "moving-grant": ("HOU-04.02", "cash", "council", "tenant"),
    "energy-support": ("ELS-07.01", "cash", "central government", "household"),
    "assessment": ("ELS-07.01", "receivable", "landlord", "central government"),
    "collection": ("ELS-07.03", "cash", "landlord", "central government"),
}


def event_ledger(data):
    fields(data, ("as_of", "terms", "cases"))
    cutoff = date.fromisoformat(data["as_of"])
    rows = []
    for case, events in data["cases"].items():
        exposure = debt = unpaid = 0
        guarantee_open = False
        seen = set()
        last = date.min
        for day, kind, value in events:
            when = date.fromisoformat(day)
            require(last <= when <= cutoff, "event dates outside ordered window")
            require((when, kind) not in seen, "duplicate dated transaction")
            seen.add((when, kind))
            last = when
            money(value)
            source, basis, payer, payee = EVENTS[kind]
            if kind == "commit":
                exposure += value
                guarantee_open = guarantee_open or value > 0
            elif kind == "expire":
                require(value == 0 and guarantee_open, "expiry releases remaining commitment")
                value, exposure = exposure, 0
                guarantee_open = False
            elif kind == "verified-call":
                exposure -= value
            elif kind == "advance":
                debt += value
            elif kind == "repayment":
                debt -= value
            elif kind == "assessment":
                unpaid += value
            elif kind == "collection":
                unpaid -= value
            require(min(exposure, debt, unpaid) >= 0, "payment exceeds outstanding balance")
            rows.append(dict(case_id=case, date=day, mechanism=source, event=kind, basis=basis,
                             payer=payer, payee=payee, amount=value, gross_cash=value if basis == "cash" else 0,
                             guarantee_exposure=exposure, advance_owed=debt, landlord_unpaid=unpaid))
    return rows


def event_summaries(rows):
    """Keep gross flows by purpose. Balances are closing stocks, never summed over dates."""
    summaries = {}
    for r in rows:
        s = summaries.setdefault(r["case_id"], dict(case_id=r["case_id"], guarantee_called=0,
                                 deposit_advanced=0, deposit_repaid=0, moving_grant=0, household_energy_support=0,
                                 landlord_assessed=0, landlord_collected=0))
        field = {"verified-call": "guarantee_called", "advance": "deposit_advanced",
                 "repayment": "deposit_repaid", "moving-grant": "moving_grant",
                 "energy-support": "household_energy_support", "assessment": "landlord_assessed",
                 "collection": "landlord_collected"}.get(r["event"])
        if field:
            s[field] += r["amount"]
        for field in ("guarantee_exposure", "advance_owed", "landlord_unpaid"):
            s[field] = r[field]
        if r["mechanism"].startswith("ELS-07"):
            s.update(retrofit_amount=None, retrofit_reason="ELS-07.02 requires a works specification and funding terms")
    return list(summaries.values())
