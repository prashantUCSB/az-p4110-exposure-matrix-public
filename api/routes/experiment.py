"""
POST /experiment/suggest  →  protocol rows
POST /experiment/fit      →  fitted params + diagnosis

All state is passed in the request body — the engine is recreated per call,
so no server-side session is required.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from experiment_engine import ExperimentEngine, GOALS, FIT_METHODS

router = APIRouter()


class SuggestRequest(BaseModel):
    sim_params: dict
    goal: str


class Measurement(BaseModel):
    row_idx: int
    cd_nm:   float


class FitRequest(BaseModel):
    sim_params:   dict
    goal:         str
    measurements: list[Measurement]
    method:       str


@router.get("/goals")
def list_goals():
    return {"goals": GOALS}


@router.get("/fit-methods")
def list_fit_methods():
    return {"methods": FIT_METHODS}


@router.post("/suggest")
def suggest(req: SuggestRequest):
    if req.goal not in GOALS:
        raise HTTPException(400, f"Unknown goal. Valid: {GOALS}")
    engine = ExperimentEngine()
    engine.set_sim_params(req.sim_params)
    protocol = engine.suggest_protocol(req.goal)
    return {"protocol": [r.as_dict() for r in protocol]}


@router.post("/fit")
def fit(req: FitRequest):
    if req.goal not in GOALS:
        raise HTTPException(400, f"Unknown goal. Valid: {GOALS}")
    if req.method not in FIT_METHODS:
        raise HTTPException(400, f"Unknown method. Valid: {FIT_METHODS}")

    engine = ExperimentEngine()
    engine.set_sim_params(req.sim_params)
    engine.suggest_protocol(req.goal)   # populates protocol rows

    for m in req.measurements:
        engine.set_measurement(m.row_idx, m.cd_nm)

    result    = engine.fit(req.method)
    diagnosis = engine.diagnose()
    return {"result": result, "diagnosis": diagnosis}
