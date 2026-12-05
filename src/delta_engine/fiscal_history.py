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


def historical(cells, locators):
    used = {}
    output = []

    def cell(variant, location):
        key = f"{variant}-{location}"
        row = cells[key]
        used[key] = row
        match = re.search(r"([+−-]?)£([0-9.]+)bn", row["displayed_cell"])
        require(match is not None, f"no printed historical amount in {key}")
        return Decimal(match[2]) * (-1 if match[1] in ("−", "-") else 1)

    def line(variant, label, formula, calculated, printed=None, *, sources, year_one=False, note=""):
        rounded = calculated.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        residual = None if printed is None else printed - rounded
        output.append(dict(
            vintage=variant, presentation=label, scope="historical national DELTA model, as printed",
            period="Year 1 (2026/27)" if year_one else "annual presentation",
            price_basis=("Table 4 constant 2026 GBP" if year_one else "Table 3 GBP as printed; no independent rebasing"),
            unit="GBP billion", formula=formula, calculated_gbp_bn=format(calculated, "f"),
            calculated_at_printed_precision_gbp_bn=str(rounded),
            printed_gbp_bn=None if printed is None else str(printed),
            unexplained_difference_gbp_bn=None if residual is None else str(residual),
            source="; ".join(sources), qualification=note,
        ))

    for variant in ("upload", "pinned-main"):
        vintage = "earlier upload / AA Table 1.2" if variant == "upload" else "revised pinned main"
        core, base, uplift = (cell(variant, f"T3R5C{col}") for col in (3, 4, 5))
        gross, legacy, printed = (cell(variant, f"T3R11C{col}") for col in (3, 4, 5))
        specialist = cell(variant, "T3R10C3")
        specialist_base = cell(variant, "T3R10C4")
        extras = [cell(variant, f"T3R{row}C5") for row in (6, 7, 8)]
        if variant == "upload":
            components = [cell(variant, f"T3R{row}C3") for row in (1, 2, 3, 4)]
        else:
            # The revised Table 3 derivation note supplies finer precision than its displayed rows.
            components = list(map(Decimal, ("34.03", "16.86", "6.36", "8.83")))
        line(vintage, "Core living package subtotal", " + ".join(map(str, components)), sum(components),
             core, sources=[f"{variant} Table 3 rows 1–5 and derivation note", "PUB-003 pp. 34–35"])
        line(vintage, "Ordinary allowance marginal uplift", f"{core} − {base}", core - base,
             uplift, sources=[f"{variant} Table 3 row 5", "Original Reconciliation UC-01"])
        line(vintage, "Annual marginal sum of components", " + ".join(map(str, (uplift, *extras))),
             uplift + sum(extras), printed,
             sources=[f"{variant} Table 3 rows 5–9", "Original Reconciliation UC-01, HOU-01–04, AST-01 and HUB-01"])
        line(vintage, "Annual gross less comparator", f"{gross} − {legacy}", gross - legacy, printed,
             sources=[f"{variant} Table 3 row 11", "PUB-003 pp. 34–35"],
             note="Use the annual measure separately from the accompanying Year 1 display.")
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
             sources=["Earlier upload and revised pinned-main " + loc, "PUB-003 pp. 34–35"], note=note)

    selected = {("AA UC Batch 1 Green Paper.md", str(n)) for n in (68, 70, 76, 79, 90, 94)}
    selected |= {("main/output.md", str(n)) for n in (38, 43, 44, 52)}
    lineage = [row for row in locators if (row["source"], row["line"]) in selected]
    markdown = [
        "# Historical DELTA welfare-cost reconciliation", "",
        "Historical arithmetic in £bn at the source precision. These vintages and periods are separate.", "",
        "| Vintage | Presentation | Arithmetic | Calculated £bn | At printed precision | Printed £bn | Unexplained difference £bn |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for row in output:
        markdown.append("| " + " | ".join(str(row[k]) if row[k] is not None else "—" for k in (
            "vintage", "presentation", "formula", "calculated_gbp_bn", "calculated_at_printed_precision_gbp_bn",
            "printed_gbp_bn", "unexplained_difference_gbp_bn",
        )) + " |")
    markdown += [
        "", "The £18.2bn specialist amount appears on both sides. Its relationship to the populations in the ordinary "
        "allowance comparator remains open. The earlier Year 1 difference is £0.1bn at printed precision.",
        "", f"[Master Register Original Reconciliation]({REGISTER}) · [PUB-003 assurance schedule, pp. 34–35]({PUB003})",
    ]
    return dict(reconciliation=output, printed_cells=list(used.values()), historical_locators=lineage), "\n".join(markdown) + "\n"
