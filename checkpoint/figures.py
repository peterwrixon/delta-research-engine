"""Reconcile the two releases and keep study estimates at their reported evidential strength."""

import io
import re
from collections import Counter
from decimal import Decimal
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .common import csv_rows, indexed, require, same_ids, sha, write

WORKBOOK = "11a591e4a2144ed6a686be6a9ded4e5d5b3b8d4887bd57c1ff0632bd251009de"
REG = "acb1e4c58267fbeb19acbf81686678f2d8ce2e7df49b4f25df527fd15a929f36"
SHEET = "Universal Credit and equivalent"


def workbook_cells(raw):
    with ZipFile(io.BytesIO(raw)) as z:
        book = ET.fromstring(z.read("xl/workbook.xml"))
        sheet = next(s for s in book.findall(".//{*}sheet") if s.get("name") == SHEET)
        rid = sheet.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
        relationships = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.attrib["Target"] for r in relationships if r.attrib["Id"] == rid)
        tab = ET.fromstring(z.read(str(PurePosixPath("xl") / target)))
        return {c.attrib["r"]: c.findtext("{*}v") for c in tab.findall(".//{*}c")}


def formulas():
    # Arithmetic transcribed from 3B_figures.calculation. Express FIG-B-002 in GBP billions.
    d = Decimal
    return {
        "FIG-B-001": d("49.50") + 7 + d("3.50") + 6,
        "FIG-B-002": 6 * 52 * 7200000 * d("1.377") / 10**9,
        "FIG-B-015": d("6.7") * d(".441"),
        "FIG-B-016": d("7.2") - d("6.7"),
        **{
            f"P2-FD-{i:03}": v
            for i, v in enumerate(
                (
                    66 - 60,
                    6 * 52,
                    66 * (1 + d(".3")),
                    d("7.48") * 7,
                    40 * min(1 * 10, 40),
                    100 * min(4 * 15, 150),
                    200 * min(8 * 20, 150),
                    100 * 4 * 4 / d(".8") / 10,
                    60 - d(".55") * 60,
                    d(".55") * (450 - 710),
                    d(".55") * 450,
                    d(".85") * 400,
                    d(".14") * 500,
                    100 - 70,
                ),
                1,
            )
        },
    }


def checked_input(path, name, digest, review):
    if path is None or not path.is_file():
        review.missing(name, digest)
        return None
    raw = review.file(name, path)
    if sha(raw) != digest:
        review.vintages.append(
            dict(
                input=name,
                expected_sha256=digest,
                supplied_sha256=sha(raw),
                reason="Different source bytes; matching vintage unverified.",
            )
        )
        review.missing(name, digest)
        return None
    return raw


def figures(pack, pass2, audit, workbook, regulation, review, out):
    def table(name, key):
        return indexed(csv_rows(pack[name + ".csv"]), key)

    figures = table("3B_figures", "figure_id")
    old = indexed(csv_rows(pass2), "figure_id")
    witnesses = indexed(audit, "figure_id")
    same_ids(old, witnesses, "inherited audit")
    require(len(figures) == 138 and len(old) == 98 and set(old) <= set(figures), "figure populations")
    dispositions = table("P3-H_figure_dispositions", "id")
    same_ids(figures, [k for k, r in dispositions.items() if r["origin"] == "3B_figures"], "P3-H figures")
    claims = table("3A_baseline", "claim_id")
    other = table("3B_claims", "claim_id")
    for key in claims.keys() & other.keys():
        require(
            all(other[key].get(k) == v for k, v in claims[key].items()),
            f"{key}: conflicting shared 3A/3B claim",
        )
    claims.update(other)
    sources = table("00_sources", "source_id")
    historical = [r for k, r in dispositions.items() if k not in figures]
    require(
        len(historical) == 12
        and all(
            r["id"] in claims and r["origin"] == "legacy claim (can contain multiple figures)"
            for r in historical
        ),
        "historical claim population",
    )
    write(out / "historical-claim-dispositions.json", historical)
    excel = checked_input(workbook, "DWP Spring Forecast 2026 workbook", WORKBOOK, review)
    xml = checked_input(regulation, "REG 2026-11-23/data.xml", REG, review)
    cells = workbook_cells(excel) if excel else {}
    sections = {e.get("id"): e for e in ET.fromstring(xml).iter() if e.get("id")} if xml else {}
    calculated = formulas()
    workbook_ids = {f"FIG-A-{i:03}" for i in range(51, 61)}
    legal_ids = {f"FIG-A-{i:03}" for i in (*range(1, 12), *range(13, 23), *range(67, 71))}
    inherited, additions = [], []
    for key, f in figures.items():
        h = dispositions[key]
        require(
            all(f[k] for k in ("units", "period", "value", "meaning_and_limitation", "source_locator"))
            and h["stage4_action"]
            and h["specific_limit"],
            f"{key}: incomplete register",
        )
        c = claims[f["claim_id"]]
        for k in (
            "source_ids",
            "period",
            "source_locator",
            "classification",
            "disposition",
            "meaning_and_limitation",
        ):
            require(c[k] == f[k], f"{key}: claim {k} differs")
        urls = [sources[s]["url"] for s in f["source_ids"].split()]
        require(all(urls), f"{key}: unresolved source URL")
        for a, b in (("units", "units"), ("source_ids", "source_ids"), ("locator", "source_locator")):
            require(h[a] == f[b], f"{key}: disposition {a}")
        review.number(key + "/disposition", f["value"], h["value"])
        record = {
            **f,
            "source_urls": urls,
            "stage4_action": h["stage4_action"],
            "specific_limit": h["specific_limit"],
        }
        if key not in old:
            additions.append(record)
            continue
        require(old[key] == f, f"{key}: inherited release row changed")
        a = witnesses[key]
        for ak, fk in (
            ("claim_id", "claim_id"),
            ("label", "claim"),
            ("units", "units"),
            ("geography", "geography"),
            ("source_ids", "source_ids"),
            ("source_locator", "source_locator"),
            ("inherited_classification", "classification"),
            ("inherited_disposition", "disposition"),
        ):
            require(a[ak] == f[fk], f"{key}: audit {ak}")
        if a["period"] != f["period"]:
            review.vintages.append(dict(figure_id=key, source_period=f["period"], audit_period=a["period"]))
        require(
            a["source_urls"] == " | ".join(urls)
            and a["pass3_action"] == h["stage4_action"]
            and a["specific_limit"] == h["specific_limit"],
            f"{key}: audit source or qualification",
        )
        review.number(key + "/audit", f["value"], a["value"])
        record.update(
            reviewer_check=a["checkpoint_check"],
            reviewer_detail=a["detail"],
            local_check="source transcription compared with supplied row audit",
        )
        expected_check = "Reported value traced to source"
        if key in calculated:
            expected_check = "Worked arithmetic reproduced"
        elif key in workbook_ids:
            expected_check = "Official workbook cell reproduced"
        elif key in legal_ids:
            expected_check = "Amount located in archived legislation"
        require(a["checkpoint_check"] == expected_check, f"{key}: reviewer control type")
        if key in calculated:
            review.number(key + "/worked formula", calculated[key], f["value"])
            record.update(
                local_check="fixture arithmetic",
                local_value=str(calculated[key]),
                formula_source="Pass 2 3B_figures.csv#" + key,
                source_sha256=sha(pass2),
            )
        elif a["checkpoint_check"] == "Official workbook cell reproduced":
            col = "CD" + str(([4] + list(range(15, 24)))[int(key[-3:]) - 51])
            record.update(
                local_check="pending workbook",
                cell=SHEET + "!" + col,
                source_version=sources["SPEND"]["vintage"],
            )
            if cells:
                # Excel numeric cells are binary64. Keep raw XML as well as its nearest binary64 decimal.
                raw = cells[col]
                value = str(float(raw))
                review.number(key + "/SPEND/" + col, value, f["value"])
                record.update(
                    local_check="official workbook cell",
                    raw_xml_value=raw,
                    local_value=value,
                    sha256=WORKBOOK,
                )
        elif a["checkpoint_check"] == "Amount located in archived legislation":
            section = a["detail"].split(";")[0].removeprefix("REG ")
            record.update(local_check="pending dated regulation", section=section)
            if sections:
                numbers = re.findall(
                    r"(?<![\d.])\d+(?:,\d{3})*(?:\.\d+)?", " ".join(sections[section].itertext())
                )
                require(
                    Decimal(f["value"]) in {Decimal(n.replace(",", "")) for n in numbers},
                    f"{key}: missing in REG/{section}",
                )
                record.update(local_check="numeric transcription in dated regulation", sha256=REG)
        elif f["classification"] in ("research synthesis", "primary evaluation / original research"):
            record["local_check"] = "published study finding or denominator compared with supplied audit"
        inherited.append(record)
    write(out / "inherited-figures.json", inherited)
    write(out / "pass3-additions.json", additions)
    write(
        out / "figure-counts.json",
        dict(
            inherited=len(inherited),
            added=len(additions),
            historical_claims=len(historical),
            local_checks=Counter(r["local_check"] for r in inherited),
        ),
    )
