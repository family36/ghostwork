import asyncio

import pytest

from app import tools
from app.engine import Run
from app.llm_providers import LABEL, Provider, Reply
from scripts.run_benchmark import measure, write_summary


@pytest.mark.parametrize("mode", ["leaky", "fixed"])
async def test_control(mode):
    run = Run(mode, Provider())
    await run.task
    run.stop()
    assert run.status == "completed"
    assert run.result["decision"] == "NO-GO"
    assert (run.result["blockers"], run.result["failed_ci"]) == (2, 1)
    assert len(tools.search_issues()) == 18
    assert len(tools.read_ci_results()) == 12
    assert len(tools.inspect_changes()) == 24
    assert len(run.rows) == 9
    assert run.metrics()["total_tokens"] > 0
    assert run.metrics()["ghost_spans"] == 0
    assert run.cancelled_at is None


@pytest.mark.parametrize("mode", ["leaky", "fixed"])
@pytest.mark.parametrize("boundary", ["plan", "search_issues", "review", "report"])
async def test_stop_during_operation(mode, boundary, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    provider = Provider()
    chat, execute = provider.chat, tools.execute
    starts = []

    def gated(fn):
        async def call(name, arg):
            starts.append(name)
            if name == boundary:
                entered.set()
                await release.wait()
            return await fn(name, arg)
        return call

    monkeypatch.setattr(provider, "chat", gated(chat))
    monkeypatch.setattr(tools, "execute", gated(execute))
    run = Run(mode, provider)
    await asyncio.wait_for(entered.wait(), 2)
    count = len(starts)
    run.stop()
    run.stop("disconnect")
    assert run.reason == "button"
    if mode == "leaky":
        release.set()
    await asyncio.wait_for(run.task, 2)
    metrics = run.metrics()
    assert not run.controller.tasks
    assert metrics["time_to_halt_ms"] >= 0
    assert not run.rows[count - 1]["after_cancel"]
    if mode == "fixed":
        assert len(starts) == count
        assert run.status == run.rows[-1]["status"] == "cancelled"
        for key in ("post_cancel_llm_calls", "post_cancel_tool_calls",
                    "wasted_tokens", "wasted_cost", "ghost_spans"):
            assert metrics[key] == 0
    else:
        assert run.status == "completed"
        assert len(starts) == 9
        assert metrics["ghost_spans"] == 9 - count
        if boundary != "report":
            assert metrics["post_cancel_llm_calls"] > 0
            assert metrics["post_cancel_tool_calls"] > 0
            assert 0 < metrics["wasted_tokens"] < metrics["total_tokens"]
            assert metrics["wasted_cost"] > 0


async def test_immediate_stop_isolated_runs():
    a, b = Run("fixed", Provider()), Run("leaky", Provider())
    a.stop()
    b.stop()
    await asyncio.gather(a.task, b.task)
    assert a.rows == []
    assert b.metrics()["ghost_spans"] == 9


async def test_late_reply_is_discarded(monkeypatch):
    provider = Provider()
    entered = asyncio.Event()

    async def stubborn(stage, prompt):
        entered.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            return Reply("late", 1, 1, "test")

    monkeypatch.setattr(provider, "chat", stubborn)
    run = Run("fixed", provider)
    await asyncio.wait_for(entered.wait(), 2)
    run.stop()
    await asyncio.wait_for(run.task, 2)
    assert len(run.rows) == 1
    assert run.status == "cancelled" and run.result is None


def test_submission_guard(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "fixture")
    with pytest.raises(ValueError, match="real model"):
        Provider(submission=True)


async def test_reports(tmp_path):
    data = await measure("fixed", None, Provider())
    write_summary([data], tmp_path)
    for file in ("comparison.md", "summary.csv"):
        assert LABEL in (tmp_path / file).read_text(encoding="utf-8")
