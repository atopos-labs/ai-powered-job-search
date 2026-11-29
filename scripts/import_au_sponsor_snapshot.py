"""Rebuild the bundled AU snapshot from the official scanned FOI release.

Install pypdf, Pillow and tesserocr in the import environment. Supply a local
copy of the source PDF and a directory containing Tesseract eng.traineddata
from tesseract-ocr/tessdata_best. The application loads only the output JSON.
The bundled OCR used pypdf 7.1.1, Pillow 13.0.0 and tesserocr 2.13.0 with
Tesseract 5.5.4 and English model SHA-256
8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba.
For labour agreements, POST AGREEMENTS_REQUEST as JSON to AGREEMENTS_API and
save the public response locally for --agreements-json.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import hashlib
from itertools import groupby, pairwise
import json
import os
from pathlib import Path


SOURCE_URL = "https://www.homeaffairs.gov.au/foi/files/2025/fa-250101229-document-released.PDF"
SOURCE_SHA256 = "c723f7aac98b8a90672f417033c2952322c6d74dda2d6049d67ccabc64418230"
OUTPUT = Path(__file__).resolve().parents[1] / "pipeline/defaults/sponsor_evidence/bulk/AU.json"
TABLE_BORDER = (142, 169, 214)
AGREEMENTS_URL = (
    "https://immi.homeaffairs.gov.au/visas/employing-and-sponsoring-someone/"
    "labour-agreements/list-of-current-labour-agreements"
)
AGREEMENTS_API = "https://immi.homeaffairs.gov.au/_layouts/15/api/Data.aspx/GetLabourAgreementData"
AGREEMENTS_REQUEST = {"webUrl": "/employer-subsite", "category": "All"}
AGREEMENTS_DATE = date(2026, 9, 30)
AGREEMENTS_SHA256 = "629e479e970d3c71741045393f0ded488c58f73c91f2e60d5fd8548ab79d62e6"
# Transcriptions checked against the scan, including the low-confidence rows.
OCR_CORRECTIONS = {
    "WTGPTYLTD": "W T G PTY LTD",
    "QATAR AIRWAYS GROUP (Q.C.S.C)": "QATAR AIRWAYS GROUP (Q.C.S.C.)",
    "MQHEALTH PTY LIMITED": "MQ HEALTH PTY LIMITED",
    "QINETIQPTY LTD": "QINETIQ PTY LTD",
    "NEXON ASIA PACIFICPTY LTD": "NEXON ASIA PACIFIC PTY LTD",
}


def table_cells(image, page_number):
    image = image.convert("RGB")
    if image.size != (1190, 1686):
        raise ValueError(f"Unexpected scan dimensions on page {page_number}: {image.size}")

    # One table column spans each page. A fixed sample near the right end
    # finds the horizontal rules without reading names or the FOI watermark.
    rule_pixels = (y for y in range(230, 1656) if image.getpixel((900, y)) == TABLE_BORDER)
    rules = [
        [y for _, y in group]
        for _, group in groupby(enumerate(rule_pixels), key=lambda point: point[1] - point[0])
    ]
    expected = {1: 25, 47: 29, 48: 27, 129: 14}.get(page_number, 28)
    if len(rules) != expected + 1:
        raise ValueError(f"Expected {expected} table rows on page {page_number}, found {len(rules) - 1}")

    for previous, following in pairwise(rules):
        top, bottom = previous[-1] + 1, following[0]
        left = 100 if page_number == 1 else 105
        right = 1035 if top >= 1000 else 1075
        yield image.crop((left, top, right, bottom)).convert("L")


def read_page(api, image, page_number):
    from PIL import Image, ImageOps
    from tesserocr import PSM, RIL

    cells = []
    for row_number, cell in enumerate(table_cells(image, page_number), 1):
        mask = cell.point(lambda value: 255 if value < 130 else 0)
        bounds = mask.getbbox()
        if bounds is None:
            if (page_number, row_number) == (47, 10):
                continue  # The published table contains an empty cell here.
            raise ValueError(f"Blank row on page {page_number}")
        text = ImageOps.autocontrast(cell.crop(bounds), cutoff=1)
        cells.append(text.resize((text.width * 2, text.height * 2), Image.Resampling.LANCZOS))

    canvas = Image.new("L", (max(cell.width for cell in cells) + 40, 80 * len(cells)), 255)
    for index, cell in enumerate(cells):
        canvas.paste(cell, (20, index * 80 + 12))

    api.SetPageSegMode(PSM.SINGLE_BLOCK)
    api.SetImage(canvas)
    api.Recognize()
    detected = [[] for _ in cells]
    iterator = api.GetIterator()
    if iterator:
        while True:
            _, top, _, _ = iterator.BoundingBox(RIL.TEXTLINE)
            index = top // 80
            detected[index].append((iterator.GetUTF8Text(RIL.TEXTLINE), iterator.Confidence(RIL.TEXTLINE)))
            if not iterator.Next(RIL.TEXTLINE):
                break

    names = []
    for row_number, (cell, fragments) in enumerate(zip(cells, detected, strict=True), 1):
        if len(fragments) != 1:
            api.SetPageSegMode(PSM.SINGLE_BLOCK)
            api.SetImage(ImageOps.expand(cell, border=20, fill=255))
            fragments = [(api.GetUTF8Text(), api.MeanTextConf())]
        raw_name, confidence = fragments[0]
        name = " ".join(raw_name.split())
        if not name:
            raise ValueError(f"Empty OCR result on page {page_number}, row {row_number}")
        names.append((OCR_CORRECTIONS.get(name, name), confidence))
    return names


def extract_snapshot(pdf_path, tessdata):
    from pypdf import PdfReader
    from tesserocr import PyTessBaseAPI

    with pdf_path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SOURCE_SHA256:
            raise ValueError("The PDF digest does not match Home Affairs FOI release FA 25/01/01229")
    reader = PdfReader(pdf_path)
    if len(reader.pages) != 129:
        raise ValueError(f"Expected 129 PDF pages, found {len(reader.pages)}")

    def extract_chunk(chunk):
        with PyTessBaseAPI(path=str(tessdata.resolve()), lang="eng") as api:
            return [(number, read_page(api, image, number)) for number, image in chunk]

    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    with ThreadPoolExecutor(max_workers=4) as executor:
        chunks = []
        for index in range(0, len(reader.pages), 8):
            chunk = [
                (number + 1, reader.pages[number].images[0].image)
                for number in range(index, min(index + 8, len(reader.pages)))
            ]
            chunks.append(executor.submit(extract_chunk, chunk))
        return [names for chunk in chunks for _, names in chunk.result()]


def append_agreement_snapshot(snapshot, api_response):
    payload = api_response.read_bytes()
    if hashlib.sha256(payload).hexdigest() != AGREEMENTS_SHA256:
        raise ValueError("The JSON digest does not match the 30 September 2026 Home Affairs response")
    response = json.loads(payload)["d"]
    if not response["success"]:
        raise ValueError("Home Affairs labour agreements API reported failure")

    rows = response["data"]
    categories = {}
    excluded = Counter()
    for row in rows:
        name = " ".join(row["companyname"].split())
        category = row["latype"].strip()
        start = datetime.strptime(row["startdate"], "%d-%b-%Y").date()
        end = datetime.strptime(row["enddate"], "%d-%b-%Y").date()
        if not name or not category or end < start:
            raise ValueError(f"Invalid Home Affairs agreement row: {row!r}")
        if name.casefold() == category.casefold():
            excluded["regional umbrella agreement"] += 1
        elif not start <= AGREEMENTS_DATE <= end:
            excluded["outside snapshot validity dates"] += 1
        else:
            categories.setdefault(category, {}).setdefault(name.casefold(), name)

    for category, names in sorted(categories.items()):
        source_index = len(snapshot["sources"])
        snapshot["sources"].append({
            "url": AGREEMENTS_URL,
            "date": AGREEMENTS_DATE.isoformat(),
            "summary": (
                f"Australia's Department of Home Affairs listed this entity under {category} "
                "in its 30 September 2026 labour agreement snapshot. Agreement terms may limit "
                "eligible occupations, work locations and validity dates. The snapshot only "
                "establishes a named agreement at that date."
            ),
            "kind": "historical",
            "agreement_type": category,
            "endpoint": AGREEMENTS_API,
            "request": AGREEMENTS_REQUEST,
            "sha256": AGREEMENTS_SHA256,
            "published_rows": len(rows),
            "excluded_rows": dict(excluded),
        })
        snapshot["employers"].extend([name, source_index] for name in sorted(names.values(), key=str.casefold))

    agreements = sum(len(names) for names in categories.values())
    employers = len({name for names in categories.values() for name in names})
    print(f"Labour agreements: {len(rows)} published rows, {dict(excluded)}, "
          f"{agreements} distinct employer/type combinations for {employers} named employers")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--tessdata", required=True, type=Path)
    parser.add_argument(
        "--agreements-json", required=True, type=Path,
        help="JSON response from POSTing the published table query to the Home Affairs endpoint",
    )
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    pages = extract_snapshot(args.pdf, args.tessdata)
    names = [name for page in pages for name, _ in page]
    low_confidence = [
        (page_number, row_number, name, round(confidence))
        for page_number, page in enumerate(pages, 1)
        for row_number, (name, confidence) in enumerate(page, 1)
        if confidence < 80
    ]
    unique_names = list(dict.fromkeys(names))
    snapshot = {
        "sources": [{
            "url": SOURCE_URL,
            "date": "2025-01-15",
            "summary": (
                "Australia's Department of Home Affairs listed this entity as an accredited "
                "Temporary Resident (Skilled Employment) sponsor on 15 January 2025. "
                "The scanned FOI snapshot was transcribed by OCR."
            ),
            "kind": "historical",
            "sha256": SOURCE_SHA256,
            "pages": len(pages),
            "source_rows": len(names),
            "blank_table_cells": 1,
            "low_confidence_rows": len(low_confidence),
            "ocr_corrections": len(OCR_CORRECTIONS),
        }],
        "employers": [[name, 0] for name in unique_names],
    }
    append_agreement_snapshot(snapshot, args.agreements_json)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Keep one employer per line for straightforward reviews of regenerated data.
    source_json = ",\n".join(
        "  " + json.dumps(source, ensure_ascii=False, separators=(",", ":"))
        for source in snapshot["sources"]
    )
    employer_json = ",\n".join(
        "  " + json.dumps(employer, ensure_ascii=False, separators=(",", ":"))
        for employer in snapshot["employers"]
    )
    args.output.write_text(
        f'{{\n"sources":[\n{source_json}\n],\n"employers":[\n{employer_json}\n]\n}}\n',
        encoding="utf-8",
        newline="\n",
    )
    print(f"{len(pages)} pages, row counts {dict(Counter(map(len, pages)))}")
    print(f"{len(names)} source rows, {len(unique_names)} distinct transcribed names")
    for index in (0, len(pages) // 2, len(pages) - 1):
        print(f"Page {index + 1}: {pages[index][0][0]} / {pages[index][-1][0]}")
    for page_number, row_number, name, confidence in low_confidence:
        print(f"OCR confidence {confidence}: page {page_number}, row {row_number}: {name}")


if __name__ == "__main__":
    main()
