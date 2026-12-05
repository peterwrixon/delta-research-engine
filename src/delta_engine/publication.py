"""Private publication candidates from the independently reviewed T16 bundles."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json

from .bundle import digest, require_checkout
from .fiscal import optional_int, reviewed_payloads
from .fiscal_history import PUB003, PUB005, REGISTER, read_rows
from .local_comparison import save_comparison
from .payment_schedule import require
from .report import gbp


SOURCE_COMMIT = "ca4dd72c82326f6e922dd76132d3bfccf417a664"
SOURCE_MANIFESTS = {
    "fixtures": "feb23cf4db4c20d702d01c8725e7dcef94da882e980bf4d15444f4231a99b574",
    "historical": "cdeeb15fc8d8e89847cc5e89d2ce93a63bb9b8390821962f55ddc1d8da1ee135",
}
REVIEW_SHA256 = "f9f7459f0394b775997abd3eeacf1981170b81d11f749205f77ad61874a86a26"
EXPECTED = REGISTER.replace("200111", "200113")
GOV = "https://docs.google.com/document/d/1OAw7zLFhNsHf_iqzcConSJcavfDJjqeN-NBO4GikQNk/edit"
DEPENDENCIES = "https://docs.google.com/document/d/1vTVg0BG6Ia-iFKcsNW-h9Be_LH4Zxdtjqis4kiz5DAg/edit"

HIST = "T19-01"
ASSET = "T19-02"
REPAIR = "T19-03"
MORTGAGE = "T19-04"
CONTROLS = "T19-05"
TITLES = {
    HIST: "Historical welfare reconciliation",
    ASSET: "HH-04 household asset finance",
    REPAIR: "HH-03 repair sensitivity",
    MORTGAGE: "Mortgage arrears finance",
    CONTROLS: "Accounting controls and offset convention",
}
PUBLICATIONS = {
    HIST: "PUB-003, PUB-007", ASSET: "PUB-004", REPAIR: "PUB-004",
    MORTGAGE: "PUB-005", CONTROLS: "PUB-007, PUB-015",
}
FIXTURE_SCOPE = "one invented case per arm"
CONDITIONAL = "hypothetical control"
PUBLIC_SIGN = "receipts positive, payments negative"
CASH_CAPTION = "Cash is in nominal pounds (GBP). Public inflows are positive and payments are negative."
TABLE_CAPTIONS = {
    ASSET: CASH_CAPTION + " Installer totals and cumulative net cash summarise the component flows within each arm.",
    REPAIR: "Immediate scenario costs are shown as positive amounts in nominal pounds (GBP). The success rate is a "
            "percentage. Booked cash uses public inflows as positive and payments as negative.",
    MORTGAGE: CASH_CAPTION + " Net cash summarises the dated flows. Contractual balances are stocks.",
    CONTROLS: CASH_CAPTION + " Consolidated cash summarises the two entity legs. Each statistical treatment "
              "uses the same advance.",
}
CASH_VINTAGE = "T15 2026-12-05 terms, reviewed T16"
EXAMPLE = "independently reviewed bounded fixture"


@dataclass(frozen=True)
class Row:
    bundle: str
    file: str
    line: int
    values: dict

    def locator(self, field=None):
        return f"{self.bundle}/{self.file}:{self.line}" + (f"#{field}" if field else "")


def load_rows(bundles):
    return {
        (bundle, name): [Row(bundle, name, i, values)
                         for i, values in enumerate(read_rows(raw), start=2)]
        for bundle, payloads in bundles.items()
        for name, raw in payloads.items() if name.endswith(".csv")
    }


def pick(rows, file, *, bundle="fixtures", **keys):
    matched = [row for row in rows[bundle, file] if all(row.values[key] == value for key, value in keys.items())]
    require(len(matched) == 1, f"{bundle}/{file}: expected one T16 source row for {keys}")
    return matched[0]


def figure(table, key, measure, src, field, *, scenario, comparator, period, caveat,
           evidence=EXAMPLE, vintage=CASH_VINTAGE, scope=FIXTURE_SCOPE, status=None,
           sign="nonnegative amount or stock", unit="GBP", sign_multiplier=1, supporting="", geography="unassigned",
           price_basis=None):
    value = optional_int(src.values[field])
    state = status or ("open" if value is None else "reported")
    require((value is None) == (state in ("open", "inapplicable")), f"{key}: inconsistent value and status")
    if value is not None:
        value *= sign_multiplier
        value = gbp(value) if unit == "GBP" else str(value)
    return dict(
        table_id=table, row_id=f"{table}/{key}", publication_ids=PUBLICATIONS[table],
        measure=measure, scenario=scenario, comparator=comparator, value=value, unit=unit,
        value_status=state, evidence_status=evidence, population_scope=scope, geography=geography, period_or_date=period,
        sign_convention=sign, source_sign_multiplier=sign_multiplier,
        price_basis=price_basis or ("nominal GBP" if unit == "GBP" else "inapplicable"),
        source_unit="GBP pence" if unit == "GBP" else unit,
        source_price_basis=src.values.get("price_basis") if unit == "GBP" else None,
        source_version=vintage, source_locator=src.locator(field), supporting_evidence=supporting,
        model_commit=SOURCE_COMMIT, bundle_manifest_sha256=SOURCE_MANIFESTS[src.bundle], caveat=caveat,
    )


def amount(src, field):
    return optional_int(src.values[field])


def ensure_treatment(src, expected):
    require(src.values["status"] == expected, f"{src.locator()}: source status does not support this candidate")


def historical_rows(rows):
    output = []
    for row in rows["historical", "reconciliation.csv"]:
        info = row.values
        require(info["scope"] == "historical national DELTA model, as printed" and info["period"] in {
            "annual presentation", "annual presentation with unresolved Year 1 inclusion", "Year 1 (2026/27)",
        }, "historical arithmetic requires its printed scope and historical period")
        caveat = info["qualification"]
        if info["printed_scope_qualifier"]:
            caveat = f"Printed “{info['printed_scope_qualifier']}”. {caveat}"
        output.append(dict(
            table_id=HIST, row_id=f"{HIST}/" + info["vintage"].split()[0] + "/" + info["presentation"],
            publication_ids=PUBLICATIONS[HIST], scenario=info["vintage"], comparator="historical comparator as printed",
            measure=info["presentation"], arithmetic=info["formula"], value=info["calculated_gbp_bn"],
            rounded_value=info["calculated_at_printed_precision_gbp_bn"], printed_value=info["printed_gbp_bn"] or None,
            printed_status="reported" if info["printed_gbp_bn"] else "inapplicable",
            residual=info["unexplained_difference_gbp_bn"] or None,
            residual_status="reported" if info["unexplained_difference_gbp_bn"] else "inapplicable",
            unit=info["unit"], value_status="reported", evidence_status="historical arithmetic",
            population_scope=info["scope"], geography="historical national perimeter, geography not independently verified",
            period_or_date=info["period"],
            sign_convention="gross less comparator; residual is printed minus reconstructed",
            price_basis=info["price_basis"], source_version=info["vintage"], source_locator=row.locator(),
            supporting_evidence=info["source"], model_commit=SOURCE_COMMIT,
            bundle_manifest_sha256=SOURCE_MANIFESTS[row.bundle], caveat=caveat,
        ))
    return output


def cash_row(rows, case, category):
    return pick(rows, "cash_transactions.csv", case=case, category=category, boundary_status="external")


def case_figures(table, case, arms, specs, caveat, *, scope=FIXTURE_SCOPE):
    return [
        figure(table, f"{case.values['case']}/{field}", label, case, field, scenario=arms,
               comparator=case.values["comparator"], period=case.values["observation_date"], caveat=caveat,
               vintage=case.values.get("rule_vintage", CASH_VINTAGE), scope=scope,
               sign=PUBLIC_SIGN if field == "net_public_cash" else "nonnegative debt")
        for field, label in specs
    ]


def asset_finance_rows(rows):
    output = []
    caveat = "Matched installer payment in each illustrative arm. The cash difference does not measure a subsidy, saving or impairment."
    values = {}
    for key, label in (("HH-04-grant", "All grant"), ("HH-04-mixed", "Mixed finance")):
        case = pick(rows, "cases.csv", case=key)
        grants = cash_row(rows, key, "grant")
        vintage = case.values.get("rule_vintage", CASH_VINTAGE)
        segments = [grants] if key == "HH-04-grant" else [grants, cash_row(rows, key, "advance")]
        gross = sum(amount(src, "amount") for src in segments)
        require(all(src.values["payee"] == "installer" and src.values["date"] == grants.values["date"] for src in segments)
                and gross == amount(case, "gross_public_out"), f"{key}: installer payment does not reconcile")
        require(case.values["observed_through"] == case.values["observation_date"]
                and case.values["closing_debt_status"] == "reconciled", f"{key}: closing stock lacks full coverage")
        for src in segments:
            kind = src.values["category"]
            output.append(figure(ASSET, f"{key}/{kind}", f"Installer payment · {kind}", src, "amount",
                                 scenario=label, comparator=case.values["comparator"], period=src.values["date"],
                                 caveat=caveat, vintage=vintage, sign=PUBLIC_SIGN, sign_multiplier=-1))
        output.append(figure(ASSET, f"{key}/installer-total", "Installer payment · total", case, "gross_public_out",
                             scenario=label, comparator=case.values["comparator"], period=grants.values["date"],
                             caveat=caveat, vintage=vintage, supporting=", ".join(src.locator("amount") for src in segments),
                             sign=PUBLIC_SIGN, sign_multiplier=-1))
        receipt = 0
        if key == "HH-04-mixed":
            collection = cash_row(rows, key, "income collection")
            receipt = amount(collection, "amount")
            output.append(figure(ASSET, f"{key}/receipt", "Later income receipt", collection, "amount",
                                 scenario=label, comparator=case.values["comparator"], period=collection.values["date"],
                                 caveat=caveat, vintage=vintage, sign=PUBLIC_SIGN))
        advance = amount(case, "known_public_advance")
        require(receipt - gross == amount(case, "net_public_cash") and advance - receipt == amount(case, "closing_debt"),
                f"{key}: dated cash and contractual debt do not reconcile")
        output.extend(case_figures(ASSET, case, label, (("net_public_cash", "Cumulative net public cash"),
                                                       ("closing_debt", "Closing contractual debt")), caveat))
        values[key] = amount(case, "net_public_cash")
    comparison = pick(rows, "counterfactual_comparison.csv", comparison="HH-04 mixed minus all-grant")
    require(amount(comparison, "difference_public_net_cash") == values["HH-04-mixed"] - values["HH-04-grant"],
            "HH-04 comparison arithmetic does not match the two arms")
    output.append(figure(ASSET, "cash-difference", "Mixed less all-grant net public cash", comparison,
                         "difference_public_net_cash", scenario="Mixed less all grant", comparator="All grant",
                         period=comparison.values["coverage_date"], caveat=caveat,
                         vintage="T16 two-arm HH-04 comparison", sign="mixed minus all-grant cash"))
    return output


def repair_rows(rows):
    source = pick(rows, "repair_sensitivity.csv", case="HH-03")
    p = Decimal(source.values["success_percent"]) / 100
    # These inputs are stated in the assurance schedule, not inferred from posted fixture cash.
    callout, parts = 10900, 5000
    replacement = amount(source, "direct_invoice")
    require(callout + p * parts + (1 - p) * replacement == amount(source, "expected_immediate")
            and amount(source, "booked_cash") == 0, "HH-03 sensitivity does not reconcile")
    note = (f"One repair attempt. The £{gbp(callout)} call-out and labour charge comes from P3-PRICEX §15 and "
            f"applies outside the M25. The £{gbp(parts)} parts on success, £{gbp(replacement)} installed replacement "
            "on failure and success probability are illustrative assumptions. The sensitivity books zero cash.")
    common = dict(
        scenario=f"Attempt repair once at {source.values['success_percent']}% success", comparator="Direct installed replacement",
        period=source.values["period"], caveat=note, evidence="reviewed sensitivity, unbooked",
        scope="one illustrative appliance", geography="outside M25 for the call-out input",
        supporting=f"P3-PRICEX §15 as traced in the PUB-003 assurance schedule, pp. 26–27 ({PUB003})",
    )
    return [figure(REPAIR, field, label, source, field, unit=unit, price_basis=basis, **common)
            for field, label, unit, basis in (
                ("success_percent", "Assumed success", "%", "inapplicable"),
                ("expected_immediate", "Expected immediate repair-route cost", "GBP", "immediate scenario cost in nominal GBP"),
                ("direct_invoice", "Immediate direct installed replacement cost", "GBP", "immediate scenario cost in nominal GBP"),
                ("booked_cash", "Cash booked by sensitivity", "GBP", "booked cash in nominal GBP"),
            )]


def mortgage_rows(rows):
    output = []
    hh02 = pick(rows, "cases.csv", case="HH-02")
    caveat = "One zero-interest fixture. No arrears incidence or expected recovery estimate. Sale proceeds and costs differ from manuscript case 6; only its free-equity recovery and residual arithmetic match."
    require(hh02.values["observed_through"] == hh02.values["observation_date"]
            and hh02.values["closing_debt_status"] == "reconciled", "HH-02 closing stock lacks full coverage")
    signed = 0
    for kind, label, sign in (("advance", "Public advance to mortgage lender", -1),
                              ("income collection", "Income collection", 1), ("sale recovery", "Sale recovery", 1)):
        src = cash_row(rows, "HH-02", kind)
        signed += sign * amount(src, "amount")
        output.append(figure(MORTGAGE, f"HH-02/{kind}", label, src, "amount",
                             scenario="HH-02 arrears advance and voluntary sale", comparator=hh02.values["comparator"],
                             period=src.values["date"], caveat=caveat, vintage=hh02.values["rule_vintage"],
                             sign=PUBLIC_SIGN, sign_multiplier=sign))
    require(signed == amount(hh02, "net_public_cash") == -amount(hh02, "closing_debt"),
            "HH-02 signed flows and remaining debt do not reconcile")
    output.extend(case_figures(MORTGAGE, hh02, "HH-02 arrears advance and voluntary sale",
                               (("net_public_cash", "Cumulative net public cash"), ("closing_debt", "Closing contractual debt")),
                               caveat))

    hh01 = pick(rows, "cases.csv", case="HH-01")
    year = pick(rows, "contractual_fiscal_years.csv", case="HH-01", fiscal_year="2026/27")
    payment = cash_row(rows, "HH-01", "advance")
    last = hh01.values["last_balance_date"]
    scope = "one invented SMI case"
    require(last == year.values["last_event"] == payment.values["date"]
            and amount(hh01, "last_observed_debt") == amount(year, "last_event_balance") == amount(payment, "amount"),
            "HH-01 last dated payment and balance differ")
    vintage = hh01.values["rule_vintage"]
    common = dict(scenario="HH-01 invented SMI monthly-equivalent case", comparator=hh01.values["comparator"],
                  caveat=f"Invented monthly equivalent. SMI terms are from {vintage.split(',')[0]}. "
                  f"Fixture coverage ends {year.values['coverage_through']}. £5,500 of earlier arrears is separate.",
                  vintage=vintage, scope=scope, geography="GB frozen SMI comparator terms")
    output.append(figure(MORTGAGE, "HH-01/payment", "Illustrative SMI monthly-equivalent payment", payment, "amount",
                         period=payment.values["date"], sign=PUBLIC_SIGN, sign_multiplier=-1, **common))
    output.append(figure(MORTGAGE, "HH-01/last-balance", "Last observed contractual balance", hh01,
                         "last_observed_debt", period=last, **common))
    year_end = date(int(year.values["fiscal_year"][:4]) + 1, 3, 31)
    require(date.fromisoformat(year.values["coverage_through"]) < year_end
            and year.values["closing_stock_status"] == "open", "HH-01 coverage status is inconsistent")
    for field, label in (("closing_stock", "Fiscal-year-end debt"), ("closing_principal", "Fiscal-year-end principal"),
                         ("closing_interest", "Fiscal-year-end interest"), ("total_unpaid_collectible", "Year-end collectible amount")):
        output.append(figure(MORTGAGE, f"HH-01/{field}", label, year, field, period=year_end.isoformat(),
                             status="open", **common))
    require(hh01.values["supported_cash_status"] == "open", "HH-01 later recovery is unsupported")
    output.append(figure(MORTGAGE, "HH-01/recovery", "Later net recovery", hh01, "net_public_receipts",
                         period=hh01.values["observation_date"], status="open", sign=PUBLIC_SIGN, **common))
    return output


def accounting_rows(rows):
    output = []
    scope = "synthetic accounting control"
    for basis in ("amortised cost", "FVTPL"):
        src = pick(rows, "financial_reporting_sensitivities.csv", case="control-loan", basis=basis)
        ensure_treatment(src, "conditional illustration")
        recorded = src.values
        require(recorded["subsequent_recognition_date"] == recorded["derecognition_date"]
                and amount(src, "carrying_amount_before_remission") - amount(src, "derecognition_loss") ==
                amount(src, "closing_carrying_amount") == amount(src, "derecognition_cash") == 0,
                "accounting sensitivity does not reconcile to zero on expiry")
        for field, label in (
            ("carrying_amount_before_remission", "Carrying amount immediately before remission"),
            ("derecognition_loss", "Carrying amount derecognised"), ("derecognition_cash", "Cash at derecognition"),
            ("closing_carrying_amount", "Carrying amount after expiry"),
            ("incremental_ecl", "Incremental ECL"), ("subsequent_fair_value_loss", "Subsequent fair-value loss"),
        ):
            output.append(figure(CONTROLS, f"{basis}/{field}", label, src, field, scenario=basis,
                                 comparator="Alternative hypothetical measurement path", period=recorded["derecognition_date"],
                                 scope=scope, geography="inapplicable", evidence=CONDITIONAL, vintage="T16 P3-FRMAN ch. 8 control",
                                 caveat="Hypothetical treatment. £75 is measured before the same-day expiry.",
                                 status="inapplicable" if (field == "incremental_ecl" and basis == "FVTPL") or
                                 (field == "subsequent_fair_value_loss" and basis == "amortised cost") else None,
                                 sign=PUBLIC_SIGN if field == "derecognition_cash" else "nonnegative amount"))

    for scenario in ("full loan", "illustrative partition", "full expenditure"):
        src = pick(rows, "statistical_sensitivities.csv", case="control-loan", scenario=scenario)
        ensure_treatment(src, "conditional illustration")
        require(amount(src, "hypothetical_f4_origination") + amount(src, "hypothetical_nonfinancial_expenditure")
                == -amount(src, "posted_public_cash"), "conditional partition does not exhaust unchanged cash")
        for field, label in (("posted_public_cash", "Posted public cash"),
                             ("hypothetical_f4_origination", "Assigned to F.4"),
                             ("hypothetical_nonfinancial_expenditure", "Assigned to nonfinancial expenditure")):
            output.append(figure(CONTROLS, f"{scenario}/{field}", label, src, field, scenario=scenario,
                                 comparator="Other treatment of the same synthetic advance",
                                 period=src.values["recognition_date"], scope=scope, geography="inapplicable", evidence=CONDITIONAL,
                                 vintage="T16 P3-ESA and P3-ONS control", caveat="No official statistical decision.",
                                 sign=PUBLIC_SIGN if field == "posted_public_cash" else "nonnegative amount"))
    transfer = [pick(rows, "public_cash.csv", transaction_id="control-transfer", reporting_entity=entity)
                for entity in ("test department", "test council", "consolidated public bodies")]
    require(sum(amount(src, "cash") for src in transfer[:2]) == amount(transfer[2], "cash") == 0,
            "consolidation control is imbalanced")
    for src in transfer:
        entity = src.values["reporting_entity"]
        output.append(figure(CONTROLS, f"consolidation/{entity}", "Intra-public transfer · " + entity, src, "cash",
                             scenario="Intra-public funding control", comparator="Entity and consolidated views",
                             period=src.values["recognition_date"], evidence="reviewed synthetic control", scope=scope, geography="inapplicable",
                             vintage="T16 synthetic consolidation", caveat="Entity legs eliminate once at the consolidation boundary.",
                             sign=PUBLIC_SIGN))
    guarantee = pick(rows, "guarantees.csv", case="control-guarantee-uncalled")
    require(guarantee.values["status"] == "uncalled; no transaction" and amount(guarantee, "cash_paid") == 0,
            "guarantee control includes a payment")
    output.append(figure(CONTROLS, "uncalled-guarantee", "Cash from uncalled guarantee", guarantee, "cash_paid",
                         scenario="Uncalled guarantee control", comparator="Commitment with no draw", period=guarantee.values["date"],
                         scope=scope, geography="inapplicable", evidence="reviewed synthetic control", vintage="T16 synthetic guarantee",
                         caveat="The guarantee's accounting value remains open.", sign=PUBLIC_SIGN))
    offset = pick(rows, "framework_views.csv", case="HH-02",
                  measure="Unverified offsets credited to primary comparison")
    ensure_treatment(offset, "zero credit by convention")
    require(amount(offset, "amount") == 0, "unverified offsets must receive zero credit")
    output.append(figure(CONTROLS, "zero-offset-credit", "Unverified offsets credited", offset, "amount",
                         scenario="Primary comparison convention", comparator="Evidence-supported offsets",
                         period=offset.values["observation_date"], evidence="zero credit by convention",
                         scope="bounded primary comparison", caveat="Underlying effects remain unmeasured and open."))
    return output


def claim_mapping():
    """Map only the supported part of a manuscript claim to a local candidate."""
    links = [
        (HIST, "PUB-003", None, "Assurance schedule pp. 34–35", "Historical arithmetic block",
         "Earlier and revised bridge with separate Year 1, DHSC and specialist-support caveats.", PUB003),
        (HIST, "PUB-007", None, "Original Reconciliation, MAC-05", "Candidate",
         "Historical arithmetic only. No national fiscal score.", REGISTER),
        (ASSET, "PUB-004", None, "Expected Publication Outputs, PUB-004; Original Reconciliation, AST-01", "Candidate",
         "HH-04 matched installer payment and separate financing arms.", EXPECTED),
        (REPAIR, "PUB-004", None, "PUB-003 assurance schedule pp. 26–27; Original Reconciliation, AST-01", "Candidate",
         "HH-03 immediate cash sensitivity and assumptions. No booked cash.", PUB003),
        (MORTGAGE, "PUB-005", None, "§3, assurance references [S2] and [S3]", "Bounded supporting table",
         "£457.50 illustrative monthly equivalent under Pass 3 SMI terms frozen on 23 November 2026. "
         "This is an invented case. Closing stocks and further recovery are open.", PUB005),
        (MORTGAGE, "PUB-005", "Worked case 3", "Claim register worked cases, row 3, Existing arrears [M]", "Partial match",
         "£5,500 advance and £137.50 income collection arithmetic.", PUB005),
        (MORTGAGE, "PUB-005", "Worked case 6", "Claim register worked cases, row 6, Insufficient free equity [M]", "Partial match",
         "Only £2,000 free equity recovered and £3,362.50 carried. Sale inputs differ.", PUB005),
        (CONTROLS, "PUB-007", None, "Original Reconciliation, MAC-05", "Candidate",
         "Consolidation, conditional classification and zero unverified offset credit.", REGISTER),
        (CONTROLS, "PUB-015", None, "Expected Publication Outputs, PUB-015; P007", "Candidate",
         "Accounting controls and separate source, verification and approval records.", EXPECTED),
    ]
    mapped = [dict(table_id=table, publication_id=pub, manuscript_claim_id=claim, manuscript_figure_id=None,
                   manuscript_locator=locator, mapping_status=status, supported_scope=scope, evidence_source=url)
              for table, pub, claim, locator, status, scope, url in links]
    mapped.append(dict(table_id=None, publication_id="PUB-005", manuscript_claim_id=None, manuscript_figure_id="Figure 2",
                       manuscript_locator="§9 payment and settlement schematic", mapping_status="existing schematic",
                       supported_scope="The numerical candidate has no figure assignment to this schematic.", evidence_source=PUB005))
    return mapped


def withheld_claims():
    return [
        dict(publications="PUB-003, PUB-007, PUB-015", claim="Representative fiscal and distributional effects",
             gate="T17", evidence_needed="Matched GB baseline, representative weights and coverage, take-up and independent validation."),
        dict(publications="PUB-003, PUB-007", claim="Current gross programme cost inferred from the historical bridge",
             gate="matched contemporary costing", evidence_needed="Comparable perimeter and price base, DHSC composition and specialist overlap resolution."),
        dict(publications="PUB-004", claim="Procurement savings, incident volumes or expected asset-loan recovery",
             gate="application evidence", evidence_needed="Installed prices, observed repair and replacement outcomes, incidence, take-up and borrower history."),
        dict(publications="PUB-005", claim="National mortgage cash, eligibility or expected recovery, including the historical 94% figure",
             gate="cohort and legal evidence", evidence_needed="Dated lender and borrower records, sustainable affordability, priorities, costs and enforceability."),
        dict(publications="PUB-005, PUB-007, PUB-015", claim="Official classification, budgeting, carrying value and impairment",
             gate="authorised accounting determination", evidence_needed="Contract, holder, cohort data and financing assumptions, with relevant ONS, Treasury and reporting decisions."),
        dict(publications="PUB-003, PUB-004, PUB-005, PUB-007, PUB-015", claim="Wider effects, offset credit, economic circulation and social value",
             gate="supporting evidence", evidence_needed="Causal counterfactuals, attribution, real resource use, incidence and valuation. Unverified offsets receive zero credit."),
        dict(publications="PUB-003, PUB-004, PUB-005, PUB-007, PUB-015", claim="Release approval",
             gate="D024 and P007", evidence_needed="Independent review of the T19 candidates and the separate founder release decision."),
    ]


def assurance_rows(statuses):
    output = []
    for bundle, status in statuses.items():
        output.append(dict(stage="T16 producer status", subject=bundle, status=status["independent_assurance"],
                           evidence=f"{bundle}/status.json#independent_assurance", source_commit=SOURCE_COMMIT))
    output.extend([
        dict(stage="Source evidence", subject="T16 inputs to T19", status="hashes verified",
             evidence="Pinned fixture and historical manifests and every payload", source_commit=SOURCE_COMMIT),
        dict(stage="Software verification", subject="T16 correction", status="locked rebuilds matched",
             evidence="T16 independent/recheck.py and results.txt in the detached review checkout",
             source_commit=SOURCE_COMMIT),
        dict(stage="Independent review", subject="T16 source scope", status="cleared for bounded reuse",
             evidence=f"Commit-specific independent/results.txt, SHA-256 {REVIEW_SHA256}. Dated household rows, "
                      "qualified historical bridge and hypothetical accounting controls.",
             source_commit=SOURCE_COMMIT),
        dict(stage="Independent review", subject="T19 candidate selection and presentation", status="pending",
             evidence="Review the generated candidates and line-level evidence separately.", source_commit=SOURCE_COMMIT),
        dict(stage="Official classification", subject="Accounting controls", status="open",
             evidence="Conditional illustrations and missing holder, instrument and classification evidence.", source_commit=SOURCE_COMMIT),
        dict(stage="Publication approval", subject="T19 tables", status="private candidates",
             evidence=f"Separate approval under D024, D029, D038 and P007 ({GOV}).", source_commit=SOURCE_COMMIT),
    ])
    return output


def table_register():
    return [
        dict(table_id=key, title=title, publication_ids=PUBLICATIONS[key], status="private candidate",
             figure_assignment="local candidate ID; see claim_mapping.csv", model_commit=SOURCE_COMMIT,
             source_bundle="historical" if key == HIST else "fixtures",
             bundle_manifest_sha256=SOURCE_MANIFESTS["historical" if key == HIST else "fixtures"])
        for key, title in TITLES.items()
    ]


def display(value, status):
    if status == "inapplicable":
        return "n/a"
    return "open" if status == "open" else str(value)


def markdown_table(headers, rows):
    return [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |" for row in rows),
    ]


def publication_report(history, figures, claims, withheld):
    lines = [
        "# Private T19 publication candidates", "",
        "Candidate tables for independent review. Stocks are shown as nonnegative amounts. "
        "Dates and coverage apply to the stated arm.",
    ]
    for table, title in TITLES.items():
        lines.extend(["", f"## {table} · {title}", "", f"{PUBLICATIONS[table]} · Private candidate", ""])
        if table == HIST:
            lines.extend(["Table 4 labels its Year 1 figures in constant 2026 pounds. Table 3 values retain their "
                          "printed basis, with independent rebasing open.", ""])
            lines.extend(markdown_table(
                ("Vintage and period", "Measure", "Calculated £bn", "At printed precision", "Printed £bn",
                 "Unexplained difference £bn", "Caveat"),
                ((f"{r['scenario']} · {r['period_or_date']}", r["measure"], r["value"], r["rounded_value"],
                  display(r["printed_value"], r["printed_status"]), display(r["residual"], r["residual_status"]),
                  r["caveat"] or "Historical source basis.") for r in history),
            ))
        else:
            lines.extend([TABLE_CAPTIONS[table], ""])
            lines.extend(markdown_table(
                ("Scenario", "Measure", "Date or period", "Value", "Unit", "Caveat"),
                ((r["scenario"], r["measure"], r["period_or_date"], display(r["value"], r["value_status"]),
                  r["unit"], r["caveat"]) for r in figures if r["table_id"] == table),
            ))
    lines.extend(["", "## Manuscript mapping", ""])
    lines.extend(markdown_table(
        ("Publication", "Candidate", "Manuscript reference", "Supported scope"),
        ((r["publication_id"], r["table_id"] or "—", r["manuscript_locator"], r["supported_scope"]) for r in claims),
    ))
    lines.extend([
        "", "## Assurance and withheld claims", "",
        "T16's producer status says pending. A later, commit-specific independent receipt clears the bounded T16 "
        "source rows. Independent review of these T19 tables and founder publication approval are separate.",
        "",
        *[f"- **{r['claim']}** ({r['publications']}). {r['evidence_needed']}" for r in withheld],
        "", "The machine-readable files give the exact T16 source field, full bundle hash, reporting convention "
        "and evidence status for each selected value.",
    ])
    return "\n".join(lines) + "\n"


def run_publication(args, root):
    require_checkout(root)
    receipt = args.review_receipt.read_bytes()
    require(digest(receipt) == REVIEW_SHA256, "T16 independent review receipt digest differs")
    bundles = {name: reviewed_payloads(args.fiscal / name, expected, checkpoint="T16")
               for name, expected in SOURCE_MANIFESTS.items()}
    rows = load_rows(bundles)
    statuses = {name: json.loads(files["status.json"]) for name, files in bundles.items()}
    history = historical_rows(rows)
    figures = asset_finance_rows(rows) + repair_rows(rows) + mortgage_rows(rows) + accounting_rows(rows)
    claims = claim_mapping()
    withheld = withheld_claims()
    lineage = [dict(**r.values, source_locator=r.locator(), model_commit=SOURCE_COMMIT,
                    bundle_manifest_sha256=SOURCE_MANIFESTS["historical"])
               for r in rows["historical", "printed_cells.csv"] + rows["historical", "historical_locators.csv"]]
    save_comparison(root, args.output, dict(
        table_register=table_register(), figures=figures, historical_reconciliation=history,
        historical_lineage=lineage, claim_mapping=claims, assurance=assurance_rows(statuses),
        withheld_claims=withheld,
    ), publication_report(history, figures, claims, withheld), dict(
        source_version="T16 independently reviewed correction", source_commit=SOURCE_COMMIT,
        source_manifest_sha256=SOURCE_MANIFESTS, source_producer_status=statuses,
        independent_source_review=dict(commit=SOURCE_COMMIT, evidence="independent/results.txt",
                                       sha256=REVIEW_SHA256, scope="bounded T16 source selection"),
        candidate_independent_review="pending", official_classification="open", publication_approval="separate",
        decisions=["D024", "D029", "D038", "P007"],
        sources=dict(expected_publication_outputs=EXPECTED, original_reconciliation=REGISTER,
                     pub003_assurance=PUB003, pub005_claim_register=PUB005, pub005_dependencies=DEPENDENCIES, protocol=GOV),
    ))
