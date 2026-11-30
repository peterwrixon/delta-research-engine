"""Generate current CLI bundles before opening any reviewer comparison data."""

from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tomllib

from .common import ROOT, csv_rows, indexed, require, same_ids, sha, write

# Original acceptance population and identity, independent of the current run's fixture ordering.
ORIGINAL = {
    "C01": ("identity", "adult-01"),
    "C02a": ("identity", "parent-01"),
    "C02b": ("identity", "parent-01"),
    "C03": ("t04-identity", "parent-childcare-01"),
    "C04a": ("t04-identity", "health-lower-01"),
    "C04b": ("t04-identity", "health-higher-01"),
    "C04c": ("t04-identity", "carer-01"),
    "C05s": ("t05-main", "social-tenant-01"),
    "C05p": ("t05-main", "private-tenant-01"),
    "C06": ("t06-preferred", "unit-C06"),
}
RUNS = {
    "identity": ("", "identity"),
    "adverse": ("", "adverse_work_allowance"),
    "first-run": ("", "extend_work_allowance"),
    "t04-identity": ("_t04", "identity"),
    "t05-main": ("_t05", "identity"),
    "social": ("_t05", "remove_size_reduction"),
    "retain-relief": ("_t05_relief", "remove_size_reduction"),
    "end-relief": ("_t05_relief", "remove_size_reduction_end_relief"),
    "ceiling": ("_t05", "private_ceiling"),
    "managed": ("_t05", "managed_housing_payment"),
    "t06-preferred": ("_t06", "hub_preferred"),
    "t06-earnings": ("_t06", "hub_earnings"),
    "t06-offset": ("_t06", "hub_offset"),
}
NATIONAL = {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}


def generate(out):
    runs = {}
    for name, (suffix, policy) in RUNS.items():
        fixture = ROOT / f"data/fixtures/households{suffix}.toml"
        dest = out / "runs" / name
        cmd = [
            Path(sys.executable).with_name("delta-engine"),
            "compare",
            "--cases",
            fixture,
            "--scenario",
            ROOT / f"config/scenarios/{policy}.toml",
            "--output",
            dest,
            "--national-total",
        ]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True)
        require(json.loads(result.stdout) == NATIONAL, f"{name}: national withholding changed")
        rows = indexed(csv_rows((dest / "cases.csv").read_bytes()), "case_id")
        facts = indexed(tomllib.loads(fixture.read_text())["case"], "case_id")
        same_ids(rows, facts, name)
        for case, r in rows.items():
            fact = facts[case]
            require(
                (r["unit_id"], r["ap_start"], r["ap_end"])
                == (fact["unit_id"], str(fact["ap_start"]), str(fact["ap_end"])),
                f"{name}/{case}: unit or AP",
            )
        runs[name] = rows
    return runs


def cash(row, side, has_housing, has_hub):
    # Zero is justified only by an inapplicable fixture mechanism.
    def amount(key):
        return Decimal(row[f"{side}_{key}_gbp"])

    claimant = amount("claimant_payable_cash")
    landlord = amount("landlord_payment") if has_housing or has_hub else Decimal(0)
    relief = amount("relief_paid") if has_housing else Decimal(0)
    hub = amount("hub_payment") if has_hub else Decimal(0)
    expense = amount("participation_cost") if has_hub else Decimal(0)
    refund = amount("expense_reimbursement") if has_hub else Decimal(0)
    receipts = claimant + hub + refund
    require(receipts + landlord == amount("dwp_direct_transfer"), "DWP payee reconciliation")
    require(claimant + landlord == amount("payable_uc"), "UC payee reconciliation")
    return receipts, receipts + landlord + relief - expense, hub


def check_ledger(lines, expected_items, reported_total, control, review):
    """Total the observed DWP transfers before matching rows to expected payment items."""
    total = Decimal(0)
    by_item = {}
    for line in lines:
        if line["kind"] == "AP transfer" and line["payer"] == "DWP":
            total += Decimal(line["amount_gbp"])
        item = line["item"]
        if item in by_item:
            review.invalid.append(dict(check=control, reason="duplicate ledger item", item=item))
        by_item[item] = line
        if line["kind"] in ("AP transfer", "participation expense") and item not in expected_items:
            review.invalid.append(
                dict(
                    check=control,
                    reason="unexpected payment row",
                    item=item,
                    payer=line["payer"],
                    payee=line["payee"],
                    amount_gbp=line["amount_gbp"],
                )
            )
    review.number(control + "/DWP ledger total", total, reported_total)
    return by_item


def payees(runs, out, review):
    """Reconcile each payer/payee entry with the engine row, including nonzero sensitivities."""
    report = []
    for name, rows in runs.items():
        dest = out / "runs" / name / "component_ledger.csv"
        ledger = defaultdict(list)
        if dest.exists():
            for line in csv_rows(dest.read_bytes()):
                cid, side = line["case_id"], line["side"]
                require(
                    cid in rows and side in ("current", "scenario"),
                    f"{name}: unknown ledger case or side {cid}/{side}",
                )
                require(
                    all(line[k] == rows[cid][k] for k in ("unit_id", "ap_start", "ap_end", "scenario")),
                    f"{name}/{cid}/{side}/{line['item']}: ledger unit, AP or policy mismatch",
                )
                ledger[cid, side].append(line)
        for cid, r in rows.items():
            rent = r.get("tenure", "none") != "none"
            person = r.get("participant_id")
            for side in ("current", "scenario"):
                entries = [("UC to claimant", "DWP", "claimant", "claimant_payable_cash")]
                if rent or person:
                    entries.append(("managed UC to landlord", "DWP", "landlord", "landlord_payment"))
                if rent:
                    entries.append(("separate rent relief", r["relief_payer"], "claimant", "relief_paid"))
                if person:
                    entries.extend(
                        [
                            ("unrestricted Hub payment", "DWP", person, "hub_payment"),
                            ("participation expense reimbursement", "DWP", person, "expense_reimbursement"),
                            ("additional actual cost", person, "provider", "participation_cost"),
                        ]
                    )
                control = f"{name}/{cid}/{r['ap_start']}..{r['ap_end']}/{r['scenario']}/{side}"
                reported = r[f"{side}_dwp_direct_transfer_gbp"]
                lines = ledger[cid, side]
                if rent or person or lines:
                    expected_items = {item for item, _, _, _ in entries} if rent or person else set()
                    by_item = check_ledger(lines, expected_items, reported, control, review)
                else:
                    # These fixtures generate no component ledger and pay all UC to the claimant.
                    review.number(
                        control + "/claimant total", r[f"{side}_claimant_payable_cash_gbp"], reported
                    )
                for item, payer, payee, column in entries:
                    amount = r[f"{side}_{column}_gbp"]
                    if rent or person:
                        require(item in by_item, f"{control}: missing ledger item {item}")
                        line = by_item[item]
                        kind = "participation expense" if column == "participation_cost" else "AP transfer"
                        require(
                            (line["kind"], line["payer"], line["payee"]) == (kind, payer, payee),
                            f"{control}/{item}: ledger kind, payer or payee mismatch",
                        )
                        review.number(f"{control}/{item}", line["amount_gbp"], amount)
                        amount = line["amount_gbp"]
                    report.append(
                        dict(
                            run=name,
                            case_id=cid,
                            unit=r["unit_id"],
                            ap_start=r["ap_start"],
                            ap_end=r["ap_end"],
                            side=side,
                            item=item,
                            payer=payer,
                            payee=payee,
                            amount_gbp=amount,
                        )
                    )
    for field, expected in (
        ("payable_uc_without_childcare", "1174.90"),
        ("claimant_payable_cash", "424.90"),
        ("landlord_payment", "750"),
        ("resources_after_rent", "324.90"),
    ):
        review.number(
            "managed/C05p/" + field, runs["managed"]["C05p"]["scenario_" + field + "_gbp"], expected
        )
    write(out / "payment-reconciliation.json", report)


def pass1(runs, source, controls, review, out):
    cases = indexed(source, "case_id")
    witness = indexed(controls, "case_id")
    same_ids(cases, ORIGINAL, "Pass 1")
    same_ids(witness, ORIGINAL, "reviewer Pass 1")
    report = []
    for case, (run, unit) in ORIGINAL.items():
        r, w = runs[run][case], witness[case]
        month = "11" if case == "C02b" else "10"
        end = "30" if case == "C02b" else "31"
        dates = f"2026-{month}-01 / 2026-{month}-{end}"
        require(
            unit == r["unit_id"]
            and dates == r["ap_start"] + " / " + r["ap_end"] == w["ap"]
            and w["run"] == run,
            f"{case}: wrong unit, run or AP",
        )
        if r["vintage"] != "GB-UC-2026-27":
            review.vintages.append(
                dict(case_id=case, run=run, expected_vintage="GB-UC-2026-27", actual_vintage=r["vintage"])
            )
        rent, hub = run == "t05-main", case == "C06"
        old, resources, _ = cash(r, "current", rent, hub)
        new, after, payment = cash(r, "scenario", rent, hub)
        amounts = dict(
            current_entitlement_gbp=r["current_entitlement_gbp"],
            current_cash_gbp_assuming_no_deductions=old,
            hub_gbp_scenario=payment,
            scenario_cash_including_hub_gbp=new,
            change_in_cash_disposable_income_gbp=after - resources,
            incremental_direct_transfer_gbp=r["delta_dwp_direct_transfer_gbp"],
        )
        for key, val in amounts.items():
            review.number(f"{case}/{key}/Pass 1", val, cases[case][key])
            wk = "household_cash_change_gbp" if key == "change_in_cash_disposable_income_gbp" else key
            review.number(f"{case}/{key}/reviewer", val, w[wk])
        report.append(
            dict(
                case_id=case,
                unit_id=unit,
                ap=dates,
                run=run,
                ordinary_scenario_uc=r["scenario_payable_uc_gbp"],
                **{k: str(v) for k, v in amounts.items()},
                actual_csv_sha256=sha((out / "runs" / run / "cases.csv").read_bytes()),
                anchor_csv_sha256=w["output_csv_sha256"],
            )
        )
    write(out / "original-households.json", report)
    extras = {
        run: sorted(set(runs[run]) - set(ORIGINAL)) for run in sorted({s for s, _ in ORIGINAL.values()})
    }
    write(
        out / "fixture-exclusions.json",
        {
            "rows": extras,
            "reason": "P2-C10 is an additional case. P2-C07 and SYN-* are separate Hub interaction and sensitivity fixtures.",
        },
    )


# Named observable controls for the implemented part of each additional case.
BRANCHES = {
    "P2-C02": [
        ("adverse", "C02a", "scenario_entitlement", "481.34"),
        ("adverse", "C02b", "scenario_entitlement", "371.34"),
        ("adverse", "C02a", "delta_entitlement", "-143"),
        ("adverse", "C02b", "delta_entitlement", "-143"),
    ],
    "P2-C03": [("t04-identity", "C03", "current_childcare_element", "340")],
    "P2-C04": [
        ("t04-identity", "C04a", "current_lcwra_element", "217.26"),
        ("t04-identity", "C04b", "current_lcwra_element", "429.80"),
        ("t04-identity", "C04c", "current_carer_element", "209.34"),
    ],
    "P2-C05": [
        ("social", "C05s", "delta_entitlement", "70"),
        ("social", "C05s", "delta_resources_after_rent", "70"),
        ("retain-relief", "C05s", "scenario_relief_paid", "70"),
        ("retain-relief", "C05s", "delta_resources_after_rent", "70"),
        ("end-relief", "C05s", "delta_relief_paid", "-70"),
        ("end-relief", "C05s", "delta_resources_after_rent", "0"),
    ],
    "P2-C06": [
        ("ceiling", "C05p", "delta_entitlement", "50"),
        ("ceiling", "C05p", "scenario_shortfall_before_relief", "50"),
    ],
    "P2-C07": [
        ("t06-" + s, "P2-C07", "delta_household_resources", v)
        for s, v in (("preferred", "60"), ("earnings", "27"), ("offset", "0"))
    ],
    "P2-C10": [
        ("first-run", "P2-C10", "current_entitlement", "149.90"),
        ("first-run", "P2-C10", "scenario_entitlement", "397.40"),
        ("first-run", "P2-C10", "delta_entitlement", "247.50"),
    ],
    "P3-HH-07": [
        ("t06-preferred", "C06", "scenario_hub_payment", "60"),
        ("t06-preferred", "C06", "delta_household_resources", "60"),
    ],
}


def additional(runs, source, controls, review, out):
    cases, dispositions = indexed(source, "case_id"), indexed(controls, "case_id")
    same_ids(cases, dispositions, "additional cases")
    require(len(cases) == 17, "expected 17 additional cases")
    output = []
    for case, s in cases.items():
        d = dispositions[case]
        status = (
            "Partial"
            if case in ("P2-C03", "P2-C04", "P3-HH-07")
            else "Reproduced"
            if case in BRANCHES
            else "Deferred"
        )
        require(
            d["status"] == status
            and d["source_condition"] == s["conditional_result"]
            and d["missing_inputs"] == s["further_inputs"]
            and d["task_or_run"]
            and d["evidence_or_gap"],
            f"{case}: missing or inconsistent disposition",
        )
        actual = []
        for run, cid, field, expected in BRANCHES.get(case, []):
            value = runs[run][cid][field + "_gbp"]
            review.number(f"{case}/{run}/{cid}/{field}", value, expected)
            actual.append(dict(run=run, case_id=cid, field=field, actual=value, expected=expected))
        output.append({**d, "comparison_question": s["comparison"], "observed": actual})
    write(out / "additional-cases.json", output)


def arithmetic(runs, controls, review, out):
    d = Decimal
    base = d("424.90") + d("303.94")
    answers = {
        ("P2-C10", "first-run", "delta_entitlement_gbp"): d(".55") * (500 - 50),
        ("C02a", "identity", "current_payable_uc_gbp"): base - d(".55") * (900 - 710),
        ("C02a", "adverse", "scenario_payable_uc_gbp"): base - d(".55") * (900 - 450),
        ("P2-C07", "t06-earnings", "delta_household_resources_gbp"): 60 - d(".55") * 60,
    }
    require(len(controls) == 4, "four independent arithmetic controls required")
    same_ids(answers, [(r["case_id"], r["run"], r["field"]) for r in controls], "arithmetic")
    report = []
    for r in controls:
        case, run, field = r["case_id"], r["run"], r["field"]
        value = answers[case, run, field]
        engine = runs[run][case][field]
        for label, other in (
            ("CLI", engine),
            ("reviewer", r["reviewer_result_gbp"]),
            ("previous CLI", r["engine_result_gbp"]),
        ):
            review.number(f"{case}/{run}/{label}", value, other)
        report.append({**r, "local_calculation": str(value), "local_cli": engine})
    write(out / "independent-arithmetic.json", report)
