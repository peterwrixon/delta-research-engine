"""Dated cash-to-contract bridge and bounded fiscal reporting views."""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from itertools import groupby
import json

from .assets import rounded
from .bundle import digest, require_checkout
from .fiscal_history import FRAMEWORK_SOURCES, PASS3, PUB003, PUB005, REGISTER, frozen_evidence, historical, read_rows
from .lending import Appraisal, CASH_FIELDS, Contract, dated, known_sum, rate, replay
from .lending_report import STOCK_FIELDS, period_totals
from .local_comparison import save_comparison
from .payment_schedule import require
from .report import gbp


T15_COMMIT = "ea9dc3b52e47921927b49a94a22e370e710001e5"
T15_MANIFESTS = {
    "mortgage": "2349e7010f1203465b5ae2e312c7fc39efab701d7aa894a621a9774df1825852",
    "assets": "acf845d107bef72eca5c6719d7c901efd9bf219786c6ff6e7c9763877dc7e8f5",
}
CASES = {"mortgage": ("HH-01", "HH-02", "unknown-cash"), "assets": ("HH-04-grant", "HH-04-mixed")}
PUBLIC = frozenset(("mortgage fund", "asset fund", "test department", "test council"))
BOUNDARY = "fixture public funds and test department/council"
PRICE_BASIS = "nominal GBP pence at posting date"
RECEIPTS = {"collect": "income collection", "sale": "sale recovery", "voluntary": "voluntary receipt",
            "settle": "settlement receipt", "death": "estate receipt"}
LOAN_FIELDS = STOCK_FIELDS + CASH_FIELDS


def fiscal_year(day):
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}/{(start + 1) % 100:02d}"


def optional_int(value):
    return None if value == "" else int(value)


def reviewed_payloads(path, expected, *, checkpoint="T15"):
    raw = (path / "sha256.json").read_bytes()
    require(digest(raw) == expected, f"{path.name}: {checkpoint} manifest differs from the reviewed checkpoint")
    manifest = json.loads(raw)
    require(set(manifest) == {p.name for p in path.iterdir()} - {"sha256.json"},
            f"{path.name}: {checkpoint} payload inventory mismatch")
    payloads = {}
    for filename, checksum in manifest.items():
        data = (path / filename).read_bytes()
        require(digest(data) == checksum, f"{path.name}/{filename}: {checkpoint} payload digest mismatch")
        payloads[filename] = data
    return payloads


def split_cash(transactions):
    """Expand canonical transactions into signed entity legs and one consolidated leg."""
    posts, ids = [], set()
    for row in transactions:
        key = row["transaction_id"]
        require(key not in ids, "duplicate cash transaction ID")
        ids.add(key)
        paid = row["payer"] in PUBLIC
        received = row["payee"] in PUBLIC
        require(row["payer"] != row["payee"], "cash transaction has identical payer and payee")
        amount = row["amount"]
        require(amount is None or type(amount) is int and amount >= 0, "cash transaction amount must be unsigned pence")
        legs = [(row["payer"], -1)] if paid else []
        if received:
            legs.append((row["payee"], 1))
        rule = "inapplicable" if not legs else "eliminated" if paid and received else "external"
        for entity, sign in legs:
            posts.append(post(row, entity, "entity", amount, sign))
        if rule == "external":
            posts.append(post(row, "consolidated public bodies", "consolidated", amount, legs[0][1]))
        elif rule == "eliminated":
            posts.append(post(row, "consolidated public bodies", "consolidated", 0, 1, "eliminated"))
        row.update(boundary_status=rule, consolidation_boundary=BOUNDARY)
    return posts


def post(row, entity, scope, amount, sign, status=None):
    return dict(
        case=row["case"], transaction_id=row["transaction_id"], reporting_entity=entity, scope=scope,
        fiscal_year=fiscal_year(row["date"]), recognition_date=row["date"], category=row["category"],
        cash=None if amount is None else sign * amount, status=status or ("open" if amount is None else "posted"),
        price_basis=PRICE_BASIS,
    )


def transaction(case, key, day, payer, payee, purpose, amount, source, appraisal):
    return dict(
        case=case, transaction_id=key, date=day, payer=payer, payee=payee,
        category=RECEIPTS.get(purpose, purpose), source=source, amount=amount,
        amount_status="open" if amount is None else "posted", price_basis=PRICE_BASIS,
        pv_amount=appraisal.pv(amount, day),
    )


def read_case(payloads, application, key, appraisal):
    case, = (row for row in read_rows(payloads["cases.csv"]) if row["case"] == key)
    cash = []
    for i, row in enumerate(read_rows(payloads["cash.csv"]), start=2):
        if row["case"] != key:
            continue
        day = dated(row["date"])
        source = f"T15 {application}/cash.csv:{i}"
        tx = transaction(key, source, day, row["payer"], row["payee"], row["purpose"],
                         optional_int(row["amount"]), row["source"], appraisal)
        require(tx["pv_amount"] == optional_int(row["pv_amount"]), f"{source}: PV differs")
        cash.append(tx)
    ledger = []
    for i, row in enumerate(read_rows(payloads["loan_events.csv"]), start=2):
        if row["case"] == key:
            ledger.append(dict(
                case=key, event_id=row["event_id"], kind=row["kind"], status=row["status"],
                date=dated(row["date"]), sequence=int(row["sequence"]), source=f"T15 {application}/loan_events.csv:{i}",
                **{field: optional_int(row[field]) for field in LOAN_FIELDS},
            ))
    compare_calendar(ledger, [row for row in read_rows(payloads["loan_periods.csv"]) if row["case"] == key])
    return case, cash, ledger


def compare_calendar(ledger, calendar):
    derived = {year: period_totals(list(group))
               for year, group in groupby(ledger, key=lambda event: event["date"].year)}
    require(len(derived) == len(calendar), "T15 calendar periods and event years differ")
    for row in calendar:
        year = int(row["year"])
        require(year in derived, "unexpected or repeated T15 calendar period")
        require(derived.pop(year) == {key: optional_int(row[key]) for key in LOAN_FIELDS},
                f"T15 calendar figures do not reconcile for {row['case']} {year}")


def reconcile_case(case, transactions, ledger):
    key = case["case"]
    observation = dated(case["observation_date"])
    coverage = dated(case["observed_through"]) if case["observed_through"] else None
    require(coverage is None or coverage <= observation, f"{key}: coverage after observation")
    require(all(tx["date"] <= observation for tx in transactions), f"{key}: cash after observation")
    require(all(event["date"] <= observation and (coverage is None or event["date"] <= coverage) for event in ledger),
            f"{key}: contractual event after cutoff")
    order = [(row["date"], row["sequence"]) for row in ledger]
    require(order == sorted(set(order)), f"{key}: duplicate or unordered loan events")
    require(len({row["event_id"] for row in ledger}) == len(ledger), f"{key}: duplicate loan event ID")

    by_day = defaultdict(list)
    previous = 0
    for row in ledger:
        by_day[row["date"]].append(row)
        require(previous == row["opening_balance"], f"{key}: discontinuity in contractual balances")
        previous = row["closing_balance"]
        due = known_sum(row[k] for k in ("opening_balance", "advance", "interest", "indexation"))
        if previous is not None:
            require(due is not None and row["net_receipts"] is not None and row["remission"] is not None
                    and due - row["net_receipts"] - row["remission"] == previous,
                    f"{key}: contractual balance does not reconcile")
            require(row["opening_principal"] + row["opening_interest"] == row["opening_balance"]
                    and row["closing_principal"] + row["closing_interest"] == previous
                    and row["opening_principal"] + row["advance"] + row["indexation"] - row["principal_receipts"]
                    - row["principal_remission"] == row["closing_principal"]
                    and row["opening_interest"] + row["interest"] - row["interest_receipts"]
                    - row["interest_remission"] == row["closing_interest"],
                    f"{key}: principal and interest subledgers do not reconcile")
        if row["net_receipts"] is not None:
            require(row["gross_receipts"] - row["refunds"] == row["net_receipts"]
                    and row["net_receipts"] - row["advance"] == row["cash_to_lender"]
                    and row["principal_receipts"] + row["interest_receipts"] == row["net_receipts"],
                    f"{key}: contractual receipt sign or allocation does not reconcile")

    lender = case["public_payer"]
    cash_by_day = defaultdict(list)
    external = []
    for tx in transactions:
        category = tx["category"]
        cash = tx["amount"]
        if tx["payer"] == lender and category == "advance":
            cash_by_day[tx["date"]].append(("advance", cash))
        elif tx["payee"] == lender and category in RECEIPTS.values():
            cash_by_day[tx["date"]].append(("gross_receipts", cash))
        elif tx["payer"] == lender and category == "refund":
            cash_by_day[tx["date"]].append(("refunds", cash))
        if tx["boundary_status"] == "external":
            external.append(tx)
    daily = []
    for day in sorted(by_day.keys() | cash_by_day.keys()):
        for key_col in ("advance", "gross_receipts", "refunds"):
            observed = known_sum(amount for kind, amount in cash_by_day[day] if kind == key_col)
            contractual = known_sum(row[key_col] for row in by_day[day])
            if contractual is not None:
                require(observed == contractual, f"{key} {day}: {key_col} cash and contract differ")
            daily.append(dict(
                case=key, date=day, fiscal_year=fiscal_year(day), category=key_col,
                observed_cash=observed, contractual_movement=contractual,
                status="open" if contractual is None else "reconciled",
            ))

    outflows = [tx for tx in external if tx["payer"] in PUBLIC and tx["category"] != "refund"]
    collections = [tx for tx in external if tx["payee"] in PUBLIC]
    refunds = [tx for tx in external if tx["payer"] in PUBLIC and tx["category"] == "refund"]
    known_advance = sum(tx["amount"] for tx in outflows if tx["category"] == "advance" and tx["amount"] is not None)
    known_grant = sum(tx["amount"] for tx in outflows if tx["category"] == "grant" and tx["amount"] is not None)
    gross_out = known_sum(tx["amount"] for tx in outflows)
    received = known_sum(tx["amount"] for tx in collections)
    returned = known_sum(tx["amount"] for tx in refunds)
    net = None if coverage != observation or None in (received, returned) else received - returned
    closing = previous if coverage == observation else None
    cumulative = None if net is None or gross_out is None else net - gross_out
    last = next((r for r in reversed(ledger) if r["closing_balance"] is not None), None)
    latest_stock = last["closing_balance"] if last else 0 if not ledger and coverage else None
    latest_date = last["date"] if last else coverage if not ledger else None
    control = dict(known_public_advance=known_advance, known_public_grant=known_grant,
                   gross_public_out=gross_out, net_public_receipts=net, net_public_cash=cumulative,
                   closing_debt=closing, last_observed_debt=latest_stock)
    for field, total in control.items():
        require(total == optional_int(case[field]), f"{key}: T15 case control differs for {field}")
    require((latest_date.isoformat() if latest_date else "") == case["last_observed_debt_date"],
            f"{key}: last known balance date differs from T15")
    pv_out = known_sum(tx["pv_amount"] for tx in outflows)
    pv_in = known_sum(tx["pv_amount"] for tx in collections)
    pv_refunds = known_sum(tx["pv_amount"] for tx in refunds)
    pv_net = None if cumulative is None else pv_in - pv_refunds - pv_out
    return dict(
        case=key, comparator=case["comparator"], source=case["source"], rule_vintage=case["rule_vintage"],
        reporting_entity=lender, consolidation_boundary=BOUNDARY, price_basis=PRICE_BASIS,
        observation_date=observation, observed_through=coverage, last_balance_date=latest_date,
        supported_cash_status="open" if cumulative is None else "reconciled",
        closing_debt_status="open" if closing is None else "reconciled",
        known_disbursements_pv=pv_out, supported_net_cash_pv=pv_net, qualification=case["withhold"],
        **control,
    ), daily


def cash_years(posts, horizons):
    grouped = defaultdict(list)
    for row in posts:
        key = (row["case"], row["scope"], row["reporting_entity"], row["fiscal_year"], row["category"])
        grouped[key].append(row)
    result = []
    for (case, scope, entity, year, category), rows in sorted(grouped.items()):
        total = known_sum(r["cash"] for r in rows)
        end = date(int(year[:4]) + 1, 3, 31)
        covered = horizons.get(case)
        result.append(dict(
            case=case, scope=scope, reporting_entity=entity, fiscal_year=year, category=category,
            known_cash_subtotal=sum(r["cash"] for r in rows if r["cash"] is not None),
            total_for_listed_transactions=total, complete_fiscal_period_cash=total if covered and covered >= end else None,
            coverage_through=covered, price_basis=PRICE_BASIS,
            transaction_status="open" if total is None else "posted",
            fiscal_period_status="open" if total is None or not covered or covered < end else "covered",
        ))
    return result


def contract_years(case, ledger, coverage):
    for year, group in groupby(ledger, key=lambda event: fiscal_year(event["date"])):
        rows = list(group)
        end = date(int(year[:4]) + 1, 3, 31)
        totals = period_totals(rows)
        components = (
            ("closing_balance", "last_event_balance", "closing_stock"),
            ("closing_principal", "last_event_principal", "closing_principal"),
            ("closing_interest", "last_event_interest", "closing_interest"),
            ("total_unpaid_collectible", "last_event_unpaid_collectible", "total_unpaid_collectible"),
        )
        last_event = {last: totals.pop(source) for source, last, _ in components}
        covered = coverage is not None and coverage >= end
        closing = {stock: last_event[last] if covered else None for _, last, stock in components}
        yield dict(
            case=case, fiscal_year=year, first_event=rows[0]["date"], last_event=rows[-1]["date"],
            coverage_through=coverage, closing_stock_status="open" if closing["closing_stock"] is None else "covered",
            price_basis=PRICE_BASIS, **last_event, **closing, **totals,
        )


def accounts_control(basis, nominal, fair_value, ecl=None, fv_loss=None):
    require(0 <= fair_value <= nominal, "invalid conditional inception valuation")
    require((basis == "amortised cost" and ecl is not None and fv_loss is None) or
            (basis == "FVTPL" and fv_loss is not None and ecl is None),
            "use either incremental ECL or subsequent fair-value movement for the stated basis")
    subsequent = ecl if ecl is not None else fv_loss
    require(0 <= subsequent <= fair_value, "invalid conditional subsequent loss")
    return dict(
        basis=basis, posted_advance=nominal, assumed_initial_fair_value=fair_value,
        day_one_policy_loss=nominal - fair_value, incremental_ecl=ecl, subsequent_fair_value_loss=fv_loss,
        ecl_status="illustrative" if ecl is not None else "inapplicable",
        fair_value_movement_status="illustrative" if fv_loss is not None else "inapplicable",
        recognised_loss_before_remission=nominal - fair_value + subsequent,
        carrying_amount_before_remission=fair_value - subsequent,
    )


def controls(appraisal):
    d1, d2, d3 = map(dated, ("2026-11-23", "2027-04-01", "2027-09-30"))
    case = "control-consolidation"
    department, council = "test department", "test council"
    transfers = [
        (case, "control-transfer", d1, department, council, "intra-public funding", 8000),
        (case, "control-grant", d1, council, "test supplier", "grant", 8000),
        (case, "control-admin", d2, department, "test service provider", "administration", 500),
        ("control-guarantee", "control-call", d2, department, "test lender", "guarantee call", 5000),
        ("control-loan", "control-advance", d1, department, "test household", "advance", 10000),
    ]
    cash = [transaction(*item, source="T16 accounting control", appraisal=appraisal) for item in transfers]
    terms = Contract.read(dict(assessments={}, accruals={"posting": {"interest": "0.10", "indexation": "0"}},
                               sale_residual="disabled", death="write_off"))
    specs = [dict(id="issue", kind="advance", date=d1.isoformat(), amount=10000),
             dict(id="posting", kind="capitalise", date=d2.isoformat(), rule="posting"),
             dict(id="remission", kind="term_end", date=d3.isoformat())]
    ledger = [dict(case="control-loan", source="T16 contract replay", **row) for row in replay(terms, specs, appraisal)]
    partitions = []
    for label, share in (("full loan", 1), ("illustrative partition", Decimal("0.60")), ("full expenditure", 0)):
        f4 = rounded(10000 * Decimal(share))
        partitions.append(dict(
            case="control-loan", scenario=label, transaction_id="control-advance", recognition_date=d1,
            reporting_entity="hypothetical public-sector statistics",
            posted_public_cash=-10000, hypothetical_f4_origination=f4,
            hypothetical_nonfinancial_expenditure=10000 - f4, inception_psnb_increase=10000 - f4,
            status="conditional illustration", price_basis=PRICE_BASIS, source="P3-ESA §4.8; P3-ONS precedent",
        ))
    remission = ledger[-1]
    require(remission["kind"] == "term_end" and remission["closing_balance"] == 0
            and remission["cash_to_lender"] == 0 and remission["remission"] == remission["opening_balance"],
            "financial reporting control requires full noncash contractual remission")
    fr = []
    for basis, adjustment in (("amortised cost", {"ecl": 500}), ("FVTPL", {"fv_loss": 500})):
        measurement = accounts_control(basis, 10000, 8000, **adjustment)
        derecognition_loss = measurement["carrying_amount_before_remission"]
        fr.append(dict(
            case=remission["case"], transaction_id="control-advance", reporting_entity=department,
            initial_recognition_date=d1, subsequent_recognition_date=remission["date"],
            subsequent_recognition_order="before same-day contractual remission",
            derecognition_date=remission["date"], derecognition_event_id=remission["event_id"],
            contractual_remission=remission["remission"], derecognition_loss=derecognition_loss,
            derecognition_cash=remission["cash_to_lender"], closing_carrying_amount=0,
            total_recognised_loss=measurement["recognised_loss_before_remission"] + derecognition_loss,
            price_basis=PRICE_BASIS, status="conditional illustration", source="P3-FRMAN ch. 8 and IFRS 9 derecognition",
            qualification="The subsequent loss is incremental to the recognised concession. Expiry removes only "
            "the remaining carrying amount. FVTPL uses a single fair-value movement.",
            **measurement,
        ))
    guarantee = [
        dict(case="control-guarantee-uncalled", date=d1, reporting_entity=department, guaranteed_exposure=50000,
             call=None, cash_paid=0, status="uncalled; no transaction", accounting_value=None, price_basis=PRICE_BASIS),
        dict(case="control-guarantee", date=d2, reporting_entity=department, guaranteed_exposure=50000,
             call=5000, cash_paid=5000, status="posted", accounting_value=None, price_basis=PRICE_BASIS),
    ]
    return cash, ledger, dict(guarantees=guarantee, statistical_sensitivities=partitions,
                              financial_reporting_sensitivities=fr)


def framework_rows(summary, appraisal):
    case = summary["case"]
    entity = summary["reporting_entity"]
    groups = (
        ("departmental budget", "Capital DEL and AME", "P3-CBG ch. 8",
         "Agreed holder and instrument treatment for net lending, capitalised interest and capital transfers"),
        ("departmental budget", "Resource DEL and AME", "P3-CBG ch. 8",
         "Accrued interest, policy loss, impairment and administration with agreed budget mapping"),
        ("National Accounts", "F.4 loan origination and repayment", "P3-ESA §4.8; P3-ONS",
         "Cohort evidence at inception and an official decision on the loan component"),
        ("National Accounts", "Nonfinancial transfer and partition", "P3-ESA §4.8; P3-ONS",
         "Contractual contingencies, expected nonrepayment evidence and approved treatment"),
        ("National Accounts", "PSNB", "P3-C; P3-ESA; P3-ONS",
         "Sector, classification, transfer, accrued interest and valuation treatment; F.4 principal is financial"),
        ("National Accounts", "Current budget", "P3-C; P3-ESA",
         "Current spending and receipts, depreciation and separation of capital transfers"),
        ("National Accounts", "Net investment", "P3-C; P3-ESA",
         "Capital transfers and investment net of depreciation on a compatible perimeter"),
        ("National Accounts", "PSND", "P3-C; P3-ONS",
         "Financing and liquid assets; an illiquid household loan does not offset debt"),
        ("National Accounts", "PSNFL", "P3-C; P3-ONS",
         "Financing, statistical loan asset values and changes in holdings"),
        ("financial reporting", "Carrying amount and initial policy loss", "P3-FRMAN ch. 8",
         "Holder, enforceable terms, business model, cash-flow test and evidenced initial fair value"),
        ("financial reporting", "ECL or subsequent fair-value movement", "P3-FRMAN ch. 8",
         "Measurement basis and expected collectability; incremental ECL and FVTPL movement are alternative paths"),
        ("social appraisal", "Social costs and benefits", "P3-GB",
         "Matched counterfactual, real resource use, distribution and valuation"),
        ("social appraisal", "Economic circulation and downstream effects", "P3-C; P3-GB",
         "Causal and additional effects, price basis, time horizon and fiscal attribution"),
    )
    result = []
    for frame, measure, source, needs in groups:
        loan_measure = frame == "financial reporting" or measure.startswith("F.4")
        status = "inapplicable" if loan_measure and case == "HH-04-grant" else "open"
        result.append(dict(
            case=case, framework=frame, reporting_entity=entity if frame in ("departmental budget", "financial reporting")
            else "UK statistics (unassigned)" if frame == "National Accounts" else "social appraisal boundary unassigned",
            measure=measure, amount=None, recognition_date=None, observation_date=summary["observation_date"],
            status=status, source=source, evidence_needed="No loan exists in the grant arm" if status == "inapplicable" else needs,
            price_basis=PRICE_BASIS if frame != "social appraisal" else "real social price basis open",
        ))
    result.append(dict(
        case=case, framework="social appraisal", reporting_entity="consolidated public bodies",
        measure="Unverified offsets credited to primary comparison", amount=0, status="zero credit by convention",
        recognition_date=None, observation_date=summary["observation_date"], price_basis="no cash or resource effect scored",
        source="P3-C and D024", evidence_needed="Underlying effects remain unmeasured",
    ))
    result.append(dict(
        case=case, framework="cash illustration", reporting_entity="consolidated public bodies",
        measure="PV of supported net public cash", amount=summary["supported_net_cash_pv"],
        status=summary["supported_cash_status"], recognition_date=None, observation_date=summary["observation_date"],
        valuation_date=appraisal.base, price_basis="nominal cash discounted ACT/365 at " + str(appraisal.discount_rate),
        source="T15 cash date and appraisal terms", evidence_needed="Complete dated cash coverage",
    ))
    return result


def fixture_report(cases, sensitivity):
    lines = [
        "# T16 selected household cash and contractual reconciliation", "",
        "Public inflows are positive. Each case and financing arm has its own cash and contractual record.",
        "", "| Case | Known advances | Known grants | Supported net public cash | Closing debt | Last known debt and date |",
        "|---|---:|---:|---:|---:|---|",
    ]

    def pounds(amount):
        return "open" if amount is None else gbp(amount)

    for row in cases:
        amounts = [pounds(row[k]) for k in ("known_public_advance", "known_public_grant", "net_public_cash", "closing_debt")]
        lines.append("| " + " | ".join([
            row["case"], *amounts, f"{pounds(row['last_observed_debt'])} on {row['last_balance_date']}",
        ]) + " |")
    lines += [
        "", "HH-02 has equal and opposite public net cash and closing debt because its opening debt is zero, "
        "the advance is the only public outflow, and no interest, remission or other noncash movement posts.",
        "HH-04 shows £30 more cash received on mixed finance at the comparison date and £70 of debt still outstanding.",
        f"HH-03 shows £{gbp(sensitivity['expected_immediate'])} expected immediate repair-route cash at 40% success "
        f"against £{gbp(sensitivity['direct_invoice'])} direct replacement. Cash posted by this sensitivity is £0.",
        "", "Framework figures for the household cases remain open. The statistical control posts the same "
        "£100 advance under three assumptions. The illustrative partition assigns £60 to F.4 and £40 to "
        "nonfinancial expenditure. The financial reporting control illustrates a £20 initial loss and £5 "
        "incremental loss under either measurement path. On 30 September 2027 the £75 carrying amount is measured "
        "before remission. Expiry derecognises that £75 without cash and leaves a £0 carrying amount. "
        "Social costs, benefits and circulation remain open. "
        "Unverified offsets receive £0 credit.",
        "", f"[PUB-005 claim register]({PUB005})",
    ]
    return "\n".join(lines) + "\n"


def run_fiscal(args, root):
    require_checkout(root)
    cells, locators, sources = frozen_evidence(args.pass3)
    pinned_stdout = (root / "legacy/L01/pinned/replayed_stdout.md").read_bytes()
    historical_tables, historical_md = historical(cells, locators, pinned_stdout)
    all_cash, all_ledger, summaries, daily, fiscal_loans, frameworks, posts = [], [], [], [], [], [], []
    coverage_by_case = {}
    appraisal = None
    for app, keys in CASES.items():
        payloads = reviewed_payloads(args.applications / app, T15_MANIFESTS[app])
        terms = json.loads(payloads["provenance.json"])["effective_inputs"]["terms"]
        valuation = Appraisal(dated(terms["valuation_date"]), rate(terms["nominal_annual_discount"], 0))
        require(appraisal is None or appraisal == valuation, "T15 application discount bases differ")
        appraisal = valuation
        for key in keys:
            case, cash, ledger = read_case(payloads, app, key, appraisal)
            posts.extend(split_cash(cash))
            summary, checks = reconcile_case(case, cash, ledger)
            summaries.append(summary)
            coverage_by_case[key] = summary["observed_through"]
            all_cash.extend(cash)
            all_ledger.extend(dict(**row, fiscal_year=fiscal_year(row["date"]), price_basis=PRICE_BASIS)
                              for row in ledger)
            daily.extend(checks)
            fiscal_loans.extend(contract_years(key, ledger, coverage_by_case[key]))
            frameworks.extend(framework_rows(summary, appraisal))
    repair, = (row for row in read_rows(payloads["repair_sensitivity.csv"]) if row["success_percent"] == "40")
    sensitivity = dict(case="HH-03", success_percent=40, expected_immediate=int(repair["expected_immediate"]),
                       direct_invoice=int(repair["direct_invoice"]), booked_cash=0,
                       source="T15 assets/repair_sensitivity.csv (40% row), Pass 3 HH-03",
                       period="immediate route-cost illustration", price_basis=PRICE_BASIS)
    control_cash, control_ledger, sensitivities = controls(appraisal)
    posts.extend(split_cash(control_cash))
    all_cash.extend(control_cash)
    all_ledger.extend(dict(**row, fiscal_year=fiscal_year(row["date"]), price_basis=PRICE_BASIS)
                      for row in control_ledger)
    fiscal_loans.extend(contract_years("control-loan", control_ledger, control_ledger[-1]["date"]))
    posting_years = cash_years(posts, coverage_by_case)
    control_cash_total = sum(row["cash"] for row in posts if row["case"] == "control-consolidation"
                             and row["scope"] == "consolidated")
    expected_net = next(row["amount"] for row in control_cash if row["transaction_id"] == "control-advance")
    guarantee_posted = sum(row["cash"] for row in posts
                           if row["category"] == "guarantee call" and row["scope"] == "consolidated")
    require(control_cash_total == -8500 and guarantee_posted == -sum(row["cash_paid"] for row in sensitivities["guarantees"])
            and sum(row["cash_to_lender"] for row in control_ledger) == -expected_net, "fixture accounting controls failed")
    assets = {row["case"]: row for row in summaries if row["case"].startswith("HH-04")}
    grant, mixed = (assets[key] for key in ("HH-04-grant", "HH-04-mixed"))
    arms = dict(
        comparison="HH-04 mixed minus all-grant", coverage_date=mixed["observation_date"],
        difference_public_net_cash=mixed["net_public_cash"] - grant["net_public_cash"],
        difference_closing_contractual_debt=mixed["closing_debt"] - grant["closing_debt"],
        price_basis=PRICE_BASIS, status="bounded fixture comparison",
    )
    save_comparison(root, args.output / "fixtures", dict(
        cases=summaries, cash_transactions=all_cash, public_cash=posts, cash_fiscal_years=posting_years,
        contractual_events=all_ledger, contractual_fiscal_years=fiscal_loans, cash_contract_checks=daily,
        framework_views=frameworks, repair_sensitivity=[sensitivity], counterfactual_comparison=[arms],
        **sensitivities,
    ), fixture_report(summaries, sensitivity), dict(
        t15_commit=T15_COMMIT, t15_manifest_sha256=T15_MANIFESTS, pass3_sha256=PASS3,
        sources=[row for row in sources if row["source_id"] in FRAMEWORK_SOURCES],
        claim_register=PUB005, consolidation_boundary=BOUNDARY, accrual_basis="date of contractual event; official entries open",
        fiscal_period="1 April to 31 March", cash_sign="public receipts positive, payments negative",
        valuation_date=appraisal.base, nominal_annual_discount=str(appraisal.discount_rate),
        price_basis=PRICE_BASIS, zero_unverified_offsets=True,
    ))
    save_comparison(root, args.output / "historical", historical_tables, historical_md, dict(
        pass3_sha256=PASS3, source_members=["P3-H_legacy_printed_cells.csv", "P3-H_historical_numeric_locators.csv"],
        pinned_derivation_note=dict(path="legacy/L01/pinned/replayed_stdout.md", sha256=digest(pinned_stdout)),
        assurance_schedule=PUB003, original_reconciliation=REGISTER,
        reporting_perimeter="historical DELTA model perimeter as printed",
        sign="gross less comparator; residual is printed minus reconstructed at printed precision",
        price_basis="historical source basis; separate annual and Year 1 presentations",
    ))
