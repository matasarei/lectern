"""How close an exact Word copy comes to its scan:

    uv run python -m lectern.dev.layout_check <an OCR session's folder>

The document is exported, LibreOffice turns the DOCX into a PDF (in a container with no network,
built the first time), and each line's place there is compared with its place on the scan. It
says how many lines are within 3 mm, and names the ones farthest off. For developers: Lectern
itself never runs LibreOffice, and Word may still lay the page out differently.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from lectern.documents.document import Document, PageInfo
from lectern.documents.export import (
    DOCUMENT_MD,
    ExportOptions,
    load_for_export,
    resolved_options,
    segments,
)
from lectern.modules.export_docx import DocxExporter
from lectern.projects.text import PDFIUM_LOCK

IMAGE = "lectern-layout-check"
DOCKERFILE = """FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \\
    libreoffice-writer-nogui fonts-liberation fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
"""
PDF_HYPHENS = "\x02\ufffe"  # how PDFium gives a hyphen that ends a line
NEAR_MM = 3.0
MM = 25.4 / 72  # of a point
TIMEOUT = 300.0


@dataclass(frozen=True)
class Line:
    text: str
    left: float  # in points from the page's top left
    right: float
    y: float  # its middle


@dataclass(frozen=True)
class PageScore:
    page: int
    off: list[tuple[float, str]]  # each line's distance in mm, the farthest first

    @property
    def near(self) -> int:
        return sum(distance <= NEAR_MM for distance, _ in self.off)


def expected(doc: Document, page: PageInfo) -> list[Line]:
    """The lines the page should have, by their places on the scan."""
    per_px = 72 / (page.dpi or 300)
    doubts = [d for b in doc.blocks for d in b.doubts]
    lines = []
    for item in page.placed or []:
        for line in item.lines + [line for cell in item.cells for line in cell.lines]:
            text = "".join(run for run, _ in segments(line.text, doubts))
            if item.kind != "picture" and text.strip():
                x0, y0, x1, y1 = (v * per_px for v in line.bbox)
                lines.append(Line(text, x0, x1, (y0 + y1) / 2))
    return lines


def letters(pdf: Path) -> list[list[Line]]:
    """Each page's letters, with their places. Letters and not words: spaced-out print
    ("T O T A L") has no words a PDF reader could tell."""
    import pypdfium2 as pdfium

    with PDFIUM_LOCK:
        opened = pdfium.PdfDocument(pdf)
        try:
            pages = []
            for page in opened:
                height, text_page = page.get_height(), page.get_textpage()
                found = []
                for i, letter in enumerate(text_page.get_text_range()):
                    if not letter.isspace():
                        x0, y0, x1, y1 = text_page.get_charbox(i, loose=True)
                        letter = "-" if letter in PDF_HYPHENS else letter
                        found.append(Line(letter, x0, x1, height - (y0 + y1) / 2))
                text_page.close()
                page.close()
                pages.append(found)
            return pages
        finally:
            opened.close()


def score(page: int, wanted: list[Line], got: list[Line]) -> PageScore:
    """How far each line is from where it should be: the nearest place the PDF has its letters
    in a row. A line that isn't there is a page away."""
    off = []
    printed = "".join(letter.text for letter in got)
    for line in wanted:
        text = "".join(line.text.split())
        best, at = 999.0, printed.find(text)
        while at >= 0:
            run = got[at : at + len(text)]
            dx = (run[0].left + run[-1].right - line.left - line.right) / 2
            dy = median(letter.y for letter in run) - line.y
            best = min(best, (dx**2 + dy**2) ** 0.5 * MM)
            at = printed.find(text, at + 1)
        off.append((round(best, 2), line.text))
    return PageScore(page, sorted(off, reverse=True))


def to_pdf(docx: Path) -> Path:
    """The file as LibreOffice prints it, beside it."""
    docker = shutil.which("docker")
    if docker is None:
        raise RuntimeError("Docker isn't installed; it runs LibreOffice for this check.")
    have = subprocess.run([docker, "image", "inspect", IMAGE], capture_output=True)  # noqa: S603
    if have.returncode != 0:
        print(f"Building {IMAGE} (LibreOffice, a few minutes, once)…")
        subprocess.run([docker, "build", "-t", IMAGE, "-"], input=DOCKERFILE.encode(), check=True)  # noqa: S603
    subprocess.run(  # noqa: S603
        [docker, "run", "--rm", "--network", "none", "-v", f"{docx.parent}:/work", "-w", "/work",
         IMAGE, "soffice", "--headless", "--convert-to", "pdf", docx.name],
        check=True, capture_output=True, timeout=TIMEOUT,
    )  # fmt: skip
    return docx.with_suffix(".pdf")


def check(folder: Path, out: Path) -> tuple[Document, list[PageScore], int]:
    """The document, each page's score, and how many pages the PDF has."""
    doc = load_for_export(folder.parent, f"{folder.name}/{DOCUMENT_MD}")
    exporter = DocxExporter()
    docx = out / "exact.docx"
    docx.write_bytes(exporter.export(doc, resolved_options(ExportOptions(), exporter)))
    got = letters(to_pdf(docx))
    scores = [
        score(page.n, expected(doc, page), got[i] if i < len(got) else [])
        for i, page in enumerate(doc.pages)
        if page.placed is not None
    ]
    return doc, scores, len(got)


def main(folder: Path, out: Path | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix="lectern-layout-") as scratch:
        doc, scores, printed = check(folder.resolve(), (out or Path(scratch)).resolve())
    print(f"{doc.title}: {len(doc.pages)} pages scanned, {printed} printed")
    for page in scores:
        distances = [d for d, _ in page.off]
        middle = f", median {median(distances):.2f} mm" if distances else ""
        print(f"  page {page.page}: {page.near} of {len(distances)} lines within 3 mm{middle}")
        for distance, text in page.off[:5]:
            if distance > NEAR_MM:
                print(f"    {'missing' if distance > 900 else f'{distance} mm'}: {text[:70]}")
    total = Counter(near=sum(p.near for p in scores), all=sum(len(p.off) for p in scores))
    if total["all"]:
        print(f"In all: {100 * total['near'] / total['all']:.1f}% of {total['all']} lines")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None)
