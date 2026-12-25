"""A piece of a page with the words on it painted out, for the words to be written over it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lectern.modules.ocr.layout import Box

if TYPE_CHECKING:
    import numpy as np
    from PIL import Image

TILE = 8  # pixels: the colours around the words are taken from tiles of this size
AROUND_WORDS = 0.15  # of a line's height: blur, and accents that stand out of its box


def without(image: Image.Image, box: tuple[int, int, int, int], words: list[Box]) -> Image.Image:
    """The image's part in `box`, the words' boxes filled with the colours around them, and its
    paper white: Word's page is."""
    import numpy as np
    from PIL import Image

    page = np.asarray(image.convert("RGB"))
    paper = np.median(page[:: max(1, len(page) // 200), ::7].reshape(-1, 3), axis=0)
    pixels = page[box[1] : box[3], box[0] : box[2]]
    hidden = np.zeros(pixels.shape[:2], bool)
    for x0, y0, x1, y1 in words:
        pad = AROUND_WORDS * min(x1 - x0, y1 - y0)
        top, bottom = (max(0, round(v) - box[1]) for v in (y0 - pad, y1 + pad))
        left, right = (max(0, round(v) - box[0]) for v in (x0 - pad, x1 + pad))
        hidden[top:bottom, left:right] = True
    if hidden.any():
        pixels = np.where(hidden[:, :, None], _around(pixels, hidden), pixels)
    white = pixels * (255 / np.maximum(paper, 1))
    return Image.fromarray(np.clip(white, 0, 255).astype(np.uint8))


def _around(pixels: np.ndarray, hidden: np.ndarray) -> np.ndarray:
    """What the hidden pixels would be, going by those around them: worked out in tiles, from
    the outside in, so that a shade that changes down the page goes on changing."""
    import numpy as np
    from PIL import Image

    height, width = hidden.shape
    down, across = np.arange(0, height, TILE), np.arange(0, width, TILE)

    def tiled(values: np.ndarray) -> np.ndarray:
        return np.add.reduceat(np.add.reduceat(values, down, axis=0), across, axis=1)

    seen = tiled((~hidden).astype(np.float64))
    total = tiled(np.where(hidden[:, :, None], 0.0, pixels))
    known = seen > 0
    if not known.any():
        return np.full_like(pixels, 255)
    tiles = np.where(known[:, :, None], total / np.maximum(seen, 1)[:, :, None], 0.0)
    while not known.all():
        weight, colour = _neighbours(known.astype(float)), _neighbours(tiles)
        reached = ~known & (weight > 0)
        tiles[reached] = colour[reached] / weight[reached][:, None]
        known |= reached
    small = Image.fromarray(np.round(tiles).astype(np.uint8))
    large = small.resize((len(across) * TILE, len(down) * TILE), Image.Resampling.BILINEAR)
    return np.asarray(large)[:height, :width]


def _neighbours(tiles: np.ndarray) -> np.ndarray:
    """Each tile's four neighbours added up; past the edge there is nothing."""
    import numpy as np

    around = np.zeros_like(tiles)
    around[1:] += tiles[:-1]
    around[:-1] += tiles[1:]
    around[:, 1:] += tiles[:, :-1]
    around[:, :-1] += tiles[:, 1:]
    return around
