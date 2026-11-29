"""GB case-period arithmetic. All monetary values are integer pence."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date

FORMULA_VERSION = "gb-uc-case-period/1"


@dataclass(frozen=True)
class Household:
    jurisdiction: str
    adults: int
    age: int
    qualifying_child_birth_years: tuple[int, ...]
    limited_capability_for_work: bool
    eligible_housing: bool
    ap_start: date
    ap_end: date
    earnings: int

    def validate(self):
        if type(self.adults) is not int or self.adults != 1:
            raise ValueError("unsupported adults: requires one adult")
        if type(self.age) is not int or not 25 <= self.age <= 65:
            raise ValueError("unsupported age: requires age 25 to 65")
        if self.limited_capability_for_work is not False or self.eligible_housing is not False:
            raise ValueError("unsupported limited capability for work or eligible housing")
        if self.qualifying_child_birth_years not in ((), (2019,)) or any(
            type(year) is not int for year in self.qualifying_child_birth_years
        ):
            raise ValueError("unsupported qualifying children: requires none or one born in 2019")
        if type(self.ap_start) is not date or type(self.ap_end) is not date:
            raise ValueError("AP dates must be TOML local dates")
        last_day = monthrange(self.ap_start.year, self.ap_start.month)[1]
        if self.ap_start.day != 1 or self.ap_end != self.ap_start.replace(day=last_day):
            raise ValueError("unsupported AP: requires one full calendar month")
        if type(self.earnings) is not int or self.earnings < 0:
            raise ValueError("earnings must be non-negative integer pence")


@dataclass(frozen=True)
class Rules:
    jurisdiction: str
    start: date
    stop: date
    standard: int
    child: int
    allowance: int
    taper_percent: int

    def applies(self, household):
        return (household.jurisdiction == self.jurisdiction
                and self.start <= household.ap_start < self.stop)


@dataclass(frozen=True)
class Policy:
    mode: str = "identity"
    amount: int = 0

    def __post_init__(self):
        if self.mode not in ("identity", "extend", "replace_eligible"):
            raise ValueError(f"unknown scenario mode {self.mode!r}")
        if type(self.amount) is not int or self.amount < 0 or (self.mode == "identity" and self.amount):
            raise ValueError("invalid scenario allowance")


@dataclass(frozen=True)
class Award:
    standard_element: int
    child_element: int
    maximum: int
    allowance_basis: str
    allowance: int
    earnings_offset: int
    excess_earnings: int
    earnings_reduction: int
    entitlement: int

    @property
    def claimant_payable_cash(self):
        return self.entitlement

    @property
    def dwp_direct_transfer(self):
        return self.claimant_payable_cash


def calculate(household: Household, rules: Rules, policy: Policy = Policy()) -> Award:
    household.validate()
    if not rules.applies(household):
        raise ValueError(f"no supported rule vintage for {household.jurisdiction} AP {household.ap_start}")

    eligible = bool(household.qualifying_child_birth_years) or household.limited_capability_for_work
    if eligible:
        basis, allowance = "statutory", rules.allowance
        if policy.mode == "replace_eligible":
            basis, allowance = "adverse replacement", policy.amount
    elif policy.mode == "extend":
        # The supported population is single, aged 25+, with no housing element.
        basis, allowance = "illustrative extension", policy.amount
    else:
        basis, allowance = "ineligible", 0

    child = rules.child * len(household.qualifying_child_birth_years)
    maximum = rules.standard + child
    offset = min(household.earnings, allowance)
    excess = household.earnings - offset
    # UC Regulations 2013, regs 22(1)(b) and 6(1): round the deduction half up.
    reduction = (excess * rules.taper_percent + 50) // 100
    return Award(rules.standard, child, maximum, basis, allowance, offset, excess,
                 reduction, max(0, maximum - reduction))


def national_transfer():
    return {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
