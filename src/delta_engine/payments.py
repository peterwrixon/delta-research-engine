"""Installed CLI entry for the Stage 3 dated-payment examples."""

import csv
import io
import json
import tomllib

from .bundle import code_fingerprint, digest, json_text, publish
from .inputs import read_cases, read_rules
from .model import national_transfer
from .payment_schedule import schedule, require
from .payment_report import comparison, reports
from .report import csv_report

COVERAGE = {
    "P2-C01": (
        "Deferred",
        "Synthetic external creditor schedule with one due amount, no interest, new charges or write-off. "
        "Any residual remains outstanding. DWP own-advance recovery, multiple creditors, priority and statutory limits are unresolved.",
    ),
    "P2-C03": (
        "Partial",
        "Accepted C03 ordinary UC. Earlier cash is a non-recoverable instalment of that award. "
        "The separate grant assumes full retention across UC, tax, NI, CTR and the benefit cap. "
        "Provider routing assumes an unpaid invoice qualifies for the same element and the provider accepts deferred settlement. "
        "Real eligibility, refunds, local funded hours and interactions require evidence.",
    ),
    "P2-C08": (
        "Deferred",
        "Matched cohorts share synthetic ordinary reform awards at the same dates. The comparator pays those awards alone. "
        "Protection is a DELTA illustration. Statutory managed migration is outside this comparison. "
        "Three-child, disabled-child and child-basket awards, actual reference awards and final policy terms await T09/T10 or a founder decision.",
    ),
}


def run_payments(args, root):
    paths = {
        "schedule": args.cases,
        "scenario": args.scenario,
        "rules": root / "data/rules/gb-2026-27.json",
        "evidence": root / "data/evidence.json",
        "lock": root / "uv.lock",
    }
    raw = {k: p.read_bytes() for k, p in paths.items()}
    f = tomllib.loads(raw["schedule"].decode())
    config = tomllib.loads(raw["scenario"].decode())
    case = f["case_id"]
    require(case in COVERAGE, "unsupported dated-payment case")
    base = None
    base_facts = None
    if case != "P2-C08":
        default = "households.toml" if case == "P2-C01" else "households_t04.toml"
        raw["base_cases"] = (args.base_cases or root / "data/fixtures" / default).read_bytes()
        facts = tomllib.loads(raw["base_cases"].decode())
        cases = {c.case_id: c for c in read_cases(facts)}
        base = cases[f["base_case"]]
        base_facts = facts["common"] | next(c for c in facts["case"] if c["case_id"] == base.case_id)
    else:
        require(args.base_cases is None, "P2-C08 takes synthetic ordinary amounts directly")
    statutory = json.loads(raw["rules"])
    awards = schedule(f, config, base, read_rules(statutory))
    events = [e for a in awards for e in a.events]
    events.sort(key=lambda e: (e["unit_id"], e["side"], e["cash_date"], e["ap_start"]))
    event_bytes = csv_report(events).encode()
    actual_bytes = (args.output / "events.csv").read_bytes() if args.verify else event_bytes
    reader = csv.DictReader(io.StringIO(actual_bytes.decode(), newline=""))
    require(reader.fieldnames == list(events[0]), "dated event columns differ")
    actual = list(reader)
    require(all(None not in row and None not in row.values() for row in actual), "malformed dated event row")
    periods, cutoffs = reports(awards, actual, f)
    inherited, coverage = COVERAGE[case]
    status = dict(
        case_id=case,
        scenario=config["id"],
        scenario_status="illustrative",
        t07_disposition=inherited,
        t08_coverage=coverage,
        independent_assurance="pending",
        publication_approval="pending",
        unresolved=[
            dict(unit=a.unit, ap_start=a.period.start, side=a.side, reason=a.unresolved)
            for a in awards
            if a.unresolved
        ],
        national_dwp_transfer=national_transfer(),
    )
    evidence = json.loads(raw["evidence"])
    prov = dict(
        input_sha256={k: digest(v) for k, v in raw.items()},
        code_file_sha256=code_fingerprint(root),
        schedule=f,
        scenario=config,
        base_facts=base_facts,
        statutory=statutory if base else None,
        case_source=f["source"],
        stage3_release=evidence["release"],
        stage3_archive_sha256=evidence["zip_sha256"],
        stage3_members=evidence["member_sha256"],
        option_source={
            "continued": "3C_parameter_options.csv#TR-1",
            "erosion": "3C_parameter_options.csv#TR-2",
            "expiry": "3C_parameter_options.csv#TR-3",
        }.get(config["mode"], config["source"]),
        comparator_basis="synthetic ordinary reform award without protection"
        if case == "P2-C08"
        else "current-law ordinary UC with an illustrative settlement schedule",
        statutory_context="Stage 3 checked 2026-11-23. 3A_baseline.csv#A-029 supplies AP context. "
        "A-030 and A-031 identify advance and deduction rules outside this synthetic schedule.",
        base_source=base.source if base else None,
        award_basis="calculated current-law GB UC" if base else "synthetic matched ordinary reform amounts",
        schedule_basis="All AP cash dates, collection terms and invoice or transition events are synthetic. "
        "Protection is a recurring monthly amount; positive ordinary increases erode it only in erosion mode. "
        "Falls never reinstate a lost amount. Expiry applies from the named AP start.",
        scope=status,
        assurance_sources=[
            "stage4a/4A-04_engineering_backlog.md#T08",
            "stage4a/4A-05_acceptance_and_assurance.md",
            "P3-H_Stage4_technical_handoff.md#GB UC and household comparator",
        ],
    )
    files = {
        "events.csv": event_bytes,
        "periods.csv": csv_report(periods).encode(),
        "cutoffs.csv": csv_report(cutoffs).encode(),
        "comparison.md": comparison(case, config, periods, cutoffs, coverage).encode(),
        "status.json": json_text(status).encode(),
        "provenance.json": json_text(prov).encode(),
    }
    files["sha256.json"] = json_text({k: digest(v) for k, v in files.items()}).encode()
    if args.verify:
        for name, data in files.items():
            require(
                (args.output / name).read_bytes() == data,
                f"{name} differs from regenerated payment comparison",
            )
    else:
        publish(args.output, files)
    return status
