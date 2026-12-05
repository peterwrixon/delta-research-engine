"""Local checkout CLI. Write each result bundle as one directory."""

import argparse
import json
from pathlib import Path
import tomllib

from .council_report import run_council
from .basket_report import run_baskets
from .bundle import code_fingerprint, digest, json_text, publish, require_checkout
from .hub_service_report import run_service
from .hub_travel import run_travel
from .assets import run_assets
from .lending_report import run_lending
from .lending_applications import run_applications
from .fiscal import run_fiscal
from .publication import run_publication
from .payments import run_payments
from .inputs import read_cases, read_policy, read_rules
from .model import FORMULA_VERSION, national_transfer
from .report import compare, comparison_report, component_ledger, csv_report


def run(case_path, scenario_path, output, root):
    require_checkout(root)
    # Hash the same bytes we parse. Input paths are caller-local and may change between runs.
    paths = {"cases": case_path, "scenario": scenario_path, "rules": root / "data/rules/gb-2026-27.json",
             "evidence": root / "data/evidence.json", "lock": root / "uv.lock"}
    raw = {k: path.read_bytes() for k, path in paths.items()}
    facts = tomllib.loads(raw["cases"].decode())
    scenario = tomllib.loads(raw["scenario"].decode())
    statutory = json.loads(raw["rules"])
    evidence = json.loads(raw["evidence"])
    cases = read_cases(facts)
    rules = read_rules(statutory)
    policy = read_policy(scenario)
    rows, traces = compare(cases, rules, statutory["vintage"], policy, scenario)
    code = code_fingerprint(root)
    status = {"measure": "modelled case-period transfers", "independent_assurance": "pending",
              "national_dwp_transfer": national_transfer(), "case_periods": len(rows),
              "scenario": scenario["id"], "scenario_status": scenario["status"]}
    if "hub" in scenario:
        status["unresolved_net_gains"] = {r["case_id"]: r["net_gain_unresolved_reason"]
                                          for r in rows if r.get("net_gain_unresolved_reason")}
    provenance = {
        "formula_version": FORMULA_VERSION,
        "formula": "childcare = min(round_half_up(eligible attributable pence * childcare_percent / 100), "
                   "one-child maximum); childcare bill less element, before earnings deduction = expenditure - childcare; "
                   "maximum = standard + child + childcare + payable_lcwra + payable_carer + housing; "
                   "excess = max(0, earnings + any Hub amount treated as earnings - allowance); "
                   "reduction = excess * taper_percent / 100, rounded to nearest penny, half up; "
                   "ordinary UC = max(0, maximum - reduction - applicable Hub income offset - benefit cap reduction); "
                   "DWP direct transfer = claimant UC + landlord UC + Hub cash + expense reimbursement",
        "childcare_affordability": "For each policy, compare payable UC for the same unit and AP with "
                                   "and without childcare costs. Subtract that increase from the full bill.",
        "sha256_code_fingerprint": digest(json_text(code).encode()), "code_file_sha256": code,
        "input_sha256": {k: digest(v) for k, v in raw.items()}, "statutory": statutory,
        "evidence": evidence, "scenario": scenario,
        "assumption_source": "3D_comparator.md, Common case assumptions; exact calendar dates are synthetic fixture choices",
        "common_assumptions": facts["common"], "traces": traces,
    }
    effective_facts = {item["case_id"]: facts["common"] | item for item in facts["case"]}
    for trace in traces:
        trace["fixture_facts"] = effective_facts[trace["result"]["case_id"]]
    if any(case.household.provision for case in cases):
        provenance["retained_formula"] = (
            "For the identity comparison sum assessed earnings across the unit, apply one applicable allowance "
            "and the rounded taper. Subtract prescribed monthly unearned income and any capital tariff. "
            "Ordinary capital above the limit is ineligible. The income condition requires at least one penny "
            "after the income deductions. Apply any cap to the eligible pre-cap award. "
            "Receipts and expenses in component_ledger are actual AP cash or modelled UC transfers.")
        november = statutory["november_payroll"]
        for trace in traces:
            if "provision_locators" in trace:
                period = november if trace["result"]["ap_start"] == november["ap_start"] else statutory["october_provisions"]
                sources = period["sources"]
                trace["provision_sources"] = {k: v for k, v in sources.items()
                                              if k.startswith("REG") or any(loc.startswith(k + " ")
                                              for loc in trace["provision_locators"])}
    ledger = component_ledger(rows, traces)
    files = {"cases.csv": csv_report(rows).encode(), "comparison.md": comparison_report(rows, ledger).encode(),
             "status.json": json_text(status).encode()}
    if "hub" in scenario:
        provenance["hub_assumptions"] = {
            "legal_status": "Each treatment below is illustrative and requires legal specification.",
            "treatments": {"uc": policy.hub.uc, "income_tax": scenario["hub"]["income_tax"],
                           "national_insurance": scenario["hub"]["national_insurance"],
                           "ctr": policy.hub.ctr, "benefit_cap": policy.hub.benefit_cap},
            "spending": "Unrestricted cash paid to the participant. Attendance is voluntary.",
            "payment": "For each eligible participant and AP, count completed qualifying sessions meeting the minimum "
                       "duration, apply the frequency limit, multiply by the session rate and apply the cash limit.",
            "expenses": "Additional costs arise only with the proposal. Any separate reimbursement is assumed fully retained.",
            "resource_change": "Change in total DWP transfers plus change in separate rent relief less additional costs; "
                               "final net gain withheld for unknown applicable local CTR treatment.",
            "binding_cap": "Synthetic residual room for UC after other counted benefits. Counting Hub cash uses that room; "
                           "cap deduction cannot exceed remaining UC. The same ceiling applies to current law and scenario.",
        }
    if "tenure" in rows[0]:
        provenance["housing"] = {
            "period_basis": "Modelled assessment-period transfers. No payment dates assigned.",
            "size_reduction": "Round eligible liability times the applicable percentage to the nearest penny, half up.",
            "private_limit": "Lesser of eligible monthly liability and the matching monthly ceiling.",
            "relief": "Separate AP receipt to claimant from the fixture payer; only the explicit ending scenario withdraws it.",
            "resources_after_rent": "Earnings + claimant UC + separate relief + Hub cash and reimbursement "
                                    "- participation costs - (actual rent - landlord UC).",
        }
    if ledger:
        files["component_ledger.csv"] = csv_report(ledger).encode()
    files["provenance.json"] = json_text(provenance).encode()
    files["sha256.json"] = json_text({k: digest(v) for k, v in files.items()}).encode()
    publish(output, files)
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(prog="delta-engine")
    commands = parser.add_subparsers(dest="command", required=True)
    service = commands.add_parser("hub-service", help="compare finite Hub service capacity, payments and costs")
    service.add_argument("--cases", type=Path, default=Path("data/fixtures/hub-service.json"))
    service.add_argument("--scenario", type=Path, default=Path("config/scenarios/t12-service.json"))
    service.add_argument("--output", type=Path, required=True)
    assets = commands.add_parser("assets", help="compare essential asset events and origination")
    assets.add_argument("--cases", type=Path, default=Path("data/fixtures/asset-events.json"))
    assets.add_argument("--output", type=Path, required=True)
    lending = commands.add_parser("lending", help="replay dated income-contingent loan cash and balances")
    lending.add_argument("--cases", type=Path, default=Path("data/fixtures/loan-events.json"))
    lending.add_argument("--terms", type=Path, default=Path("config/scenarios/t14-lending.json"))
    lending.add_argument("--output", type=Path, required=True)
    applications = commands.add_parser("lending-applications", help="compare bounded mortgage and asset lending cases")
    applications.add_argument("--cases", type=Path, default=Path("data/fixtures/t15-cases.json"))
    applications.add_argument("--terms", type=Path, default=Path("config/scenarios/t15-lending.json"))
    applications.add_argument("--assets", type=Path, required=True, help="reviewed T13 assets output bundle")
    applications.add_argument("--output", type=Path, required=True)
    fiscal = commands.add_parser("fiscal", help="reconcile selected T15 cash, contractual debt and historical totals")
    fiscal.add_argument("--applications", type=Path, required=True, help="reviewed T15 application bundle root")
    fiscal.add_argument("--pass3", type=Path, required=True, help="frozen Stage 3 Pass 3 archive")
    fiscal.add_argument("--output", type=Path, required=True)
    publication = commands.add_parser("publication-tables", help="build private candidate tables from reviewed T16 evidence")
    publication.add_argument("--fiscal", type=Path, required=True, help="reviewed T16 bundle root")
    publication.add_argument("--review-receipt", type=Path, required=True, help="commit-specific independent T16 results.txt")
    publication.add_argument("--output", type=Path, required=True)
    travel = commands.add_parser("hub-travel", help="compare access and cash for a return journey")
    travel.add_argument("--cases", type=Path, default=Path("data/fixtures/hub-travel.json"))
    travel.add_argument("--output", type=Path, required=True)
    council = commands.add_parser("council-tax", help="compare local bills, relief and public funding")
    council.add_argument("--cases", type=Path, default=Path("data/fixtures/council-tax.json"))
    council.add_argument("--scenario", type=Path, default=Path("config/scenarios/t11.json"))
    council.add_argument("--events", type=Path, default=Path("data/fixtures/housing-events.json"))
    council.add_argument("--output", type=Path, required=True)
    baskets = commands.add_parser("baskets", help="compare matched family budgets and child provision")
    baskets.add_argument("--cases", type=Path, required=True)
    baskets.add_argument("--scenario", type=Path, required=True)
    baskets.add_argument("--prices", type=Path, default=Path("data/rules/family-basket-2026.toml"))
    baskets.add_argument("--output", type=Path, required=True)
    dated = commands.add_parser("payments", help="compare dated T08 payments and balances")
    dated.add_argument("--cases", type=Path, required=True)
    dated.add_argument("--scenario", type=Path, required=True)
    dated.add_argument("--base-cases", type=Path, help="override the accepted C01 or C03 household file")
    dated.add_argument("--output", type=Path, required=True)
    dated.add_argument("--verify", action="store_true", help="audit an existing bundle against its inputs")
    command = commands.add_parser("compare")
    command.add_argument("--cases", type=Path, required=True)
    command.add_argument("--scenario", type=Path, required=True)
    command.add_argument("--output", type=Path, required=True)
    command.add_argument("--national-total", action="store_true",
                         help="also print the withheld national DWP transfer as JSON")
    args = parser.parse_args(argv)
    try:
        if args.command == "publication-tables":
            run_publication(args, Path.cwd())
            return
        if args.command == "fiscal":
            run_fiscal(args, Path.cwd())
            return
        if args.command == "lending-applications":
            run_applications(args, Path.cwd())
            return
        if args.command == "lending":
            run_lending(args, Path.cwd())
            return
        if args.command == "assets":
            run_assets(args, Path.cwd())
            return
        if args.command == "hub-travel":
            run_travel(args, Path.cwd())
            return
        if args.command == "hub-service":
            status = run_service(args, Path.cwd())
            print(f"{status['comparisons']} local service comparisons in {args.output}")
            return
        if args.command == "council-tax":
            status = run_council(args, Path.cwd())
            print(f"{status['comparisons']} Council Tax comparisons in {args.output}")
            return
        if args.command == "baskets":
            status = run_baskets(args, Path.cwd())
            print(f"{status['comparisons']} family comparisons in {args.output}")
            return
        if args.command == "payments":
            root = Path.cwd()
            require_checkout(root)
            status = run_payments(args, root)
            print(f"{status['case_id']} {status['scenario']} in {args.output}")
            return
        status = run(args.cases, args.scenario, args.output, Path.cwd())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"delta-engine: {exc}\n")
    if args.national_total:
        print(json.dumps(status["national_dwp_transfer"], ensure_ascii=False))
    else:
        print(f"{status['case_periods']} modelled case-period transfers in {args.output}")
