"""Independent controls for the installed matched-basket CLI."""

import csv
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

import pytest


CASES = Path("data/fixtures/family_baskets.toml")
PRICES = Path("data/rules/family-basket-2026.toml")
SCENARIO = Path("config/scenarios/t10-baskets.toml")
CLI = Path(sys.executable).with_name("delta-engine")
MAIN = "P3-HH-06"


def run(out, cases=CASES, prices=PRICES, scenario=SCENARIO, check=True):
    return subprocess.run([CLI, "baskets", "--cases", cases, "--prices", prices, "--scenario", scenario,
                           "--output", out], text=True, capture_output=True, check=check)


def read(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def results(out):
    return {(r["case_id"], r["comparison"]): r for r in read(out / "cases.csv")}


def variant(tmp, file, old, new):
    text = file.read_text()
    assert old in text
    changed = tmp / file.name
    changed.write_text(text.replace(old, new))
    return changed


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("basket") / "main"
    run(out)
    return out


def test_weekly_controls_and_sources(bundle):
    rows = results(bundle)
    for control in read(Path("tests/fixtures/t10_weekly.csv")):
        key = control["case_id"], control["comparison"]
        assert {k: rows[key][k] for k in control} == control
    r = rows[MAIN, "identity"]
    assert (r["hypothetical_adult_income_gbp"], r["family_increment_gbp"]) == ("310.25", "324.69")
    status = json.loads((bundle / "status.json").read_text())
    assert status["full_statutory_award_verified"] is False
    assert status["national_dwp_transfer"] == {"amount_gbp": None, "reason": "representative GB population inputs unavailable"}
    prov = json.loads((bundle / "provenance.json").read_text())
    assert prov["statutory_child_records"]["A-005"]["figure_id"] == "FIG-A-005"
    assert prov["benchmark_and_prices"]["benchmark"]["source"] == "P2-MIS"
    assert prov["traces"][0]["figure_id"] == "P3-F-032"


def test_every_payer_and_household_receipt(bundle):
    ledger = read(bundle / "component_ledger.csv")
    payers = {"visible_child": "DWP", "integrated_child": "DWP", "needs_top_up": "DWP",
              "disability_addition": "DWP", "childcare_reimbursement": "DWP", "child_benefit": "HMRC",
              "maintenance_received": "maintenance payer"}
    for key, row in results(bundle).items():
        entries = [e for e in ledger if (e["case_id"], e["comparison"]) == key]
        assert len(entries) == len(payers) and {e["component"]: e["payer"] for e in entries} == payers
        assert {e["recipient"] for e in entries} == {"parent"}
        for payer, column in [("DWP", "change_dwp_gbp"), ("HMRC", "change_hmrc_gbp"),
                              ("maintenance payer", "change_maintenance_gbp")]:
            assert sum(Decimal(e["change_weekly_gbp"]) for e in entries if e["payer"] == payer) == Decimal(row[column])
        assert sum(Decimal(e["change_weekly_gbp"]) for e in entries) == Decimal(row["change_household_receipts_gbp"])
        for e in entries:
            assert e["weekly_equivalent_gbp"] == row[e["component"] + "_gbp"]
            if e["weekly_equivalent_gbp"]:
                assert Decimal(e["weekly_equivalent_gbp"]) - Decimal(e["reference_weekly_gbp"]) == Decimal(e["change_weekly_gbp"])
        if row["comparable_resources_gbp"]:
            resources = Decimal(row["hypothetical_adult_income_gbp"]) + sum(Decimal(e["weekly_equivalent_gbp"]) for e in entries)
            assert resources == Decimal(row["resources_including_baseline_gbp"])
            costs = sum(Decimal(row[k + "_gbp"]) for k in ("uncovered_rent", "net_water", "net_council_tax", "childcare_cost"))
            assert resources - costs == Decimal(row["comparable_resources_gbp"])


def test_item_sharing_and_aggregate_residual(bundle):
    rows = results(bundle)
    assert [rows[MAIN, "identity"][k] for k in ("priced_items_gbp", "unitemised_aggregate_gbp", "full_need_gbp")] == [
        "2.53", "632.41", "634.94"]
    items = [r for r in read(bundle / "basket_items.csv") if r["case_id"] == MAIN and r["comparison"] == "higher-price"]
    assert [(r["item_id"], r["applied_quantity"], r["applied_weekly_gbp"]) for r in items] == [
        ("streaming", "1", "1.38"), ("shoes", "1", "2.15")]
    for name in ("higher-price", "fixed-top-up", "recalculated-top-up"):
        assert rows[MAIN, name]["full_need_gbp"] == "635.94"
    assert rows[MAIN, "recalculated-top-up"]["change_dwp_gbp"] == "140.46"


def test_unpriced_need_and_missing_receipt(bundle):
    rows = results(bundle)
    need = rows["T10-unpriced-journey", "identity"]
    assert (need["priced_items_gbp"], need["known_need_gbp"], need["comparable_resources_gbp"],
            need["full_need_gbp"], need["shortfall_gbp"]) == ("2.53", "634.94", "495.48", "", "")
    assert "accessible journey" in need["unresolved_reason"] and need["change_shortfall_gbp"] == "0.00"
    receipt = rows["T10-maintenance-unknown", "identity"]
    assert (receipt["maintenance_received_gbp"], receipt["comparable_resources_gbp"], receipt["shortfall_gbp"]) == ("", "", "")
    assert (receipt["dwp_child_transfers_gbp"], receipt["full_need_gbp"], receipt["known_resources_including_baseline_gbp"]) == (
        "140.28", "634.94", "495.48")
    assert rows[MAIN, "identity"]["maintenance_received_gbp"] == "0.00"


def test_external_receipts_and_separate_bills(tmp_path):
    facts = tmp_path / "family.toml"
    text = CASES.read_text()
    for field, value in [("maintenance_received", "15"), ("disability_addition", "20"),
                         ("childcare_reimbursement", "17"), ("childcare_cost", "20"),
                         ("net_council_tax", "4"), ("net_water", "3")]:
        text = text.replace(f'{field}_gbp = "0"', f'{field}_gbp = "{value}"', 1)
    facts.write_text(text)
    run(tmp_path / "out", cases=facts)
    row = results(tmp_path / "out")[MAIN, "identity"]
    assert [row[k] for k in ("dwp_child_transfers_gbp", "maintenance_received_gbp", "child_benefit_gbp",
                             "resources_including_baseline_gbp", "comparable_resources_gbp", "shortfall_gbp")] == [
        "177.28", "15.00", "44.95", "547.48", "520.48", "114.46"]


def test_free_extra_need_is_resolved(tmp_path):
    prices = variant(tmp_path, PRICES, 'price_gbp = "unknown"', 'price_gbp = "0"')
    run(tmp_path / "free", prices=prices)
    row = results(tmp_path / "free")["T10-unpriced-journey", "identity"]
    assert row["shortfall_gbp"] == "139.46" and not row["unresolved_reason"]


def test_dated_cash_is_not_added_to_the_weekly_budget(bundle):
    rows = results(bundle)
    cash = {(r["case_id"], r["comparison"]): r for r in read(bundle / "cash_dates.csv")}
    for key, available, answer, short in [("T10-shoes-friday", "20.00", "False", "40.00"),
                                           ("T10-shoes-paid-early", "64.95", "True", "0.00"),
                                           ("T10-shoes-date-unknown", "", "", "")]:
        r = cash[key, "identity"]
        assert (r["available_before_purchase_gbp"], r["can_pay_on_due_date"], r["cash_still_needed_gbp"]) == (
            available, answer, short)
        assert (r["extra_weekly_need_gbp"], r["bill_gbp"], r["due"]) == ("0.00", "60.00", "2026-10-02")
        assert rows[key, "identity"]["shortfall_gbp"] == "139.46"
    topped_up = "T10-shoes-friday", "visible-plus-top-up"
    assert rows[topped_up]["shortfall_gbp"] == "0.00"
    assert cash[topped_up]["cash_still_needed_gbp"] == "40.00"


def test_missing_opening_cash_affects_only_day(tmp_path):
    facts = variant(tmp_path, CASES, 'opening_gbp = "20"', 'opening_gbp = "unknown"')
    out = tmp_path / "unknown"
    run(out, cases=facts)
    assert all(r["can_pay_on_due_date"] == "" and "opening cash unknown" in r["unresolved_reason"]
               for r in read(out / "cash_dates.csv"))
    assert results(out)["T10-shoes-friday", "identity"]["shortfall_gbp"] == "139.46"


@pytest.mark.parametrize("old,new,changed,field,expected", [
    ('weekly_cut_gbp = "10"', 'weekly_cut_gbp = "12"', ["lower-payment"], "comparable_resources_gbp", ["483.48"]),
    ('shoes = "112"', 'shoes = "164"', ["higher-price", "fixed-top-up", "recalculated-top-up"],
     "shortfall_gbp", ["141.46", "2.00", "0.00"]),
])
def test_one_input_reaches_report_only_for_exposed_cases(tmp_path, bundle, old, new, changed, field, expected):
    scenario = variant(tmp_path, SCENARIO, old, new)
    out = tmp_path / "change"
    run(out, scenario=scenario)
    before, after = results(bundle), results(out)
    assert {key for key in before if after[key] != before[key]} == {(MAIN, name) for name in changed}
    assert [after[MAIN, name][field] for name in changed] == expected
    assert expected[0] in (out / "comparison.md").read_text()


def test_recalculation_protects_specialist_cash_and_leaves_rent_outstanding(bundle):
    rows = results(bundle)
    option = "recalculated-at-reference-prices"
    reference = rows[MAIN, option]
    disability = rows["T10-disability-support", option]
    rent = rows["T10-uncovered-rent", option]
    assert [r["needs_top_up_gbp"] for r in (reference, disability, rent)] == ["139.46"] * 3
    for field in ("resources_including_baseline_gbp", "dwp_child_transfers_gbp"):
        assert Decimal(disability[field]) - Decimal(reference[field]) == Decimal("20.00")
        assert rent[field] == reference[field]
    assert (rent["comparable_resources_gbp"], rent["shortfall_gbp"]) == ("609.94", "25.00")
    assert rows[MAIN, "recalculated-top-up"]["needs_top_up_gbp"] == "140.46"


@pytest.mark.parametrize("price,full_gap", [("unknown", ""), ("9.00", "9.00")])
def test_additional_need_affects_only_adequacy(tmp_path, price, full_gap):
    facts = variant(tmp_path, CASES, 'id = "T10-unpriced-journey"',
                    'id = "T10-unpriced-journey"\ncomparisons = ["recalculated-at-reference-prices"]')
    prices = variant(tmp_path, PRICES, 'price_gbp = "unknown"', f'price_gbp = "{price}"')
    run(tmp_path / "out", cases=facts, prices=prices)
    row = results(tmp_path / "out")["T10-unpriced-journey", "recalculated-at-reference-prices"]
    assert (row["needs_top_up_gbp"], row["comparable_resources_gbp"], row["shortfall_gbp"]) == (
        "139.46", "634.94", full_gap)


def test_unknown_maintenance_leaves_ordinary_top_up_known(tmp_path):
    facts = variant(tmp_path, CASES, 'id = "T10-maintenance-unknown"',
                    'id = "T10-maintenance-unknown"\ncomparisons = ["recalculated-at-reference-prices"]')
    run(tmp_path / "out", cases=facts)
    row = results(tmp_path / "out")["T10-maintenance-unknown", "recalculated-at-reference-prices"]
    assert (row["needs_top_up_gbp"], row["maintenance_received_gbp"], row["shortfall_gbp"]) == ("139.46", "", "")


@pytest.mark.parametrize("old,new,reason", [
    ("[3, 6]", "[3, 12]", "composition"), ('nation = "England"', 'nation = "Wales"', "geography"),
    ('["streaming", "shoes"]', '["shoes", "shoes"]', "duplicate item"),
    ('receipt_on = 2026-10-05', 'receipt_on = 2026-09-30', "receipt date"),
])
def test_invalid_facts_fail_before_output(tmp_path, old, new, reason):
    facts = variant(tmp_path, CASES, old, new)
    out = tmp_path / "invalid"
    result = run(out, cases=facts, check=False)
    assert result.returncode == 2 and reason in result.stderr and not out.exists()
