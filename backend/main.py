"""FastAPI app. Run from repo root:

    uvicorn backend.main:app --port 8000

Docs at http://localhost:8000/docs. One worker only (single-owner state).
"""
from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from backend.schemas import (ApprovalModeRequest, DisruptionRequest, ExperimentRequest,
                             ModeRequest, ResetRequest, ScenarioRequest, StartRequest, StepRequest)
from backend.service import RESULTS_DIR, ServiceError, SimulationService

TICK_WALL_S = 0.1
service = SimulationService()


async def _ticker():
    while True:
        await asyncio.sleep(TICK_WALL_S)
        service.advance_wall(TICK_WALL_S)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_ticker())
    yield
    task.cancel()


app = FastAPI(title="FlowSync API", version="1.0",
              description="Simulation-first adaptive bus coordination. All data is SYNTHETIC.",
              lifespan=lifespan)
app.add_middleware(CORSMiddleware,
                   allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(ServiceError)
async def _service_error(_req: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail})


api = APIRouter(prefix="/api")


@api.get("/health")
def health():
    return {"status": "ok"}


@api.get("/routes")
def routes():
    return service.route_info()


@api.post("/simulation/reset")
def reset(req: ResetRequest | None = None):
    req = req or ResetRequest()
    return service.reset(**req.model_dump())


@api.post("/simulation/start")
def start(req: StartRequest | None = None):
    return service.start((req or StartRequest()).speed)


@api.post("/simulation/pause")
def pause():
    return service.pause()


@api.post("/simulation/step")
def step(req: StepRequest | None = None):
    return service.step((req or StepRequest()).ticks)


@api.post("/simulation/mode")
def mode(req: ModeRequest):
    return service.set_mode(req.mode)


@api.post("/simulation/approval_mode")
def approval_mode(req: ApprovalModeRequest):
    return service.set_approval_mode(req.approval_mode)


@api.post("/simulation/scenario")
def scenario(req: ScenarioRequest):
    c = service.cfg
    return service.reset(seed=c.seed, scenario=req.scenario, mode=service.loop.mode,
                         approval_mode=service.loop.approval_mode,
                         pause_on_recommendation=service.pause_on_recommendation)


@api.post("/simulation/disruption")
def disruption(req: DisruptionRequest):
    return service.disruption(**req.model_dump())


@api.get("/simulation/state")
def state():
    return service.state()


@api.get("/recommendations")
def recommendations():
    return service.recommendations()


@api.post("/recommendations/{rec_id}/approve")
def approve(rec_id: str):
    return service.approve(rec_id)


@api.post("/recommendations/{rec_id}/reject")
def reject(rec_id: str):
    return service.reject(rec_id)


@api.get("/passenger/eta")
def passenger_eta(stop_id: str = Query(..., pattern=r"^S\d{2}$")):
    return service.passenger_eta(stop_id)


@api.get("/results")
def results():
    return service.saved_results()


@api.get("/results/raw.csv")
def results_csv():
    p = RESULTS_DIR / "raw_results.csv"
    if not p.exists():
        raise ServiceError(404, "no saved results")
    return FileResponse(p, media_type="text/csv", filename="flowsync_raw_results.csv")


@api.post("/experiments/run")
def run_experiments(req: ExperimentRequest):
    return service.start_experiment(req.scenarios, req.seeds)


@api.get("/experiments/{job_id}")
def experiment(job_id: str):
    return service.experiment(job_id)


app.include_router(api)
