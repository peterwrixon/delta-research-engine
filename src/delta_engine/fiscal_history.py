"""Historical printed welfare-cost arithmetic, kept outside the fixture bridge."""

import csv
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO, StringIO
import re
from zipfile import ZipFile

from .bundle import digest
from .payment_schedule import require


PASS3 = "2afb45aee6c218210db7f19a0837ff805901b31ff097d2058a379288d36c2fb3"
REGISTER = "https://docs.google.com/spreadsheets/d/1Yt8YwTE5Td-PBHE2MzoL4EDMP5vE-J8Y76z_zTmGnHk/edit#gid=200111"
PUB003 = "https://docs.google.com/document/d/1xaTIosGbqSU1Vlo9DtvCEQtfTihwiCybryrnVDM6FQo/edit"
PUB005 = "https://docs.google.com/document/d/1tsxqAdlS0ihbJobcoIjXI-E0scGw1QpkmW4P8FNbBcg/edit"
FRAMEWORK_SOURCES = ("P3-CBG", "P3-FRMAN", "P3-ESA", "P3-ONS", "P3-GB")


def read_rows(raw):
    return list(csv.DictReader(StringIO(raw.decode("utf-8-sig"))))


def frozen_evidence(path):
    raw = path.read_bytes()
    require(digest(raw) == PASS3, "frozen Pass 3 archive digest mismatch")
    with ZipFile(BytesIO(raw)) as archive:
        cells = read_rows(archive.read("P3-H_legacy_printed_cells.csv"))
        locators = read_rows(archive.read("P3-H_historical_numeric_locators.csv"))
        sources = read_rows(archive.read("00_sources.csv"))
    return {row["id"]: row for row in cells}, locators, sources


def historical(cells, locators, pinned_stdout):
    used = {}
    output = []

    def cell(variant, location):
        key = f"{variant}-{location}"
        row = cells[key]
        used[key] = row
        match = re.search(r"([+−-]?)£([0-9.]+)bn", row["displayed_cell"])
        require(match is not None, f"no printed historical amount in {key}")
        return Decimal(match[2]) * (-1 if match[1] in ("−", "-") else 1)

    def gross_scope(variant):
        gross_cell = cells[f"{variant}-T3R11C3"]
        match = re.search(r"\(([^()]+)\)", gross_cell["displayed_cell"])
        require(match is not None, f"{variant}: printed gross scope qualifier missing")
        return match[1]

    scope_note = ("Table 4 adds £0.5bn for Year 1 DHSC passporting. Whether the Table 3 gross "
                  "already includes that amount remains unresolved.")

    def line(variant, label, formula, calculated, printed=None, *, sources, year_one=False, note="",
             printed_scope=None):
        rounded = calculated.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        residual = None if printed is None else printed - rounded
        output.append(dict(
            vintage=variant, presentation=label, scope="historical national DELTA model, as printed",
            period=("Year 1 (2026/27)" if year_one else "annual presentation with unresolved Year 1 inclusion"
                    if printed_scope else "annual presentation"),
            price_basis=("Table 4 constant 2026 GBP" if year_one else "Table 3 GBP as printed; no independent rebasing"),
            unit="GBP billion", formula=formula, calculated_gbp_bn=format(calculated, "f"),
            calculated_at_printed_precision_gbp_bn=str(rounded),
            printed_gbp_bn=None if printed is None else str(printed),
            unexplained_difference_gbp_bn=None if residual is None else str(residual),
            source="; ".join(sources), printed_scope_qualifier=printed_scope, qualification=note,
        ))

    for variant in ("upload", "pinned-main"):
        vintage = "earlier upload / AA Table 1.2" if variant == "upload" else "revised pinned main"
        core, base, uplift = (cell(variant, f"T3R5C{col}") for col in (3, 4, 5))
        gross, legacy, printed = (cell(variant, f"T3R11C{col}") for col in (3, 4, 5))
        specialist = cell(variant, "T3R10C3")
        specialist_base = cell(variant, "T3R10C4")
        extras = [cell(variant, f"T3R{row}C5") for row in (6, 7, 8)]
        core_ids = [f"T3R{row}C3" for row in (1, 2, 3, 4)]
        components = [cell(variant, key) for key in core_ids]
        source_path = ("uploads/Universal Credit Reform/uc_welfare_engine_outputs.md"
                       if variant == "upload" else "main/output.md")
        first_cell, last_cell = (used[f"{variant}-{key}"] for key in (core_ids[0], "T3R5C3"))
        line(vintage, "Core living package subtotal from printed components",
             " + ".join(map(str, components)), sum(components), core,
             sources=[f"{source_path} lines {first_cell['line']}–{last_cell['line']}, Table 3 rows 1–5",
                      "PUB-003 pp. 34–35"])
        if variant == "pinned-main":
            require(digest(pinned_stdout) == last_cell["sha256"], "revised derivation-note source digest mismatch")
            note_line, note_text = next(
                (i, text) for i, text in enumerate(pinned_stdout.decode().splitlines(), start=1)
                if text.startswith("*Derivation Note (Table 3):*")
            )
            derivation = re.search(r"Components 1 to 4 \(([^=]+)=", note_text)
            require(derivation is not None, "revised Table 3 derivation-note inputs missing")
            finer = list(map(Decimal, re.findall(r"£([0-9.]+)bn", derivation[1])))
            require(len(finer) == 4, "revised Table 3 derivation note requires four components")
            line(vintage, "Core living package subtotal from derivation note",
                 " + ".join(map(str, finer)), sum(finer), core,
                 sources=[f"main/output.md line {note_line}, Table 3 derivation note",
                          f"legacy/L01/pinned/replayed_stdout.md line {note_line}"],
                 note="The derivation note supplies finer values than those shown in the printed component rows.")
        line(vintage, "Ordinary allowance marginal uplift", f"{core} − {base}", core - base,
             uplift, sources=[f"{variant} Table 3 row 5", "Original Reconciliation UC-01"])
        line(vintage, "Annual marginal sum of components", " + ".join(map(str, (uplift, *extras))),
             uplift + sum(extras), printed,
             sources=[f"{variant} Table 3 rows 5–9", "Original Reconciliation UC-01, HOU-01–04, AST-01 and HUB-01"])
        gross_cell = cells[f"{variant}-T3R11C3"]
        line(vintage, "Annual gross less comparator", f"{gross} − {legacy}", gross - legacy, printed,
             sources=[f"{source_path} line {gross_cell['line']}, Table 3 row 11", "PUB-003 pp. 34–35"],
             printed_scope=gross_scope(variant), note=scope_note)
        line(vintage, "Specialist support carried on both sides", f"{specialist} − {specialist_base}",
             specialist - specialist_base, Decimal("0.0"),
             sources=[f"{variant} Table 3 rows 5 and 10", "Original Reconciliation UC-01"],
             note="£18.2bn appears on each side; the ordinary comparator also references this population. Potential overlap is unresolved.")
        year_one = cell(variant, "T4R1C2")
        capex = Decimal("0.3" if variant == "upload" else "0.4")
        components_y1 = printed + Decimal("0.5") + capex
        line(vintage, "Reported Year 1 compared with identified components", f"{printed} + 0.5 + {capex}",
             components_y1, year_one, sources=[f"{variant} Table 4 row 1 and derivation note", "PUB-003 pp. 34–35"],
             year_one=True, note="Earlier £0.1bn difference remains unexplained at printed precision."
             if variant == "upload" else "Later components account for the £0.9bn uplift at printed precision.")

    basket = Decimal(6) * 52 * 7200000 * Decimal("1.377") / Decimal(1000000000)
    note = "The £60 to £66 basket change is a historical assumption. Rounded values are not a newly estimated cost."
    line("cross-vintage bridge", "Basket uplift", "6 × 52 × 7,200,000 × 1.377 ÷ 1,000,000,000",
         basket, sources=["PUB-003 pp. 34–35", "Original Reconciliation ELS-01"], note=note)
    for label, start, end, loc in (
        ("Revised core subtotal from basket increment", Decimal("63.0"), Decimal("66.1"), "T3R5C3"),
        ("Revised gross from basket increment", Decimal("106.7"), Decimal("109.8"), "T3R11C3"),
        ("Revised annual marginal from basket increment", Decimal("36.0"), Decimal("39.1"), "T3R11C5"),
    ):
        line("cross-vintage bridge", label, f"{start} + {basket}", start + basket, end,
             sources=["Earlier upload and revised pinned-main " + loc, "PUB-003 pp. 34–35"],
             printed_scope=gross_scope("pinned-main") if loc == "T3R11C3" else None,
             note=scope_note if loc == "T3R11C3" else note)

    selected = {("AA UC Batch 1 Green Paper.md", str(n)) for n in (68, 70, 76, 79, 90, 94)}
    selected |= {("main/output.md", str(n)) for n in (34, 35, 36, 37, 38, 43, 44, note_line, 52)}
    selected.add(("uploads/Universal Credit Reform/uc_welfare_engine_outputs.md", "45"))
    lineage = [row for row in locators if (row["source"], row["line"]) in selected]
    markdown = [
        "# Historical DELTA welfare-cost reconciliation", "",
        "Historical arithmetic in £bn at the source precision. These vintages and periods are separate.", "",
        "| Vintage | Presentation | Arithmetic | Calculated £bn | At printed precision | Printed £bn | Unexplained difference £bn | Scope caveat |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    for row in output:
        amounts = (str(row[k]) if row[k] is not None else "—" for k in (
            "vintage", "presentation", "formula", "calculated_gbp_bn", "calculated_at_printed_precision_gbp_bn",
            "printed_gbp_bn", "unexplained_difference_gbp_bn",
        ))
        qualifier = row["printed_scope_qualifier"]
        caveat = f"Printed as “{qualifier}”. {row['qualification']}" if qualifier else "—"
        markdown.append("| " + " | ".join([*amounts, caveat]) + " |")
    markdown += [
        "", "The £18.2bn specialist amount appears on both sides. Its relationship to the populations in the ordinary "
        "allowance comparator remains open. The earlier Year 1 difference is £0.1bn at printed precision.",
        "", f"[Master Register Original Reconciliation]({REGISTER}) · [PUB-003 assurance schedule, pp. 34–35]({PUB003})",
    ]
    return dict(reconciliation=output, printed_cells=list(used.values()), historical_locators=lineage), "\n".join(markdown) + "\n"
