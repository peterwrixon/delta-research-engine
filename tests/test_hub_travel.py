import csv
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_remote_home_removes_only_beas_fare(tmp_path):
    out = tmp_path / "service"
    subprocess.run(
        [Path(sys.executable).with_name("delta-engine"), "hub-service", "--output", out], cwd=ROOT, check=True
    )

    def rows(name):
        with (out / (name + ".csv")).open() as f:
            return [r for r in csv.DictReader(f) if r["comparison"] == "remote"]

    bea = next(r for r in rows("households") if r["person"] == "Bea")
    assert (bea["reward_earned"], bea["direct_to_provider"], rows("service")[0]["gross_hub_cost"]) == (
        "1500",
        "0",
        "175500",
    )


import json
import pytest


def run(out, facts=None):
    command = [Path(sys.executable).with_name("delta-engine"), "hub-travel", "--output", out]
    if facts is not None:
        path = out.parent / "travel.json"
        path.write_text(json.dumps(facts))
        command.extend(["--cases", path])
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


@pytest.fixture(scope="module")
def journeys(tmp_path_factory):
    out = tmp_path_factory.mktemp("travel") / "bundle"
    assert run(out).returncode == 0
    with (out / "journeys.csv").open() as f:
        return {r["comparison"]: r for r in csv.DictReader(f)}


@pytest.mark.parametrize(
    "case,can,needed,provider,gain",
    [
        ("home", True, 0, 0, 750),
        ("spoke-direct", True, 0, 1200, 750),
        ("prepaid", True, 0, 1200, 750),
        ("advance", True, 1200, 0, 750),
        ("late-advance", False, 1200, 0, 0),
        ("self-no-float", False, 1200, 0, 0),
        ("reimbursement-no-float", False, 1200, 0, 0),
        ("reimbursement-with-float", True, 1200, 0, 750),
        ("self-with-float", True, 1200, 0, -450),
        ("rural-accessible", True, 0, 3200, 750),
        ("existing-pass", True, 0, 0, 750),
        ("partial-pass", True, 0, 700, 750),
        ("school-pass", True, 0, 1200, 750),
        ("new-pass", True, 0, 1650, 750),
        ("unusable-ticket", False, 1200, 1200, 0),
        ("two-purposes", True, 0, 1200, 750),
        ("no-route", False, "", 0, 0),
        ("usable-remote-fallback", True, 0, 0, 750),
        ("declined", False, 0, 0, 0),
        ("unable", False, 0, 0, 0),
        ("cancelled-after-trip", False, 1200, 0, 0),
        ("cancelled-no-refund", False, 1200, 0, -1200),
    ],
)
def test_journey_outcomes(journeys, case, can, needed, provider, gain):
    r = journeys[case]
    assert (r["can_participate"], r["required_upfront"], r["provider_cash"], r["net_gain"]) == tuple(
        map(str, (can, needed, provider, gain))
    )
    assert int(r["ordinary_uc"]) == 42490
    assert int(r["final_cash"]) == int(r["opening_cash"]) + 42490 + gain
    assert int(r["consolidated_increment"]) == int(r["council_known_increment"]) + int(
        r["dwp_known_increment"]
    )


def test_advance_repayment_and_unknown_cost(journeys):
    assert journeys["late-advance"]["returned_advance"] == "1200"
    assert journeys["new-pass"]["council_known_increment"] == "1650"
    for name in ("unknown-route", "unknown-fare", "unverified-pass"):
        r = journeys[name]
        assert (r["reward_paid"], r["ordinary_uc"], r["net_gain"]) == ("750", "42490", "")
        assert r["reason"]


@pytest.mark.parametrize(
    "key,val",
    [
        ("beneficiary", "child"),
        ("zone", "other"),
        ("purpose", "school"),
        ("accessible", False),
        ("end", "2026-10-05"),
    ],
)
def test_pass_must_fit_journey(tmp_path, key, val):
    cfg = json.loads((ROOT / "data/fixtures/hub-travel.json").read_bytes())
    case = cfg["comparisons"]["existing-pass"]
    case["cover"][key] = val
    cfg["comparisons"] = {"test": case}
    out = tmp_path / "out"
    assert run(out, cfg).returncode == 0
    with (out / "journeys.csv").open() as f:
        r = next(csv.DictReader(f))
    assert (r["eligible_cover"], r["provider_cash"]) == ("0", "1200")


@pytest.mark.parametrize(
    "edit",
    [
        {"linked_purposes": ["Hub training", "Hub training"]},
        {"person": "Alex"},
        {"date": "2026-10-13"},
        {"fare": -1},
        {"outcome": "cancelled-after-trip", "route": "unavailable"},
        {"reimbursements": [1200, 1200]},
    ],
)
def test_invalid_travel_rejected(tmp_path, edit):
    cfg = json.loads((ROOT / "data/fixtures/hub-travel.json").read_bytes())
    cfg["comparisons"] = {"invalid": edit}
    result = run(tmp_path / "out", cfg)
    assert result.returncode and not (tmp_path / "out").exists()


def test_boarding_not_end_of_day_and_fare_transmission(tmp_path):
    cfg = json.loads((ROOT / "data/fixtures/hub-travel.json").read_bytes())
    cfg["comparisons"] = {"exact": {"issue_time": "09:00", "instrument": "advance"}, "rate": {"fare": 1837}}
    out = tmp_path / "out"
    assert run(out, cfg).returncode == 0
    with (out / "journeys.csv").open() as f:
        exact, rate = csv.DictReader(f)
    assert (exact["can_make_trip"], exact["cash_at_departure"], exact["returned_advance"]) == (
        "False",
        "0",
        "1200",
    )
    assert (rate["reward_paid"], rate["provider_cash"], rate["consolidated_increment"]) == (
        "750",
        "1837",
        "2587",
    )


def test_advice_only_booking_cannot_draw_expense_support(tmp_path):
    cfg = json.loads((ROOT / "data/fixtures/hub-travel.json").read_bytes())
    cfg["comparisons"] = {"test": {"person": "Dee", "appointment": "D1"}}
    out = tmp_path / "out"
    result = run(out, cfg)
    assert result.returncode and "ineligible for new travel support" in result.stderr and not out.exists()
