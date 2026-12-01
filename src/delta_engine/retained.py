"""Dated retained provision. All amounts are pence for one assessment period."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Joint:
    partner_age: int
    claimant_net: int
    partner_net: int


@dataclass(frozen=True)
class Capital:
    ordinary: int


@dataclass(frozen=True)
class Maintenance:
    monthly: int
    received: int
    received_on: date


@dataclass(frozen=True)
class Cap:
    residence: str
    grace: str
    other_exemptions: str


@dataclass(frozen=True)
class Trade:
    receipts: int
    expenses: int
    hours: int
    startup: bool


@dataclass(frozen=True)
class Pay:
    reference: str
    net: int
    received: date
    reported_to_dwp: date


@dataclass(frozen=True)
class Payroll:
    payments: tuple[Pay, ...]


@dataclass(frozen=True)
class Provision:
    match: str
    facts: Joint | Capital | Maintenance | Cap | Trade | Payroll


@dataclass(frozen=True)
class ProvisionRules:
    start: date
    end: date
    payroll_period: tuple[date, date]
    minimum_payable: int
    joint_standard: int
    disregard: int
    capital_limit: int
    band_width: int
    tariff: int
    hourly_rate: int
    annual_caps: dict[str, int]


@dataclass(frozen=True)
class Cash:
    item: str
    payer: str
    payee: str
    amount_pence: int


@dataclass(frozen=True)
class Assessment:
    earnings: int = 0
    unearned: int = 0
    bands: int | None = None
    tariff: int = 0
    capital_eligible: bool = True
    floor: int | None = None
    cap_limit: int | None = None
    cap_exempt: bool = False
    cap_unknown: str = ""
    cash: tuple[Cash, ...] = ()

    def apply_cap(self, before):
        if self.cap_limit is None or before <= self.cap_limit or self.cap_exempt:
            return 0
        if self.cap_unknown:
            return None
        return before - self.cap_limit

    @property
    def other_cash(self):
        return sum(-c.amount_pence if c.payer == "claimant" else c.amount_pence for c in self.cash)


# Dated statutory sources and their hashes accompany the trace for each AP.
LOCATORS = {
    Joint: ("22(1)(b), (2); 24(1); 36(1) joint allowance and ordinary child rows",),
    Capital: ("18(1)(a); 46(1); 48; 66(1); 72(1)-(3)", "ACT section 5(1)(a)"),
    Maintenance: ("22(1)(a); 66(1)(d); 73(1)",),
    Cap: ("Schedule 4 paragraph 36(1)-(3); 79(1)-(2); 80(1)-(2); 80A(1)-(3); 81(1)-(3); 82(1)(b), (2)-(3); 83",),
    Trade: ("54(1); 57(2) steps 1-5; 58(1); 62(1)-(2),(4)-(5); 63; 64; 90(2)(b); 6(1A)(a)",
            "NMW regulation 4"),
    Payroll: ("54(1); 55(1),(5); 61(2)-(7)",),
}


def assess(h, rules):
    f = h.provision.facts
    period = (h.ap_start, h.ap_end)
    if period != (rules.start, rules.end) and not (isinstance(f, Payroll) and period == rules.payroll_period):
        raise ValueError("retained provisions cover October 2026, with November 2026 for payroll only")
    if isinstance(f, Joint):
        return Assessment(f.claimant_net + f.partner_net, cash=(
            Cash("net employed pay", "claimant employer", "claimant", f.claimant_net),
            Cash("net employed pay", "partner employer", "partner", f.partner_net)))
    if isinstance(f, Capital):
        if f.ordinary > rules.capital_limit:
            return Assessment(capital_eligible=False)
        excess = max(0, f.ordinary - rules.disregard)
        bands = (excess + rules.band_width - 1) // rules.band_width
        return Assessment(bands=bands, tariff=bands * rules.tariff)
    if isinstance(f, Maintenance):
        return Assessment(unearned=f.monthly, cash=(
            Cash("monthly spousal maintenance received", "former spouse", "claimant", f.received),))
    if isinstance(f, Cap):
        annual = rules.annual_caps[f.residence]
        unknown = []
        if f.grace == "unknown":
            unknown.append("regulation 82 grace period unresolved")
        if f.other_exemptions == "unknown":
            unknown.append("regulation 83 exemption status unresolved")
        return Assessment(cap_limit=(annual + 6) // 12, cap_exempt=f.grace == "established",
                          cap_unknown=", ".join(unknown))
    if isinstance(f, Trade):
        # Reg 6(1A)(a) discards fractional pounds from the reg 90 threshold.
        threshold = (rules.hourly_rate * f.hours * 52 // 1200) * 100
        floor = None if f.startup else threshold
        profit = f.receipts - f.expenses
        return Assessment(max(profit, floor or 0), floor=floor, cash=(
            Cash("trade receipts", "customers", "claimant", f.receipts),
            Cash("permitted business expense paid", "claimant", "supplier", f.expenses)))
    if isinstance(f, Payroll):
        assessed = sum(p.net for p in f.payments if h.ap_start <= p.reported_to_dwp <= h.ap_end)
        cash = tuple(Cash("net pay " + p.reference, "employer", "claimant", p.net)
                     for p in f.payments if h.ap_start <= p.received <= h.ap_end)
        return Assessment(assessed, cash=cash)
    raise ValueError("unsupported retained provision")
