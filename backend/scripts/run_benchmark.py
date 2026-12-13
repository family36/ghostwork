"""Run from any directory. The offline path also works without dependencies."""
import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app import tracing
from app.engine import Run
from app.llm_providers import Provider


async def measure(mode, delay, provider, tool_delay=None):
    scenario = "complete" if delay is None else f"stop-{delay:g}s"
    run = Run(mode, provider, scenario, tool_delay)
    timer = None
    if delay is not None:
        timer = asyncio.get_running_loop().call_later(delay, run.stop, "benchmark")
    try:
        await run.task
    finally:
        if timer:
            timer.cancel()
    return run.snapshot()


def write_summary(records, directory):
    rows = [{**{k: r[k] for k in ("source", "model", "scenario", "mode", "status",
                                  "stop_ms", "elapsed_ms", "trace_id")}, **r["metrics"]}
            for r in records]
    with (directory / "summary.csv").open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# Ghostwork comparison", "", f"{rows[0]['source']} / {rows[0]['model']}", "",
             "Costs are estimates in USD. A dash indicates unavailable or inapplicable data.", "",
             "| Scenario | Mode | Outcome | Duration ms | Post-stop LLM | Post-stop tools | "
             "Wasted tokens | Wasted USD | Halt ms |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for row in rows:
        keys = ("scenario", "mode", "status", "elapsed_ms", "post_cancel_llm_calls",
                "post_cancel_tool_calls", "wasted_tokens", "wasted_cost", "time_to_halt_ms")
        lines.append("| " + " | ".join(str(row[k]) if row[k] is not None else "—"
                                      for k in keys) + " |")
    (directory / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


async def benchmark(args):
    provider = Provider(submission=args.submission)
    tracing.configure()
    args.output.mkdir(exist_ok=True, parents=True)
    records = []
    valid = True
    with (args.output / "benchmark_runs.jsonl").open("w", encoding="utf-8") as out:
        for delay in (1.5, 2.5, 3.5, None):
            for mode in ("leaky", "fixed"):
                record = await measure(mode, delay, provider)
                records.append(record)
                out.write(json.dumps(record) + "\n")
                out.flush()
                print(record["source"], record["scenario"], mode, record["status"],
                      record["error"] or "", record["metrics"])
                if delay is None:
                    valid &= (record["result"] or {}).get("decision") == "NO-GO"
                elif mode == "fixed":
                    valid &= record["status"] == "cancelled" and not record["metrics"]["ghost_spans"]
                else:
                    valid &= record["status"] == "completed" and record["stop_ms"] is not None
    write_summary(records, args.output)
    if tracing.sdk:
        tracing.sdk.flush(timeout=10)
    if not valid:
        raise SystemExit("Incomplete or invalid experiment. Inspect benchmark_runs.jsonl.")


if __name__ == "__main__":
    if (ROOT / ".env").exists():
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    asyncio.run(benchmark(parser.parse_args()))
