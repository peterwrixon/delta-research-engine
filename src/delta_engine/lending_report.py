"""Bounded borrower, calendar-period and cohort outputs for the lending CLI."""

from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby

from .bundle import require_checkout
from .inputs import fields, label
from .lending import Appraisal, CASH_FIELDS, Contract, dated, known_sum, rate, replay
from .local_comparison import read_input, save_comparison
from .payment_schedule import require
from .report import gbp


STOCK_FIELDS = ("opening_principal", "opening_interest", "opening_balance",
                "closing_principal", "closing_interest", "closing_balance",
                "total_unpaid_collectible")


def period_totals(rows):
    return {
        **{key: rows[0][key] for key in STOCK_FIELDS[:3]},
        **{key: rows[-1][key] for key in STOCK_FIELDS[3:]},
        **{key: known_sum(row[key] for row in rows) for key in CASH_FIELDS},
    }


def ratio(numerator, denominator):
    if numerator is None or not denominator:
        return None
    return str((Decimal(numerator) / denominator).quantize(Decimal("0.000001"), ROUND_HALF_UP))


def run_lending(args, root):
    require_checkout(root)
    config, terms_hash = read_input(args.terms)
    cases, cases_hash = read_input(args.cases)
    fields(config, ("appraisal", "contracts"))
    fields(config["appraisal"], ("valuation_date", "nominal_annual_discount"))
    appraisal = Appraisal(dated(config["appraisal"]["valuation_date"]),
                          rate(config["appraisal"]["nominal_annual_discount"], 0))
    contracts = {key: Contract.read(value) for key, value in config["contracts"].items()}
    require(isinstance(cases, list) and cases, "expected a nonempty borrower list")
    ids = set()
    for case in cases:
        fields(case, ("borrower", "cohort", "contract", "source", "events"))
        for name in ("borrower", "cohort", "contract", "source"):
            label(case[name], name)
        require(case["borrower"] not in ids, "duplicate borrower ID")
        ids.add(case["borrower"])

    events, periods, borrowers, cohorts = [], [], [], []
    for case in sorted(cases, key=lambda c: (c["cohort"], c["borrower"])):
        identity = {key: case[key] for key in ("cohort", "borrower", "contract", "source")}
        rows = replay(contracts[case["contract"]], case["events"], appraisal)
        events.extend({**identity, **row} for row in rows)
        for year, group in groupby(rows, key=lambda row: row["date"].year):
            periods.append(dict(**identity, year=year, **period_totals(list(group))))
        borrowers.append(dict(**identity, first_event=rows[0]["date"], last_event=rows[-1]["date"],
                              **period_totals(rows)))
    for cohort, group in groupby(borrowers, key=lambda row: row["cohort"]):
        members = list(group)
        totals = {key: known_sum(row[key] for row in members) for key in STOCK_FIELDS + CASH_FIELDS}
        cohorts.append(dict(
            cohort=cohort, borrowers=len(members), **totals,
            nominal_net_receipts_including_interest_over_advances=ratio(totals["net_receipts"], totals["advance"]),
            pv_net_receipts_including_interest_over_pv_advances=ratio(totals["pv_net_receipts"], totals["pv_advance"]),
        ))

    lines = [
        "# Illustrative income-contingent loans",
        "",
        "Selected unweighted borrower histories in nominal GBP. Net receipts include interest and deduct refunds.",
        "Discounted cash uses nominal GBP at the stated valuation date and discount rate.",
        "",
        "| Cohort | Borrowers | Advances | Net receipts | PV advances | PV net receipts | Closing debt | Unpaid collectible | Remission |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in cohorts:
        amounts = (row[key] for key in (
            "advance", "net_receipts", "pv_advance", "pv_net_receipts",
            "closing_balance", "total_unpaid_collectible", "remission",
        ))
        cells = ["unknown" if value is None else gbp(value) for value in amounts]
        lines.append("| " + " | ".join([row["cohort"], str(row["borrowers"]), *cells]) + " |")
    save_comparison(
        root, args.output, dict(events=events, periods=periods, borrowers=borrowers, cohorts=cohorts),
        "\n".join(lines) + "\n",
        dict(
            inputs=dict(cases=cases_hash, terms=terms_hash),
            effective_inputs=dict(terms=config, cases=cases),
            status="illustrative unweighted fixtures",
            money="integer nominal GBP pence; round half up at assessment, capitalisation and event PV",
            order="calendar date then ascending sequence; capitalisation uses balances immediately before posting",
            cash="lender perspective; refunds positive in refunds, negative in net receipts",
            discount="annual effective nominal rate, ACT/365 from valuation date, with no separate deflator",
            frozen_pass3_sha256="2afb45aee6c218210db7f19a0837ff805901b31ff097d2058a379288d36c2fb3",
        ),
    )
