"""Read-only checkpoint inputs and deterministic review reports."""

import csv
import hashlib
import io
import json
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PASS3 = "2afb45aee6c218210db7f19a0837ff805901b31ff097d2058a379288d36c2fb3"
PASS2 = "09cc4e635d183cdfcc7d99c9535bf4d32911da27729b62ffa0994fd1edf82f78"
ANCHOR = "fc8b07a5165f2c40db7ed25cc8e3fece4a096b11"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, obj):
    path.write_text(json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def csv_rows(raw):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    require(
        reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames),
        "missing or duplicate CSV headers",
    )
    rows = list(reader)
    require(all(None not in r and None not in r.values() for r in rows), "malformed CSV row")
    return rows


def indexed(rows, key):
    result = {}
    for row in rows:
        value = row[key]
        require(value and value not in result, f"missing or duplicate {key}: {value!r}")
        result[value] = row
    return result


def same_ids(actual, expected, label):
    diff = set(actual) ^ set(expected)
    require(not diff, f"{label} ID mismatch: {sorted(diff)}")


def archive(path, expected):
    raw = path.read_bytes()
    require(sha(raw) == expected, f"{path.name} SHA-256 mismatch, expected {expected}")
    with ZipFile(io.BytesIO(raw)) as z:
        require(len(z.namelist()) == len(set(z.namelist())), "duplicate archived member")
        members = {name: z.read(name) for name in z.namelist()}
    manifest = json.loads(members["manifest.json"])
    same_ids(members, [*manifest["files"], "manifest.json"], "manifest")
    for name, digest in manifest["files"].items():
        require(sha(members[name]) == digest, f"{name} member digest mismatch")
    return members


class Review:
    def __init__(self):
        self.numeric = []
        self.vintages = []
        self.pending = []
        self.invalid = []
        self.fingerprints = {}

    def number(self, where, actual, expected):
        a, e = Decimal(str(actual)), Decimal(str(expected))
        require(a.is_finite() and e.is_finite(), f"{where}: nonfinite amount")
        if a != e:
            self.numeric.append(dict(control=where, actual=str(actual), expected=str(expected)))

    def missing(self, name, digest=None):
        self.pending.append(dict(input=name, expected_sha256=digest))

    def file(self, name, path):
        raw = path.read_bytes()
        self.fingerprints[name] = sha(raw)
        return raw
