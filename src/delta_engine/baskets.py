"""Matched family budgets. Monetary calculations use integer pence per week."""

from datetime import date

from .inputs import fields, label, pence
from .report import gbp


SOURCE = "3D_additional_cases.csv#P3-HH-06"
RECEIPTS = {
    "visible_child": "DWP", "integrated_child": "DWP", "needs_top_up": "DWP",
    "disability_addition": "DWP", "childcare_reimbursement": "DWP",
    "child_benefit": "HMRC", "maintenance_received": "maintenance payer",
}
COSTS = ("uncovered_rent", "childcare_cost", "net_council_tax", "net_water")
FREQUENCY = {"weekly": 52, "monthly": 12, "annually": 1}
OPTIONS = {"separate": "CH-1", "integrated": "CH-2", "supplement": "CH-2", "hybrid": "CH-3", "recalculate": "CH-3"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def optional_money(value):
    return None if value == "unknown" else pence(value)


def weekly(unit_price, quantity, frequency):
    return (unit_price * quantity * FREQUENCY[frequency] + 26) // 52


def unique_names(values, what):
    require(isinstance(values, list) and values, f"expected at least one {what}")
    names = [label(v, what) for v in values]
    require(len(set(names)) == len(names), f"duplicate {what}")
    return names


def family_cases(data, scenarios):
    fields(data, ("common", "case"))
    require(isinstance(data["case"], list) and data["case"], "expected family cases")
    cases = []
    for override in data["case"]:
        require(isinstance(override, dict) and "id" in override, "expected a family case ID")
        f = data["common"] | override
        fields(f, ("id", "family", "children_ages", "nation", "period", "source", "conditions", "items",
                   "comparisons", "hypothetical_adult_income_gbp", "maintenance_received_gbp",
                   "disability_addition_gbp", "childcare_reimbursement_gbp", *(k + "_gbp" for k in COSTS)),
               ("cash_window",))
        label(f["id"], "case ID")
        require(f["source"] == SOURCE and f["period"] == "2026-10", "unsupported family source or period")
        require(f["family"] == "one working-age parent" and f["nation"] == "England"
                and isinstance(f["children_ages"], list) and all(type(a) is int for a in f["children_ages"])
                and sorted(f["children_ages"]) == [3, 6], "unsupported MIS household composition or geography")
        require(f["conditions"] == "both ordinary elements in full; no taper, cap or deductions",
                "unsupported UC child provision assumptions")
        unique_names(f["items"], "item")
        for name in unique_names(f["comparisons"], "comparison"):
            require(name in scenarios, f"unknown comparison {name}")
        cases.append(f)
    unique_names([f["id"] for f in cases], "case ID")
    return cases


def price_basket(f, catalog, benchmark, overrides):
    """Hold the unitemised part of the published basket fixed when an explicit price changes."""
    require(isinstance(overrides, dict) and not overrides.keys() - set(f["items"]), "unknown price override")
    subtotal = included = repriced_included = 0
    missing, lines = [], []
    for item_id in f["items"]:
        require(item_id in catalog, f"unknown basket item {item_id}")
        item = catalog[item_id]
        fields(item, ("name", "unit", "quantity", "sharing", "frequency", "price_gbp", "price_vintage",
                      "geography", "source", "coverage"))
        for key in ("name", "unit", "price_vintage", "geography", "source"):
            label(item[key], key)
        require(item["coverage"] in ("additional", "within aggregate") and item["frequency"] in FREQUENCY,
                "unsupported item coverage or frequency")
        require(type(item["quantity"]) is int and item["quantity"] > 0, "expected positive item quantity")
        require(item["sharing"] in ("once per household", "per primary-school child"), "unknown sharing rule")
        count = 1 if item["sharing"] == "once per household" else sum(5 <= a <= 10 for a in f["children_ages"])
        quantity = count * item["quantity"]
        anchor = optional_money(item["price_gbp"])
        price = pence(overrides[item_id]) if item_id in overrides else anchor
        amount = None if price is None else weekly(price, quantity, item["frequency"])
        if item["coverage"] == "within aggregate":
            require(anchor is not None, "an item credited against the aggregate requires a reference price")
            included += weekly(anchor, quantity, item["frequency"])
            repriced_included += amount
        if amount is None:
            missing.append(item["name"])
        else:
            subtotal += amount
        lines.append({**item, "item_id": item_id, "applied_quantity": quantity, "applied_unit_gbp": gbp(price),
                      "applied_price_vintage": f["period"] if item_id in overrides else item["price_vintage"],
                      "price_basis": "synthetic scenario override" if item_id in overrides else item["source"],
                      "applied_weekly_gbp": gbp(amount)})
    residual = benchmark - included
    require(residual >= 0, "itemised reference amounts exceed the published family total")
    return subtotal, residual, residual + repriced_included, missing, lines


def shoe_cash(window, items, benefit, period):
    """A closed synthetic cash window, with same-day receipts available before purchase."""
    fields(window, ("opens", "opening_gbp", "purchase_on", "purchase_item", "receipt", "receipt_on", "other_cash_flows"))
    require(window["other_cash_flows"] == "none through purchase", "a complete cash window is required")
    opens, due, received = (window[k] for k in ("opens", "purchase_on", "receipt_on"))
    require(type(opens) is date and type(due) is date and opens <= due and due.isoformat()[:7] == period,
            "invalid cash window dates")
    require(received == "unknown" or type(received) is date and received >= opens, "invalid receipt date")
    require(window["receipt"] == "child_benefit", "cash window requires one weekly Child Benefit receipt")
    purchase = next((i for i in items if i["item_id"] == window["purchase_item"]), None)
    require(purchase and purchase["item_id"] == "shoes" and purchase["coverage"] == "within aggregate",
            "cash test requires school shoes already included in the basket")
    opening = optional_money(window["opening_gbp"])
    reasons = []
    if opening is None:
        reasons.append("opening cash unknown")
    if received == "unknown":
        reasons.append("Child Benefit receipt date unknown")
    available = None if reasons else opening + (benefit if received <= due else 0)
    price = pence(purchase["applied_unit_gbp"])
    can_pay = None if available is None else available >= price
    return dict(opens=opens, opening_gbp=gbp(opening), payer="HMRC", recipient="parent", receipt="Child Benefit",
                receipt_gbp=gbp(benefit), receipt_on=None if received == "unknown" else received,
                due=due, purchase_item=purchase["item_id"], bill_gbp=gbp(price), payee="shoe retailer",
                available_before_purchase_gbp=gbp(available), can_pay_on_due_date=can_pay,
                cash_still_needed_gbp=None if available is None else gbp(max(0, price - available)),
                unresolved_reason=", ".join(reasons), extra_weekly_need_gbp="0.00")


def evaluate(f, options, prices, child_rate, overrides):
    design = options["design"]
    require(design in OPTIONS, "unknown child provision design")
    cut = pence(options.get("weekly_cut_gbp", "0"))
    require("weekly_cut_gbp" not in options or design == "integrated", "payment cut requires integration")
    benchmark = prices["benchmark"]
    adult, family = (pence(benchmark[k]) for k in ("adult_gbp", "family_gbp"))
    adult_income = pence(f["hypothetical_adult_income_gbp"])
    require(adult_income == adult, "matched example requires hypothetical income covering the adult basket")
    subtotal, residual, ordinary_need, missing, items = price_basket(f, prices["item"], family, overrides)
    known_need = subtotal + residual
    kids = len(f["children_ages"])
    ordinary = weekly(child_rate, kids, "monthly")
    cb = prices["child_benefit"]
    benefit = pence(cb["eldest_gbp"]) + (kids - 1) * pence(cb["additional_gbp"])
    require(cut <= ordinary, "payment cut exceeds child provision")
    external = {k: pence(f[k + "_gbp"]) for k in ("disability_addition", "childcare_reimbursement")}
    maintenance = optional_money(f["maintenance_received_gbp"])
    costs = {k: pence(f[k + "_gbp"]) for k in COSTS}
    base = dict(visible_child=ordinary, integrated_child=0, needs_top_up=0, child_benefit=benefit,
                maintenance_received=maintenance, **external)
    pay = base.copy()
    supplement = max(0, family - adult - benefit)
    if design in ("integrated", "supplement"):
        pay.update(visible_child=0, integrated_child=ordinary - cut if design == "integrated" else supplement)
    elif design == "hybrid":
        pay["needs_top_up"] = max(0, supplement - ordinary)
    elif design == "recalculate":
        pay["needs_top_up"] = max(0, ordinary_need - adult - ordinary - benefit)
    ledger = []
    for key, payer in RECEIPTS.items():
        # The maintenance input is shared on both sides, even if the actual receipt is unknown.
        change = 0
        if pay[key] != base[key]:
            change = None if pay[key] is None else pay[key] - base[key]
        ledger.append(dict(component=key, payer=payer, recipient="parent",
                           reference_weekly_gbp=gbp(base[key]), weekly_equivalent_gbp=gbp(pay[key]),
                           change_weekly_gbp=gbp(change)))
    dwp = [v for k, v in pay.items() if RECEIPTS[k] == "DWP"]
    dwp_total = None if None in dwp else sum(dwp)
    reference_dwp = sum(v for k, v in base.items() if RECEIPTS[k] == "DWP")
    change = None if dwp_total is None else dwp_total - reference_dwp
    known_resources = adult_income + sum(v for v in pay.values() if v is not None)
    resources = None if None in pay.values() else known_resources
    reference_resources = None if maintenance is None else adult_income + sum(base.values()) - sum(costs.values())
    # Reference prices and the separate statement for the same family, including any additional needs.
    if overrides:
        ref_subtotal, ref_residual, _, ref_missing, _ = price_basket(f, prices["item"], family, {})
    else:
        ref_subtotal, ref_residual, ref_missing = subtotal, residual, missing
    reference_gap = (None if ref_missing or reference_resources is None else
                     max(0, ref_subtotal + ref_residual - reference_resources))
    comparable = None if resources is None else resources - sum(costs.values())
    gap = None if missing or comparable is None else max(0, known_need - comparable)
    if gap is not None and reference_gap is not None:
        gap_change = gap - reference_gap
    elif change == 0 and missing == ref_missing and known_need == ref_subtotal + ref_residual:
        gap_change = 0
    else:
        gap_change = None
    reasons = [f"unpriced need: {item}" for item in missing]
    if maintenance is None:
        reasons.append("child maintenance actually received unknown")
    row = dict(design=design, option_id=OPTIONS[design], hypothetical_adult_income_gbp=gbp(adult_income),
               adult_benchmark_gbp=gbp(adult), family_benchmark_gbp=gbp(family), family_increment_gbp=gbp(family - adult),
               **{k + "_gbp": gbp(v) for k, v in pay.items()}, **{k + "_gbp": gbp(v) for k, v in costs.items()},
               priced_items_gbp=gbp(subtotal), unitemised_aggregate_gbp=gbp(residual),
               ordinary_basket_need_gbp=gbp(ordinary_need), known_need_gbp=gbp(known_need), full_need_gbp=None if missing else gbp(known_need),
               known_resources_including_baseline_gbp=gbp(known_resources),
               resources_including_baseline_gbp=gbp(resources), comparable_resources_gbp=gbp(comparable),
               shortfall_gbp=gbp(gap), reference_shortfall_gbp=gbp(reference_gap),
               change_shortfall_gbp=gbp(gap_change),
               dwp_child_transfers_gbp=gbp(dwp_total),
               change_dwp_gbp=gbp(change), change_hmrc_gbp="0.00", change_maintenance_gbp="0.00",
               change_household_receipts_gbp=gbp(change), unresolved_reason=", ".join(reasons))
    cash = None
    if "cash_window" in f:
        cash = shoe_cash(f["cash_window"], items, benefit, f["period"])
    return row, ledger, items, cash
