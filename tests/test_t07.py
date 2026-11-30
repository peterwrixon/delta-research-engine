"""Exercise the reviewer separately from the installed award calculator."""

import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture
def reviewer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return importlib.import_module("checkpoint.households")


@pytest.fixture
def originals(reviewer, tmp_path):
    runs = reviewer.generate(tmp_path)
    controls = reviewer.csv_rows(
        (reviewer.ROOT / "checkpoint/controls/pass1_household_checks.csv").read_bytes()
    )
    source = [dict(r, change_in_cash_disposable_income_gbp=r["household_cash_change_gbp"]) for r in controls]
    review = importlib.import_module("checkpoint.common").Review()
    return runs, source, controls, review, tmp_path


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("duplicate", "duplicate case_id"),
        ("drop", "ID mismatch"),
        ("swap", "unit, run or AP"),
        ("unit", "unit, run or AP"),
        ("missing component", "scenario_hub_payment_gbp"),
        ("missing expected", "current_entitlement_gbp"),
    ],
)
def test_original_join_rejects_damaged_inputs(reviewer, originals, damage, reason):
    runs, source, controls, review, out = originals
    if damage == "duplicate":
        source.append(dict(source[0]))
    elif damage == "drop":
        source.pop()
    elif damage == "swap":
        parent = runs["identity"]["C02b"]
        parent["ap_start"], parent["ap_end"] = "2026-10-01", "2026-10-31"
    elif damage == "unit":
        runs["identity"]["C02b"]["unit_id"] = "other-parent"
    elif damage == "missing component":
        del runs["t06-preferred"]["C06"]["scenario_hub_payment_gbp"]
    else:
        del source[0]["current_entitlement_gbp"]
    with pytest.raises((ValueError, KeyError), match=reason):
        reviewer.pass1(*originals)


def test_penny_in_reviewer_control_does_not_change_cli(reviewer, originals):
    runs, source, controls, review, out = originals
    controls[0]["current_entitlement_gbp"] = "424.91"
    reviewer.pass1(*originals)
    assert review.numeric == [
        dict(control="C01/current_entitlement_gbp/reviewer", actual="424.90", expected="424.91")
    ]
    rows = json.loads((out / "original-households.json").read_text())
    assert len(rows) == 10 and rows[-1]["ordinary_scenario_uc"] == "424.90"
    assert rows[-1]["scenario_cash_including_hub_gbp"] == "484.90"


def test_missing_inputs_allow_independent_checks(tmp_path):
    missing = tmp_path / "missing"
    out = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "checkpoint",
            "--evidence",
            missing,
            "--sources",
            missing,
            "--legacy-python",
            missing,
            "--output",
            out,
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2, result.stderr
    assert json.loads((out / "status.json").read_text())["status"] == "pending"
    assert len(json.loads((out / "unresolved-inputs.json").read_text())) == 3
    assert len(json.loads((out / "independent-arithmetic.json").read_text())) == 4
    assert json.loads((out / "unavailable-national-inputs.json").read_text())["amount_gbp"] is None


def test_missing_inherited_figure_id_rejected(reviewer, tmp_path):
    figures = importlib.import_module("checkpoint.figures")
    sample = b"figure_id,value\nFIG-A-001,338.58\n"
    with pytest.raises(ValueError, match="inherited audit ID mismatch.*FIG-A-001"):
        figures.figures({"3B_figures.csv": sample}, sample, [], None, None, None, tmp_path)


def test_historical_byte_change_rejected(reviewer, monkeypatch, tmp_path):
    legacy = importlib.import_module("checkpoint.legacy")
    pinned = tmp_path / "legacy/L01/pinned"
    pinned.mkdir(parents=True)
    script = "uc_epc_welfare_model.py"
    (pinned / script).write_bytes((reviewer.ROOT / "legacy/L01/pinned" / script).read_bytes() + b" ")
    manifest = json.loads((reviewer.ROOT / "checkpoint/controls/legacy_replay.json").read_text())
    monkeypatch.setattr(legacy, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="historical byte mismatch"):
        legacy.replay(None, None, manifest, None, tmp_path)
