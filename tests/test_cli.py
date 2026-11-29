import csv
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from delta_engine.cli import main
from delta_engine.model import FORMULA_VERSION

CASES = Path("data/fixtures/households.toml")
SCENARIOS = Path("config/scenarios")
EXTENSION = SCENARIOS / "extend_work_allowance.toml"
ADVERSE = SCENARIOS / "adverse_work_allowance.toml"
IDENTITY = SCENARIOS / "identity.toml"
EXPECTED = Path("tests/fixtures/awards.csv")


def args(output, scenario, cases=CASES):
    return ["compare", "--output", str(output), "--cases", str(cases), "--scenario", str(scenario)]


def rows(path):
    with path.open() as f:
        return {r["case_id"]: r for r in csv.DictReader(f)}


def check_bundle(output):
    digests = json.loads((output / "sha256.json").read_text())
    assert set(digests) == {"provenance.json", "status.json", "cases.csv", "comparison.md"}
    for name, expected in digests.items():
        assert sha256((output / name).read_bytes()).hexdigest() == expected
    prov = json.loads((output / "provenance.json").read_text())
    assert prov["input_sha256"]["lock"] == sha256(Path("uv.lock").read_bytes()).hexdigest()
    results = rows(output / "cases.csv")
    for trace in prov["traces"]:
        r = trace["result"]
        assert results[r["case_id"]] == r
        assert all(c in prov["statutory"]["records"] for c in trace["rule_claim_ids"])
    return results, prov


@pytest.mark.parametrize("order", [(EXTENSION, ADVERSE), (ADVERSE, EXTENSION)])
def test_both_orders_and_identity_in_same_process(tmp_path, order):
    expected = rows(EXPECTED)
    for n, scenario in enumerate((*order, IDENTITY, order[0])):
        out = tmp_path / str(n)
        main(args(out, scenario))
        actual, _ = check_bundle(out)
        assert actual.keys() == expected.keys()
        column = {EXTENSION: "extension_gbp", ADVERSE: "adverse_gbp", IDENTITY: "current_gbp"}[scenario]
        for case_id, row in actual.items():
            baseline = expected[case_id]["current_gbp"]
            alternative = expected[case_id][column]
            delta = Decimal(alternative) - Decimal(baseline)
            for measure in ("entitlement", "claimant_payable_cash", "dwp_direct_transfer"):
                assert row[f"current_{measure}_gbp"] == baseline
                assert row[f"scenario_{measure}_gbp"] == alternative
                assert Decimal(row[f"delta_{measure}_gbp"]) == delta
    for file in (tmp_path / "0").iterdir():
        assert file.read_bytes() == (tmp_path / "3" / file.name).read_bytes()


def test_cli_altered_option_and_nominal_weights(tmp_path):
    policy = tmp_path / "variant.toml"
    policy.write_text(EXTENSION.read_text().replace('"450.00"', '"500.00"'))
    cases = tmp_path / "weighted.toml"
    cases.write_text(CASES.read_text().replace("[[case]]", "[[case]]\nnominal_weight = 1"))
    output = tmp_path / "bundle"
    cmd = [str(Path(sys.executable).with_name("delta-engine")), *args(output, policy, cases), "--national-total"]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    withheld = {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
    assert json.loads(result.stdout) == withheld
    assert json.loads((output / "status.json").read_text())["national_dwp_transfer"] == withheld
    actual, prov = check_bundle(output)
    assert prov["input_sha256"]["scenario"] == sha256(policy.read_bytes()).hexdigest()
    assert prov["scenario"]["amount_gbp"] == "500.00"
    assert {k: r["scenario_entitlement_gbp"] for k, r in actual.items()} == {
        k: r["extension_500_gbp"] for k, r in rows(EXPECTED).items()}
    traces = {t["result"]["case_id"]: t for t in prov["traces"]}
    c10 = traces["P2-C10"]["result"]
    assert c10["scenario_allowance_gbp"] == "500.00"
    assert c10["scenario_excess_earnings_gbp"] == c10["scenario_earnings_reduction_gbp"] == "0.00"
    assert c10["delta_dwp_direct_transfer_gbp"] == "275.00"
    assert traces["C02a"]["result"]["scenario_allowance_basis"] == "statutory"
    assert actual["C01"]["scenario_allowance_gbp"] == "500.00"
    assert actual["C01"]["scenario_earnings_offset_gbp"] == "0.00"
    for key in ("C02a", "C02b"):
        assert actual[key]["delta_dwp_direct_transfer_gbp"] == "0.00"
    # A renamed case and changed earnings must still follow the household facts.
    cases.write_text(cases.read_text().replace('case_id = "P2-C10"', 'case_id = "other"')
                     .replace('assessed_earnings_gbp = "500.00"', 'assessed_earnings_gbp = "600.00"'))
    failed = subprocess.run(cmd, capture_output=True, text=True)
    assert failed.returncode == 2 and "different contents" in failed.stderr
    assert check_bundle(output)[0] == actual
    changed = tmp_path / "changed"
    main(args(changed, policy, cases))
    changed_rows, _ = check_bundle(changed)
    assert changed_rows["other"]["scenario_entitlement_gbp"] == "369.90"


def test_cli_rejects_unsupported_case_without_publishing(tmp_path):
    cases = tmp_path / "out-of-scope.toml"
    cases.write_text(CASES.read_text().replace("sanction = false", "sanction = true"))
    output = tmp_path / "bundle"
    cmd = [str(Path(sys.executable).with_name("delta-engine")), *args(output, EXTENSION, cases)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 2
    assert "case 1: unsupported sanction" in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("kind", ["household", "scenario"])
def test_cli_rejects_mistyped_evidence_reference_before_output(tmp_path, kind):
    bad = "3D_additional_cases.csv#P2-C1O"
    input_path = CASES if kind == "household" else EXTENSION
    changed = tmp_path / input_path.name
    changed.write_text(input_path.read_text().replace("3D_additional_cases.csv#P2-C10", bad))
    output = tmp_path / "runs" / "bundle"
    cases = changed if kind == "household" else CASES
    scenario = changed if kind == "scenario" else EXTENSION
    cli = Path(sys.executable).with_name("delta-engine")
    result = subprocess.run([cli, *args(output, scenario, cases)], capture_output=True, text=True)
    assert result.returncode == 2
    assert f"unknown {kind} evidence reference: {bad!r}" in result.stderr
    assert not output.parent.exists()


def test_installed_cli_rejects_a_different_checkout(tmp_path):
    # A second complete runtime tree, including distinct formula source. This
    # also exercises the regression when the reviewer runs tests from a ZIP.
    other = tmp_path / "checkout-b"
    for directory in ("src", "config", "data"):
        shutil.copytree(directory, other / directory)
    for filename in ("pyproject.toml", ".python-version", "uv.lock"):
        shutil.copyfile(filename, other / filename)
    model = other / "src/delta_engine/model.py"
    model.write_text(model.read_text().replace(FORMULA_VERSION, "checkout-b"))
    output = other / "outputs" / "bundle"
    cli_from_a = Path(sys.executable).with_name("delta-engine")
    result = subprocess.run([cli_from_a, *args(output, EXTENSION)], cwd=other,
                            capture_output=True, text=True)
    assert result.returncode == 2
    assert "different checkout" in result.stderr
    assert not output.parent.exists()
