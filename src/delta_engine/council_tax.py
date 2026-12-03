"""Council Tax accruals for the supplied month and three narrow working-age routes."""

from bisect import bisect_left
from datetime import date

from .baskets import require, unique_names
from .inputs import fields, label

ROUTES = {("England", "Ealing"): ("A-036", "ealing", "englaw", "default"),
          ("Scotland", "Glasgow City"): ("A-037", "scotland"),
          ("Wales", "Denbighshire"): ("A-038", "wales", "denbighshire")}
BILL = ("id", "mode", "period", "start", "end", "other_relief", "options")
ANNUAL = ("annual_charge", "annual_discount", "annual_exemption", "bill_year", "band", "age",
          "non_dependants", "capital", "household", "discount", "exemption", "claim", "category",
          "uc", "water_sewerage", "assessed_weekly", "weekly_cash", "income_type", "nation", "authority")


def money(value):
    require(type(value) is int and value >= 0, f"expected non-negative integer pence, got {value!r}")
    return value


def percent(amount, rate):
    require(money(rate) <= 100, "percentage exceeds 100")
    return (amount * rate + 50) // 100


def weekly_entitlement(f, eligible, rules):
    route = ROUTES.get((f.get("nation"), f.get("authority")))
    if not route:
        return None, "no adopted rule indexed for this nation and authority"
    if (f["start"], f["end"], f["bill_year"]) != ("2026-10-05", "2026-10-11", "2026/27"):
        return None, "scheme reviewed for 5–11 October 2026 only"
    supported = {"household": "single, sole liable adult, no children", "band": "A",
                 "category": "ordinary resident, no exclusions or protection", "uc": "unclaimed",
                 "non_dependants": 0, "exemption": "none", "capital": 0,
                 "discount": "single adult on supplied bill", "claim": "in payment throughout"}
    for key, expected in supported.items():
        if f.get(key) != expected:
            return None, f"unverified {key} for {f['authority']}"
    if type(f.get("age")) is not int or not 25 <= f["age"] <= 59:
        return None, "outside reviewed working-age range"
    if f["annual_exemption"] or f["annual_discount"] * 4 != f["annual_charge"]:
        raise ValueError("bill contradicts single-adult discount or exemption status")
    if f["other_relief"]:
        return None, "ordering of additional relief outside reviewed award rules"
    income = f.get("assessed_weekly")
    if income is None:
        return None, "weekly assessed income missing"
    money(income)
    if f["nation"] != "England":
        if income or f.get("income_type") != "none":
            return None, "only the zero-income daily maximum is implemented"
        return eligible, ""
    if f.get("income_type") != "net employment":
        return None, "Ealing comparison needs assessed weekly net employment earnings only"
    table = rules["england"]
    band = bisect_left(table["band_upper_pence"], income)
    numerator = eligible * table["award_percent"][band]
    if numerator % 100:
        return None, "fractional-penny band award outside exact weekly control"
    award = numerator // 100
    return (award if award >= table["minimum_week_pence"] else 0), ""


def bill(f, rules):
    start, end = (date.fromisoformat(f[k]) for k in ("start", "end"))
    require(start <= end, "reversed liability dates")
    other = money(f["other_relief"])
    reason = ""
    if f["mode"] == "net-period":
        fields(f, (*BILL, "net", "current_credit", "source"), ("integration", "billing_records"))
        require(f["period"] == "month" and (start.isoformat(), end.isoformat()) ==
                ("2026-10-01", "2026-10-31"), "unsupported supplied billing month")
        require(f["source"] == "3D_additional_cases.csv#P2-C09", "unknown supplied-credit source")
        eligible = money(f["net"])
        credit = money(f["current_credit"])
        entitlement = None
    else:
        fields(f, (*BILL, "bill_year", "annual_charge", "annual_discount", "annual_exemption"), ANNUAL)
        require(f["mode"] == "annual-charge" and f["period"] == "week" and (end-start).days == 6,
                "expected seven liable days")
        net = money(f["annual_charge"]) - money(f["annual_discount"]) - money(f["annual_exemption"])
        require(net >= 0, "ordinary reductions exceed annual charge")
        if f.get("water_sewerage") is not None:
            money(f["water_sewerage"])
        if f.get("weekly_cash") is not None:
            money(f["weekly_cash"])
        # Only convert within the input bill year. Carry the annual components even if the week cannot be valued.
        if not (f["bill_year"] == "2026/27" and date(2026, 4, 1) <= start <= end <= date(2027, 3, 31)):
            return None, None, None, "period outside supplied bill year"
        if net % 365:
            return None, None, None, "fractional-penny daily liability outside exact control"
        eligible = net // 365 * 7
        entitlement, reason = weekly_entitlement(f, eligible, rules)
        credit = entitlement  # Explicit synthetic assumption: full calculated award posted.
    require(other <= eligible and (credit is None or credit + other <= eligible),
            f"{f['id']}: credits exceed eligible liability")
    return eligible, entitlement, credit, reason


def compare_bill(f, name, option, rules):
    eligible, entitlement, current, reason = bill(f, rules)
    method = option["method"]
    required = {"identity": (), "supplement": ("minimum",), "replace": ("minimum",),
                "weekly-taper": ("maximum_percent", "threshold", "taper_percent")}
    require(method in required, "unknown Council Tax policy method")
    fields(option, ("method", *required[method]), ("central_percent", "grant_date"))
    for key in required[method]:
        money(option[key])
    central_percent = option.get("central_percent", 0)
    require(money(central_percent) <= 100, "invalid central share")
    if "grant_date" in option:
        require(central_percent > 0 and date.fromisoformat(option["grant_date"]) >= date.fromisoformat(f["end"]),
                "grant settlement must cover an accrued period")
    old_due = new_due = new = delta = local = None
    grant = 0 if central_percent == 0 else None
    if current is not None:
        ceiling = eligible - f["other_relief"]
        old_due = ceiling - current
        if method == "identity":
            new = current
        elif method in ("supplement", "replace"):
            target = max(0, ceiling - option["minimum"])
            new = max(current, target) if method == "supplement" else target
        elif (f.get("nation"), f.get("authority"), f["period"]) == ("England", "Ealing", "week"):
            excess = max(0, f["assessed_weekly"] - option["threshold"])
            new = max(0, percent(ceiling, option["maximum_percent"]) - percent(excess, option["taper_percent"]))
        else:
            reason = "weekly taper requires the Ealing assessed-income comparison"
        if new is not None:
            new_due = ceiling - new
            delta = new - current
            grant = percent(max(0, delta), central_percent)
            local = delta - grant
    if method == "identity" and current is None:
        delta = grant = local = 0
    receipts = f.get("weekly_cash")
    return dict(case_id=f["id"], option=name, method=method, start=f["start"], end=f["end"], period=f["period"],
                nation=f.get("nation"), authority=f.get("authority"), bill_mode=f["mode"],
                annual_charge=f.get("annual_charge"), annual_discount=f.get("annual_discount"),
                annual_exemption=f.get("annual_exemption"), eligible_liability=eligible,
                annual_net_liability=(f["annual_charge"] - f["annual_discount"] - f["annual_exemption"]
                                      if f["mode"] == "annual-charge" else None),
                excluded_water_sewerage=f.get("water_sewerage"), other_relief=f["other_relief"],
                daily_eligible_liability=(eligible // 7 if eligible is not None and f["mode"] == "annual-charge" else None),
                daily_ctr_maximum=(entitlement // 7 if entitlement is not None and f.get("nation") in
                                   ("Scotland", "Wales") else None),
                baseline_calculated_ctr=entitlement, baseline_credit=current, baseline_bill=old_due,
                option_credit=new, option_bill=new_due, additional_credit=delta, central_grant=grant,
                local_increment=local, consolidated_increment=delta, change_ordinary_uc=0,
                change_household_cash_receipts=0, change_resources_after_tax=delta,
                assessed_weekly=f.get("assessed_weekly"), cash_received_in_period=receipts,
                receipts_basis="supplied cash for week" if receipts is not None else "unspecified",
                baseline_resources_after_tax=None if receipts is None or old_due is None else receipts-old_due,
                option_resources_after_tax=None if receipts is None or new_due is None else receipts-new_due,
                baseline_ordinary_uc=0 if f.get("uc") == "unclaimed" else None,
                option_ordinary_uc=0 if f.get("uc") == "unclaimed" else None, unresolved=reason)


def comparisons(data, config, rules):
    fields(data, ("units", "defaults", "cases"))
    require(data["units"] == "integer pence", "invalid money unit")
    unique_names([f["id"] for f in data["cases"]], "case ID")
    for override in data["cases"]:
        f = data["defaults"][override["mode"]] | override
        label(f["id"], "case ID")
        for name in unique_names(f["options"], "option or credit"):
            option = config["options"][name]
            yield f, option, compare_bill(f, name, option, rules)
