"""Local checkout CLI. Write each result bundle as one directory."""

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import tempfile
import tomllib

from .inputs import read_cases, read_policy, read_rules
from .model import FORMULA_VERSION, national_transfer
from .report import compare, comparison_report, component_ledger, csv_report


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, default=date.isoformat) + "\n"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def publish(directory, files):
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        staging = Path(temp) / "bundle"
        staging.mkdir()
        for name, raw in files.items():
            (staging / name).write_bytes(raw)
        if not directory.exists():
            try:
                staging.rename(directory)
                return
            except OSError:
                if not directory.exists():
                    raise
        if (directory.is_dir() and {p.name for p in directory.iterdir()} == files.keys()
                and all((directory / name).is_file() and (directory / name).read_bytes() == raw
                        for name, raw in files.items())):
            return
        raise ValueError(f"output already exists with different contents: {directory}; choose a new output directory")


def run(case_path, scenario_path, output, root):
    if Path(__file__).resolve().parent != (root / "src/delta_engine").resolve():
        raise ValueError("installed delta-engine belongs to a different checkout; "
                         "run uv sync --locked and use this checkout's executable")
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
    code = {str(p.relative_to(root)): digest(p.read_bytes()) for p in
            [root / "pyproject.toml", root / ".python-version", *sorted((root / "src/delta_engine").glob("*.py"))]}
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
    files = {"cases.csv": csv_report(rows).encode(), "comparison.md": comparison_report(rows).encode(),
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
    ledger = component_ledger(rows)
    if ledger:
        files["component_ledger.csv"] = csv_report(ledger).encode()
    files["provenance.json"] = json_text(provenance).encode()
    files["sha256.json"] = json_text({k: digest(v) for k, v in files.items()}).encode()
    publish(output, files)
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(prog="delta-engine")
    command = parser.add_subparsers(dest="command", required=True).add_parser("compare")
    command.add_argument("--cases", type=Path, required=True)
    command.add_argument("--scenario", type=Path, required=True)
    command.add_argument("--output", type=Path, required=True)
    command.add_argument("--national-total", action="store_true",
                         help="also print the withheld national DWP transfer as JSON")
    args = parser.parse_args(argv)
    try:
        status = run(args.cases, args.scenario, args.output, Path.cwd())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"delta-engine: {exc}\n")
    if args.national_total:
        print(json.dumps(status["national_dwp_transfer"], ensure_ascii=False))
    else:
        print(f"{status['case_periods']} modelled case-period transfers in {args.output}")
