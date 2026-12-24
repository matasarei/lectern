"""The fonts and the paper a page is taken to be made of. What reads a page (the OCR module) and
what writes it (an exporter) both go by these, and neither knows the other: a line measured in
one font and written in another would come out wider or narrower than it was printed.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

Family = Literal["sans", "serif"]
Face = tuple[Family, bool, bool]  # family, bold, italic
Sheet = tuple[float, float]  # the shorter side and the longer, in inches

FONT_NAMES: dict[Family, str] = {"sans": "Arial", "serif": "Times New Roman"}
# The same fonts' files, by PostScript name, the first installed is used. Liberation's letters
# are as wide as theirs.
FACES: dict[Face, tuple[str, ...]] = {
    ("sans", False, False): ("ArialMT", "LiberationSans"),
    ("sans", True, False): ("Arial-BoldMT", "LiberationSans-Bold"),
    ("sans", False, True): ("Arial-ItalicMT", "LiberationSans-Italic"),
    ("serif", False, False): ("TimesNewRomanPSMT", "LiberationSerif"),
    ("serif", True, False): ("TimesNewRomanPS-BoldMT", "LiberationSerif-Bold"),
    ("serif", False, True): ("TimesNewRomanPS-ItalicMT", "LiberationSerif-Italic"),
}

A4: Sheet = (210 / 25.4, 297 / 25.4)
LETTER: Sheet = (8.5, 11.0)
USUAL = (A4, LETTER)  # what a page is, when only its shape is known
SHEETS = (*USUAL, (11.69, 16.54), (5.83, 8.27), (4.13, 5.83), (6.93, 9.84))  # A3, A5, A6, B5
# A2, A1, A0, ANSI C and E: drawings and posters.
LARGE_SHEETS = ((16.54, 23.39), (23.39, 33.11), (33.11, 46.81), (17.0, 22.0), (34.0, 44.0))


def sheet_of_size(size: tuple[float, float], sheets: Iterable[Sheet], near: float) -> Sheet | None:
    """The sheet that a page of this size (in inches, either way up) is, each side to within
    `near` of the sheet's."""
    short, long = sorted(size)
    for sheet in sheets:
        if abs(short / sheet[0] - 1) <= near and abs(long / sheet[1] - 1) <= near:
            return sheet
    return None


def sheet_of_shape(size: tuple[float, float], near: float) -> Sheet | None:
    """The usual sheet with a page's proportions, whatever the page's units."""
    short, long = sorted(size)
    for sheet in USUAL:
        if abs(long / short / (sheet[1] / sheet[0]) - 1) <= near:
            return sheet
    return None
