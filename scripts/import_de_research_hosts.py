"""Import a local copy of BAMF's recognised research institution register (section 18d)."""

import argparse
import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile


SOURCE = "https://www.bamf.de/SharedDocs/Anlagen/DE/Forschung/ListenAnerkennungsverfahren/001-liste-der-anerkennungen.html"
OUTPUT = Path(__file__).resolve().parents[1] / "pipeline/defaults/sponsor_evidence/bulk/DE.json"


def parse(workbook):
    with ZipFile(workbook) as archive:
        strings = [
            "".join(node.text or "" for node in entry.findall(".//{*}t")).strip()
            for entry in ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
        ]
        sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    issued = None
    states = set()
    employers = []
    for row in sheet.findall(".//{*}row"):
        cells = {}
        for cell in row.findall("{*}c"):
            value = cell.findtext("{*}v", "")
            if cell.get("t") == "s":
                value = strings[int(value)]
            if value:
                cells[cell.get("r").rstrip("0123456789")] = value
        if not cells:
            continue
        if set(cells) == {"C"}:
            if cells["C"].startswith("Stand:"):
                issued = datetime.strptime(cells["C"].partition(":")[2].strip(), "%d.%m.%Y").date()
            continue
        if set(cells) == {"B"}:
            states.add(cells["B"])
            continue
        if cells.get("C") == "Bezeichnung der Forschungseinrichtung":
            continue
        if not all(cells.get(key) for key in ("B", "C", "E")):
            raise ValueError(f"Unrecognised research-host record at row {row.get('r')}")
        name, _, site_note = cells["C"].partition("\n- ")
        details = {"city": cells["B"]}
        note = cells.get("F", "").strip()
        if note.isdigit():
            details["valid_until"] = (date(1899, 12, 30) + timedelta(days=int(note))).isoformat()
        else:
            dated = re.match(r"^(\d\d\.\d\d\.\d{4})(.*)$", note)
            if dated:
                details["valid_until"] = datetime.strptime(dated[1], "%d.%m.%Y").date().isoformat()
                note = dated[2].strip(" ;()")
            if note:
                details["site_note"] = note
            if note.casefold().startswith("gültig für forschungsstätt"):
                # The register limits recognition to particular premises. Require
                # an address from the posting before showing those records.
                restriction = re.fullmatch(r"gültig für Forschungsstätte(?:n)? (?:in )?(.+?), \d{5}(?: .+)?", note, re.I)
                if not restriction:
                    raise ValueError(f"Unrecognised site restriction: {note}")
                street = restriction[1]
                shared_street = re.fullmatch(r"(.+?) (\d+) & (\d+)", street)
                details["required_sites"] = (
                    [f"{shared_street[1]} {number}" for number in shared_street.groups()[1:]]
                    if shared_street else [street]
                )
        if site_note:
            details["site_note"] = site_note.strip(" -")
        employers.append([" ".join(name.split()), 0, details])
    if len(states) != 16 or not employers or not issued:
        raise ValueError("Incomplete German federal register")
    return {
        "sources": [{
            "url": SOURCE, "date": issued.isoformat(), "kind": "research_host",
            "summary": "BAMF lists this institution as a recognised host for researchers under section 18d. Confirm the research project and hosting agreement for the vacancy.",
            "sha256": hashlib.sha256(workbook.read_bytes()).hexdigest(),
            "source_rows": len(employers), "federal_states": len(states),
        }],
        "employers": employers,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workbook", type=Path)
    cli.add_argument("--output", type=Path, default=OUTPUT)
    args = cli.parse_args()
    data = parse(args.workbook)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Imported {len(data['employers'])} research-host rows.")
