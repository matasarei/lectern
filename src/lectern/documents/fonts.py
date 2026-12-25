"""The fonts installed on this computer, by PostScript name: for editing a PDF in its own font
(lectern.modules.pdf_edit.fonts) and for telling how a scanned line is set
(lectern.modules.ocr.style). A font names itself in its name table (ID 6).
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont, TTLibError

log = logging.getLogger(__name__)
# fontTools warns about every table it doesn't know (Apple's morx, feat…) and about quirks in
# Apple's fonts it reads around; expected for the fonts we open, noise in the log.
logging.getLogger("fontTools").setLevel(logging.ERROR)

FONT_SUFFIXES = (".ttf", ".ttc", ".otf")


def default_dirs() -> list[Path]:
    """Where this platform keeps installed fonts, the user's own included."""
    home = Path.home()
    if sys.platform == "darwin":
        return [
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            home / "Library" / "Fonts",
        ]
    if sys.platform == "win32":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        return [windir / "Fonts", local / "Microsoft" / "Windows" / "Fonts"]
    return [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        home / ".local" / "share" / "fonts",
        home / ".fonts",
    ]


@dataclass(frozen=True)
class Installed:
    path: Path
    index: int  # the face within a .ttc collection; 0 otherwise


class InstalledFonts:
    """An index of the fonts under `dirs`, built once and kept for the life of the process.
    PDF editing builds it before the first edit, needed or not, so it never runs while PDFium
    is locked: 0.45 s for 904 fonts on the developer's Mac (measured 2026-11-08)."""

    def __init__(self, dirs: list[Path]) -> None:
        self._dirs = dirs
        self._lock = threading.Lock()
        self._by_name: dict[str, Installed] | None = None

    def load(self) -> dict[str, Installed]:
        """The index, built now if it isn't yet (it opens every font file)."""
        with self._lock:
            if self._by_name is None:
                self._by_name = self._scan()
            return self._by_name

    def find(self, ps_name: str) -> Installed | None:
        return self.load().get(ps_name)

    def _scan(self) -> dict[str, Installed]:
        found: dict[str, Installed] = {}
        for folder in self._dirs:
            if not folder.is_dir():
                continue
            for path in sorted(folder.rglob("*")):
                if path.suffix.lower() not in FONT_SUFFIXES or not path.is_file():
                    continue
                for index, name in _names(path):
                    found.setdefault(name, Installed(path, index))
        return found


def _names(path: Path) -> list[tuple[int, str]]:
    """(face index, PostScript name) for each face in the file; nothing if it can't be read."""
    try:
        opened = TTCollection(path, lazy=True) if path.suffix.lower() == ".ttc" else None
        single = None if opened else TTFont(path, lazy=True)
    except (TTLibError, OSError, AssertionError, ValueError):
        log.debug("Skipped a font file that couldn't be read: %s", path.name)
        return []
    try:
        faces = opened.fonts if opened else [single]
        names = []
        for index, face in enumerate(faces):
            name = face["name"].getDebugName(6) if "name" in face else None
            if name:
                names.append((index, name))
        return names
    except (TTLibError, OSError, KeyError, AssertionError, ValueError):
        log.debug("Skipped a font file that couldn't be read: %s", path.name)
        return []
    finally:
        (opened or single).close()


_default: InstalledFonts | None = None
_default_lock = threading.Lock()


def installed() -> InstalledFonts:
    """This computer's fonts (one index per process)."""
    global _default
    with _default_lock:
        if _default is None:
            _default = InstalledFonts(default_dirs())
        return _default
