"""
POST /report/pdf  →  application/pdf

Body: {sim_params, cells, nom_image_b64}
Reconstructs resist_grids from cell data and calls pdf_report.generate_report().
"""

import base64
import io
import os
import tempfile

import numpy as np
from fastapi import APIRouter
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

import pdf_report

router = APIRouter()


class ReportRequest(BaseModel):
    sim_params:    dict
    cells:         list[dict]   # cell events from SSE (include image_b64, ri, ci)
    nom_image_b64: str | None = None


def _b64_to_array(b64: str) -> np.ndarray:
    raw = base64.b64decode(b64)
    img = Image.open(io.BytesIO(raw)).convert("L")
    return np.array(img, dtype=np.float32) / 255.0


@router.post("")
def generate_pdf(req: ReportRequest):
    resist_grids = {
        (c["ri"], c["ci"]): _b64_to_array(c["image_b64"])
        for c in req.cells
        if "image_b64" in c and "ri" in c and "ci" in c
    }
    nom_resist = _b64_to_array(req.nom_image_b64) if req.nom_image_b64 else None

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        out_path = tmp.name

    try:
        pdf_report.generate_report(req.sim_params, resist_grids, nom_resist, out_path)
        with open(out_path, "rb") as f:
            pdf_bytes = f.read()
    finally:
        os.unlink(out_path)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="ProcessWindowReport.pdf"'},
    )
