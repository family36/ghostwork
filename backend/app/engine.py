import asyncio
import json
import time
import uuid
from datetime import datetime, timezone

from . import tools, tracing
from .llm_providers import LABEL, number


class CancellationController:
    def __init__(self):
        self.event = asyncio.Event()
        self.generation = 0
        self.tasks = set()

    def guard(self, generation):
        if self.event.is_set() or generation != self.generation:
            raise asyncio.CancelledError

    async def dispatch(self, operation):
        generation = self.generation
        self.guard(generation)

        async def guarded():
            self.guard(generation)  # scheduled, but possibly not started yet
            result = await operation()
            self.guard(generation)  # reject late SDK results
            return result

        task = asyncio.create_task(guarded())
        self.tasks.add(task)
        try:
            result = await task
            self.guard(generation)
            return result
        finally:
            self.tasks.discard(task)

    def cancel(self):
        self.event.set()
        self.generation += 1
        for task in self.tasks:
            task.cancel()


class Run:
    def __init__(self, mode, provider, scenario="interactive", tool_delay=None):
        if mode not in ("leaky", "fixed"):
            raise ValueError("Unknown mode")
        self.mode, self.provider, self.scenario = mode, provider, scenario
        self.source = LABEL if provider.simulated else provider.name
        self.tool_delay = number("TOOL_DELAY_SECONDS", 0.75) if tool_delay is None else tool_delay
        self.id = uuid.uuid4().hex
        self.controller = CancellationController()
        self.generation = self.controller.generation
        self.rows = []
        self.status = "running"
        self.started = time.monotonic()
        self.cancelled_at = self.stop_ms = self.end_ms = self.reason = None
        self.result = self.error = self.trace_id = self.parent = None
        self.task = asyncio.create_task(self._run())

    def elapsed(self):
        return round((time.monotonic() - self.started) * 1000, 3)

    def stop(self, reason="button"):
        if self.status != "running" or self.cancelled_at is not None:
            return
        self.stop_ms = self.elapsed()
        self.cancelled_at = datetime.now(timezone.utc).isoformat()
        self.reason = reason
        if self.mode == "fixed":
            self.controller.cancel()
        tracing.mark_stop(self)

    def metrics(self):
        ghosts = [r for r in self.rows if r["after_cancel"]]

        def totals(rows):
            inputs = sum(r.get("input_tokens", 0) for r in rows)
            outputs = sum(r.get("output_tokens", 0) for r in rows)
            cost = None
            if self.provider.rates:
                a, b = self.provider.rates
                cost = round((inputs * a + outputs * b) / 1e6, 10)
            return inputs + outputs, cost

        total, cost = totals(self.rows)
        wasted, lost = totals(ghosts)
        return dict(post_cancel_llm_calls=sum(r["kind"] == "llm" for r in ghosts),
                    post_cancel_tool_calls=sum(r["kind"] == "tool" for r in ghosts),
                    ghost_spans=len(ghosts), wasted_tokens=wasted, wasted_cost=lost,
                    total_tokens=total, total_cost=cost,
                    time_to_halt_ms=round(self.end_ms - self.stop_ms, 3)
                    if self.end_ms is not None and self.stop_ms is not None else None)

    def snapshot(self):
        return dict(id=self.id, mode=self.mode, scenario=self.scenario, source=self.source,
                    model=self.provider.model, rates=self.provider.rates, trace_id=self.trace_id,
                    status=self.status, error=self.error, cancelled_at=self.cancelled_at,
                    stop_ms=self.stop_ms, reason=self.reason, result=self.result,
                    elapsed_ms=self.end_ms if self.end_ms is not None else self.elapsed(),
                    spans=[dict(r) for r in self.rows], metrics=self.metrics())

    async def _step(self, name, prompt=None):
        async def invoke():
            row = dict(kind="llm" if prompt else "tool", name=name,
                       start_ms=self.elapsed(), end_ms=None, status="running",
                       after_cancel=self.cancelled_at is not None)
            self.rows.append(row)
            with tracing.operation(self, row) as span:
                try:
                    if prompt:
                        reply = await self.provider.chat(name, prompt)
                        tracing.usage(span, reply)
                        row.update(input_tokens=reply.inputs, output_tokens=reply.outputs)
                        value = reply.text
                    else:
                        value = await tools.execute(name, self.tool_delay)
                    self.controller.guard(self.generation)
                    row["status"] = "completed"
                    return value
                except asyncio.CancelledError:
                    row["status"] = "cancelled"
                    raise
                except Exception:
                    row["status"] = "failed"
                    raise
                finally:
                    row["end_ms"] = self.elapsed()

        return await self.controller.dispatch(invoke)

    async def _investigate(self):
        evidence = {"project": tools.DATA["project"]}
        queue = asyncio.Queue()
        for name in tools.TOOLS:
            queue.put_nowait(name)

        async def drain(count):
            for _ in range(count):
                self.controller.guard(self.generation)
                name = queue.get_nowait()
                evidence[name] = await self._step(name)

        async def ask(stage, instruction):
            prompt = f"{instruction} Use at most 50 words. Evidence: {json.dumps(evidence)}"
            evidence[stage] = await self._step(stage, prompt)

        await ask("plan", "Plan a release readiness investigation.")
        await drain(2)
        await ask("review", "Identify release risks from the issues and CI results.")
        await drain(queue.qsize())
        await ask("report", "Explain the summarize_findings decision and next steps.")
        # A deterministic release gate owns the decision, even if a model disagrees.
        return {**evidence["summarize_findings"], "report": evidence["report"]}

    async def _run(self):
        try:
            with tracing.investigation(self):
                try:
                    self.result = await self._investigate()
                    self.status = "completed"
                except asyncio.CancelledError:
                    self.status = "cancelled"
                except Exception as exc:
                    self.status, self.error = "failed", type(exc).__name__
                finally:
                    self.end_ms = self.elapsed()
        except Exception as exc:
            self.end_ms = self.elapsed()
            self.status, self.error = "failed", type(exc).__name__
