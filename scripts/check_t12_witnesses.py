"""Compare the inherited runs with retained T12-base witnesses, including input digests."""

import hashlib
import json
import sys
from pathlib import Path


def compare(candidate, witness):
    actual = sorted(p.name for p in candidate.iterdir() if p.is_file())
    expected = sorted(p.name for p in witness.iterdir() if p.is_file())
    if actual != expected:
        raise ValueError(f"{candidate}: file inventory differs")
    for name in actual:
        if name == "sha256.json":
            # Digests of provenance legitimately change. Check every file named in either manifest.
            for directory in (candidate, witness):
                manifest = json.loads((directory / name).read_bytes())
                if set(manifest) != set(actual) - {name}:
                    raise ValueError(f"{directory}: digest coverage differs from inventory")
                for key, digest in manifest.items():
                    if hashlib.sha256((directory / key).read_bytes()).hexdigest() != digest:
                        raise ValueError(f"{directory}/{key}: digest mismatch")
        elif name == "provenance.json":
            a, b = (json.loads((directory / name).read_bytes()) for directory in (candidate, witness))
            for obj in (a, b):
                obj.pop("code_file_sha256", None)
                obj.pop("sha256_code_fingerprint", None)
            if a != b:
                raise ValueError(
                    f"{candidate}: provenance differs at {sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))}"
                )
        elif (candidate / name).read_bytes() != (witness / name).read_bytes():
            raise ValueError(f"{candidate}/{name}: substantive difference")


if __name__ == "__main__":
    root, prior = map(Path, sys.argv[1:])
    pairs = [
        (f"{group}/{p.name}", f"t12-{group}/{p.name}")
        for group in ("t06", "t08", "t09", "t10")
        for p in sorted((prior / f"t12-{group}").iterdir())
        if (p / "provenance.json").is_file()
    ]
    pairs.extend([("t09/higher", "t12-higher"), ("t11", "t12-t11"), ("full-call", "t12-full-call-matched")])
    if len(pairs) != 26:
        raise ValueError(f"Expected 26 inherited comparisons, found {len(pairs)}")
    for rel, old in pairs:
        compare(root / rel, prior / old)
    print(f"{len(pairs)} inherited comparisons match, allowing only the code fingerprint and its digests.")
