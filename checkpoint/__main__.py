"""Run the local Stage 4A T07 reviewer checkpoint from the repository root."""

import argparse
import io
import json
import platform
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile, BadZipFile

from .common import ANCHOR, PASS2, PASS3, ROOT, Review, archive, csv_rows, require, same_ids, sha, write
from .figures import figures
from .households import NATIONAL, additional, arithmetic, generate, pass1, payees
from .legacy import replay

STAGE0 = "810ed00e12a4cd3683dbcbfa395fc119e03384e93aa9f174ffc797c20db4d18b"
DOWNLOADS = Path.home() / "Downloads"
CONTROL_HASHES = {
    "additional_case_dispositions.csv": "2a2f828f3930e0b1ce177b1b1317db5e092691b92ce81663ba15845a35ab8d77",
    "independent_arithmetic.csv": "9d074af49d9941d289744f1ad1dcbc786c15bc68e8a3180418149fe9354c272d",
    "inherited_figure_audit.csv": "24e63c6b89bc27fad045c571f6f8e8475fea739c0d9cfed520d014349a0dc5cd",
    "legacy_replay.json": "ceb77c6423987f1c5cdac1b7585f5b01c8909e9a7e79eb7ad82dcb5692f7c963",
    "pass1_household_checks.csv": "322358e14e57c3d813783cb20e06f9c9c6dbe2de6797f518e8574ce91678aaba",
}


def sources(path):
    raw = path.read_bytes()
    require(sha(raw) == STAGE0, f"{path.name}: source transfer digest mismatch")
    with ZipFile(io.BytesIO(raw)) as z:
        require(len(set(z.namelist())) == len(z.namelist()), "duplicate source transfer member")
        data = {name: z.read(name) for name in z.namelist()}
    checks = {}
    for line in data["SHA256SUMS"].decode().splitlines():
        digest, name = line.split(maxsplit=1)
        require(
            name not in checks and sha(data[name]) == digest, f"{name}: source transfer manifest mismatch"
        )
        checks[name] = digest
    same_ids(data, [*checks, "SHA256SUMS"], "source transfer")
    return data


def run(args):
    require(platform.python_version() == "3.12.16", "use the locked modern CPython 3.12.16 environment")
    subprocess.run(["git", "merge-base", "--is-ancestor", ANCHOR, "HEAD"], cwd=ROOT, check=True)
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    review = Review()

    def check(label, func, *params):
        try:
            return func(*params)
        except FileNotFoundError as e:
            review.missing(Path(e.filename).name, CONTROL_HASHES.get(Path(e.filename).name))
        except (
            ValueError,
            KeyError,
            IndexError,
            ArithmeticError,
            BadZipFile,
            OSError,
            subprocess.SubprocessError,
        ) as e:
            review.invalid.append(dict(check=label, reason=str(e)))
        return None

    runs = check("installed CLI", generate, out)
    pack, supplement = None, None
    if args.evidence.is_file():
        pack = check("Pass 3 archive", archive, args.evidence, PASS3)
    else:
        review.missing(args.evidence.name, PASS3)
    if args.sources.is_file():
        supplement = check("Stage 0/4A transfer", sources, args.sources)
    else:
        review.missing(args.sources.name, STAGE0)
    if supplement:
        review.fingerprints.update({"source-transfer/" + k: sha(v) for k, v in supplement.items()})
        review.fingerprints["Stage 0/4A transfer"] = STAGE0
    if pack:
        review.fingerprints.update({"pass3/" + k: sha(v) for k, v in pack.items()})
        review.fingerprints["Stage 3 Pass 3 archive"] = PASS3

    def control(name):
        raw = review.file("review/" + name, args.controls / name)
        if sha(raw) != CONTROL_HASHES[name]:
            review.invalid.append(
                dict(
                    check=name,
                    reason="comparison control differs from supplied checkpoint",
                    expected_sha256=CONTROL_HASHES[name],
                    actual_sha256=sha(raw),
                )
            )
        return raw

    if runs:
        check("payments", payees, runs, out, review)
        check(
            "independent arithmetic",
            lambda: arithmetic(runs, csv_rows(control("independent_arithmetic.csv")), review, out),
        )
    if runs and pack:
        check(
            "original cases",
            lambda: pass1(
                runs,
                csv_rows(pack["3D_household_cases.csv"]),
                csv_rows(control("pass1_household_checks.csv")),
                review,
                out,
            ),
        )
        check(
            "additional cases",
            lambda: additional(
                runs,
                csv_rows(pack["3D_additional_cases.csv"]),
                csv_rows(control("additional_case_dispositions.csv")),
                review,
                out,
            ),
        )
    if pack:

        def figure_check():
            manifest = json.loads(pack["manifest_pass2.json"])
            require(json.loads(pack["manifest.json"])["input_pass2_sha256"] == PASS2, "Pass 2 release link")
            if supplement:
                require(
                    supplement["pass2/manifest.json"] == pack["manifest_pass2.json"],
                    "Pass 2 manifest mismatch",
                )
                inherited = supplement["pass2/3B_figures.csv"]
            else:
                inherited = pack["3B_figures.csv"][:68658]
            require(
                sha(inherited) == manifest["files"]["3B_figures.csv"], "inherited Pass 2 figure member digest"
            )
            review.fingerprints["Pass 2 figure member"] = sha(inherited)
            figures(
                pack,
                inherited,
                csv_rows(control("inherited_figure_audit.csv")),
                args.workbook,
                args.regulation,
                review,
                out,
            )

        check("figures", figure_check)

    def legacy_check():
        raw = control("legacy_replay.json")
        require(
            sha(raw) == CONTROL_HASHES["legacy_replay.json"],
            "unrecognised historical replay manifest",
        )
        if supplement:
            require(raw == supplement["review/legacy_replay.json"], "Stage 0 replay manifest mismatch")
        replay(supplement, args.legacy_python, json.loads(raw), review, out)

    check("L01", legacy_check)
    write(out / "numeric-failures.json", review.numeric)
    write(out / "vintage-differences.json", review.vintages)
    write(out / "unavailable-national-inputs.json", NATIONAL)
    write(out / "unresolved-inputs.json", review.pending)
    write(out / "validation-errors.json", review.invalid)
    state = (
        "failed"
        if review.numeric or review.invalid
        else "pending"
        if review.pending or review.vintages
        else "passed"
    )
    code = {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sorted((ROOT / "checkpoint").glob("*.py"))}
    write(
        out / "status.json",
        dict(
            status=state,
            anchor=ANCHOR,
            commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            python=platform.python_version(),
            checkpoint_sha256=code,
            modern_lock_sha256=sha((ROOT / "uv.lock").read_bytes()),
            legacy_lock_sha256=sha((ROOT / "legacy/L01/requirements.lock").read_bytes()),
            inputs=review.fingerprints,
            review="local software and arithmetic review",
            external_analytical_assurance="pending",
            policy_and_publication="existing approval gates retained",
            national=NATIONAL,
        ),
    )
    files = {
        str(p.relative_to(out)): sha(p.read_bytes())
        for p in sorted(out.rglob("*"))
        if p.is_file() and p.suffix != ".stderr"
    }
    write(out / "deterministic-files.json", files)
    print(
        f"T07 {state}: {len(review.numeric)} numeric failures, {len(review.invalid)} validation errors, "
        f"{len(review.vintages)} vintage differences, {len(review.pending)} missing inputs. {out}"
    )
    return {"passed": 0, "failed": 1, "pending": 2}[state]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory for this review")
    parser.add_argument("--evidence", type=Path, default=DOWNLOADS / "DELTA_UC_Stage_3_Pass_3_Evidence.zip")
    parser.add_argument(
        "--sources", type=Path, default=DOWNLOADS / "DELTA_T07_Stage0_and_Stage4A_Source_Files.zip"
    )
    parser.add_argument("--controls", type=Path, default=ROOT / "checkpoint/controls")
    parser.add_argument("--workbook", type=Path, default=ROOT / "outputs/t07-inputs/spring-2026.xlsx")
    parser.add_argument("--regulation", type=Path, default=ROOT / "outputs/t07-inputs/reg-2026-11-23.xml")
    parser.add_argument(
        "--legacy-python", type=Path, default=ROOT / "outputs/t07-inputs/legacy-venv/bin/python"
    )
    return run(parser.parse_args())


if __name__ == "__main__":
    sys.exit(main())
