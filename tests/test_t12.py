"""Independent October controls for the installed Hub service comparator."""

import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def cli(out, *args, check=True):
    return subprocess.run(
        [
            str(Path(sys.executable).with_name("delta-engine")),
            "hub-service",
            "--output",
            str(out),
            *map(str, args),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=check,
    )


def rows(out, table, comparison):
    with (out / (table + ".csv")).open() as f:
        return [r for r in csv.DictReader(f) if r["comparison"] == comparison]


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("t12") / "service"
    cli(out)
    return out


def test_stock_flow_and_staff_constraint(bundle):
    for design, offered, booked, complete, unmet, unique, operating in [
        ("preferred", 12, 8, 7, 0, 3, 118000),
        ("less-staff", 4, 4, 4, 4, 3, 54000),
        ("no-staff", 0, 0, 0, 8, 0, 22000),
    ]:
        (r,) = rows(bundle, "service", design)
        assert [
            int(r[k]) for k in ("unique_enrolled", "spells", "active_person_days", "stock_denominator_days")
        ] == [5, 6, 152, 31]
        assert [
            int(r[k])
            for k in ("offered", "booked", "completed", "unmet", "unique_attendees", "operating_cost")
        ] == [offered, booked, complete, unmet, unique, operating]
        a = rows(bundle, "appointments", design)
        assert len(a) == 9 and len({x["request"] for x in a}) == 9
        assert sum(x["result"] == "declined" for x in a) == 1
        assert booked + unmet + 1 == len(a)
        for day in rows(bundle, "capacity", design):
            assert int(day["booked"]) + int(day["idle"]) == int(day["offered"])
    assert rows(bundle, "service", "no-staff")[0]["operating_pence_per_completion"] == ""
    assert rows(bundle, "service", "preferred")[0]["operating_pence_per_completion"] == "16857"


@pytest.mark.parametrize(
    "design,alex,bea",
    [
        ("preferred", 6000, 1500),
        ("C0", 0, 0),
        ("C1", 7500, 7500),
        ("C2", 0, 53000),
        ("C3", 15000, 53000),
        ("C4b", 10000, 10000),
        ("C4c", 0, 15000),
        ("C4d", 10000, 25000),
    ],
)
def test_individual_rewards_and_access(bundle, design, alex, bea):
    people = {r["person"]: r for r in rows(bundle, "households", design)}
    for person, value in (("Alex", alex), ("Bea", bea), ("Cal", 0), ("Dee", 0), ("Eli", 0)):
        r = people[person]
        assert int(r["reward_earned"]) == int(r["household_gain"]) == value
        assert int(r["payable_ordinary_uc"]) == (0 if person == "Dee" else 42490)
        assert r["change_uc"] == r["essential_floor_change_assumption"] == "0"
    assert [x["result"] for x in rows(bundle, "appointments", "claimants") if x["person"] == "Dee"] == [
        "outside advice access"
    ]
    assert [x["result"] for x in rows(bundle, "appointments", "simple") if x["person"] == "Bea"] == [
        "unmet by spell end"
    ] * 2


@pytest.mark.parametrize(
    "design,delta,gain",
    [
        ("preferred", "0", "6000"),
        ("earnings", "-3300", "2700"),
        ("offset", "-6000", "0"),
        ("unknown-local", "-3300", ""),
    ],
)
def test_t06_interface(bundle, design, delta, gain):
    r = next(x for x in rows(bundle, "households", design) if x["person"] == "Alex")
    assert r["reward_earned"] == r["reward_settled"] == "6000"
    assert r["change_uc"] == delta and r["household_gain"] == gain
    if not gain:
        assert r["ctr_change"] == "" and "Brent" in r["reason"]


def test_expense_and_cross_period_cash(bundle):
    for option, direct, incurred, returned, gain in [
        ("preferred", 1200, 0, 0, 1500),
        ("reimbursed", 0, 1200, 1200, 1500),
        ("delayed", 0, 1200, 1200, 1500),
        ("self-funded", 0, 1200, 0, 300),
    ]:
        person = next(x for x in rows(bundle, "households", option) if x["person"] == "Bea")
        assert [
            int(person[k])
            for k in ("direct_to_provider", "incurred_by_person", "reimbursed", "household_gain")
        ] == [direct, incurred, returned, gain]
    cutoff = next(
        x
        for x in rows(bundle, "cash_cutoffs", "delayed")
        if x["person"] == "Bea" and x["cutoff"] == "2026-10-31"
    )
    assert cutoff["change_after_interactions"] == "-1200"
    reward = next(x for x in rows(bundle, "lifecycle", "delayed") if x["request"] == "A4")
    assert (reward["earned_on"], reward["due"], reward["settled"]) == (
        "2026-10-27",
        "2026-10-29",
        "2026-11-28",
    )
    for h in rows(bundle, "households", "unsettled"):
        assert h["reward_settled"] == "0" and h["reward_outstanding"] == h["reward_earned"]


def test_fiscal_consolidation_and_cash(bundle):
    for name in ("preferred", "offset", "shared-funding", "extensions", "unsettled"):
        (s,) = rows(bundle, "service", name)
        fiscal = rows(bundle, "fiscal", name)
        inter = int(s["central_reimbursement"])
        assert sum(int(r["amount"]) for r in fiscal if r["category"] != "internal") == int(
            s["consolidated_increment"]
        )
        assert sum(int(r["amount"]) for r in fiscal if r["category"] == "internal") == inter
        assert int(s["central_increment"]) + int(s["council_increment"]) == int(s["consolidated_increment"])
        assert sum(int(r["amount"]) for r in fiscal if "common administration" in r["item"]) == 6000
        cash = rows(bundle, "public_cash", name)
        unpaid = sum(int(r["reward_outstanding"]) for r in rows(bundle, "households", name))
        assert sum(int(r["amount"]) for r in cash if r["item"] != "delivery reimbursement") + unpaid == int(
            s["consolidated_increment"]
        )
    (base,) = rows(bundle, "service", "preferred")
    assert (
        base["gross_hub_cost"],
        base["consolidated_increment"],
        base["council_increment"],
        base["central_increment"],
        base["central_reimbursement"],
    ) == ("188700", "188700", "180000", "8700", "0")
    (shared,) = rows(bundle, "service", "shared-funding")
    assert (shared["consolidated_increment"], shared["council_increment"], shared["central_increment"]) == (
        "188700",
        "0",
        "188700",
    )
    bridge = json.loads((bundle / "offset_sensitivity.json").read_bytes())
    assert (bridge["candidate_gbp_m"], bridge["applied_to_named_service"]) == ("323.7", 0)


def new_input(tmp_path, path):
    return json.loads((ROOT / path).read_bytes()), tmp_path / Path(path).name


def test_rate_caps_and_unrelated_arms(tmp_path, bundle):
    data, inp = new_input(tmp_path, "config/scenarios/t12-service.json")
    data["comparisons"]["preferred"]["session_rate"] = 2000
    data["comparisons"]["preferred"]["session_limit"] = 3
    data["comparisons"]["preferred"]["ap_cap"] = 5500
    inp.write_text(json.dumps(data))
    dest = tmp_path / "altered"
    cli(dest, "--scenario", inp)
    h = {r["person"]: r for r in rows(dest, "households", "preferred")}
    assert h["Alex"]["reward_earned"] == "5500" and h["Bea"]["reward_earned"] == "2000"
    assert rows(dest, "service", "C0") == rows(bundle, "service", "C0")


def test_binding_cap_and_unresolved_interaction(tmp_path):
    data, inp = new_input(tmp_path, "data/fixtures/hub-service.json")
    data["people"]["Alex"]["household"] = "SYN-binding-cap"
    data["people"]["Bea"]["unresolved_interactions"] = ["child maintenance variation undetermined"]
    inp.write_text(json.dumps(data))
    cfg, policy = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["comparisons"] = {"counted": {"legal": "cap-count"}}
    policy.write_text(json.dumps(cfg))
    dest = tmp_path / "cap"
    cli(dest, "--cases", inp, "--scenario", policy)
    people = {r["person"]: r for r in rows(dest, "households", "counted")}
    assert (
        people["Alex"]["ordinary_baseline"],
        people["Alex"]["change_uc"],
        people["Alex"]["household_gain"],
    ) == ("37490", "-6000", "0")
    assert (people["Bea"]["change_uc"], people["Bea"]["reward_earned"], people["Bea"]["household_gain"]) == (
        "0",
        "1500",
        "",
    )


@pytest.mark.parametrize(
    "damage,message",
    [
        ("milestone", "duplicate participant milestone"),
        ("request", "duplicate request"),
        ("spell", "overlapping spells"),
        ("NI", "NI requires separate"),
    ],
)
def test_reject_before_publish(tmp_path, damage, message):
    data, inp = new_input(tmp_path, "data/fixtures/hub-service.json")
    if damage == "milestone":
        data["requests"][1]["milestone"] = "course-1"
    elif damage == "request":
        data["requests"].append(data["requests"][0])
    elif damage == "spell":
        data["spells"]["a2"][1] = "2026-10-14"
    else:
        data["nation"] = "Northern Ireland"
    inp.write_text(json.dumps(data))
    dest = tmp_path / "invalid"
    r = cli(dest, "--cases", inp, check=False)
    assert r.returncode and message in r.stderr and not dest.exists()


def test_output_and_national_reason(bundle, tmp_path):
    dest = tmp_path / "repeat"
    cli(dest)
    manifest = json.loads((bundle / "sha256.json").read_bytes())
    for name, sha in manifest.items():
        assert hashlib.sha256((dest / name).read_bytes()).hexdigest() == sha
    assert (dest / "sha256.json").read_bytes() == (bundle / "sha256.json").read_bytes()
    assert json.loads((dest / "status.json").read_bytes())["national_dwp_transfer"] == {
        "amount_gbp": None,
        "reason": "representative GB population inputs unavailable",
    }


def test_modular_community_and_whole_sessions(tmp_path, bundle):
    whole = next(r for r in rows(bundle, "households", "whole-sessions") if r["person"] == "Bea")
    assert whole["reward_earned"] == "0"
    data, path = new_input(tmp_path, "data/fixtures/hub-service.json")
    data["requests"][0]["activity"] = "community"
    path.write_text(json.dumps(data))
    out = tmp_path / "community"
    cli(out, "--cases", path)

    def reward(option):
        return next(r["reward_earned"] for r in rows(out, "households", option) if r["person"] == "Alex")

    assert (reward("preferred"), reward("community-appraisal")) == ("4500", "6000")


def test_late_assessed_reward_preserves_october_and_marks_later_uc_unknown(tmp_path):
    cfg, path = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["comparisons"] = {"late": {"legal": "earnings", "settlement_lag_days": 40}}
    path.write_text(json.dumps(cfg))
    out = tmp_path / "late"
    cli(out, "--scenario", path)
    alex = next(r for r in rows(out, "households", "late") if r["person"] == "Alex")
    assert (
        alex["paid_in_earning_ap"],
        alex["reward_settled"],
        alex["change_uc"],
        alex["household_gain"],
    ) == ("0", "6000", "0", "")
    assert "subsequent assessment period" in alex["reason"]


def test_issue1_access_populations(bundle):
    (r,) = rows(bundle, "service", "claimants")
    assert (r["common_people"], r["common_spells"], r["unique_enrolled"], r["spells"]) == ("5", "6", "4", "5")
    assert [int(x["active_spells"]) for x in rows(bundle, "capacity", "claimants")] == [4, 4, 4, 4]


def test_issue1_expense_only_uncertainty(tmp_path):
    data, path = new_input(tmp_path, "data/fixtures/hub-service.json")
    data["people"]["Bea"]["unresolved_interactions"] = ["treatment of expense reimbursement unresolved"]
    path.write_text(json.dumps(data))
    out = tmp_path / "expense-only"
    cli(out, "--cases", path)
    r = next(x for x in rows(out, "households", "C0") if x["person"] == "Bea")
    assert (r["reward_earned"], r["direct_to_provider"], r["change_uc"], r["household_gain"]) == (
        "0",
        "1200",
        "0",
        "",
    )
    assert r["reason"] and r["other_interactions"] == ""


def test_issue1_known_cutoff_with_later_income(tmp_path):
    cfg, path = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["comparisons"] = {
        "late": {
            "legal": "earnings",
            "settlement_lag_days": 40,
            "expenses": "reimburse",
            "expense_lag_days": 40,
        }
    }
    path.write_text(json.dumps(cfg))
    out = tmp_path / "late-cost"
    cli(out, "--scenario", path)
    r = next(
        x for x in rows(out, "cash_cutoffs", "late") if x["person"] == "Bea" and x["cutoff"] == "2026-10-31"
    )
    assert (r["known_change_before_other_interactions"], r["change_after_interactions"]) == ("-1200", "-1200")
    assert next(x for x in rows(out, "households", "late") if x["person"] == "Bea")["household_gain"] == ""


def test_issue1_social_outcome_unmeasured(bundle):
    r = next(x for x in rows(bundle, "households", "preferred") if x["person"] == "Cal")
    assert (r["essential_floor_change_assumption"], r["essential_social_participation_change"]) == ("0", "")
    assert r["social_participation_status"] == "unmeasured"


@pytest.mark.parametrize(
    "key,value,alex,bea",
    [
        ("session_rate", 2000, 8000, 2000),
        ("session_minutes", 480, 3000, 750),
        ("session_limit", 3, 4500, 1500),
        ("ap_cap", 3500, 3500, 1500),
        ("session_rate", 1501, 6004, 1501),
    ],
)
def test_one_setting_reaches_household_and_payer(tmp_path, key, value, alex, bea):
    cfg, path = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["comparisons"] = {"control": {}, "one": {key: value}}
    path.write_text(json.dumps(cfg))
    out = tmp_path / "one"
    cli(out, "--scenario", path)
    h = {r["person"]: int(r["reward_earned"]) for r in rows(out, "households", "one")}
    assert h["Alex"] == alex and h["Bea"] == bea
    (costs,) = rows(out, "service", "one")
    assert int(costs["dwp_increment"]) == alex + bea + 1200
    assert int(costs["gross_hub_cost"]) == 180000 + alex + bea + 1200
    assert (
        sum(int(r["amount"]) for r in rows(out, "public_cash", "one") if r["payer"] == "DWP")
        == alex + bea + 1200
    )
    if value == 1501:
        assert [
            r["earned"]
            for r in rows(out, "lifecycle", "one")
            if r["person"] == "Bea" and r["obligation"] == "reward"
        ] == ["751", "750"]


def test_person_obligations_reconcile_at_every_cutoff(bundle):
    for design in ("preferred", "delayed", "unsettled", "C0", "C4d"):
        prior = {}
        for r in rows(bundle, "cash_cutoffs", design):
            for category in ("reward", "expense"):
                opening, award, settled, closing, due = [
                    int(r[category + "_" + k])
                    for k in ("opening", "awarded", "settled", "closing", "due_unpaid")
                ]
                key = (r["person"], category)
                assert opening == prior.get(key, 0)
                assert opening + award - settled == closing and 0 <= due <= closing
                prior[key] = closing
        assert prior["Alex", "reward"] == (6000 if design == "unsettled" else 0)
    b = next(
        r
        for r in rows(bundle, "cash_cutoffs", "delayed")
        if r["person"] == "Bea" and r["cutoff"] == "2026-10-31"
    )
    assert (b["reward_closing"], b["expense_closing"], b["expense_due_unpaid"]) == ("1500", "1200", "1200")


def test_extensions_residual_penny_and_same_day(tmp_path):
    cfg, path = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["settings"]["common_admin"] += 1
    cfg["comparisons"] = {
        "part": {"central_share_percent": 50, "due_days": 0},
        **{e: {"extensions": [e]} for e in ("wallet", "licence", "incubation")},
    }
    path.write_text(json.dumps(cfg))
    out = tmp_path / "penny"
    cli(out, "--scenario", path)
    (s,) = rows(out, "service", "part")
    assert (
        s["central_reimbursement"],
        s["council_increment"],
        s["dwp_increment"],
        s["consolidated_increment"],
    ) == ("90001", "90000", "8700", "188701")
    for r in rows(out, "lifecycle", "part"):
        assert r["earned_on"] == r["due"] == r["settled"]
    for name, price in (("wallet", 10000), ("licence", 5000), ("incubation", 20000)):
        f = rows(out, "fiscal", name)
        assert [(r["item"], int(r["amount"])) for r in f if r["category"] == "extension"] == [(name, price)]
        assert [int(r["amount"]) for r in f if r["item"].startswith("common administration")] == [3001, 3000]


def test_arm_order_and_approved_self_paced(tmp_path):
    data, inp = new_input(tmp_path, "data/fixtures/hub-service.json")
    next(r for r in data["requests"] if r["id"] == "A3")["activity"] = "approved-learning"
    inp.write_text(json.dumps(data))
    cfg, path = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["comparisons"] = {"C3": {"mechanism": "C3"}, "preferred": {}}
    for order in ("forward", "reverse"):
        path.write_text(json.dumps(cfg))
        cli(tmp_path / order, "--scenario", path, "--cases", inp)
        cfg["comparisons"] = dict(reversed(list(cfg["comparisons"].items())))
    for file in (tmp_path / "forward").glob("*.csv"):
        assert file.read_bytes() == (tmp_path / "reverse" / file.name).read_bytes()
    for design, earned in (("preferred", "6000"), ("C3", "0")):
        assert (
            next(r for r in rows(tmp_path / "forward", "households", design) if r["person"] == "Alex")[
                "reward_earned"
            ]
            == earned
        )


@pytest.mark.parametrize(
    "edit,reason",
    [
        ({"expense_kind": "childcare"}, "only travel costs supported"),
        ({"from": "2026-09-30"}, "outside spell"),
        ({"expense": -1}, "expense"),
        ({"expense": True}, "expense"),
    ],
)
def test_invalid_claim_has_no_output(tmp_path, edit, reason):
    d, path = new_input(tmp_path, "data/fixtures/hub-service.json")
    d["requests"][0].update(edit)
    path.write_text(json.dumps(d))
    out = tmp_path / "bad"
    res = cli(out, "--cases", path, check=False)
    assert res.returncode and reason in res.stderr and not out.exists()


def test_unknown_geography_and_vintage(tmp_path):
    data, path = new_input(tmp_path, "data/fixtures/hub-service.json")
    data.update(nation="Scotland", authority="Glasgow City")
    path.write_text(json.dumps(data))
    cfg, config = new_input(tmp_path, "config/scenarios/t12-service.json")
    cfg["input_vintage"] = "November"
    config.write_text(json.dumps(cfg))
    for flag, inp in (("--cases", path), ("--scenario", config)):
        out = tmp_path / "unsupported"
        assert cli(out, flag, inp, check=False).returncode and not out.exists()


def test_nonclaimant_cash_preserves_unknown_absolute_resources(tmp_path):
    facts, path = new_input(tmp_path, "data/fixtures/hub-service.json")
    facts["people"]["Dee"]["pay_eligible"] = True
    path.write_text(json.dumps(facts))
    out = tmp_path / "nonclaimant"
    cli(out, "--cases", path)
    dee = next(r for r in rows(out, "households", "C1") if r["person"] == "Dee")
    assert (dee["payable_ordinary_uc"], dee["reward_settled"], dee["household_gain"]) == ("0", "7500", "7500")
    assert (dee["gross_uc_maximum"], dee["ordinary_earnings"], dee["resources_after_rent_and_expenses"]) == (
        "",
        "",
        "",
    )
