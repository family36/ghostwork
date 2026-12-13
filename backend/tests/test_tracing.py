import asyncio
from contextlib import nullcontext

import pytest

from app import tracing
from app.engine import Run
from app.llm_providers import Provider


class Recorder:
    def __init__(self):
        self.spans = []
        self.conversations = []

    def isolation_scope(self):
        return nullcontext()

    new_scope = isolation_scope

    def set_conversation_id(self, value):
        self.conversations.append(value)

    def start_span(self, op, **kwargs):
        span = Span(self, op)
        self.spans.append(span)
        return nullcontext(span)

    start_transaction = start_span


class Span:
    trace_id = "offline-test"

    def __init__(self, recorder, op):
        self.start_child = recorder.start_span
        self.op = op
        self.data = {}

    def set_data(self, key, value):
        self.data[key] = value

    def set_status(self, status):
        self.status = status


@pytest.mark.parametrize("mode", ["fixed", "leaky"])
async def test_trace_contract(monkeypatch, mode):
    recorder = Recorder()
    monkeypatch.setattr(tracing, "sdk", recorder)
    provider = Provider()
    entered, resume = asyncio.Event(), asyncio.Event()
    original = provider.chat

    async def pause(stage, prompt):
        entered.set()
        await resume.wait()
        return await original(stage, prompt)

    monkeypatch.setattr(provider, "chat", pause)
    run = Run(mode, provider)
    await asyncio.wait_for(entered.wait(), 2)
    run.stop()
    resume.set()
    await asyncio.wait_for(run.task, 2)
    assert recorder.conversations == [run.id]
    ops = [s.op for s in recorder.spans]
    assert ops.count("ghostwork.cancel") == 1
    assert ops.count("gen_ai.invoke_agent") == 1
    parent = recorder.spans[1].data
    assert parent["ghostwork.cancelled"] is True
    assert parent["ghostwork.post_cancel_llm_calls"] == (0 if mode == "fixed" else 2)
    assert all(s.data["ghostwork.mode"] == mode for s in recorder.spans)
    if mode == "fixed":
        assert recorder.spans[2].data["ghostwork.cancelled"]
        assert not any(s.data["ghostwork.after_cancel"] for s in recorder.spans)
    else:
        assert ops.count("gen_ai.chat") == 3
        assert ops.count("gen_ai.execute_tool") == 6
        assert sum(s.data["ghostwork.after_cancel"] for s in recorder.spans) == 8
        assert sum(s.data.get("gen_ai.usage.total_tokens", 0) for s in recorder.spans
                   if s.data["ghostwork.after_cancel"]) == run.metrics()["wasted_tokens"]
