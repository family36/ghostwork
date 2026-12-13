---
title: I Clicked Stop. My AI Agent Kept Spending Money.
published: false
tags: devchallenge, sentrychallenge
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

Imagine asking an agent if a release is safe to ship. Halfway through the investigation you learn the release has been postponed. You click **Stop**. The screen immediately says “Stopped.” Which part of the system actually stopped?

**Ghostwork** puts that question to a release-readiness agent built with FastAPI, `asyncio`, and React. It investigates **Project Northstar v2.4.0**, a synthetic release dataset with 18 open issues, 12 CI jobs, and 24 recent changes. The model plans the investigation, reviews risks mid-run, and writes the final release gate decision across six local tools (`search_issues`, `read_ci_results`, `inspect_changes`, `read_release_notes`, `check_dependencies`, `summarize_findings`). Two unresolved blockers (`NS-410`, `NS-411`) and one failed CI job (`migration-rollback`) make **`NO-GO`** the expected uninterrupted control result.

I deliberately gave the first version (`leaky` mode) a realistic async cancellation bug. The interactive demo and CLI benchmark let you toggle between `leaky` (Before) and `fixed` (After, cooperative cancellation) on the exact same workload.

I used **OpenAI `gpt-6.3-astra`** (Standard API tier, measured on December 13, 2026) for the recorded experiment.

## Demo

[TODO: INSERT PUBLIC DEMO VIDEO OR WORKING LINK]

Watch the left panel (**User-Facing UI**) when I press Stop—it immediately switches to “Stopped.” Then follow the red vertical stop line across the **Behind-the-Scenes Live Trace & Ghost Detector** on the right as the worker keeps executing tools and firing new `gpt-6.3-astra` calls.

## Code

https://github.com/family36/ghostwork

The core cancellation logic lives in `backend/app/engine.py` and the manual Sentry instrumentation lives in `backend/app/tracing.py`. The reproducible benchmark (`backend/scripts/run_benchmark.py --submission`) runs the exact same worker as the interactive UI and outputs raw run logs (`results/benchmark_runs.jsonl`) and tables (`results/summary.csv`).

## How I Traced My Agent with Sentry

Each investigation runs inside its own Sentry transaction (`op="ghostwork.run"`, `traces_sample_rate=1.0`, `send_default_pii=False`) so the HTTP request that spawns it can return immediately without severing the trace.

Inside the transaction, the Python SDK (`sentry-sdk 2.78.0`) opens a parent `gen_ai.invoke_agent` span for `ReleaseReadinessAgent` and links the session via `sentry_sdk.set_conversation_id(run.id)`. I disable automatic integrations (`default_integrations=False, auto_enabling_integrations=False`) and use manual AI span instrumentation so every model call is counted once without duplicate auto-instrumented spans:

- **`gen_ai.chat`**: records `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.response.id`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.total_tokens`, and `ghostwork.stage` (`plan` / `review` / `report`).
- **`gen_ai.execute_tool`**: records `gen_ai.tool.name` and `gen_ai.tool.type="function"`.
- **`ghostwork.cancel` (`User Clicked Stop`)**: attached directly as a child span of the running `gen_ai.invoke_agent` span from the Stop handler, creating a visible marker in the Sentry waterfall.
- **Ghostwork attribution**: every child span records `ghostwork.after_cancel` (`true` / `false`), `ghostwork.mode`, `ghostwork.scenario`, and `ghostwork.outcome`, and the parent span summarizes `ghostwork.post_cancel_llm_calls`, `ghostwork.post_cancel_tool_calls`, `ghostwork.wasted_tokens`, `ghostwork.wasted_cost`, and `ghostwork.time_to_halt_ms`.

## What the Traces Showed

In the uninterrupted control runs (`complete`), both modes reached the exact same **`NO-GO`** decision with nearly identical latency, token usage, and cost:
- **Leaky control** (trace `6960f74079cf405a88575d18b4535e79`): `13,457.5 ms`, `2,186` total tokens, estimated `$0.025552`.
- **Fixed control** (trace `619d5125437e451e9cc719fa6d0a4c47`): `13,547.3 ms`, `2,159` total tokens, estimated `$0.024920`.

When I triggered **Stop** mid-run across three stop timings (`1.5s`, `2.5s`, `3.5s`), Sentry immediately exposed the hidden spend. Across the three stopped `leaky` runs, **6,182 of 6,540 tokens (94.5%)** and **$0.065392 of $0.076352 (85.6%)** were spent **after** the server accepted Stop.

### Full Matched Comparison (`openai / gpt-6.3-astra`)

The table counts operations that **started after** the server accepted Stop:

| Scenario | Mode | Outcome | Duration (ms) | Post-stop LLM calls | Post-stop tools | Wasted tokens | Est. wasted USD | Time to halt (ms) | Sentry Trace ID |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| `stop-1.5s` | leaky | completed | 16,573.8 | 2 | 6 | 2,051 | $0.021560 | 15,069.2 | `2d3232ad5b9e4179948e18a6ab65516b` |
| `stop-1.5s` | fixed | cancelled | 1,503.2 | **0** | **0** | **0** | **$0.000000** | **0.45** | `7e311363ded44fda88690f26b0debe1e` |
| `stop-2.5s` | leaky | completed | 13,663.5 | 2 | 6 | 2,058 | $0.021904 | 11,163.2 | `05ef2dc2fcd64fddbc219ebc7d792f1e` |
| `stop-2.5s` | fixed | cancelled | 2,515.6 | **0** | **0** | **0** | **$0.000000** | **0.41** | `e1478aafcc4247039bb6310ad062c61b` |
| `stop-3.5s` | leaky | completed | 12,718.8 | 2 | 4 | 2,073 | $0.021928 | 9,208.7 | `d3d6558279ce4b59add7f49cf337e546` |
| `stop-3.5s` | fixed | cancelled | 3,511.7 | **0** | **0** | **0** | **$0.000000** | **0.17** | `798b5b2f55ba4aa6bf01f2110c49d7f7` |
| `complete` | leaky | completed | 13,457.5 | 0 | 0 | 0 | $0.000000 | — | `6960f74079cf405a88575d18b4535e79` |
| `complete` | fixed | completed | 13,547.3 | 0 | 0 | 0 | $0.000000 | — | `619d5125437e451e9cc719fa6d0a4c47` |

### Deep Dive on the `stop-3.5s` Pair

In `stop-3.5s` (`leaky`, trace `d3d6558279ce4b59add7f49cf337e546`), the initial `plan` call (`119` tokens) and `search_issues` had finished, and `read_ci_results` was already in flight when Stop arrived at `3,510.1 ms`. Even after `ghostwork.cancel` was recorded, the worker launched **`review` (`gpt-6.3-astra`, 800 input / 90 output tokens)** at `4,180.1 ms`, executed four more tools (`inspect_changes`, `read_release_notes`, `check_dependencies`, `summarize_findings`), and finally fired **`report` (`gpt-6.3-astra`, 1,106 input / 77 output tokens)**—running for another **9.21 seconds** and wasting **2,073 tokens (94.6% of total tokens)**.

In the matched `stop-3.5s` (`fixed`, trace `798b5b2f55ba4aa6bf01f2110c49d7f7`), `plan` had completed (`117` tokens, `$0.003560`) and `search_issues` was running when Stop arrived at `3,511.5 ms`. Cooperative cancellation terminated the active tool span in **`0.17 ms`**, leaving **0 post-stop model calls**, **0 post-stop tools**, and **$0.000000 post-stop waste**. (In `stop-1.5s` and `stop-2.5s`, the `fixed` worker cancelled the in-flight `plan` call itself before any tool began, halting in `0.45 ms` and `0.41 ms`.)

### Root Cause & Fix

- **Root cause**: Task ownership was severed. The start endpoint launched a detached `asyncio.create_task` worker, so aborting the browser fetch/SSE stream or marking the UI as “Stopped” left the background coroutine free to drain its remaining tool queue and invoke the final synthesis LLM calls.
- **Fix**: `CancellationController` attaches an `asyncio.Event`, active child-task registry, and generation counter to each run. Receiving Stop (or SSE client disconnect in `fixed` mode) invalidates the current generation and cancels the active awaited coroutine immediately. Guards before every tool and model call prevent new spans from starting, and a post-await check discards any late reply even if a downstream library suppresses cancellation.

## Traces and Screenshots

**Before (`stop-2.5s` or `stop-3.5s` leaky — Trace `05ef2dc2fcd64fddbc219ebc7d792f1e` / `d3d6558279ce4b59add7f49cf337e546`).** Expand `invoke_agent ReleaseReadinessAgent` to show `ghostwork.cancel — User Clicked Stop` followed by the post-stop `gen_ai.chat` and `gen_ai.execute_tool` ghost spans:

[TODO: INSERT REAL SENTRY SCREENSHOT — Before waterfall from trace `d3d6558279ce4b59add7f49cf337e546` or `05ef2dc2fcd64fddbc219ebc7d792f1e`]

**After (`stop-3.5s` fixed — Trace `798b5b2f55ba4aa6bf01f2110c49d7f7`).** Show `ghostwork.cancel`, the immediately cancelled `search_issues` span (`0.17 ms` halt), and the parent span’s `ghostwork.post_cancel_llm_calls = 0` / `ghostwork.wasted_tokens = 0` attributes:

[TODO: INSERT REAL SENTRY SCREENSHOT — After waterfall from trace `798b5b2f55ba4aa6bf01f2110c49d7f7`]

**AI Agents Usage & Token Breakdown.** Show Sentry’s span detail / AI Agents Insights confirming `gen_ai.request.model = gpt-6.3-astra`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, and all six `gen_ai.execute_tool` spans:

[TODO: INSERT REAL SENTRY SCREENSHOT — Sentry AI Agents Insights / span usage details]

## Bonus

A call that starts **before** Stop and crosses the stop line is not counted as ghostwork under this definition—only operations that **begin after** the server accepts Stop are counted as `wasted_tokens` / `wasted_cost`. This keeps the waste calculation conservative and honest, because cancelling a local async HTTP request cannot prove whether a remote provider stopped server-side token generation immediately.

Estimated USD costs are computed separately from real reported input and output tokens using OpenAI’s published Standard API rates for **`gpt-6.3-astra`** as of December 13, 2026 (`$8.00 / 1M` input tokens, `$40.00 / 1M` output tokens; source: OpenAI API Pricing documentation).

**AI disclosure:** I used OpenAI Codex (`gpt-6.3-astra`, medium reasoning effort) to assist with designing and implementing Ghostwork, writing automated tests, and drafting this article and demo script. I reviewed the code, ran the live `gpt-6.3-astra` benchmark against a real Sentry project (`ghostwork-lab/ghostwork`), and verified every reported trace ID, token count, and latency metric directly against the recorded benchmark artifacts and Sentry traces. All release data (`Project Northstar v2.4.0`) is synthetic.
