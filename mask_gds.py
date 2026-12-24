"""
GDS / OASIS mask importer for the Process Window Simulator.

Requires gdstk  (pip install gdstk) and Pillow (already present via matplotlib).

Public API
----------
load_layout(path)           auto-detect GDSII/OASIS and load → GdsInfo
load_gds(path)              alias kept for backward compatibility
get_file_info(path)         → dict with size, format, path
compute_gds_equivalent(info)→ size in MB of equivalent GDSII file (for OAS ratio)
rasterise(info, cell, layer, datatype, polarity, cx, cy, window, out_px) → ndarray
preview_raster(info, cell, layer, datatype, out_px=512) → ndarray
clip_and_export(info, cell, layer, datatype, polarity,
                cx, cy, window, out_oas, out_png, out_px)  saves OAS + PNG
layer_label(layer, datatype) → str
cell_center(info, cell)      → (cx, cy) µm
cell_window(info, cell)      → side length µm
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

try:
    import gdstk
    GDSTK_OK = True
except ImportError:
    GDSTK_OK = False

try:
    from PIL import Image, ImageDraw
    PIL_OK = True
except ImportError:
    PIL_OK = False


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class GdsInfo:
    lib:     object                                       # gdstk.Library
    path:    str
    fmt:     str                                          # 'GDSII' | 'OASIS'
    unit_um: float                                        # µm per database unit
    cells:   List[str]                                    # sorted cell names
    layers:  Dict[str, List[Tuple[int, int]]]             # cell → [(layer,dt)]
    bbox:    Dict[str, Tuple[float, float, float, float]] # cell → (x0,y0,x1,y1)


# ── Loader ────────────────────────────────────────────────────────────────────

def _build_info(lib, path: str, fmt: str) -> GdsInfo:
    """Shared post-load processing: enumerate cells, layers, bboxes."""
    unit_um = lib.unit * 1e6   # metres → µm

    cells_sorted: List[str] = sorted(c.name for c in lib.cells)
    layers_per_cell: Dict[str, List[Tuple[int, int]]] = {}
    bbox_per_cell:   Dict[str, Tuple[float, float, float, float]] = {}

    for cell in lib.cells:
        polys = cell.get_polygons()
        layers_per_cell[cell.name] = sorted(
            {(p.layer, p.datatype) for p in polys}
        )
        if polys:
            pts = np.concatenate([p.points for p in polys], axis=0)
            bbox_per_cell[cell.name] = (
                float(pts[:, 0].min()), float(pts[:, 1].min()),
                float(pts[:, 0].max()), float(pts[:, 1].max()),
            )
        else:
            bbox_per_cell[cell.name] = (0.0, 0.0, 1.0, 1.0)

    return GdsInfo(lib=lib, path=str(path), fmt=fmt, unit_um=unit_um,
                   cells=cells_sorted,
                   layers=layers_per_cell,
                   bbox=bbox_per_cell)


def load_layout(path: str) -> GdsInfo:
    """
    Load a GDSII (.gds / .gds2) or OASIS (.oas) file.

    Format is detected from the file extension.  All coordinates in the
    returned GdsInfo are in µm regardless of the original database unit.
    """
    if not GDSTK_OK:
        raise ImportError("gdstk is not installed.  Run:  pip install gdstk")

    ext = Path(path).suffix.lower()
    if ext in ('.oas', '.oasis'):
        lib = gdstk.read_oas(infile=path)
        fmt = "OASIS"
    else:
        lib = gdstk.read_gds(infile=path)
        fmt = "GDSII"

    return _build_info(lib, path, fmt)


# backward-compatibility alias
load_gds = load_layout


# ── File metadata ─────────────────────────────────────────────────────────────

def get_file_info(path: str) -> dict:
    """
    Return a dict with keys: size_bytes, size_mb, format, path.

    ``format`` is 'OASIS' or 'GDSII'.
    """
    p = Path(path)
    size_bytes = p.stat().st_size
    ext = p.suffix.lower()
    fmt = "OASIS" if ext in ('.oas', '.oasis') else "GDSII"
    return dict(size_bytes=size_bytes,
                size_mb=size_bytes / 1e6,
                format=fmt,
                path=str(path))


def compute_gds_equivalent(info: GdsInfo) -> float:
    """
    Write the library to a temporary GDSII file and return its size in MB.

    Used to compute the OASIS compression ratio (OAS file size / GDS equivalent).
    May take several seconds for large files.
    """
    if not GDSTK_OK:
        raise ImportError("gdstk is not installed.")
    with tempfile.NamedTemporaryFile(suffix='.gds', delete=False) as f:
        tmp = f.name
    try:
        info.lib.write_gds(tmp)
        size_mb = os.path.getsize(tmp) / 1e6
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return size_mb


# ── Rasteriser ────────────────────────────────────────────────────────────────

# Supersampling: render at up to _SUPERSAMPLE× the requested resolution,
# then box-average down.  Pillow's scanline fill rounds float coordinates to
# integers internally, so without SS a narrow feature can lose pixels on each
# edge.  We cap the intermediate canvas at _SS_MAX_PX so that calling
# rasterise() at a high out_px (e.g. 1024 for display) doesn't create a
# 4096-px canvas when a 2048-px canvas is already more than sufficient.
_SUPERSAMPLE = 4
_SS_MAX_PX   = 4096   # maximum intermediate (supersampled) canvas side


def rasterise(info: GdsInfo,
              cell_name: str,
              layer: int,
              datatype: int,
              polarity: str,
              cx_um: float,
              cy_um: float,
              window_um: float,
              out_px: int) -> np.ndarray:
    """
    Rasterise GDS polygons into a square float32 mask.

    Uses adaptive supersampling (up to _SUPERSAMPLE×, capped at _SS_MAX_PX
    intermediate pixels) then box-averages down to out_px × out_px.  Each
    output pixel contains the polygon area coverage fraction in [0, 1], giving
    sub-pixel accuracy at edges and for features narrower than one output pixel.

    Polygons entirely outside the crop window are skipped before rasterising
    to avoid huge pixel coordinates and to speed up large-layout crops.

    Coordinate convention
    ---------------------
    GDS y increases upward; image row 0 maps to the *top* of the crop window
    (largest y) so that ``imshow(mask)`` displays in standard screen orientation.

    Parameters
    ----------
    polarity : 'dark'  — polygons = clear openings, the rest chrome
                         (mask = 1 inside, 0 outside)
               'light' — polygons = chrome, the rest clear
                         (mask inverted after rendering)
               The mask is a transmission map: 1 = clear, light passes and
               positive resist clears (resist_sim builds the aerial image
               from it directly).
    cx_um, cy_um : centre of the square crop window in GDS µm coordinates.
    window_um    : side length of the crop window in µm.
    out_px       : output pixel count (square).
    """
    if not GDSTK_OK:
        raise ImportError("gdstk is not installed.")
    if not PIL_OK:
        raise ImportError("Pillow is not installed.  Run:  pip install pillow")
    if window_um <= 0:
        raise ValueError(f"window_um must be positive, got {window_um}")

    # Adaptive supersampling: use as many SS levels as fit within _SS_MAX_PX
    ss    = min(_SUPERSAMPLE, max(1, _SS_MAX_PX // out_px))
    ss_px = out_px * ss

    scale  = ss_px / window_um
    x_left = cx_um - window_um / 2
    x_rght = cx_um + window_um / 2
    y_bot  = cy_um - window_um / 2
    y_top  = cy_um + window_um / 2   # GDS y flipped to image row 0

    polys  = info.lib[cell_name].get_polygons(layer=layer, datatype=datatype)

    img  = Image.new("L", (ss_px, ss_px), 0)
    draw = ImageDraw.Draw(img)

    for poly in polys:
        pts = poly.points   # Nx2 float64 array in µm
        if len(pts) < 3:
            continue
        # Bounding-box reject: skip polygons entirely outside the crop window.
        # Prevents very large pixel coordinates (which can cause Pillow issues)
        # and dramatically speeds up large layouts with many off-crop polygons.
        px_min, py_min = pts[:, 0].min(), pts[:, 1].min()
        px_max, py_max = pts[:, 0].max(), pts[:, 1].max()
        if px_max < x_left or px_min > x_rght or py_max < y_bot or py_min > y_top:
            continue
        pix = [((p[0] - x_left) * scale, (y_top - p[1]) * scale) for p in pts]
        draw.polygon(pix, fill=255)

    ss_arr = np.array(img, dtype=np.float32) / 255.0
    if ss > 1:
        mask = ss_arr.reshape(out_px, ss, out_px, ss).mean(axis=(1, 3))
    else:
        mask = ss_arr
    return (1.0 - mask) if polarity == "light" else mask


def preview_raster(info: GdsInfo,
                   cell_name: str,
                   layer: int,
                   datatype: int,
                   out_px: int = 512) -> np.ndarray:
    """Low-resolution raster of the full cell bbox (8 % margin), polygons = 1."""
    x0, y0, x1, y1 = info.bbox.get(cell_name, (0.0, 0.0, 1.0, 1.0))
    cx     = (x0 + x1) / 2.0
    cy     = (y0 + y1) / 2.0
    window = max(x1 - x0, y1 - y0) * 1.08
    if window < 1e-6:
        return np.zeros((out_px, out_px), dtype=np.float32)
    return rasterise(info, cell_name, layer, datatype, "dark",
                     cx, cy, window, out_px)


# ── Export ────────────────────────────────────────────────────────────────────

def clip_and_export(info: GdsInfo,
                    cell_name: str,
                    layer: int,
                    datatype: int,
                    polarity: str,
                    cx_um: float,
                    cy_um: float,
                    window_um: float,
                    out_oas: str,
                    out_png: str,
                    out_px: int = 512) -> None:
    """
    Clip polygons in the crop window and save as OAS + PNG.

    The OAS file contains a single cell "CROP_REGION" with all polygons from
    ``cell_name`` on ``(layer, datatype)`` clipped to the square crop window.
    The PNG is the rasterised mask at ``out_px × out_px`` resolution.

    Parameters
    ----------
    out_oas : path for the OASIS output file.
    out_png : path for the PNG output file.
    """
    if not GDSTK_OK:
        raise ImportError("gdstk is not installed.")

    x0_c = cx_um - window_um / 2
    y0_c = cy_um - window_um / 2
    x1_c = cx_um + window_um / 2
    y1_c = cy_um + window_um / 2

    polys     = info.lib[cell_name].get_polygons(layer=layer, datatype=datatype)
    crop_rect = gdstk.rectangle((x0_c, y0_c), (x1_c, y1_c))

    new_lib  = gdstk.Library(name="CROP_EXPORT", unit=1e-6, precision=1e-9)
    new_cell = new_lib.new_cell("CROP_REGION")

    for poly in polys:
        clipped = gdstk.boolean(poly, crop_rect, "and",
                                layer=layer, datatype=datatype)
        for cp in clipped:
            new_cell.add(cp)

    Path(out_oas).parent.mkdir(parents=True, exist_ok=True)
    new_lib.write_oas(str(out_oas))

    # PNG
    mask = rasterise(info, cell_name, layer, datatype, polarity,
                     cx_um, cy_um, window_um, out_px)
    if PIL_OK:
        img = Image.fromarray((mask * 255).astype(np.uint8))
        img.save(str(out_png))


# ── Helpers ───────────────────────────────────────────────────────────────────

def layer_label(layer: int, datatype: int) -> str:
    return f"Layer {layer} : DT {datatype}"


def cell_center(info: GdsInfo, cell_name: str) -> Tuple[float, float]:
    x0, y0, x1, y1 = info.bbox.get(cell_name, (0.0, 0.0, 0.0, 0.0))
    return (x0 + x1) / 2.0, (y0 + y1) / 2.0


def cell_window(info: GdsInfo, cell_name: str) -> float:
    x0, y0, x1, y1 = info.bbox.get(cell_name, (0.0, 0.0, 1.0, 1.0))
    return max(x1 - x0, y1 - y0)
