"""Illustrative voluntary Hub sessions for one participant in one assessment period."""

from dataclasses import dataclass


def check_integer(name, value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} requires an integer of at least {minimum}")


@dataclass(frozen=True)
class Sessions:
    activity: str
    completed: int
    minutes_each: int

    def __post_init__(self):
        if self.activity not in ("voluntary_job_search", "coach_approved_training", "unapproved_training"):
            raise ValueError("unsupported Hub activity")
        check_integer("completed sessions", self.completed)
        check_integer("session duration", self.minutes_each, 1)


@dataclass(frozen=True)
class Participation:
    person_id: str
    eligible: bool
    sessions: tuple[Sessions, ...]
    additional_cost: int

    def __post_init__(self):
        if type(self.eligible) is not bool:
            raise ValueError("Hub eligibility must be boolean")
        check_integer("additional participation cost", self.additional_cost)


@dataclass(frozen=True)
class HubTerms:
    session_rate: int
    session_minutes: int
    max_sessions_per_ap: int
    payment_limit: int
    uc: str
    benefit_cap: str
    ctr: str
    expenses: str

    def __post_init__(self):
        check_integer("session rate", self.session_rate)
        check_integer("session_minutes", self.session_minutes, 1)
        check_integer("max_sessions_per_ap", self.max_sessions_per_ap)
        check_integer("payment limit", self.payment_limit)
        for name, choices in (("uc", ("disregard", "assessed_earnings", "pound_for_pound")),
                              ("benefit_cap", ("disregard", "count")), ("ctr", ("disregard", "unknown")),
                              ("expenses", ("none", "full_actual"))):
            if getattr(self, name) not in choices:
                raise ValueError(f"unsupported Hub {name} assumption")


@dataclass(frozen=True)
class HubPayment:
    qualifying_sessions: int = 0
    sessions_within_frequency: int = 0
    gross: int = 0
    reimbursement: int = 0
    cost: int = 0


def hub_payment(person: Participation | None, terms: HubTerms | None) -> HubPayment:
    if person is None or terms is None:
        return HubPayment()
    count = 0
    if person.eligible:
        count = sum(s.completed for s in person.sessions if s.minutes_each >= terms.session_minutes
                    and s.activity in ("voluntary_job_search", "coach_approved_training"))
    within_frequency = min(count, terms.max_sessions_per_ap)
    gross = min(terms.payment_limit, within_frequency * terms.session_rate)
    reimbursement = person.additional_cost if person.eligible and terms.expenses == "full_actual" else 0
    return HubPayment(count, within_frequency, gross, reimbursement, person.additional_cost)
