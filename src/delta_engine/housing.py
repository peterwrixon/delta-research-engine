"""Whole-month England rental cases. Monetary amounts are integer pence."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Housing:
    tenure: str
    nation: str
    rent: int
    liability: int
    exemption: str
    relief: int
    relief_payer: str
    uc_destination: str
    spare_bedrooms: int | None = None
    brma: str | None = None
    bedrooms: int | None = None

    def validate(self):
        if self.nation != "England" or self.tenure not in ("social", "private"):
            raise ValueError("unsupported housing nation or tenure")
        if not 0 < self.liability <= self.rent:
            raise ValueError("housing requires positive eligible liability at most actual rent")
        if self.uc_destination != "claimant":
            raise ValueError("baseline housing fixture requires UC paid to claimant")
        if self.relief < 0 or (self.relief == 0) != (self.relief_payer == "none"):
            raise ValueError("positive actual relief requires a named relief payer")
        if self.tenure == "social":
            if type(self.spare_bedrooms) is not int or self.spare_bedrooms != 1:
                raise ValueError("social housing requires one established spare bedroom")
            if self.exemption not in ("none", "established"):
                raise ValueError("unresolved social size-reduction exemption")
        elif self.exemption != "none" or type(self.bedrooms) is not int or self.bedrooms != 1:
            raise ValueError("private housing requires one-bedroom entitlement and no exemption")


@dataclass(frozen=True)
class HousingRules:
    one_spare_percent: int
    nation: str
    brma: str
    bedrooms: int
    monthly_ceiling: int


@dataclass(frozen=True)
class HousingAmounts:
    element: int
    size_reduction: int
    ceiling: int | None
    relief: int
    landlord_payment: int


def housing_amounts(housing, rules, mode, scenario_amount):
    """Apply a tenure-specific limit, then the explicit relief and routing assumptions."""
    reduction = 0
    ceiling = None
    relief = housing.relief
    landlord = 0
    if housing.tenure == "social":
        remove = mode in ("remove_size_reduction", "remove_size_reduction_end_relief")
        ordinary_reduction = 0
        if housing.exemption == "none":
            ordinary_reduction = (housing.liability * rules.one_spare_percent + 50) // 100
        if not remove:
            reduction = ordinary_reduction
        element = housing.liability - reduction
        if (mode == "remove_size_reduction_end_relief" and ordinary_reduction > 0
                and housing.rent == element):
            relief = 0
    else:
        if (housing.nation, housing.brma, housing.bedrooms) != (rules.nation, rules.brma, rules.bedrooms):
            raise ValueError(f"no supported monthly LHA for {housing.nation}, {housing.brma}, {housing.bedrooms} bed")
        ceiling = scenario_amount if mode == "private_ceiling" else rules.monthly_ceiling
        element = min(housing.liability, ceiling)
        if mode == "managed_private_housing":
            landlord = element
    return HousingAmounts(element, reduction, ceiling, relief, landlord)
