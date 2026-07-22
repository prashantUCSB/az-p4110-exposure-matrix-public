"""
USAF 1951 resolution test chart — auto-scaled for UV photolithography.

Three groups are shown, centred on the minimum feature size (MFS):
  Left strip   — G_mfs-1 : 2× coarser than MFS  (clearly printable)
  Centre strip — G_mfs   : bars ≈ MFS            (at resolution limit)
  Right strip  — G_mfs+1 : 2× finer than MFS     (below limit)

Top half:    horizontal bar triplets (H resolution test)
Bottom half: vertical   bar triplets (V resolution test)

Within each strip elements are stacked/tiled until the strip is full.
Coarse groups show 1-2 partial elements; fine groups tile many elements.

mask = 1.0 → clear (light passes through chrome); positive resist clears here.
"""

import math
import numpy as np


# ── USAF maths ────────────────────────────────────────────────────────────────

def usaf_bar_um(group: int, element: int) -> float:
    """Linewidth (µm) for a USAF 1951 group/element pair. element ∈ {1..6}."""
    return 500.0 / (2.0 ** (group + (element - 1) / 6.0))


def usaf_freq_lpmm(group: int, element: int) -> float:
    """Spatial frequency (lp/mm) for a USAF group/element."""
    return 2.0 ** (group + (element - 1) / 6.0)


def mfs_to_group(mfs_um: float) -> int:
    """USAF group whose element-1 bar width is closest to mfs_um."""
    return int(round(math.log2(500.0 / mfs_um)))


def usaf_groups_for_mfs(mfs_um: float) -> list:
    """Return [G_coarse, G_mfs, G_fine] centred on the MFS resolution limit."""
    g = mfs_to_group(mfs_um)
    return [g - 1, g, g + 1]


# ── Mask builder ──────────────────────────────────────────────────────────────

def make_usaf_mask(cell_px: int, pixel_um: float,
                   mfs_um: float = 1.0,
                   groups: tuple = None,
                   scale: float = 1.0) -> np.ndarray:
    """
    Build a USAF-style dark-field mask centred on mfs_um.

    scale : mask λ — multiplies every rendered bar width/height in pixels,
            independently of the optical PSF.  scale > 1 enlarges features;
            scale < 1 shrinks them.  Groups shown are still chosen from the
            unscaled mfs_um so the group labels remain physically meaningful.

    The `groups` parameter is accepted for API compatibility but ignored.
    """
    N    = cell_px
    half = N // 2
    mask = np.zeros((N, N), dtype=np.float32)

    group_list = usaf_groups_for_mfs(mfs_um)
    strip_w    = N // 3                  # width of each of the 3 group strips

    def bpx(g: int, e: int) -> int:
        """Bar width in pixels for group g, element e (with mask scale applied)."""
        return max(1, int(round(usaf_bar_um(g, e) * scale / pixel_um)))

    for si, g in enumerate(group_list):
        c_lo = si * strip_w              # left edge of this strip
        c_hi = c_lo + strip_w            # right edge (exclusive)

        # ── TOP HALF: horizontal bar triplets, stacked from top ───────────
        row = 1
        for e in range(1, 7):
            bp      = bpx(g, e)
            bar_len = min(c_hi - c_lo - 2, 6 * bp)   # H bar length ≤ strip width
            c0 = c_lo + 1
            c1 = c0 + bar_len
            for i in range(3):
                r0 = row + i * 2 * bp
                r1 = min(half - 1, r0 + bp)
                if r0 >= half - 1:
                    break
                mask[r0:r1, c0:c1] = 1.0
            row += 5 * bp + bp           # advance past this triplet + gap
            if row >= half - 2:
                break

        # ── BOTTOM HALF: vertical bar triplets, tiled left-to-right ──────
        col = c_lo + 1
        for e in range(1, 7):
            bp     = bpx(g, e)
            bar_h  = min(N - half - 2, 6 * bp)        # V bar height ≤ bottom-half
            r0_v   = half + 1
            r1_v   = r0_v + bar_h
            for i in range(3):
                c0_v = col + i * 2 * bp
                c1_v = min(c_hi - 1, c0_v + bp)
                if c0_v >= c_hi - 1:
                    break
                mask[r0_v:r1_v, c0_v:c1_v] = 1.0
            col += 5 * bp + bp           # advance past this triplet + gap
            if col >= c_hi - 2:
                break

    return mask
