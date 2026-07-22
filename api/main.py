import sys
import os

# Repo root must be on sys.path so resist_sim, experiment_engine, etc. are importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.config import CORS_ORIGINS
from api.routes import simulate, experiment, report, masks

app = FastAPI(title="ProcessWindowSim API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(simulate.router,   prefix="/simulate",   tags=["simulate"])
app.include_router(experiment.router, prefix="/experiment", tags=["experiment"])
app.include_router(report.router,     prefix="/report",     tags=["report"])
app.include_router(masks.router,      prefix="/masks",      tags=["masks"])


@app.get("/health")
def health():
    return {"status": "ok", "version": "2.0.0"}
