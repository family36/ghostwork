import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.engine import Run
from app.llm_providers import Provider
from app.main import app, events, runs


def test_api(monkeypatch):
    monkeypatch.setenv("SIMULATED_DELAY_SECONDS", "5")
    with TestClient(app) as client:
        assert client.post("/api/runs", json={"mode": "invalid"}).status_code == 422
        assert client.get("/api/runs/missing").status_code == 404
        response = client.post("/api/runs", json={"mode": "fixed"})
        assert response.status_code == 201
        path = "/api/runs/" + response.json()["id"]
        stopped = client.post(path + "/stop").json()
        assert stopped["cancelled_at"]
        assert client.post(path + "/stop").json()["cancelled_at"] == stopped["cancelled_at"]
        lines = client.get(path + "/events").text.strip().splitlines()
        final = json.loads(lines[-1].removeprefix("data: "))
        assert final["status"] == "cancelled"
        assert client.get(path).json()["metrics"]["ghost_spans"] == 0


@pytest.mark.parametrize("mode", ["leaky", "fixed"])
async def test_disconnect(mode):
    class Request:
        async def is_disconnected(self):
            return False

    run = Run(mode, Provider())
    runs[run.id] = run
    try:
        stream = (await events(run.id, Request())).body_iterator
        await anext(stream)
        await stream.aclose()
        await asyncio.wait_for(run.task, 2)
        assert run.reason == "disconnect"
        assert run.metrics()["ghost_spans"] == (9 if mode == "leaky" else 0)
    finally:
        runs.pop(run.id)
