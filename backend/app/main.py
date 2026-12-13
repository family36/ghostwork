import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import tracing
from .engine import Run
from .llm_providers import LABEL, Provider

runs: dict[str, Run] = {}


@asynccontextmanager
async def lifespan(app):
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    tracing.configure()
    app.state.provider = Provider()
    try:
        yield
    finally:
        for run in runs.values():
            if not run.task.done():
                run.task.cancel()
        await asyncio.gather(*(run.task for run in runs.values()), return_exceptions=True)
        runs.clear()
        if tracing.sdk:
            tracing.sdk.flush(timeout=5)


app = FastAPI(title="Ghostwork", lifespan=lifespan)


class Start(BaseModel):
    mode: Literal["leaky", "fixed"]


def lookup(run_id):
    if run_id not in runs:
        raise HTTPException(404, "Unknown investigation")
    return runs[run_id]


@app.get("/api/config")
async def config():
    provider = app.state.provider
    return {"source": LABEL if provider.simulated else provider.name,
            "model": provider.model, "tracing": tracing.sdk is not None}


@app.post("/api/runs", status_code=201)
async def start(body: Start):
    if len(runs) >= 100:
        oldest = next((key for key, run in runs.items() if run.task.done()), None)
        if oldest is None:
            raise HTTPException(429, "Too many active investigations")
        del runs[oldest]
    run = Run(body.mode, app.state.provider)
    runs[run.id] = run
    return run.snapshot()


@app.get("/api/runs/{run_id}")
async def snapshot(run_id: str):
    return lookup(run_id).snapshot()


@app.post("/api/runs/{run_id}/stop")
async def stop(run_id: str):
    run = lookup(run_id)
    run.stop()
    return run.snapshot()


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, request: Request):
    run = lookup(run_id)

    async def stream():
        try:
            while not await request.is_disconnected():
                data = run.snapshot()
                yield f"data: {json.dumps(data)}\n\n"
                if data["status"] != "running":
                    return
                await asyncio.sleep(0.1)
        finally:
            run.stop("disconnect")

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
