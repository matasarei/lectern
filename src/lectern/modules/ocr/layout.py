"""What is where on a scanned page: PP-DocLayoutV4, on the CPU through onnxruntime.

It finds the page's tables, pictures and blocks of text as boxes. Like a voice
(lectern.modules.voice), it runs in this process: it is 137 MB, takes a fraction of a second a
page, and needs no GPU room, so it never makes another model swap out.

Its labels only choose how a region is read (a table, a picture, text). They never drop
anything: it called an invoice's company name a header and its terms a footer.

The model is optional. Without it on disk, or if it fails, pages are read without positions.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lectern.catalog import catalog
from lectern.downloads.manager import DownloadManager

log = logging.getLogger(__name__)

SIDE = 800  # the model takes every page as a square of this side
THREADS = 2  # as a voice: a llama-server on the CPU keeps the rest
# Below this a text region is noise. A table or a picture has to be surer: read as one by
# mistake, text loses its lines' places.
TEXT_SCORE = 0.3
OBJECT_SCORE = 0.5
OVERLAP = 0.7  # two regions of a kind sharing this much of the smaller are one
# The model's classes, in its own order (inference.yml in its repository).
LABELS = (
    "abstract", "algorithm", "aside_text", "chart", "content", "display_formula", "doc_title",
    "figure_title", "footer", "footer_image", "footnote", "formula_number", "header",
    "header_image", "image", "inline_formula", "number", "paragraph_title", "reference",
    "reference_content", "seal", "table", "text", "vertical_text", "vision_footnote",
)  # fmt: skip
PICTURES = frozenset({"chart", "footer_image", "header_image", "image", "seal"})

Box = tuple[float, float, float, float]  # left, top, right, bottom, in the page image's pixels
Kind = Literal["text", "table", "picture"]


@dataclass(frozen=True)
class Region:
    label: str
    score: float
    box: Box

    @property
    def kind(self) -> Kind:
        if self.label == "table":
            return "table"
        return "picture" if self.label in PICTURES else "text"


def shared(a: Box, b: Box) -> float:
    """How much of the smaller box lies in the other, from 0 to 1."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    smaller = min((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in (a, b))
    return width * height / smaller if smaller > 0 else 0.0


def _same_place(a: Region, b: Region) -> bool:
    """The model found one thing twice. Two of a kind are when one lies in the other. A text
    block or a seal in a table isn't the table: those must cover the same place."""
    in_other = shared(a.box, b.box)
    if a.kind == b.kind or in_other == 0:
        return in_other >= OVERLAP
    areas = sorted((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in (a.box, b.box))
    both = in_other * areas[0]
    return both / (areas[1] + areas[0] - both) >= OVERLAP


def regions_from(rows: list[list[float]], width: int, height: int) -> list[Region]:
    """The model's rows (class, score, four corners) as regions: the sure ones, each place
    once (the surer region wins), cut to the page."""
    found = []
    for row in rows:
        number, score, corners = int(row[0]), float(row[1]), row[2:10]
        if not 0 <= number < len(LABELS):
            continue
        xs = [min(max(float(x), 0.0), width) for x in corners[0::2]]
        ys = [min(max(float(y), 0.0), height) for y in corners[1::2]]
        region = Region(LABELS[number], score, (min(xs), min(ys), max(xs), max(ys)))
        if score < (TEXT_SCORE if region.kind == "text" else OBJECT_SCORE):
            continue
        if region.box[2] - region.box[0] < 1 or region.box[3] - region.box[1] < 1:
            continue
        found.append(region)
    kept: list[Region] = []
    for region in sorted(found, key=lambda r: -r.score):
        if not any(_same_place(region, other) for other in kept):
            kept.append(region)
    return kept


Detect = Callable[[Path], list[Region]]


def load(model: Path) -> Detect:
    """The model, ready to look at page images. onnxruntime is imported here, not with the
    app: only someone reading scans needs it."""
    import numpy as np
    import onnxruntime
    from PIL import Image

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    options.log_severity_level = 3  # errors: it warns about every unused constant in the file
    session = onnxruntime.InferenceSession(
        str(model), sess_options=options, providers=["CPUExecutionProvider"]
    )

    def detect(page: Path) -> list[Region]:
        with Image.open(page) as image:
            width, height = image.size
            small = image.convert("RGB").resize((SIDE, SIDE), Image.Resampling.BICUBIC)
        pixels = np.asarray(small, dtype=np.float32).transpose(2, 0, 1)[None] / 255
        boxes = session.run(
            None,
            {
                "image": pixels,
                "im_shape": np.array([[SIDE, SIDE]], dtype=np.float32),
                "scale_factor": np.array([[SIDE / height, SIDE / width]], dtype=np.float32),
            },
        )[0]
        return regions_from(boxes.tolist(), width, height)

    return detect


class LayoutFinder:
    """The layout model for OCR jobs: loaded at the first page, let go after the last."""

    def __init__(self, downloads: DownloadManager, loader: Callable[[Path], Detect] = load) -> None:
        self.downloads = downloads
        self.loader = loader
        self._detect: Detect | None = None
        self._lock = threading.Lock()

    async def find(self, page: Path) -> list[Region] | None:
        """The page's regions, or None when the model isn't on disk or couldn't look."""
        return await asyncio.to_thread(self._find, page)

    def _find(self, page: Path) -> list[Region] | None:
        entry = catalog.load().layout_model()
        if entry is None or not self.downloads.is_downloaded(entry):
            return None
        try:
            with self._lock:
                if self._detect is None:
                    self._detect = self.loader(
                        self.downloads.file_path(entry, entry.files.model[0])
                    )
                return self._detect(page)
        except Exception:  # onnxruntime raises its own types; the page can be read without it
            log.exception("The page's layout couldn't be found; reading it without positions")
            return None

    def release(self) -> None:
        """Let the model go: a job is done with it, and it holds a few hundred MB."""
        with self._lock:
            self._detect = None
