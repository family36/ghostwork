# 👻 Ghostwork

**I Clicked Stop. My AI Agent Kept Spending Money.**

Ghostwork puts the user's status and the worker's timeline on the same screen. Stop a release investigation while it runs, watch the rest of the queue, then replay with cooperative cancellation. A Sentry trace and a local benchmark record the same operation boundaries.

## Run locally

Use Python 3.12+ and Node.js 22 LTS or newer. From the repository root in PowerShell, in a networked environment, run

```powershell
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

In another terminal run

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open the URL printed by Vite, usually http://localhost:5173. Vite proxies /api to port 8000. On macOS or Linux use `cp`, `.venv/bin/python` and `npm`. The root .env is read on startup. Existing environment variables take precedence.

1. Select **Leaky (Before)** and start the investigation. Press **STOP AGENT** during search_issues. The left panel freezes while the worker keeps draining its queue.
2. Let the worker finish. Hover over bars for latency and token counts. The red line marks server receipt of Stop. Red bars indicate work started afterward.
3. Select **Fixed (After)** and repeat during the same tool. Compare the latest run in each mode. Reloading clears the browser comparison.
4. Let each mode finish without stopping. The gate should return **NO-GO** because Northstar has two blockers and one failed CI job.

This is a local, single-process demo. Keep the API on loopback. It has no authentication or spend limit. Runs are in memory, with a maximum of 100 retained. Use one Uvicorn worker and one SSE viewer per run. A viewer disconnect requests cancellation, even if another viewer is still connected.

## Providers and prices

Choose one `LLM_PROVIDER` in .env and restart the backend.

| Provider | Configuration |
| --- | --- |
| simulated | Default offline fixture. **SIMULATED_NON_SUBMISSION**. Uses one synthetic token per four bytes rounded up and illustrative rates of $1 input and $4 output per million. |
| openai | Set OPENAI_API_KEY and optionally OPENAI_MODEL (default gpt-5.4-mini). |
| gemini | Set GEMINI_API_KEY and GEMINI_MODEL to an available Google model. Uses google-genai. |
| ollama | Start a local OpenAI-compatible server, load the model specified by OLLAMA_MODEL and set OLLAMA_BASE_URL including /v1. |

Set INPUT_USD_PER_MILLION and OUTPUT_USD_PER_MILLION to the rates for the selected model. Without both, real-model costs are unknown and displayed as a dash. Set both to 0 only if zero marginal API charges are appropriate. Estimates use reported input and output tokens at flat rates, ignoring discounts, caching tiers and infrastructure. Use TOOL_DELAY_SECONDS and SIMULATED_DELAY_SECONDS to tune playback.

## Sentry and submission

Create a Sentry project, copy its client DSN into SENTRY_DSN, set SENTRY_RELEASE and restart. A blank DSN keeps all instrumentation local. Never put keys in frontend variables. Use a separate project for simulation if needed.

The Python SDK 2.x configuration in [tracing.py](backend/app/tracing.py) samples every experiment, disables default PII and automatic integrations, and emits manual spans only. This prevents duplicate OpenAI instrumentation. The agent runs in an isolated transaction so the start request can finish immediately. When supported the SDK receives the conversation ID. Spans also carry the run ID as gen_ai.conversation.id. No prompts or generated text are explicitly attached to spans.

Find **Release readiness** in Sentry Traces using the trace ID shown in the UI or JSONL after completion. Expand **invoke_agent ReleaseReadinessAgent**. Inspect gen_ai.chat model and usage attributes, gen_ai.execute_tool names, and the ghostwork.cancel marker. Compare ghostwork.after_cancel, ghostwork.mode and ghostwork.scenario. The parent records stop receipt, outcome and totals. Check the AI Agents views and the waterfall against the local spans. A trace ID alone does not confirm ingestion.

For contest evidence set SUBMISSION_MODE=true and run the benchmark with --submission. Either guard requires a non-simulated provider, a DSN and both prices. Verify successful ingestion and authentic provider usage manually. Replace the placeholders in [SUBMISSION_DEVTO.md](SUBMISSION_DEVTO.md) using only real runs. See [the recording guide](DEMO_SCRIPT_120S.md).

## Verification and benchmarks

From the root after dependency setup run

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe backend/scripts/run_benchmark.py
# Separate real-provider evidence, after configuring credentials and prices
.\.venv\Scripts\python.exe backend/scripts/run_benchmark.py --submission --output results/real
```

The default command overwrites results/benchmark_runs.jsonl, results/summary.csv and results/comparison.md. It exercises both modes at 1.5, 2.5 and 3.5 seconds and without a stop. Each JSON line contains operation timings in milliseconds, run metadata, provider, rates, trace ID, metrics and final result. Check status and stop_ms before interpreting a row. A late timer may miss a fast run. A failed or missed scenario exits nonzero. Real runs can incur charges even when cancelled.

## What counts as ghostwork?

The model plans the investigation, assesses the first two tool results, and writes a report using all findings. A fixed queue of six tools reads [Northstar](backend/data/northstar_v24.json). The deterministic gate in summarize_findings owns the verdict. This keeps tool order and policy constant across providers.

- **Leaky** records a stop without notifying the detached worker. **Fixed** sets an asyncio event, invalidates the generation and cancels the registered operation task, including an awaited SDK request. Guards check queue boundaries, scheduled starts and returned results.
- Each operation samples cancellation state immediately before invocation on the same event loop. Post-stop counts include newly started operations. Wasted tokens and estimated cost include their returned usage only. An already running call may finish or be billed remotely even if its local task is cancelled. Unreported usage is unknown.
- Time to halt is the monotonic interval from server-side stop acceptance to local worker exit. It excludes client network latency. An uninterrupted run has no halt time.
- POST /api/runs accepts `{"mode":"fixed"}` or `{"mode":"leaky"}`. GET /api/runs/{id} reads a snapshot. GET /api/runs/{id}/events streams snapshots. POST /api/runs/{id}/stop is idempotent. GET /api/config exposes only provider, model and tracing availability.
