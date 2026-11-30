"""Shared deterministic CLI bundle and checkout operations."""

from datetime import date
import hashlib
import json
from pathlib import Path
import tempfile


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
        if (
            directory.is_dir()
            and {p.name for p in directory.iterdir()} == files.keys()
            and all(
                (directory / name).is_file() and (directory / name).read_bytes() == raw
                for name, raw in files.items()
            )
        ):
            return
        raise ValueError(
            f"output already exists with different contents: {directory}; choose a new output directory"
        )


def code_fingerprint(root):
    return {
        str(p.relative_to(root)): digest(p.read_bytes())
        for p in [
            root / "pyproject.toml",
            root / ".python-version",
            *sorted((root / "src/delta_engine").glob("*.py")),
        ]
    }


def require_checkout(root):
    if Path(__file__).resolve().parent != (root / "src/delta_engine").resolve():
        raise ValueError(
            "installed delta-engine belongs to a different checkout; "
            "run uv sync --locked and use this checkout's executable"
        )
