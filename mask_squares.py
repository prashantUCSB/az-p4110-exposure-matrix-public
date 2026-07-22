"""
Squares mask: N×N grid of isolated clear squares on a chrome background.
Square side lengths are log-spaced from sq_max_um (top-left) to sq_min_um
(bottom-right), so the coarsest (easiest to print) feature is always in
the top-left cell and the finest (hardest to print) is in the bottom-right.

mask = 1.0 → clear (light passes); positive resist clears here.
"""

import numpy as np


def make_squares_mask(cell_px: int, pixel_um: float,
                      n_grid: int = 3,
                      sq_min_um: float = 0.5,
                      sq_max_um: float = 4.0,
                      scale: float = 1.0) -> np.ndarray:
    """
    Parameters
    ----------
    cell_px   : simulation cell side in pixels
    pixel_um  : µm per pixel
    n_grid    : grid dimension (N×N squares)
    sq_min_um : smallest square side before scaling (µm)
    sq_max_um : largest  square side before scaling (µm)
    scale     : mask λ — multiplies all square sizes
    """
    N      = cell_px
    mask   = np.zeros((N, N), dtype=np.float32)

    # Effective sizes after mask-scale
    lo = sq_min_um * scale
    hi = sq_max_um * scale
    n_sq = n_grid ** 2

    # Log-spaced sizes from hi → lo, row-major (coarse top-left → fine btm-right)
    if n_sq == 1:
        sizes_um = np.array([hi])
    else:
        sizes_um = np.geomspace(hi, lo, n_sq)

    tile_px = N // n_grid        # pixels per tile side

    for idx, sz_um in enumerate(sizes_um):
        row = idx // n_grid
        col = idx  % n_grid

        # Tile origin (top-left corner of this tile)
        t_top  = row * tile_px
        t_left = col * tile_px

        # Square size in pixels, capped so it fits inside the tile with margin
        margin = max(1, tile_px // 8)
        max_sq_px = tile_px - 2 * margin
        sq_px  = min(max_sq_px, max(1, int(round(sz_um / pixel_um))))

        # Centre the square in its tile
        offset_r = (tile_px - sq_px) // 2
        offset_c = (tile_px - sq_px) // 2

        r0 = t_top  + offset_r
        r1 = r0 + sq_px
        c0 = t_left + offset_c
        c1 = c0 + sq_px

        mask[r0:r1, c0:c1] = 1.0

    return mask


def squares_sizes_um(n_grid: int, sq_min_um: float, sq_max_um: float,
                     scale: float = 1.0) -> np.ndarray:
    """Return the N² square sizes (µm) after scaling, coarse → fine."""
    lo = sq_min_um * scale
    hi = sq_max_um * scale
    n_sq = n_grid ** 2
    return np.geomspace(hi, lo, n_sq) if n_sq > 1 else np.array([hi])
