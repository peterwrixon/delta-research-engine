"""Synthetic dated settlement instructions. All amounts are integer pence."""

from calendar import monthrange
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from .inputs import evidence_source, fields, label, pence, read_policy
from .model import calculate
from .report import gbp


def require(condition, message):
    if not condition:
        raise ValueError(message)


def day(value):
    require(type(value) is date, f"expected a TOML date, got {value!r}")
    return value


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    payment: date

    def __post_init__(self):
        for value in (self.start, self.end, self.payment):
            day(value)
        require(
            self.start.day == 1
            and self.end == self.start.replace(day=monthrange(self.start.year, self.start.month)[1]),
            "requires full monthly AP",
        )
        require(self.payment >= self.end, "ordinary payment precedes end of AP")


def periods(rows, extra=()):
    require(isinstance(rows, list) and rows, "expected at least one period")
    result = []
    for row in rows:
        fields(row, ("ap_start", "ap_end", "payment_date", *extra))
        p = Period(row["ap_start"], row["ap_end"], row["payment_date"])
        if result:
            require(
                p.start == result[-1].end + timedelta(days=1) and p.payment > result[-1].payment,
                "requires consecutive APs and increasing payment dates",
            )
        result.append(p)
    return result


@dataclass
class AwardPeriod:
    case: str
    unit: str
    scenario: str
    side: str
    period: Period
    ordinary: int
    grant: int = 0
    protection: int | None = 0
    reference: int | None = None
    remaining: int | None = None
    decision: str = ""
    unresolved: str = ""
    without_childcare: int | None = None
    childcare_element: int | None = None
    bill: int | None = None
    events: list = field(default_factory=list)

    def event(
        self, purpose, when, payer, payee, amount, *, book="", opening=None, closing=None, kind="transfer"
    ):
        self.events.append(
            dict(
                event_id="/".join(
                    [self.case, self.unit, self.period.start.isoformat(), self.scenario, self.side, purpose]
                ),
                case_id=self.case,
                unit_id=self.unit,
                scenario=self.scenario,
                side=self.side,
                ap_start=str(self.period.start),
                ap_end=str(self.period.end),
                cash_date=str(when),
                kind=kind,
                payer=payer,
                payee=payee,
                purpose=purpose,
                amount_gbp=gbp(amount),
                balance=book,
                opening_gbp="" if opening is None else gbp(opening),
                closing_gbp="" if closing is None else gbp(closing),
            )
        )


def counterparty(s):
    name = label(s, "counterparty")
    require(name not in ("DWP", "claimant"), "requires a distinct external counterparty")
    return name


def debt(f, config, base, rules, side, mode):
    fields(
        f,
        (
            "case_id",
            "source",
            "base_case",
            "route",
            "creditor",
            "opening_debt_gbp",
            "collection_due_gbp",
            "periods",
        ),
    )
    require(
        f["route"] == "external_creditor",
        "only one external creditor is supported; DWP advance recovery and priority rules are unresolved",
    )
    creditor = counterparty(f["creditor"])
    balance = pence(f["opening_debt_gbp"])
    due = pence(f["collection_due_gbp"])
    schedule = periods(f["periods"])
    require(len(schedule) == 2, "P2-C01 needs two scheduled payments")
    result = []
    for index, p in enumerate(schedule):
        h = replace(base.household, ap_start=p.start, ap_end=p.end)
        ordinary = calculate(h, rules).payable_uc
        a = AwardPeriod(f["case_id"], base.unit_id, config["id"], side, p, ordinary)
        paid = min(due, balance, ordinary) if index == int(mode == "pause") else 0
        a.event(
            "creditor collection",
            p.payment,
            "DWP",
            creditor,
            paid,
            book="debt",
            opening=balance,
            closing=balance - paid,
        )
        a.event("ordinary claimant UC", p.payment, "DWP", "claimant", ordinary - paid)
        balance -= paid
        result.append(a)
    return result


def childcare(f, config, base, rules, side, mode):
    fields(f, ("case_id", "source", "base_case", "invoice_date", "payment_date", "provider"))
    h = base.household
    care = h.childcare
    require(care is not None, "C03 requires established qualifying childcare")
    provider = counterparty(f["provider"])
    p = Period(h.ap_start, h.ap_end, day(f["payment_date"]))
    invoice = day(f["invoice_date"])
    require(p.start <= invoice <= care.paid_on <= p.payment, "invoice must exist before parent payment")
    award = calculate(h, rules)
    ordinary = award.payable_uc
    a = AwardPeriod(
        f["case_id"],
        base.unit_id,
        config["id"],
        side,
        p,
        ordinary,
        without_childcare=calculate(replace(h, childcare=None), rules).payable_uc,
        childcare_element=award.childcare_element,
        bill=care.paid,
    )
    portion = 0
    if mode in ("early", "provider"):
        portion = (
            pence(config["portion_gbp"])
            if "portion_gbp" in config
            else min(ordinary, award.childcare_element)
        )
        require(
            portion <= min(award.childcare_element, ordinary),
            "portion exceeds payable childcare or available award",
        )
    a.event(
        "invoice issued",
        invoice,
        provider,
        "claimant",
        care.paid,
        book="invoice",
        opening=0,
        closing=care.paid,
        kind="liability",
    )
    if mode == "provider":
        require(
            config["eligibility"] == "invoice_credit_qualifies",
            "provider routing requires explicit invoice-credit eligibility",
        )
        parent_day = day(config["parent_settlement_date"])
        require(parent_day >= p.payment, "parent settlement precedes provider credit")
        a.event(
            "provider UC credit",
            p.payment,
            "DWP",
            provider,
            portion,
            book="invoice",
            opening=care.paid,
            closing=care.paid - portion,
        )
        parent_due = care.paid - portion
    else:
        parent_day = care.paid_on
        parent_due = care.paid
    a.event(
        "parent invoice payment",
        parent_day,
        "claimant",
        provider,
        parent_due,
        book="invoice",
        opening=parent_due,
        closing=0,
    )
    if mode == "early":
        early = day(config["early_date"])
        require(
            care.paid_on <= early <= p.payment,
            "early instalment must follow eligible cost and precede or coincide with ordinary payment",
        )
        a.event("early UC instalment", early, "DWP", "claimant", portion)
    if mode == "grant":
        require(config["retention"] == "full", "only explicit full grant retention is supported")
        a.grant = pence(config["grant_gbp"])
        a.event("additional grant", p.payment, "DWP", "claimant", a.grant)
    a.event("ordinary claimant UC", p.payment, "DWP", "claimant", ordinary - portion)
    return [a]


def transition(f, config, side, mode):
    fields(f, ("case_id", "source", "existing_unit", "new_unit", "old_reference_gbp", "periods"))
    old = pence(f["old_reference_gbp"])
    existing = label(f["existing_unit"], "existing unit")
    new = label(f["new_unit"], "new unit")
    require(new != existing, "matched units require distinct IDs")
    schedule = periods(f["periods"], ("ordinary_gbp", "circumstances_change"))
    expiry = day(config["expiry_ap_start"]) if mode == "expiry" else None
    require(not expiry or expiry.day == 1, "expiry must be an explicit AP start")
    on_change = config.get("on_change")
    require(
        mode == "identity" or on_change in ("continue", "end", "unknown"),
        "unknown on_change value; specify unknown for an unresolved rule",
    )
    result = []
    for unit in (existing, new):
        previous = None
        remaining = 0
        for p, row in zip(schedule, f["periods"], strict=True):
            ordinary = pence(row["ordinary_gbp"])
            changed = row["circumstances_change"]
            require(type(changed) is bool, "circumstances_change must be boolean")
            decision = (
                "no protection in comparator"
                if mode == "identity"
                else "new claimant outside protected cohort"
            )
            if unit == existing and mode != "identity":
                if previous is None:
                    remaining = max(0, old - ordinary)
                    decision = "initial reference less ordinary award (floor zero)"
                else:
                    decision = "carry forward; no reinstatement"
                if (expiry and p.start >= expiry) or (changed and on_change == "end"):
                    remaining = 0
                    decision = "expired" if expiry and p.start >= expiry else "terminated on change"
                elif changed and on_change == "unknown" and remaining != 0:
                    remaining = None
                    decision = "unknown protection treatment on change of circumstances"
                elif mode == "erosion" and previous is not None and remaining is not None:
                    remaining = max(0, remaining - max(0, ordinary - previous))
                    decision = "erode by positive ordinary increase; no reinstatement"
                if changed and on_change == "continue":
                    decision += "; change permits continuation"
            a = AwardPeriod(
                f["case_id"],
                unit,
                config["id"],
                side,
                p,
                ordinary,
                protection=remaining,
                reference=old if unit == existing else None,
                remaining=remaining,
                decision=decision,
            )
            a.event("ordinary claimant UC", p.payment, "DWP", "claimant", ordinary)
            if remaining is None:
                a.unresolved = "unknown protection treatment on change of circumstances"
            elif unit == existing and mode != "identity":
                a.event("transition supplement", p.payment, "DWP", "claimant", remaining)
            result.append(a)
            previous = ordinary
    return result


OPTIONS = {
    "P2-C01": {"pause": ()},
    "P2-C03": {
        "early": ("early_date",),
        "provider": ("eligibility", "parent_settlement_date"),
        "grant": ("grant_gbp", "retention"),
    },
    "P2-C08": {
        "continued": ("on_change",),
        "erosion": ("on_change",),
        "expiry": ("on_change", "expiry_ap_start"),
    },
}


def schedule(f, config, base, rules):
    case = f["case_id"]
    require(case in OPTIONS, "unsupported dated-payment case")
    source = "3D_additional_cases.csv#" + case
    evidence_source(f["source"], "payment case", (source,))
    mode = config["mode"]
    if mode == "identity":
        read_policy(config)
    else:
        require(mode in OPTIONS[case], f"{case}: unsupported payment policy {mode}")
        fields(
            config,
            ("id", "source", "mode", "status", *OPTIONS[case][mode]),
            ("portion_gbp",) if mode in ("early", "provider") else (),
        )
        evidence_source(config["source"], "payment scenario", (source,))
        require(config["status"] == "illustrative", "payment scenario must be illustrative")
    label(config["id"], "scenario ID")
    if case != "P2-C08":
        required = {"P2-C01": "C01", "P2-C03": "C03"}[case]
        require(
            base
            and f["base_case"] == base.case_id == required
            and base.source == "3D_household_cases.csv#" + required,
            f"{case} requires accepted {required} facts",
        )
        h = base.household
        require(
            not (
                h.eligible_housing
                or h.participant
                or h.qualifying_care_for
                or h.limited_capability_for_work
                or h.synthetic_uc_ceiling is not None
            ),
            "unsupported payment combination with other elements or recipients",
        )
        require(
            (case == "P2-C03") == bool(h.childcare)
            and (case == "P2-C03") == bool(h.qualifying_child_birth_years),
            "unsupported base household composition",
        )
    awards = []
    for side, option in (("current", "identity"), ("scenario", mode)):
        if case == "P2-C08":
            awards.extend(transition(f, config, side, option))
        else:
            calculator = debt if case == "P2-C01" else childcare
            awards.extend(calculator(f, config, base, rules, side, option))
    return awards
