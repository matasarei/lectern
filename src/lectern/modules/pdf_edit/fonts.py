"""The installed fonts (lectern.documents.fonts) as a PDF needs them: for an edit whose new
letters the PDF's own (subset) font doesn't have, the installed copy of the same font has them.
Only a TrueType-outline font whose licence allows embedding is used, and only the letters an edit
needs are embedded (fontTools subsets it; PDFium would embed the whole file).

A PDF names its subset fonts "ABCDEF+TimesNewRomanPSMT"; the part after the plus is the
PostScript name an installed font carries.
"""

from __future__ import annotations

import hashlib
import io
import re

from fontTools import subset
from fontTools.ttLib import TTFont

from lectern.documents.fonts import Installed, InstalledFonts, default_dirs, installed

__all__ = [
    "Installed",
    "InstalledFonts",
    "NotEmbeddable",
    "default_dirs",
    "installed",
    "postscript_name",
    "subset_for",
    "subset_tag",
]

SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")
# OS/2 fsType: 0x0002 "restricted licence embedding" (may not be embedded at all), 0x0200
# "bitmap embedding only". Anything else allows embedding the outlines we need.
NO_EMBEDDING = 0x0002
BITMAP_ONLY = 0x0200


def postscript_name(pdf_font_name: str) -> str:
    """'BAAAAA+TimesNewRomanPSMT' → 'TimesNewRomanPSMT'."""
    return SUBSET_PREFIX.sub("", pdf_font_name)


class NotEmbeddable(Exception):
    """The installed font can't be used: its licence forbids embedding, or it has no
    TrueType outlines (PDFium embeds only those)."""


def subset_tag(ps_name: str, text: str, n: int) -> str:
    """Six capital letters naming one embedded subset ("KQZRTB+TimesNewRomanPSMT"), as PDF
    subsets are named. Each must be unique in a document: PDFium takes a second font loaded
    under a name it has seen for the first, and draws the wrong letters. A hash, so editing
    an edited PDF again doesn't reuse a tag that is already in it."""
    digest = hashlib.sha256(f"{ps_name}|{text}|{n}".encode()).digest()
    return "".join(chr(ord("A") + b % 26) for b in digest[:6])


def subset_for(font: Installed, ps_name: str, text: str, tag: str) -> bytes:
    """The installed font cut down to the letters of `text`, as TrueType bytes for PDFium,
    its PostScript name prefixed with `tag`. Raises NotEmbeddable when its licence or
    outlines rule it out."""
    face = TTFont(font.path, fontNumber=font.index)
    try:
        fs_type = face["OS/2"].fsType if "OS/2" in face else 0
        if fs_type & NO_EMBEDDING or fs_type & BITMAP_ONLY:
            raise NotEmbeddable("its licence doesn't allow embedding it")
        if "glyf" not in face:
            raise NotEmbeddable("it has no TrueType outlines")
        options = subset.Options()
        options.name_IDs = ["*"]  # keep its names: the PDF shows the font's real name
        options.notdef_outline = True
        options.layout_features = []  # no ligatures or kerning tables: PDFium doesn't use them
        subsetter = subset.Subsetter(options)
        subsetter.populate(text=text)
        subsetter.subset(face)
        # The PostScript name in both the Mac and the Windows records: PDFium reads the
        # Windows one, and Apple's own fonts often have only the Mac one ("Untitled" then).
        name = f"{tag}+{ps_name}"
        face["name"].setName(name, 6, 3, 1, 0x409)
        face["name"].setName(name, 6, 1, 0, 0)
        out = io.BytesIO()
        face.save(out)
        return out.getvalue()
    finally:
        face.close()
