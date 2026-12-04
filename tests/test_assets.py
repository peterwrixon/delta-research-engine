import csv
import json
from collections import defaultdict
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/fixtures/asset-events.json"


def run_assets(out, facts=None):
    command = [Path(sys.executable).with_name("delta-engine"), "assets", "--output", out]
    if facts is not None:
        path = out.parent / "facts.json"
        path.write_text(json.dumps(facts))
        command.extend(["--cases", path])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


def rows(out, table):
    with (out / (table + ".csv")).open() as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("assets") / "bundle"
    result = run_assets(out)
    assert result.returncode == 0, result.stderr
    return out


def test_repair_endpoints_expected_cash_and_break_even(bundle):
    rates = rows(bundle, "repair_sensitivity")
    assert [tuple(r[k] for k in ("success_percent", "expected_immediate")) for r in rates] == [
        ("0", "35900"),
        ("40", "27900"),
        ("60", "23900"),
        ("100", "15900"),
    ]
    for r in rates:
        assert (r["success_invoice"], r["failure_invoice"], r["direct_invoice"], r["break_even_percent"]) == (
            "15900",
            "35900",
            "25000",
            "54.5",
        )
    moves = [r for r in rows(bundle, "cash") if r["comparison"] == "repair-failure" and r["side"] == "scheme"]
    assert [(r["payee"], r["amount"]) for r in moves] == [("repairer", "10900"), ("installer", "25000")]


@pytest.mark.parametrize(
    "arm,total,increment,own,debt,days",
    [
        ("repair-success", 15900, 15900, 0, 0, 2),
        ("repair-failure", 35900, 35900, 0, 0, 4),
        ("refurbished", 16000, 16000, 0, 0, 2),
        ("replace", 25000, 25000, 0, 0, 3),
        ("warranty", 0, 0, 0, 0, 3),
        ("landlord", 0, 0, 0, 0, 3),
        ("prior-usable", 0, 0, 0, 0, 0),
        ("no-repair", 25000, 25000, 0, 0, 3),
        ("no-take-up", 25000, 0, 25000, 0, 3),
        ("full-help", 25000, 0, 0, 0, 3),
        ("partial-help", 25000, 15000, 3000, 0, 3),
        ("rural", 28500, 28500, 0, 0, 3),
        ("backlog", 16000, 16000, 0, 0, 2),
        ("P3-HH-04-grant", 30000, 30000, 0, 0, 3),
        ("P3-HH-04-mixed", 30000, 30000, 0, 10000, 3),
    ],
)
def test_dated_control(bundle, arm, total, increment, own, debt, days):
    r = next(r for r in rows(bundle, "events") if r["comparison"] == arm)
    assert tuple(
        r[k] for k in ("invoice_total", "incremental_public", "personal_paid", "advance", "days_without_use")
    ) == tuple(map(str, (total, increment, own, debt, days)))
    assert r["uc_change"] == "0"


def test_household_moves_and_origination_payees(bundle):
    moves = rows(bundle, "cash")
    for name, grant, debt in (("P3-HH-04-grant", 30000, 0), ("P3-HH-04-mixed", 20000, 10000)):
        funded = [r for r in moves if r["comparison"] == name and r["side"] == "scheme"]
        assert all(
            (r["date"], r["payer"], r["payee"]) == ("2026-10-05", "asset fund", "installer") for r in funded
        )
        assert {r["purpose"]: int(r["amount"]) for r in funded} == (
            {"grant": grant} | ({"advance origination": debt} if debt else {})
        )
        record = next(
            r for r in rows(bundle, "origination") if r["comparison"] == name and r["side"] == "scheme"
        )
        assert (record["opening_borrower_debt_after_issue"], record["future_recoveries"]) == (str(debt), "")
        household = next(r for r in rows(bundle, "events") if r["comparison"] == name)
        assert (household["ordinary_uc_each_side"], household["uc_received"]) == ("0", "False")
    bundle_cash = [r for r in moves if r["comparison"] == "move-bundle" and r["side"] == "scheme"]
    assert sum(int(r["amount"]) for r in bundle_cash) == 31000
    assert [r["amount"] for r in bundle_cash if r["payee"] == "delivery operator"] == ["2000"]
    repeat = [r for r in rows(bundle, "events") if r["comparison"] == "repeat-failure"]
    assert [r["restored"] for r in repeat] == ["2026-10-05", "2026-10-24"]


def test_payer_conservation_subtotals_and_benchmark(bundle):
    money = defaultdict(int)
    for r in rows(bundle, "cash"):
        if r["payer"] in {"asset fund", "council"}:
            money[r["comparison"], r["event"], r["side"]] += int(r["amount"])
    cases = rows(bundle, "events")
    for r in cases:
        if r["incremental_public"]:
            assert (
                int(r["incremental_public"])
                == money[r["comparison"], r["event"], "scheme"]
                - money[r["comparison"], r["event"], "baseline"]
            )
    by_case = {r["comparison"]: r for r in cases}
    assert (
        by_case["install-unknown"]["known_quote_subtotal"],
        by_case["install-unknown"]["invoice_total"],
        by_case["install-unknown"]["reason"],
    ) == ("22500", "", "unpriced installation")
    assert (by_case["help-unknown"]["invoice_total"], by_case["help-unknown"]["grant"]) == ("25000", "")
    assert by_case["responsibility-unknown"]["restored"] == ""
    (r,) = rows(bundle, "benchmark")
    assert (r["quantity"], r["GBP"], r["calculated_mean_pence"], r["value_cell"], r["quantity_cell"]) == (
        "19455",
        "4363344",
        "22428",
        "T46 E8",
        "T44 G8",
    )
    assert r["workbook_sha256"] == "9da4a81279d6b473fe9559d66004c4603b9f1b227004635a6dc5b4dd674dfe3f"
    assert json.loads((bundle / "status.json").read_bytes())["national"] == {
        "amount_gbp": None,
        "reason": "representative GB population inputs unavailable",
    }


def test_changed_quote_transmits_and_changes_expected_cash(tmp_path):
    cfg = json.loads(SOURCE.read_bytes())
    cfg["quotes"]["installed-washer"]["item"] = 28000
    cfg["repair_sensitivity"]["probability_percent"] = [50]
    out = tmp_path / "out"
    assert run_assets(out, cfg).returncode == 0
    (expected,) = rows(out, "repair_sensitivity")
    assert (expected["success_invoice"], expected["failure_invoice"], expected["expected_immediate"]) == (
        "15900",
        "38900",
        "27400",
    )
    costs = next(r for r in rows(out, "service_cost") if r["comparison"] == "replace")
    assert costs["incremental_public"] == "28000"
    moves = [r for r in rows(out, "cash") if r["comparison"] == "replace" and r["side"] == "scheme"]
    assert [(r["amount"], r["payee"]) for r in moves] == [("28000", "installer")]


@pytest.mark.parametrize(
    "damage",
    [
        "duplicate id",
        "duplicate need",
        "repeated help",
        "split delivery",
        "negative price",
        "repeat before restoration",
        "double delivery",
        "success above 100",
    ],
)
def test_invalid_asset_input_leaves_no_bundle(tmp_path, damage):
    cfg = json.loads(SOURCE.read_bytes())
    arm = cfg["comparisons"]["move-bundle"]
    if damage == "duplicate id":
        arm["events"].append("bed")
    elif damage == "duplicate need":
        cfg["events"]["fridge"]["item"] = "bed"
    elif damage == "repeated help":
        arm["facts"] = {"prior_help": 500, "prior_reference": "one voucher"}
    elif damage == "split delivery":
        cfg["shipments"]["second"] = cfg["shipments"]["move-load"]
        cfg["events"]["fridge"]["shipment"] = "second"
    elif damage == "negative price":
        cfg["quotes"]["installed-washer"]["item"] = -1
    elif damage == "repeat before restoration":
        cfg["events"]["repeat"].update(day="2026-10-04", issue="2026-10-04", attempt="2026-10-05")
    elif damage == "double delivery":
        cfg["quotes"]["bed"]["delivery"] = 2000
    else:
        cfg["repair_sensitivity"]["probability_percent"] = [101]
    out = tmp_path / "out"
    assert run_assets(out, cfg).returncode and not out.exists()


def test_unavailable_refurb_access_and_conditional_dates(tmp_path):
    cfg = json.loads(SOURCE.read_bytes())
    cfg["quotes"]["refurb"]["accessible"] = False
    out = tmp_path / "out"
    assert run_assets(out, cfg).returncode == 0
    cases = {r["comparison"]: r for r in rows(out, "events")}
    assert cases["refurbished"]["restored"] == "" and cases["refurbished"]["reason"]
    assert cases["install-unknown"]["restored"] == ""
    assert cases["install-unknown"]["quoted_ready_if_funded"] == "2026-10-06"
