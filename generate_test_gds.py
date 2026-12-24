#!/usr/bin/env python3
"""
Generate a test GDS file for the Process Window Simulator GDS import feature.

Creates test_files/test_mask.gds with three cells on Layer 1 / datatype 0:

  MIXED_MASK   — 100×100 µm, 4-quadrant pattern mirroring the built-in
                 mixed mask (2µm L/S, 1µm L/S, 2µm contacts, 1µm contacts).
                 Use as a ground-truth comparison against the built-in mask.

  SQUARES_GRID — 5×5 grid of squares ranging from 0.5 µm to 8 µm,
                 each in its own 30×30 µm tile.  Use to test the GDS
                 import at a range of feature sizes.

  LS_ARRAY     — Five L/S pitches (0.5, 1, 2, 4, 8 µm) stacked vertically,
                 each 150 µm wide.  Use to test resolution-limit behaviour.

Every polygon is CHROME.  Load the file with Light-field polarity in the GUI
(mask_gds.rasterise(..., "light")); Dark-field treats polygons as openings
and prints every cell inverted.

Usage:
    python generate_test_gds.py
Output:
    test_files/test_mask.gds
"""

import gdstk
import numpy as np
from pathlib import Path

LAYER = 1   # chrome layer
DT    = 0   # datatype

OUT_DIR = Path("test_files")


# ── Helpers ──────────────────────────────────────────────────────────────────

def rect(x0: float, y0: float, x1: float, y1: float) -> gdstk.Polygon:
    return gdstk.rectangle((x0, y0), (x1, y1), layer=LAYER, datatype=DT)


def add_ls_h(cell: gdstk.Cell,
             x0: float, y0: float, width: float, height: float,
             bar: float, space: float) -> None:
    """Horizontal chrome bars (L/S, bars drawn as chrome)."""
    pitch = bar + space
    y = y0
    while y + bar <= y0 + height + 1e-9:
        cell.add(rect(x0, y, x0 + width, min(y + bar, y0 + height)))
        y += pitch


def add_contacts_df(cell: gdstk.Cell,
                    x0: float, y0: float, width: float, height: float,
                    sq: float, pitch: float) -> None:
    """
    Contact holes: chrome surrounds, square openings sq wide on a pitch grid.
    Drawn as chrome rails between the openings: each pitch cell holds one
    hole centred in it, so a rail is pitch - sq wide (half that at the
    region's edges). A partial pitch cell at the far edge stays chrome.
    """
    half_rail = (pitch - sq) / 2

    def rails(lo: float, span: float):
        n = int(span / pitch + 1e-9)           # whole pitch cells
        for k in range(n + 1):
            a = max(lo, lo + k * pitch - half_rail)
            b = min(lo + span, lo + k * pitch + half_rail)
            if b - a > 1e-9:
                yield a, b
        if lo + n * pitch + half_rail < lo + span - 1e-9:   # partial cell: chrome
            yield lo + n * pitch + half_rail, lo + span

    for a, b in rails(y0, height):             # horizontal rails
        cell.add(rect(x0, a, x0 + width, b))
    for a, b in rails(x0, width):              # vertical rails (overlaps are fine)
        cell.add(rect(a, y0, b, y0 + height))


# ── Cell 1: MIXED_MASK ───────────────────────────────────────────────────────

def build_mixed_mask(lib: gdstk.Library) -> gdstk.Cell:
    """
    100×100 µm 4-quadrant mask (dark-field, Layer 1):

      TL  2 µm horizontal L/S  |  TR  2 µm contact holes
      BL  1 µm horizontal L/S  |  BR  1 µm contact holes

    Chrome bars / rails = Layer 1 (opaque).
    Clear areas = no polygon (transparent).
    """
    cell = lib.new_cell("MIXED_MASK")
    Q = 50.0   # quadrant side in µm

    # ── Top-left: 2 µm L/S ───────────────────────────────────────────────────
    add_ls_h(cell, 0, Q, Q, Q, bar=2.0, space=2.0)

    # ── Bottom-left: 1 µm L/S ────────────────────────────────────────────────
    add_ls_h(cell, 0, 0, Q, Q, bar=1.0, space=1.0)

    # ── Top-right: 2 µm contacts ──────────────────────────────────────────────
    add_contacts_df(cell, Q, Q, Q, Q, sq=2.0, pitch=4.0)

    # ── Bottom-right: 1 µm contacts ───────────────────────────────────────────
    add_contacts_df(cell, Q, 0, Q, Q, sq=1.0, pitch=2.0)

    return cell


# ── Cell 2: SQUARES_GRID ─────────────────────────────────────────────────────

def build_squares_grid(lib: gdstk.Library,
                       n: int = 5,
                       sizes_um: list | None = None) -> gdstk.Cell:
    """
    N×N grid of chrome squares.  Each square sits centred in a 30×30 µm tile.
    Sizes are distributed log-uniformly from 0.5 to 8 µm by default.
    """
    cell = lib.new_cell("SQUARES_GRID")
    if sizes_um is None:
        sizes_um = list(np.round(np.geomspace(0.5, 8.0, n * n), 3))

    tile = 30.0
    for idx, sz in enumerate(sizes_um):
        col = idx % n
        row = idx // n
        cx  = col * tile + tile / 2
        cy  = row * tile + tile / 2
        half = sz / 2
        cell.add(rect(cx - half, cy - half, cx + half, cy + half))

    return cell


# ── Cell 3: LS_ARRAY ─────────────────────────────────────────────────────────

def build_ls_array(lib: gdstk.Library) -> gdstk.Cell:
    """
    Five L/S pitches stacked vertically, each band 20 µm tall × 150 µm wide.
    Pitches: 0.5, 1, 2, 4, 8 µm (equal bar/space, 50% duty cycle).
    """
    cell  = lib.new_cell("LS_ARRAY")
    width = 150.0
    band  = 20.0
    pitches = [0.5, 1.0, 2.0, 4.0, 8.0]

    for i, pitch in enumerate(pitches):
        y0  = i * band
        bar = pitch / 2
        add_ls_h(cell, 0, y0, width, band, bar=bar, space=bar)

    return cell


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / "test_mask.gds"

    lib = gdstk.Library(name="TCR_TEST", unit=1e-6, precision=1e-9)

    mixed   = build_mixed_mask(lib)
    squares = build_squares_grid(lib)
    ls_arr  = build_ls_array(lib)

    lib.write_gds(str(out))

    print(f"Written: {out}")
    print(f"  Cells: MIXED_MASK, SQUARES_GRID, LS_ARRAY")
    print(f"  Layer: {LAYER} / datatype: {DT}")
    print()
    print("MIXED_MASK (100×100 µm):")
    print("  TL 2µm L/S  |  TR 2µm contacts (dark-field)")
    print("  BL 1µm L/S  |  BR 1µm contacts (dark-field)")
    print()
    print("SQUARES_GRID (5×5 tiles, 30×30 µm each):")
    sizes = list(np.round(np.geomspace(0.5, 8.0, 25), 3))
    print(f"  Square sizes: {sizes[0]} – {sizes[-1]} µm")
    print()
    print("LS_ARRAY (150 µm wide, 5 bands × 20 µm tall):")
    print("  Pitches: 0.5 / 1 / 2 / 4 / 8 µm")
    print()
    print("To import: select 'GDS File' in the Mask Pattern panel,")
    print(f"browse to {out.resolve()}, then pick a cell and layer.")
    print("Polarity: Light-field (the polygons are chrome).")


if __name__ == "__main__":
    main()
