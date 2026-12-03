"""GB case-period arithmetic. All monetary values are integer pence."""

from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from .housing import Housing, HousingAmounts, HousingRules, housing_amounts
from .hub import HubPayment, HubTerms, Participation, hub_payment
from .retained import Assessment, Cap, Joint, Provision, ProvisionRules, assess

FORMULA_VERSION = "gb-uc-case-period/5"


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
    participant: Participation | None = None
    synthetic_uc_ceiling: int | None = None
    provision: Provision | None = None

    def validate(self):
        detail = self.provision.facts if self.provision else None
        if self.provision:
            if (self.earnings or self.limited_capability_for_work or self.childcare or self.participant
                    or self.qualifying_care_for or self.lcwra_group not in (None, "none")
                    or self.synthetic_uc_ceiling is not None):
                raise ValueError("unsupported combination of retained provision with other earnings or elements")
            if self.qualifying_child_birth_years and not isinstance(detail, Joint):
                raise ValueError("only the joint retained path covers child responsibility")
            if isinstance(detail, Cap):
                if (not isinstance(self.eligible_housing, Housing) or self.eligible_housing.tenure != "social"
                        or self.eligible_housing.relief):
                    raise ValueError("cap path requires social housing and zero separate relief")
            elif self.eligible_housing:
                raise ValueError("retained path with housing supported only for cap case")
        if self.synthetic_uc_ceiling is not None and (
            self.participant is None or self.eligible_housing or type(self.synthetic_uc_ceiling) is not int
            or self.synthetic_uc_ceiling < 0
        ):
            raise ValueError("synthetic benefit-cap headroom requires a no-housing Hub fixture and non-negative pence")
        if type(self.adults) is not int or self.adults != (2 if isinstance(detail, Joint) else 1):
            raise ValueError("unsupported adults: requires matching single or joint facts")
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
    provision: ProvisionRules | None = None

    def applies(self, household):
        return (household.jurisdiction == self.jurisdiction
                and self.start <= household.ap_start < self.stop)


@dataclass(frozen=True)
class Policy:
    mode: str = "identity"
    amount: int = 0
    hub: HubTerms | None = None

    def __post_init__(self):
        priced = ("extend", "replace_eligible", "private_ceiling")
        if self.mode not in (*priced, "identity", "remove_size_reduction",
                             "remove_size_reduction_end_relief", "managed_private_housing", "hub"):
            raise ValueError(f"unknown scenario mode {self.mode!r}")
        if (self.mode == "hub") != (self.hub is not None):
            raise ValueError("Hub scenarios require explicit session terms and interaction assumptions")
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
    entitlement: int | None
    childcare_element: int
    residual_childcare_cost: int
    lcwra_element: int
    carer_element: int
    specialist_decision: str
    housing: HousingAmounts
    hub: HubPayment
    hub_uc_offset: int
    benefit_cap_reduction: int | None
    before_cap: int
    assessment: Assessment | None = None

    @property
    def claimant_payable_cash(self):
        return None if self.entitlement is None else self.entitlement - self.housing.landlord_payment

    @property
    def payable_uc(self):
        return self.entitlement

    @property
    def dwp_direct_transfer(self):
        return None if self.payable_uc is None else self.payable_uc + self.hub.gross + self.hub.reimbursement


def calculate(household: Household, rules: Rules, policy: Policy = Policy(), *,
              hub_payment_pence: int | None = None) -> Award:
    household.validate()
    if not rules.applies(household):
        raise ValueError(f"no supported rule vintage for {household.jurisdiction} AP {household.ap_start}")

    assessment = None
    standard = rules.standard
    if household.provision:
        if policy.mode != "identity":
            raise ValueError("new retained provisions support only the current-law identity comparison")
        if rules.provision is None:
            raise ValueError("missing dated retained provision rules")
        assessment = assess(household, rules.provision)
        if household.adults == 2:
            standard = rules.provision.joint_standard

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
    maximum = standard + child + reimbursement + lcwra + carer + housing.element
    hub = hub_payment(household.participant, policy.hub)
    if hub_payment_pence is not None:
        if (policy.hub is None or household.participant is None or household.participant.sessions
                or type(hub_payment_pence) is not int or hub_payment_pence < 0
                or (hub_payment_pence and not household.participant.eligible)):
            raise ValueError("independently earned Hub award requires matching participant and empty session ledger")
        hub = replace(hub, gross=hub_payment_pence)
    earnings = assessment.earnings if assessment else household.earnings
    if policy.hub and policy.hub.uc == "assessed_earnings":
        earnings += hub.gross
    offset = min(earnings, allowance)
    excess = earnings - offset
    reduction = percent_of(excess, rules.taper_percent)
    unearned = assessment.unearned + assessment.tariff if assessment else 0
    before_offset = max(0, maximum - reduction - unearned)
    if assessment and not assessment.capital_eligible:
        before_offset = 0
    hub_offset = min(hub.gross, before_offset) if policy.hub and policy.hub.uc == "pound_for_pound" else 0
    before_cap = before_offset - hub_offset
    cap_reduction = assessment.apply_cap(before_cap) if assessment else 0
    if household.synthetic_uc_ceiling is not None:
        counted = hub.gross if policy.hub and policy.hub.benefit_cap == "count" else 0
        available = max(0, household.synthetic_uc_ceiling - counted)
        cap_reduction = max(0, before_cap - available)
    return Award(
        standard_element=standard, child_element=child, maximum=maximum,
        allowance_basis=basis, allowance=allowance, earnings_offset=offset,
        excess_earnings=excess, earnings_reduction=reduction, before_cap=before_cap,
        entitlement=None if cap_reduction is None else before_cap - cap_reduction,
        childcare_element=reimbursement, residual_childcare_cost=residual,
        lcwra_element=lcwra, carer_element=carer, specialist_decision=decision, housing=housing,
        hub=hub, hub_uc_offset=hub_offset, benefit_cap_reduction=cap_reduction, assessment=assessment,
    )


def national_transfer():
    return {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
