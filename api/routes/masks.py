"""
POST /masks/upload   →  base64 PNG preview of rasterised GDS/OASIS file
GET  /masks/builtin  →  list of available built-in mask names
"""

import base64
import io
import tempfile
import os

import numpy as np
from fastapi import APIRouter, File, HTTPException, UploadFile
from PIL import Image

import mask_usaf
import mask_squares
import mask_gds
import resist_sim

router = APIRouter()

CELL_PX  = resist_sim.CELL_PX
PIXEL_UM = resist_sim.PIXEL_UM

BUILTIN = {
    "usaf":    lambda: mask_usaf.make_usaf_mask(CELL_PX, PIXEL_UM),
    "squares": lambda: mask_squares.make_squares_mask(CELL_PX, PIXEL_UM),
}


def _arr_to_b64(arr: np.ndarray) -> str:
    img = Image.fromarray((arr * 255).clip(0, 255).astype(np.uint8), mode="L")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


@router.get("/builtin")
def list_builtin():
    return {"masks": list(BUILTIN.keys())}


@router.get("/builtin/{name}/preview")
def builtin_preview(name: str):
    if name not in BUILTIN:
        raise HTTPException(404, f"Unknown mask '{name}'. Valid: {list(BUILTIN)}")
    arr = BUILTIN[name]()
    return {"name": name, "image_b64": _arr_to_b64(arr)}


@router.post("/upload")
async def upload_gds(file: UploadFile = File(...)):
    allowed = {".gds", ".gds2", ".oas", ".oasis"}
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in allowed:
        raise HTTPException(400, f"File must be GDS or OASIS. Got: '{ext}'")

    raw = await file.read()
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name

    try:
        info = mask_gds.load_layout(tmp_path)
        arr  = mask_gds.rasterise(info, cell_px=CELL_PX, pixel_um=PIXEL_UM)
    except Exception as exc:
        raise HTTPException(422, f"Failed to parse GDS file: {exc}")
    finally:
        os.unlink(tmp_path)

    return {
        "filename":  file.filename,
        "image_b64": _arr_to_b64(arr),
        "cell_count": len(info.lib.cells),
    }
