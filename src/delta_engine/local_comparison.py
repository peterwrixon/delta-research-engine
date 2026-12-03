"""Read versioned inputs and publish a deterministic bounded household comparison."""

import json
from .bundle import code_fingerprint, digest, json_text, publish
from .council_report import distinct_fields
from .model import national_transfer
from .report import csv_report


def read_input(path):
    raw = path.read_bytes()
    return json.loads(raw, object_pairs_hook=distinct_fields), digest(raw)


def save_comparison(root, output, tables, markdown, provenance):
    provenance = dict(provenance, code_file_sha256=code_fingerprint(root))
    files = {name + ".csv": csv_report(rows).encode() for name, rows in tables.items()}
    files["comparison.md"] = markdown.encode()
    files["provenance.json"] = json_text(provenance).encode()
    files["status.json"] = json_text(
        dict(national=national_transfer(), independent_assurance="pending")
    ).encode()
    files["sha256.json"] = json_text({name: digest(raw) for name, raw in files.items()}).encode()
    publish(output, files)
