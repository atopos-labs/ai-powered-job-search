"""Rebuild AU-standard.json from the three scanned Home Affairs FA 25/05/01968 PDFs.

Supply the PDFs in published order and a Tesseract tessdata_best English model.
The bundled import used pypdf 7.1.1, Pillow 13.0.0, tesserocr 2.13.0 and
eng.traineddata with SHA-256
8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


SOURCE_URL = "https://www.homeaffairs.gov.au/foi/files/2025/fa-250501968-document-released-part-{}.PDF"
SOURCE_SHA256 = (
    "3809539fcbf9f8ddfe976c4640b53a992e3890bae1a3aa912b1d8b991e98d794",
    "ac416524c471f7ce5f480d575f5a29f461cf3cb390bb90cadeb3ed332c580fbd",
    "ba91d261854cb72e9a78b6e7dc0203016ae2003032dec123ca24ca5c1852f146",
)
OUTPUT = Path(__file__).resolve().parents[1] / "pipeline/defaults/sponsor_evidence/bulk/AU-standard.json"
# Visual transcriptions of individual cells checked against the printed list.
OCR_CORRECTIONS = {
    "A NOBLE & SON LUMITED": "A. NOBLE & SON LIMITED",
    "ACCOLADE WINES AUSTRALIA UMITED": "ACCOLADE WINES AUSTRALIA LIMITED",
    "DIAGEO AUSTRAUA LIMITED": "DIAGEO AUSTRALIA LIMITED",
    "QUBE HOLDINGS UMITED": "QUBE HOLDINGS LIMITED",
    "AUSTRALIAN PARKING AND REVENUE CONTROL PTY LMITED": "AUSTRALIAN PARKING AND REVENUE CONTROL PTY LIMITED",
    "¥ CHENG & 5 SHETTY": "Y CHENG & S SHETTY",
    "YARRA FANDBPTYLTD": "YARRA F AND B PTY LTD",
    "VICFAM PLASTICS PTY. UMITED": "VICFAM PLASTICS PTY. LIMITED",
}
UNCERTAIN_TEXT = re.compile(r"[|¥�]|\b(?:UMITED|LUMITED|LMITED|LIMTED|AUSTRAUA|AUSTRAUIA|PTYLTD)\b")
MINIMUM_CONFIDENCE = 75


def table_cells(image, page_number):
    if image.size != (1224, 1584):
        raise ValueError(f"Unexpected scan size on page {page_number}: {image.size}")

    # The cropped report has one sponsor per ruled row. The first data page
    # starts one row lower than subsequent pages, and the last page is partial.
    first = 172 if page_number == 2 else 160
    count = {2: 103, 303: 36}.get(page_number, 104)
    # Long sponsor names can extend beyond the table's right border.
    grayscale = image.convert("L")
    for index in range(count):
        top = round(first + 12.24 * index)
        bottom = round(first + 12.24 * (index + 1))
        cell = grayscale.crop((189, top + 1, 1170, bottom))
        visible = cell.point(lambda value: 255 if value < 155 else 0).getbbox()
        if visible is None:
            raise ValueError(f"Empty sponsor cell on page {page_number}, row {index + 1}")
        yield cell.crop(visible)


def read_page(api, image, page_number):
    from PIL import Image, ImageOps
    from tesserocr import PSM, RIL

    stride = 60
    source_cells = list(table_cells(image, page_number))
    cells = [ImageOps.autocontrast(cell).resize((cell.width * 4, cell.height * 4)) for cell in source_cells]
    names = []
    for start in range(0, len(cells), 26):
        chunk = cells[start:start + 26]
        canvas = Image.new("L", (max(cell.width for cell in chunk) + 36, stride * len(chunk)), 255)
        for index, cell in enumerate(chunk):
            canvas.paste(cell, (18, stride * index + 8))

        api.SetPageSegMode(PSM.SINGLE_BLOCK)
        api.SetImage(canvas)
        api.Recognize()
        detected = [[] for _ in chunk]
        iterator = api.GetIterator()
        if iterator:
            while True:
                _, top, _, _ = iterator.BoundingBox(RIL.TEXTLINE)
                detected[top // stride].append((iterator.GetUTF8Text(RIL.TEXTLINE), iterator.Confidence(RIL.TEXTLINE)))
                if not iterator.Next(RIL.TEXTLINE):
                    break

        for index, (cell, fragments) in enumerate(zip(chunk, detected, strict=True), start + 1):
            candidates = list(fragments) if len(fragments) == 1 else []
            if not candidates or candidates[0][1] < MINIMUM_CONFIDENCE:
                source = source_cells[index - 1]
                enlarged = source.resize((source.width * 5, source.height * 5), Image.Resampling.LANCZOS)
                for mode, version in [(PSM.SINGLE_LINE, enlarged), (PSM.RAW_LINE, cell)]:
                    api.SetPageSegMode(mode)
                    api.SetImage(ImageOps.expand(version, border=20, fill=255))
                    candidates.append((api.GetUTF8Text(), api.MeanTextConf()))
                    if candidates[-1][1] >= MINIMUM_CONFIDENCE:
                        break
            raw, confidence = max(candidates, key=lambda candidate: candidate[1])
            name = " ".join(raw.split())
            if not name or not any(char.isalnum() for char in name):
                name, confidence = "", 0
            names.append((name, confidence))
    return names


def extract(pdf_paths, tessdata):
    from pypdf import PdfReader
    from tesserocr import PyTessBaseAPI

    def extract_chunk(chunk):
        with PyTessBaseAPI(path=str(tessdata.resolve()), lang="eng") as api:
            return [(number, read_page(api, image, number)) for number, image in chunk]

    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    sources = []
    with ThreadPoolExecutor(max_workers=6) as executor:
        for part, (path, digest) in enumerate(zip(pdf_paths, SOURCE_SHA256, strict=True), 1):
            with path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"Unexpected PDF digest for FA 25/05/01968 part {part}")
            reader = PdfReader(path)
            if len(reader.pages) != 101:
                raise ValueError(f"Expected 101 pages in part {part}, found {len(reader.pages)}")
            work = []
            first_page = (part - 1) * 101 + 1
            for offset, page in enumerate(reader.pages):
                page_number = first_page + offset
                if page.extract_text().strip().split()[-1] != f"{page_number:03d}":
                    raise ValueError(f"Unexpected printed page number {page_number}")
                if page_number > 1:
                    work.append(executor.submit(extract_chunk, [(page_number, page.images[1].image)]))
            sources.append(work)

        return [[result for future in work for result in future.result()] for work in sources]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", nargs=3, type=Path)
    parser.add_argument("--tessdata", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    sources, employers, ocr_review = [], {}, []
    for part, pages in enumerate(extract(args.pdf, args.tessdata), 1):
        source_rows = sum(len(rows) for _, rows in pages)
        held_out = 0
        for page_number, rows in pages:
            for row_number, (name, confidence) in enumerate(rows, 1):
                corrected = OCR_CORRECTIONS.get(name)
                if corrected:
                    employers.setdefault(corrected, part - 1)
                elif confidence < MINIMUM_CONFIDENCE or UNCERTAIN_TEXT.search(name):
                    held_out += 1
                    # This audit tuple is deliberately separate from the matcher rows.
                    ocr_review.append([part - 1, page_number, row_number, name, round(confidence, 1)])
                else:
                    employers.setdefault(name, part - 1)
        sources.append({
            "url": SOURCE_URL.format(part),
            "date": "2025-04-30",
            "summary": (
                "Australia's Department of Home Affairs listed this entity as an active Standard Business "
                "Sponsor on 30 April 2025 in FOI release FA 25/05/01968. The scanned snapshot was "
                "transcribed by OCR and reflects sponsorship status only on that date."
            ),
            "kind": "historical",
            "sha256": SOURCE_SHA256[part - 1],
            "data_pages": len(pages),
            "source_rows": source_rows,
            "ocr_minimum_confidence": MINIMUM_CONFIDENCE,
            "uncertain_rows_held_out": held_out,
        })
        print(f"Part {part}: {len(pages)} data pages, {source_rows} rows, {held_out} uncertain rows held out")

    sources_json = ",\n".join("  " + json.dumps(source, ensure_ascii=False, separators=(",", ":")) for source in sources)
    names_json = ",\n".join("  " + json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in employers.items())
    review_json = ",\n".join("  " + json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in ocr_review)
    output = NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=args.output.parent,
                                suffix=".tmp", delete=False)
    temporary_path = Path(output.name)
    try:
        with output:
            output.write(f'{{\n"sources":[\n{sources_json}\n],\n"employers":[\n{names_json}\n],\n')
            output.write('"ocr_review_columns":["source_index","printed_page","row_number","transcript","confidence"],\n')
            output.write(f'"ocr_review":[\n{review_json}\n]}}\n')
        temporary_path.replace(args.output)
    finally:
        temporary_path.unlink(missing_ok=True)
    print(f"{len(employers)} distinct transcribed names")


if __name__ == "__main__":
    main()
