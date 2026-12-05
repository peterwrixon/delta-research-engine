"""Dated contractual loan ledger in integer pence, independent of population models."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, InvalidOperation, localcontext

from .assets import rounded
from .hub import check_integer
from .inputs import fields, label
from .payment_schedule import require


EVENT_FIELDS = {
    "advance": ("amount",),
    "capitalise": ("rule",),
    "income": ("period", "amount"),
    "assess": ("start", "end", "rule", "hardship", "resources"),
    "true_up": ("start", "end", "rule", "hardship", "resources", "replaces"),
    "collect": ("assessment", "amount"),
    "refund": ("receipt", "amount"),
    "voluntary": ("amount",),
    "settle": ("amount",),
    "sale": ("proceeds", "costs", "prior_charges", "amount"),
    "term_end": (),
    "death": ("amount",),
}
CASH_FIELDS = (
    "advance", "interest", "indexation", "gross_receipts", "refunds",
    "net_receipts", "cash_to_lender", "remission", "principal_receipts",
    "interest_receipts", "principal_remission", "interest_remission",
    "pv_advance", "pv_net_receipts",
)


def money(value, name, *, nullable=False):
    if value is not None or not nullable:
        check_integer(name, value)
    return value


def rate(value, low, high=None):
    require(type(value) in (str, int), "rates require a decimal string or integer")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"invalid rate: {value}") from exc
    require(parsed.is_finite() and parsed >= low and (high is None or parsed <= high),
            f"rate out of range: {value}")
    return parsed


def dated(value):
    require(isinstance(value, str), "dates require YYYY-MM-DD strings")
    parsed = date.fromisoformat(value)
    require(parsed.isoformat() == value, "dates require YYYY-MM-DD strings")
    return parsed


def known_sum(values):
    values = list(values)
    return None if None in values else sum(values)


def capped(*values):
    if 0 in values:
        return 0
    return None if None in values else min(values)


@dataclass(frozen=True)
class AssessmentRule:
    threshold: int
    repayment_rate: Decimal
    protected_floor: int | None
    pause_on_hardship: bool


@dataclass(frozen=True)
class Contract:
    assessments: dict[str, AssessmentRule]
    accruals: dict[str, tuple[Decimal, Decimal]]
    sale_residual: str
    death: str

    @classmethod
    def read(cls, raw):
        fields(raw, ("assessments", "accruals", "sale_residual", "death"))
        assessments = {}
        for name, rule in raw["assessments"].items():
            fields(rule, ("threshold", "rate", "protected_floor", "pause_on_hardship"))
            require(type(rule["pause_on_hardship"]) is bool, "invalid hardship rule")
            assessments[name] = AssessmentRule(
                money(rule["threshold"], "threshold"), rate(rule["rate"], 0, 1),
                money(rule["protected_floor"], "protected floor", nullable=True),
                rule["pause_on_hardship"],
            )
        accruals = {}
        for name, rule in raw["accruals"].items():
            fields(rule, ("interest", "indexation"))
            accruals[name] = rate(rule["interest"], 0), rate(rule["indexation"], -1)
        require(raw["sale_residual"] in ("disabled", "carry", "write_off"), "invalid sale rule")
        require(raw["death"] in ("write_off", "estate_then_write_off"), "invalid death rule")
        return cls(assessments, accruals, raw["sale_residual"], raw["death"])


@dataclass(frozen=True)
class Appraisal:
    base: date
    discount_rate: Decimal

    def pv(self, amount, when):
        if amount is None:
            return None
        years = Decimal((when - self.base).days) / 365
        return rounded(Decimal(amount) / (1 + self.discount_rate) ** years)


@dataclass
class Assessment:
    start: date
    end: date
    assessed: int | None
    capacity: int | None
    protection: str
    credit: int = 0
    collected: int = 0
    replaced_by: str | None = None

    def collectible(self, balance):
        net_paid = self.credit + self.collected
        due = None if self.assessed is None else max(0, self.assessed - net_paid)
        room = None if self.capacity is None else max(0, self.capacity - net_paid)
        return capped(due, room, balance)

    def refund_due(self):
        return None if self.assessed is None else max(0, self.credit + self.collected - self.assessed)


@dataclass
class Receipt:
    principal: int
    interest: int
    assessment: str | None


class Ledger:
    def __init__(self, contract):
        self.contract = contract
        self.principal = 0
        self.interest = 0
        self.assessments = {}
        self.earnings = defaultdict(list)
        self.receipts = {}
        self.terminated = False

    @property
    def balance(self):
        return self.principal + self.interest

    def assess(self, event, when):
        start, end = dated(event["start"]), dated(event["end"])
        require(start <= end <= when, "assessment period ends before or on its posting date")
        records = self.earnings.pop(event["id"], [])
        require(all(start <= earned <= end for earned, _ in records), "income outside assessment period")
        income = known_sum(amount for _, amount in records) if records else None
        rule = self.contract.assessments[event["rule"]]
        assessed = None if income is None else rounded(max(0, income - rule.threshold) * rule.repayment_rate)
        resources = money(event["resources"], "resources", nullable=True)
        hardship = event["hardship"]
        require(hardship is None or type(hardship) is bool, "invalid hardship observation")
        capacity = assessed
        protection = "none"
        if rule.pause_on_hardship and hardship is True:
            protection, capacity = "hardship_pause", 0
        elif rule.pause_on_hardship and hardship is None:
            protection, capacity = "hardship_unknown", None
        elif rule.protected_floor is not None:
            protection = "protected_income"
            capacity = None if resources is None else max(0, resources - rule.protected_floor)
        current = Assessment(start, end, assessed, capacity, protection)
        if event["kind"] == "true_up":
            targets = event["replaces"]
            require(isinstance(targets, list) and targets and len(set(targets)) == len(targets),
                    "true-up requires distinct prior assessment IDs")
            for target in targets:
                prior = self.assessments[target]
                require(prior.replaced_by is None and start <= prior.start <= prior.end <= end,
                        "true-up can replace only active assessments within its period")
                prior.replaced_by = event["id"]
                current.credit += prior.credit + prior.collected
        self.assessments[event["id"]] = current
        return current, income

    def receive(self, row, event, cap, assessment=None):
        amount = event["amount"]
        applied = capped(amount, cap)
        row.update(collectible=cap, cash_offered=amount, gross_receipts=applied,
                   unapplied_cash=None if amount is None or applied is None else amount - applied)
        if applied is None:
            row["status"] = "cash_or_cap_unknown"
            return
        interest = min(self.interest, applied)
        principal = applied - interest
        self.interest -= interest
        self.principal -= principal
        row.update(principal_receipts=principal, interest_receipts=interest)
        if applied:
            self.receipts[event["id"]] = Receipt(principal, interest, assessment)
        if assessment is not None:
            self.assessments[assessment].collected += applied

    def refund(self, row, event):
        receipt = self.receipts[event["receipt"]]
        amount = event["amount"]
        require(amount <= receipt.principal + receipt.interest, "refund exceeds unrefunded applied receipt")
        # Reverse the last pence applied first, including the original subledger split.
        principal = min(receipt.principal, amount)
        interest = amount - principal
        receipt.principal -= principal
        receipt.interest -= interest
        self.principal += principal
        self.interest += interest
        row.update(refunds=amount, principal_receipts=-principal, interest_receipts=-interest)
        key = receipt.assessment
        if key is not None:
            original = self.assessments[key]
            original.collected -= amount
            while self.assessments[key].replaced_by is not None:
                key = self.assessments[key].replaced_by
                self.assessments[key].credit -= amount
        return key

    def remit(self, row):
        row.update(remission=self.balance, principal_remission=self.principal,
                   interest_remission=self.interest)
        self.principal = self.interest = 0
        self.terminated = True

    def step(self, row, event, when):
        require(not self.terminated, "event after contractual termination")
        kind = event["kind"]
        key = income = None
        if kind == "advance":
            row["advance"] = event["amount"]
            self.principal += event["amount"]
        elif kind == "capitalise":
            interest, indexation = self.contract.accruals[event["rule"]]
            row.update(interest=rounded(self.balance * interest), indexation=rounded(self.principal * indexation))
            self.interest += row["interest"]
            self.principal += row["indexation"]
        elif kind == "income":
            self.earnings[event["period"]].append((when, event["amount"]))
            income = event["amount"]
            row["status"] = "income_unknown" if income is None else "income_recorded"
            row["assessment_id"] = event["period"]
        elif kind in ("assess", "true_up"):
            key = event["id"]
            assessment, income = self.assess(event, when)
            row.update(collectible=assessment.collectible(self.balance),
                       assessment_start=assessment.start, assessment_end=assessment.end)
        elif kind == "collect":
            key = event["assessment"]
            assessment = self.assessments[key]
            require(assessment.replaced_by is None, "collection against a superseded assessment")
            self.receive(row, event, assessment.collectible(self.balance), key)
        elif kind == "refund":
            key = self.refund(row, event)
        elif kind in ("voluntary", "settle"):
            self.receive(row, event, self.balance)
            if kind == "settle" and row["gross_receipts"] is not None:
                row["status"] = "settled" if self.balance == 0 else "partial_settlement"
        elif kind == "sale":
            equity = None
            if all(event[k] is not None for k in ("proceeds", "costs", "prior_charges")):
                equity = max(0, event["proceeds"] - event["costs"] - event["prior_charges"])
            row["available_equity"] = equity
            cap = 0 if self.contract.sale_residual == "disabled" else capped(self.balance, equity)
            self.receive(row, event, cap)
            if self.contract.sale_residual == "write_off" and row["gross_receipts"] is not None:
                self.remit(row)
        elif kind == "term_end":
            self.remit(row)
        elif kind == "death":
            cap = 0 if self.contract.death == "write_off" else self.balance
            self.receive(row, event, cap)
            if row["gross_receipts"] is not None:
                self.remit(row)

        if key is not None:
            assessment = self.assessments[key]
            unpaid = None if row["gross_receipts"] is None else assessment.collectible(self.balance)
            row.update(assessment_id=key, assessed=assessment.assessed, protection=assessment.protection,
                       credited_receipts=assessment.credit, refund_due=assessment.refund_due(),
                       unpaid_collectible=unpaid)
            if row["status"] is None:
                if assessment.assessed == 0:
                    row["status"] = "no_liability"
                elif assessment.protection == "hardship_pause":
                    row["status"] = "hardship_pause"
                elif row["collectible"] is None and kind != "refund":
                    row["status"] = "assessment_or_protection_unknown"
                elif kind == "collect" and unpaid:
                    row["status"] = "part_paid" if row["gross_receipts"] else "missed"
                elif kind == "collect" and row["gross_receipts"]:
                    row["status"] = "collected"
                elif kind == "collect":
                    row["status"] = "nothing_collectible"
        row["income"] = income

    def unpaid(self):
        active = (a.collectible(self.balance) for a in self.assessments.values() if a.replaced_by is None)
        return capped(self.balance, known_sum(active))


def events_in_order(events):
    require(isinstance(events, list) and events, "borrower requires a nonempty event list")
    ordered, ids, slots = [], set(), set()
    for event in events:
        fields(event, ("id", "date", "kind"), set().union(*EVENT_FIELDS.values(), {"sequence"}))
        kind = event["kind"]
        require(kind in EVENT_FIELDS, f"unknown lending event: {kind}")
        fields(event, ("id", "date", "kind", *EVENT_FIELDS[kind]), ("sequence",))
        key = label(event["id"], "event ID")
        when, sequence = dated(event["date"]), event.get("sequence", 0)
        check_integer("event sequence", sequence)
        require(key not in ids and (when, sequence) not in slots, "duplicate event ID or dated sequence")
        ids.add(key)
        slots.add((when, sequence))
        for name in ("amount", "proceeds", "costs", "prior_charges"):
            if name in event:
                money(event[name], name, nullable=kind not in ("advance", "refund"))
        ordered.append((when, sequence, event))
    return sorted(ordered)


def replay(contract, events, appraisal):
    """Replay one borrower. Unknown admitted cash withholds dependent balance and cash rows."""
    ledger = Ledger(contract)
    rows = []
    blocked = False
    with localcontext(Context(prec=40)):
        for when, sequence, event in events_in_order(events):
            row = dict(date=when, sequence=sequence, event_id=event["id"], kind=event["kind"],
                       opening_principal=None if blocked else ledger.principal,
                       opening_interest=None if blocked else ledger.interest,
                       opening_balance=None if blocked else ledger.balance,
                       **dict.fromkeys(CASH_FIELDS, None if blocked else 0),
                       assessment_id=None, assessment_start=None, assessment_end=None,
                       income=None, assessed=None, protection=None, credited_receipts=None,
                       collectible=None, cash_offered=None, unapplied_cash=None, available_equity=None,
                       refund_due=None, unpaid_collectible=None, status=None)
            if blocked:
                row["status"] = "blocked_by_unknown_cash"
            else:
                ledger.step(row, event, when)
                blocked = row["gross_receipts"] is None
                row["net_receipts"] = None if blocked else row["gross_receipts"] - row["refunds"]
                row["cash_to_lender"] = None if blocked else row["net_receipts"] - row["advance"]
                row["pv_advance"] = appraisal.pv(row["advance"], when)
                row["pv_net_receipts"] = appraisal.pv(row["net_receipts"], when)
                if blocked:
                    row["principal_receipts"] = row["interest_receipts"] = None
                    if row["kind"] in ("sale", "death"):
                        row["remission"] = row["principal_remission"] = row["interest_remission"] = None
            row.update(closing_principal=None if blocked else ledger.principal,
                       closing_interest=None if blocked else ledger.interest,
                       closing_balance=None if blocked else ledger.balance,
                       total_unpaid_collectible=None if blocked else ledger.unpaid())
            rows.append(row)
    require(blocked or not ledger.earnings, "income requires a subsequent assessment for its period")
    return rows
