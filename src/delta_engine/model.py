"""GB case-period arithmetic. All monetary values are integer pence."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from typing import Literal

from .housing import Housing, HousingAmounts, HousingRules, housing_amounts

FORMULA_VERSION = "gb-uc-case-period/3"


def percent_of(pennies, percent):
    """UC Regulations 2013 reg 6(1), nearest penny with half pennies rounded up."""
    return (pennies * percent + 50) // 100


@dataclass(frozen=True)
class Childcare:
    paid: int
    eligible_attributable: int
    paid_on: date
    care_start: date
    care_end: date
    registered_provider: bool
    work_related: bool
    reported_in_time: bool

    def validate(self, ap_start, ap_end):
        if any(flag is not True for flag in
               (self.registered_provider, self.work_related, self.reported_in_time)):
            raise ValueError("childcare requires registered, work-related care reported in time")
        if any(type(d) is not date for d in (self.paid_on, self.care_start, self.care_end)):
            raise ValueError("childcare dates must be TOML local dates")
        if not (ap_start <= self.paid_on <= ap_end and
                ap_start <= self.care_start <= self.care_end <= ap_end):
            raise ValueError("unsupported childcare timing: payment and all care must fall within the AP")
        if (type(self.paid) is not int or type(self.eligible_attributable) is not int
                or not 0 <= self.eligible_attributable <= self.paid):
            raise ValueError("eligible attributable childcare must be between zero and paid expenditure")


@dataclass(frozen=True)
class Household:
    jurisdiction: str
    adults: int
    age: int
    qualifying_child_birth_years: tuple[int, ...]
    limited_capability_for_work: bool
    eligible_housing: Housing | Literal[False]
    ap_start: date
    ap_end: date
    earnings: int
    childcare: Childcare | None = None
    lcwra_group: str | None = None
    qualifying_care_for: str | None = None

    def validate(self):
        if type(self.adults) is not int or self.adults != 1:
            raise ValueError("unsupported adults: requires one adult")
        if type(self.age) is not int or not 25 <= self.age <= 65:
            raise ValueError("unsupported age: requires age 25 to 65")
        if self.eligible_housing is not False:
            if not isinstance(self.eligible_housing, Housing):
                raise ValueError("eligible housing requires rental facts")
            self.eligible_housing.validate()
            if self.qualifying_child_birth_years or self.limited_capability_for_work:
                raise ValueError("housing with a statutory work allowance (A-017) is outside T05")
            if self.earnings or self.qualifying_care_for or self.childcare:
                raise ValueError("T05 housing requires zero earnings and no caring or childcare")
            if self.eligible_housing.tenure == "private" and self.age < 35:
                raise ValueError("private renters under 35 are outside the supported bedroom category")
        if type(self.limited_capability_for_work) is not bool:
            raise ValueError("limited_capability_for_work must be boolean")
        if self.lcwra_group not in (None, "none", "established_lower", "established_higher"):
            raise ValueError("unsupported LCWRA group: requires an established payable group or none")
        if self.limited_capability_for_work and self.lcwra_group is None:
            raise ValueError("limited capability requires explicit established LCWRA status")
        if self.lcwra_group in ("established_lower", "established_higher") and not self.limited_capability_for_work:
            raise ValueError("a payable LCWRA group requires limited capability for work")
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
        if self.childcare is not None:
            if not self.qualifying_child_birth_years:
                raise ValueError("childcare requires one qualifying child")
            self.childcare.validate(self.ap_start, self.ap_end)


@dataclass(frozen=True)
class Rules:
    jurisdiction: str
    start: date
    stop: date
    standard: int
    child: int
    allowance: int
    taper_percent: int
    childcare_percent: int
    childcare_maximum: int
    lcwra_lower: int
    lcwra_higher: int
    carer: int
    housing: HousingRules

    def applies(self, household):
        return (household.jurisdiction == self.jurisdiction
                and self.start <= household.ap_start < self.stop)


@dataclass(frozen=True)
class Policy:
    mode: str = "identity"
    amount: int = 0

    def __post_init__(self):
        priced = ("extend", "replace_eligible", "private_ceiling")
        if self.mode not in (*priced, "identity", "remove_size_reduction",
                             "remove_size_reduction_end_relief", "managed_private_housing"):
            raise ValueError(f"unknown scenario mode {self.mode!r}")
        if type(self.amount) is not int or self.amount < 0 or (self.mode not in priced and self.amount):
            raise ValueError("invalid scenario amount")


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
    childcare_element: int
    residual_childcare_cost: int
    lcwra_element: int
    carer_element: int
    specialist_decision: str
    housing: HousingAmounts

    @property
    def claimant_payable_cash(self):
        return self.entitlement - self.housing.landlord_payment

    @property
    def dwp_direct_transfer(self):
        return self.claimant_payable_cash + self.housing.landlord_payment


def calculate(household: Household, rules: Rules, policy: Policy = Policy()) -> Award:
    household.validate()
    if not rules.applies(household):
        raise ValueError(f"no supported rule vintage for {household.jurisdiction} AP {household.ap_start}")

    eligible = bool(household.qualifying_child_birth_years) or household.limited_capability_for_work
    if eligible:
        basis, allowance = "statutory", rules.allowance
        if policy.mode == "replace_eligible" and household.qualifying_child_birth_years:
            basis, allowance = "adverse replacement", policy.amount
    elif policy.mode == "extend" and not household.eligible_housing:
        basis, allowance = "illustrative extension", policy.amount
    else:
        basis, allowance = "ineligible", 0

    child = rules.child * len(household.qualifying_child_birth_years)
    childcare = household.childcare
    reimbursement = 0
    residual = 0
    if childcare is not None:
        reimbursement = min(percent_of(childcare.eligible_attributable, rules.childcare_percent),
                            rules.childcare_maximum)
        residual = childcare.paid - reimbursement
    lcwra_rates = {"established_lower": rules.lcwra_lower, "established_higher": rules.lcwra_higher}
    lcwra = carer = 0
    decision = "none"
    if household.lcwra_group in lcwra_rates:
        lcwra = lcwra_rates[household.lcwra_group]
        decision = "LCWRA only under regulation 29(4)" if household.qualifying_care_for else "LCWRA"
    elif household.qualifying_care_for:
        carer = rules.carer
        decision = "carer"
    housing = HousingAmounts(0, 0, None, 0, 0)
    if household.eligible_housing:
        housing = housing_amounts(household.eligible_housing, rules.housing, policy.mode, policy.amount)
    maximum = rules.standard + child + reimbursement + lcwra + carer + housing.element
    offset = min(household.earnings, allowance)
    excess = household.earnings - offset
    reduction = percent_of(excess, rules.taper_percent)
    return Award(
        standard_element=rules.standard, child_element=child, maximum=maximum,
        allowance_basis=basis, allowance=allowance, earnings_offset=offset,
        excess_earnings=excess, earnings_reduction=reduction, entitlement=max(0, maximum - reduction),
        childcare_element=reimbursement, residual_childcare_cost=residual,
        lcwra_element=lcwra, carer_element=carer, specialist_decision=decision, housing=housing,
    )


def national_transfer():
    return {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
