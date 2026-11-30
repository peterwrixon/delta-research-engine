"""Reviewer controls for dated transfers. Run the installed entry point on real fixture inputs."""

import csv
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

import pytest

CLI = Path(sys.executable).with_name("delta-engine")
FIXTURES = Path("data/fixtures")
SCENARIOS = Path("config/scenarios")
IDENTITY = SCENARIOS / "identity.toml"


def run(out, case, option, *, facts=None, policy=None):
    args = [
        CLI,
        "payments",
        "--cases",
        facts or FIXTURES / f"payments_{case}.toml",
        "--scenario",
        policy or (IDENTITY if option == "identity" else SCENARIOS / f"t08/{option}.toml"),
        "--output",
        out,
    ]
    subprocess.run(args, check=True, capture_output=True)
    subprocess.run([*args, "--verify"], check=True, capture_output=True)
    return args


def rows(out, file, **where):
    with (out / file).open() as f:
        return [r for r in csv.DictReader(f) if all(r[k] == v for k, v in where.items())]


def variant(tmp, file, pairs):
    text = file.read_text()
    for old, new in pairs:
        assert old in text
        text = text.replace(old, new)
    path = tmp / file.name
    path.write_text(text)
    return path


def test_paused_debt_closes_and_repeats(tmp_path):
    out = tmp_path / "bundle"
    args = run(out, "creditor", "pause")
    subprocess.run(args, check=True, capture_output=True)
    obs = rows(out, "periods.csv")
    assert [
        (
            r["claimant_cash_gbp"],
            r["dwp_to_third_party_gbp"],
            r["closing_gbp"],
            r["delta_claimant_cash_for_ap_gbp"],
        )
        for r in obs
    ] == [
        ("394.90", "30.00", "0.00", "0.00"),
        ("424.90", "0.00", "0.00", "0.00"),
        ("424.90", "0.00", "30.00", "30.00"),
        ("394.90", "30.00", "0.00", "-30.00"),
    ]
    final = rows(out, "cutoffs.csv")[-1]
    for s in ("current", "scenario"):
        assert [
            final[f"{s}_{k}_gbp"]
            for k in ("ordinary_earned", "claimant_cash", "dwp_third_party", "dwp_total", "debt")
        ] == ["849.80", "819.80", "30.00", "849.80", "0.00"]
    assert json.loads((out / "status.json").read_text())["national_dwp_transfer"] == {
        "amount_gbp": None,
        "reason": "representative GB population inputs unavailable",
    }


@pytest.mark.parametrize(
    "debt,due,paid,remaining",
    [
        ("20.00", "20.00", "20.00", "0.00"),
        ("15.00", "30.00", "15.00", "0.00"),
        ("0.00", "30.00", "0.00", "0.00"),
        ("500.00", "490.00", "424.90", "75.10"),
        ("50.00", "30.00", "30.00", "20.00"),
    ],
)
def test_collection_limits(tmp_path, debt, due, paid, remaining):
    facts = variant(
        tmp_path,
        FIXTURES / "payments_creditor.toml",
        [
            ('opening_debt_gbp = "30.00"', f'opening_debt_gbp = "{debt}"'),
            ('collection_due_gbp = "30.00"', f'collection_due_gbp = "{due}"'),
        ],
    )
    out = tmp_path / "bundle"
    run(out, "creditor", "pause", facts=facts)
    first, last = rows(out, "periods.csv", side="scenario")
    assert first["delta_claimant_cash_for_ap_gbp"] == last["dwp_to_third_party_gbp"] == paid
    assert last["closing_gbp"] == remaining


@pytest.mark.parametrize(
    "option,claimant,dwp,gain",
    [
        ("identity", "964.34", "964.34", "0.00"),
        ("early", "964.34", "964.34", "0.00"),
        ("grant", "1024.34", "1024.34", "60.00"),
        ("provider", "624.34", "964.34", "0.00"),
    ],
)
def test_childcare_settlement(tmp_path, option, claimant, dwp, gain):
    out = tmp_path / "bundle"
    run(out, "childcare", option)
    (r,) = rows(out, "periods.csv", side="scenario")
    assert [
        r[k]
        for k in (
            "ordinary_uc_gbp",
            "childcare_element_gbp",
            "payable_uc_without_childcare_gbp",
            "bill_less_payable_uc_increase_gbp",
        )
    ] == ["964.34", "340.00", "624.34", "60.00"]
    assert (r["claimant_cash_gbp"], r["dwp_total_gbp"]) == (claimant, dwp)
    final = rows(out, "cutoffs.csv")[-1]
    assert final["delta_net_claimant_cash_gbp"] == gain and final["scenario_unpaid_invoice_gbp"] == "0.00"
    if option == "provider":
        (day,) = rows(out, "cutoffs.csv", cutoff="2026-11-07")
        assert [
            day[k]
            for k in (
                "scenario_unpaid_invoice_gbp",
                "current_unpaid_invoice_gbp",
                "delta_net_claimant_cash_gbp",
                "scenario_dwp_third_party_gbp",
            )
        ] == ["60.00", "0.00", "60.00", "340.00"]
    if option == "early":
        (day,) = rows(out, "cutoffs.csv", cutoff="2026-11-06")
        assert day["delta_claimant_cash_gbp"] == "340.00"


def test_early_date_crosses_cutoff(tmp_path):
    policy = variant(tmp_path, SCENARIOS / "t08/early.toml", [("2026-10-31", "2026-11-01")])
    for name, config, at_oct in (("original", None, "340.00"), ("later", policy, "0.00")):
        out = tmp_path / name
        run(out, "childcare", "early", policy=config)
        (r,) = rows(out, "cutoffs.csv", cutoff="2026-10-31")
        assert r["scenario_dwp_total_gbp"] == at_oct
        assert rows(out, "cutoffs.csv")[-1]["scenario_dwp_total_gbp"] == "964.34"


@pytest.mark.parametrize(
    "option,protection",
    [
        ("identity", [0] * 6),
        ("continued", [60, 60, 60, 60, 0, 0]),
        ("expiry", [60, 60, 0, 0, 0, 0]),
        ("erosion", [60, 40, 0, 0, 0, 0]),
    ],
)
def test_matched_transition(tmp_path, option, protection):
    out = tmp_path / "bundle"
    run(out, "transition", option)
    existing = rows(out, "periods.csv", unit_id="existing-parent", side="scenario")
    new = rows(out, "periods.csv", unit_id="new-parent", side="scenario")
    for r, n, paid in zip(existing, new, protection, strict=True):
        assert all(r[k] == n[k] for k in ("ap_start", "ap_end", "payment_date", "ordinary_uc_gbp"))
        assert Decimal(r["protection_remaining_gbp"]) == Decimal(r["protection_paid_gbp"]) == paid
        assert n["protection_paid_gbp"] == "0.00"
        assert Decimal(r["claimant_cash_gbp"]) - Decimal(n["claimant_cash_gbp"]) == paid


def test_erosion_700_reference_with_later_fall(tmp_path):
    facts = variant(
        tmp_path,
        FIXTURES / "payments_transition.toml",
        [(a + ".00", b + ".00") for a, b in [("660", "700"), ("600", "650"), ("620", "680"), ("670", "710")]],
    )
    out = tmp_path / "bundle"
    run(out, "transition", "erosion", facts=facts)
    rs = rows(out, "periods.csv", unit_id="existing-parent", side="scenario")
    assert [r["protection_paid_gbp"] for r in rs] == ["50.00", "20.00", "0.00", "0.00", "0.00", "0.00"]


def test_unknown_change_withholds_only_affected_outcome(tmp_path):
    config = variant(tmp_path, SCENARIOS / "t08/continued.toml", [('"end"', '"unknown"')])
    out = tmp_path / "bundle"
    run(out, "transition", "continued", policy=config)
    a, b = rows(out, "periods.csv", unit_id="existing-parent", side="scenario")[-2:]
    for r in (a, b):
        assert r["ordinary_uc_gbp"] == r["known_dwp_gbp"] == "610.00"
        assert r["protection_paid_gbp"] == r["dwp_total_gbp"] == "" and "unknown" in r["unresolved"]
    assert rows(out, "cutoffs.csv", unit_id="existing-parent")[-1]["scenario_net_claimant_cash_gbp"] == ""
    assert rows(out, "periods.csv", unit_id="new-parent", side="scenario")[-1]["dwp_total_gbp"] == "610.00"


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("missing", "missing event"),
        ("duplicate", "duplicate event"),
        ("extra", "425.90 ledger, 424.90 scheduled"),
        ("offset", "unexpected event"),
        ("date", "cash_date"),
        ("payee", "payee"),
    ],
)
def test_audit_actual_transfers(tmp_path, damage, reason):
    out = tmp_path / "bundle"
    cmd = run(out, "creditor", "pause")
    data = rows(out, "events.csv")
    row = next(
        r
        for r in data
        if r["side"] == "scenario" and r["purpose"] == "creditor collection" and r["amount_gbp"] == "30.00"
    )
    if damage == "missing":
        data.remove(row)
    elif damage == "duplicate":
        data.append(row.copy())
    elif damage in ("extra", "offset"):
        data.append(dict(row, event_id="extra", amount_gbp="1.00"))
        if damage == "offset":
            data.append(dict(row, event_id="offset", amount_gbp="-1.00"))
    else:
        row["payee" if damage == "payee" else "cash_date"] = "DWP" if damage == "payee" else "2026-11-07"
    with (out / "events.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=data[0])
        writer.writeheader()
        writer.writerows(data)
    result = subprocess.run([*cmd, "--verify"], capture_output=True, text=True)
    assert result.returncode != 0 and reason in result.stderr


def test_unsupported_own_recovery(tmp_path):
    facts = variant(
        tmp_path,
        FIXTURES / "payments_creditor.toml",
        [('route = "external_creditor"', 'route = "dwp_advance"')],
    )
    with pytest.raises(subprocess.CalledProcessError) as error:
        run(tmp_path / "out", "creditor", "pause", facts=facts)
    assert b"DWP advance recovery" in error.value.stderr and not (tmp_path / "out").exists()


def test_partial_erosion_then_fall_and_change(tmp_path):
    facts = variant(tmp_path, FIXTURES / "payments_transition.toml", [('"670.00"', '"615.00"')])
    out = tmp_path / "bundle"
    run(out, "transition", "erosion", facts=facts)
    rs = rows(out, "periods.csv", side="scenario", unit_id="existing-parent")
    assert [r["protection_paid_gbp"] for r in rs] == ["60.00", "40.00", "40.00", "40.00", "40.00", "40.00"]
    assert "change permits continuation" in rs[4]["decision"]


@pytest.mark.parametrize(
    "option,purpose", [("early", "early UC instalment"), ("provider", "provider UC credit")]
)
def test_portion_varies_without_changing_entitlement(tmp_path, option, purpose):
    policy = tmp_path / "amount.toml"
    policy.write_text((SCENARIOS / f"t08/{option}.toml").read_text() + 'portion_gbp = "200.00"\n')
    out = tmp_path / "bundle"
    run(out, "childcare", option, policy=policy)
    (event,) = rows(out, "events.csv", side="scenario", purpose=purpose)
    assert event["amount_gbp"] == "200.00"
    (ordinary,) = rows(out, "events.csv", side="scenario", purpose="ordinary claimant UC")
    assert ordinary["amount_gbp"] == "764.34"
    assert rows(out, "cutoffs.csv")[-1]["scenario_dwp_total_gbp"] == "964.34"
