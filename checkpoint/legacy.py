"""Verify historical inputs before running original entry points in a separate interpreter."""

import hashlib
import json
import os
import subprocess
import tempfile

from .common import ROOT, require, sha, write


def replay(archive, interpreter, manifest, review, out):
    base = ROOT / "legacy/L01"

    def read(name, digest):
        path = base / name
        if not path.is_file():
            review.missing(str(path.relative_to(ROOT)), digest)
            return None
        raw = path.read_bytes()
        require(sha(raw) == digest, f"{name}: historical byte mismatch")
        if archive is not None:
            require(raw == archive["stage0/" + name], f"{name}: Stage 0 mismatch")
        return raw

    for f in manifest["pinned_files"]:
        path = "pinned/" + f["path"]
        raw = read(path, f["sha256"])
        if raw is None:
            continue
        oid = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        require(oid == f["git_blob"], f"{path}: historical byte mismatch")
    saved = read("upload/uc_welfare_engine_outputs.md", manifest["upload_saved_markdown_sha256"])
    lock = (base / "requirements.lock").read_text().splitlines()
    require(
        "numpy==" + manifest["numpy"] in lock and "pandas==" + manifest["pandas"] in lock,
        "historical dependency pins",
    )
    ready = interpreter and interpreter.is_file()
    if ready:
        interpreter = interpreter.absolute()
        probe = "import platform,importlib.metadata as m,json,sys; print(json.dumps([platform.python_version(),*[m.version(n) for n in sys.argv[1:]]]))"
        versions = json.loads(
            subprocess.check_output(
                [interpreter, "-I", "-c", probe, *[v.split("==")[0] for v in lock]], text=True
            )
        )
        require(
            versions == [manifest["python"], *[v.split("==")[1] for v in lock]],
            "historical runtime version mismatch",
        )
    else:
        review.missing("isolated CPython " + manifest["python"] + " with legacy/L01/requirements.lock")
    directory = out / "replay"
    directory.mkdir()
    report = []
    for witness in manifest["replays"]:
        name = witness["witness"]
        source = "extracted_listing.py" if name == "batch4" else "uc_epc_welfare_model.py"
        script = base / name / source
        raw = read(f"{name}/{source}", witness["source_sha256"])
        expected = read(f"{name}/replayed_stdout.md", witness["generated_stdout_sha256"])
        if raw is None or expected is None:
            report.append(dict(witness=name, status="pending input"))
            continue
        require(len(expected) == witness["stdout_bytes"], f"{name}: output witness length")
        row = dict(
            witness=name, script_sha256=sha(raw), witness_sha256=sha(expected), status="pending runtime"
        )
        if ready:
            with tempfile.TemporaryDirectory() as work:
                proc = subprocess.run(
                    [interpreter, "-I", script],
                    cwd=work,
                    capture_output=True,
                    env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
                    timeout=180,
                )
            (directory / (name + ".stdout")).write_bytes(proc.stdout)
            (directory / (name + ".stderr")).write_bytes(proc.stderr)
            require(proc.returncode == 0, f"{name}: historical process exit {proc.returncode}")
            require(proc.stdout == expected, f"{name}: stdout differs from respective Stage 0 witness")
            if name == "pinned" and (base / name / "outputs/uc_welfare_engine_outputs.md").is_file():
                require(
                    proc.stdout == (base / name / "outputs/uc_welfare_engine_outputs.md").read_bytes(),
                    "pinned committed output mismatch",
                )
            row.update(status="byte match", stdout_bytes=len(proc.stdout), stdout_sha256=sha(proc.stdout))
        report.append(row)
    write(
        directory / "results.json",
        dict(
            versions=lock,
            python=manifest["python"],
            witnesses=report,
            saved_upload_sha256=sha(saved) if saved is not None else None,
            historical_commit=manifest["commit"],
        ),
    )
