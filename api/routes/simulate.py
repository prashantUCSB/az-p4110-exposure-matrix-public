"""
POST /simulate  →  text/event-stream (SSE)

Stream of JSON events:
  {"type":"nominal",  "image_b64":"...", "label":"...", "cd_pct":...}
  {"type":"cell",     "ri":0, "ci":0, "dose":..., "develop":...,
                      "image_b64":"...", "label":"...", "severity":..., "cd_pct":...}
  {"type":"analysis", "bossung":{...plotly...}, "contour":{...plotly...},
                      "tornado":{...plotly...}}
  {"type":"done"}
"""

import asyncio
import base64
import io
import json
from typing import AsyncGenerator

import numpy as np
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from PIL import Image
from pydantic import BaseModel

import resist_sim
import mask_usaf
import mask_squares

router = APIRouter()

CELL_PX  = resist_sim.CELL_PX
PIXEL_UM = resist_sim.PIXEL_UM


# ── Request schema ─────────────────────────────────────────────────────────────

class SimulateRequest(BaseModel):
    mask_type:           str   = "usaf"   # "usaf" | "squares"
    wavelength_um:       float = 0.365
    gap_um:              float = 2.0
    e_th:                float = 65.0
    nominal_dose:        float = 90.0
    nominal_develop:     float = 60.0
    resist_sharpness:    float = 12.0
    corner_sensitivity:  float = 0.65
    diffusion_sigma_px:  float = 2.0
    standing_wave_R:     float = 0.0
    spectral_lines:      list  | None = None   # [[wl_um, frac, dnq_sens], ...]
    broadband_sensor:    bool  = True
    n_doses:             int   = 5
    dose_min_frac:       float = 0.5
    dose_max_frac:       float = 2.0
    n_develops:          int   = 5
    develop_min_frac:    float = 0.5
    develop_max_frac:    float = 2.0
    cut_row:             int   = 100


# ── Helpers ────────────────────────────────────────────────────────────────────

def _get_mask(mask_type: str) -> np.ndarray:
    if mask_type == "squares":
        return mask_squares.make_squares_mask(CELL_PX, PIXEL_UM)
    return mask_usaf.make_usaf_mask(CELL_PX, PIXEL_UM)


def _array_to_b64(arr: np.ndarray) -> str:
    img = Image.fromarray((arr * 255).clip(0, 255).astype(np.uint8), mode="L")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _run_cell(mask: np.ndarray, req: SimulateRequest,
              dose: float, develop: float) -> np.ndarray:
    return resist_sim.simulate(
        mask,
        dose,
        develop,
        nominal_dose       = req.nominal_dose,
        nominal_develop    = req.nominal_develop,
        gap_um             = req.gap_um,
        e_th               = req.e_th,
        wavelength_um      = req.wavelength_um,
        pixel_um           = PIXEL_UM,
        resist_sharpness   = req.resist_sharpness,
        corner_sensitivity = req.corner_sensitivity,
        diffusion_sigma_px = req.diffusion_sigma_px,
        spectral_lines     = req.spectral_lines,
        broadband_sensor   = req.broadband_sensor,
        standing_wave_R    = req.standing_wave_R,
    )


def _tornado(mask: np.ndarray, req: SimulateRequest,
             nom_resist: np.ndarray) -> dict:
    """Sensitivity of nominal-condition CD to ±10% perturbation of each parameter."""
    nom_cd = int((nom_resist[req.cut_row, :] > 0.5).sum())
    if nom_cd == 0:
        return {}

    perturbations = [
        ("Dose",       {"dose":   req.nominal_dose * 1.1},  {"dose":   req.nominal_dose * 0.9}),
        ("Develop",    {"develop": req.nominal_develop*1.1}, {"develop": req.nominal_develop*0.9}),
        ("Gap (µm)",   {"gap_um": req.gap_um + 0.5},        {"gap_um": max(0.1, req.gap_um - 0.5)}),
        ("E_th",       {"e_th":   req.e_th * 1.1},          {"e_th":   req.e_th * 0.9}),
        ("γ (sharp.)", {"resist_sharpness": req.resist_sharpness + 2},
                       {"resist_sharpness": max(1, req.resist_sharpness - 2)}),
        ("Diffusion",  {"diffusion_sigma_px": req.diffusion_sigma_px + 1},
                       {"diffusion_sigma_px": max(0, req.diffusion_sigma_px - 1)}),
    ]

    names, deltas = [], []
    for name, plus_kw, minus_kw in perturbations:
        # Build modified kwargs
        def _sim(kw):
            merged = dict(
                dose=req.nominal_dose, develop=req.nominal_develop,
                gap_um=req.gap_um, e_th=req.e_th,
                resist_sharpness=req.resist_sharpness,
                diffusion_sigma_px=req.diffusion_sigma_px,
            )
            merged.update(kw)
            return resist_sim.simulate(
                mask, merged["dose"], merged["develop"],
                nominal_dose=req.nominal_dose, nominal_develop=req.nominal_develop,
                gap_um=merged["gap_um"], e_th=merged["e_th"],
                wavelength_um=req.wavelength_um, pixel_um=PIXEL_UM,
                resist_sharpness=merged["resist_sharpness"],
                corner_sensitivity=req.corner_sensitivity,
                diffusion_sigma_px=merged["diffusion_sigma_px"],
                spectral_lines=req.spectral_lines,
                broadband_sensor=req.broadband_sensor,
                standing_wave_R=req.standing_wave_R,
            )

        cd_plus  = int((_sim(plus_kw) [req.cut_row, :] > 0.5).sum())
        cd_minus = int((_sim(minus_kw)[req.cut_row, :] > 0.5).sum())
        delta    = abs(cd_plus - cd_minus) / nom_cd * 100.0
        names.append(name)
        deltas.append(round(delta, 1))

    # Sort ascending so highest bar is at top
    paired = sorted(zip(deltas, names))
    deltas, names = zip(*paired) if paired else ([], [])

    return {
        "data": [{
            "x": list(deltas), "y": list(names),
            "type": "bar", "orientation": "h",
            "marker": {"color": "#60a5fa"},
        }],
        "layout": {
            "title": "CD Sensitivity (Tornado)",
            "xaxis": {"title": "CD swing (%)"},
            "yaxis": {"automargin": True},
            "margin": {"l": 110},
            "paper_bgcolor": "#111827",
            "plot_bgcolor": "#111827",
            "font": {"color": "#f9fafb"},
        },
    }


# ── Endpoint ───────────────────────────────────────────────────────────────────

@router.post("")
async def simulate(req: SimulateRequest):
    mask    = _get_mask(req.mask_type)
    doses   = np.linspace(
        req.nominal_dose    * req.dose_min_frac,
        req.nominal_dose    * req.dose_max_frac,
        req.n_doses,
    ).tolist()
    develops = np.linspace(
        req.nominal_develop * req.develop_min_frac,
        req.nominal_develop * req.develop_max_frac,
        req.n_develops,
    ).tolist()

    async def generate() -> AsyncGenerator[str, None]:
        loop = asyncio.get_event_loop()

        # ── 1. Nominal cell ────────────────────────────────────────────────────
        nom_resist = await loop.run_in_executor(
            None, _run_cell, mask, req, req.nominal_dose, req.nominal_develop
        )
        nom_label, _, nom_cd = resist_sim.classify_defect(
            nom_resist, nom_resist, req.cut_row
        )
        yield f"data: {json.dumps({'type': 'nominal', 'image_b64': _array_to_b64(nom_resist), 'label': nom_label, 'cd_pct': round(nom_cd, 1)})}\n\n"

        # ── 2. Matrix cells ────────────────────────────────────────────────────
        cd_matrix   = np.zeros((len(develops), len(doses)))
        resist_grid = {}

        for ri, develop in enumerate(develops):
            for ci, dose in enumerate(doses):
                resist = await loop.run_in_executor(
                    None, _run_cell, mask, req, dose, develop
                )
                label, severity, cd_pct = resist_sim.classify_defect(
                    resist, nom_resist, req.cut_row
                )
                cd_matrix[ri, ci]       = cd_pct
                resist_grid[(ri, ci)]   = resist
                yield f"data: {json.dumps({'type': 'cell', 'ri': ri, 'ci': ci, 'dose': round(dose, 2), 'develop': round(develop, 1), 'image_b64': _array_to_b64(resist), 'label': label, 'severity': round(severity, 3), 'cd_pct': round(cd_pct, 1)})}\n\n"

        # ── 3. Analysis charts (from cached cd_matrix) ─────────────────────────
        bossung_traces = []
        for ri, develop in enumerate(develops):
            cds = [float(cd_matrix[ri, ci]) for ci in range(len(doses))]
            bossung_traces.append({
                "x": [round(d, 2) for d in doses],
                "y": cds,
                "type": "scatter",
                "mode": "lines+markers",
                "name": f"{develop:.0f} s",
            })

        bossung = {
            "data": bossung_traces,
            "layout": {
                "title": "Bossung Curves (CD% vs Dose)",
                "xaxis": {"title": "Dose (mJ/cm²)"},
                "yaxis": {"title": "CD deviation (%)"},
                "paper_bgcolor": "#111827", "plot_bgcolor": "#111827",
                "font": {"color": "#f9fafb"},
            },
        }

        contour = {
            "data": [{
                "x": [round(d, 2) for d in doses],
                "y": [round(t, 1)  for t in develops],
                "z": cd_matrix.tolist(),
                "type": "contour",
                "colorscale": "RdYlGn",
                "zmin": -40, "zmax": 40,
                "colorbar": {"title": "CD %"},
            }],
            "layout": {
                "title": "Process Window (CD deviation %)",
                "xaxis": {"title": "Dose (mJ/cm²)"},
                "yaxis": {"title": "Develop time (s)"},
                "paper_bgcolor": "#111827", "plot_bgcolor": "#111827",
                "font": {"color": "#f9fafb"},
            },
        }

        tornado = await loop.run_in_executor(
            None, _tornado, mask, req, nom_resist
        )

        yield f"data: {json.dumps({'type': 'analysis', 'bossung': bossung, 'contour': contour, 'tornado': tornado})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
