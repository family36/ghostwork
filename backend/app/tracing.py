"""One independent transaction per investigation. Only manual AI spans."""
import os
from contextlib import contextmanager

sdk = None
AGENT = "ReleaseReadinessAgent"


def configure():
    global sdk
    sdk = None
    if os.getenv("SENTRY_DSN"):
        import sentry_sdk

        # Disable auto integrations (including OpenAI & GenAI) before importing clients.
        sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0,
                        send_default_pii=False, default_integrations=False,
                        auto_enabling_integrations=False,
                        release=os.getenv("SENTRY_RELEASE") or "ghostwork@1.0.0")
        sdk = sentry_sdk


def attributes(span, **values):
    if span is not None:
        for key, value in values.items():
            if value is not None:
                span.set_data(key, value)


def common(run, after=False):
    return {"ghostwork.mode": run.mode, "ghostwork.scenario": run.scenario,
            "gen_ai.agent.name": AGENT,
            "ghostwork.after_cancel": after, "ghostwork.run_id": run.id,
            "ghostwork.source": run.source, "gen_ai.conversation.id": run.id}


@contextmanager
def investigation(run):
    if not sdk:
        yield
        return
    with sdk.isolation_scope(), sdk.new_scope():
        conversation = getattr(sdk, "set_conversation_id", None)
        if callable(conversation):
            conversation(run.id)
        with sdk.start_transaction(op="ghostwork.run", name="Release readiness") as tx:
            run.trace_id = tx.trace_id
            attributes(tx, **common(run))
            with sdk.start_span(op="gen_ai.invoke_agent",
                                description=f"invoke_agent {AGENT}") as parent:
                run.parent = parent
                attributes(parent, **common(run), **{
                    "gen_ai.operation.name": "invoke_agent",
                    "gen_ai.provider.name": run.provider.name,
                    "gen_ai.request.model": run.provider.model})
                if run.cancelled_at is not None:
                    mark_stop(run)
                try:
                    yield
                finally:
                    metrics = run.metrics()
                    attributes(parent, **{"ghostwork." + k: v for k, v in metrics.items()},
                               **{"ghostwork.cancelled": run.cancelled_at is not None,
                                  "ghostwork.outcome": run.status,
                                  "ghostwork.cancelled_at": run.cancelled_at})
                    if run.status in ("cancelled", "failed"):
                        parent.set_status("cancelled" if run.status == "cancelled" else "internal_error")
                    run.parent = None


def mark_stop(run):
    # The HTTP stop handler has a different context from the background task.
    if run.parent is not None:
        with run.parent.start_child(op="ghostwork.cancel", description="User Clicked Stop") as marker:
            attributes(marker, **common(run), **{"ghostwork.cancelled_at": run.cancelled_at,
                                                 "ghostwork.reason": run.reason})


@contextmanager
def operation(run, row):
    if not sdk:
        yield None
        return
    chat = row["kind"] == "llm"
    op = "chat" if chat else "execute_tool"
    name = run.provider.model if chat else row["name"]
    with sdk.start_span(op="gen_ai." + op, description=f"{op} {name}") as span:
        data = {"gen_ai.provider.name": run.provider.name, "gen_ai.request.model": name,
                "ghostwork.stage": row["name"]} if chat else {
                    "gen_ai.tool.name": name, "gen_ai.tool.type": "function"}
        attributes(span, **common(run, row["after_cancel"]), **data,
                   **{"gen_ai.operation.name": op})
        try:
            yield span
        finally:
            attributes(span, **{"ghostwork.cancelled": row["status"] == "cancelled",
                                "ghostwork.outcome": row["status"]})
            if row["status"] == "cancelled":
                span.set_status("cancelled")


def usage(span, reply):
    attributes(span, **{"gen_ai.response.model": reply.model,
                        "gen_ai.response.id": reply.response_id or None,
                        "gen_ai.usage.input_tokens": reply.inputs,
                        "gen_ai.usage.output_tokens": reply.outputs,
                        "gen_ai.usage.total_tokens": reply.inputs + reply.outputs})
