# Ghostwork recording guide

Target length is 110 seconds. Use a real provider with SUBMISSION_MODE=true. Run the submission benchmark first, check that Sentry received both traces, and pre-open the matched pair. Choose a stop during an early tool. If provider latency varies, trim idle footage and label the cut. Keep the actual timing labels visible.

| Time | Screen | Narration |
| --- | --- | --- |
| 0–12 s | Show the two panels and select Leaky. | “I asked an agent whether we could ship Northstar. Then the release was postponed. If I click Stop, when does the spending stop?” |
| 12–28 s | Start and stop during search_issues. Point to Stopped and the red line. | “The left panel is what the user sees. The right panel follows the independent worker. This line marks the instant the backend accepted my request.” |
| 28–43 s | Follow the later bars and hover over a completed ghost chat. | “Watch the queue. Every red bar started after Stop. This model call returned usage. A call already running at the line is excluded from the waste estimate.” |
| 43–60 s | Open the leaky Sentry waterfall and expand the first post-stop chat. | “Here is the agent transaction. The stop marker belongs to the same parent as the tools and model calls. The detached task kept its queue because cancellation never reached it.” |
| 60–77 s | Switch to Fixed, start and stop at the same tool. | “The fix sets a shared event, invalidates pending work and cancels the active await. Every tool and model boundary checks that the run is still valid.” |
| 77–92 s | Show the fixed Sentry parent and its final child. | “Look at the outcome of the interrupted operation. Now inspect the counters on the parent. We can check whether any new work began after cancellation.” |
| 92–110 s | Show the matched comparison and normal control. | “For this stop time, the before and after counts were [read verified values]. That represents [read measured tokens and estimated cost]. Both normal runs should still catch the blockers and failed CI. Stopping locally cannot guarantee a provider refund.” |

## Capture checklist

- [ ] Sentry AI Agents overview with real model identity and time range.
- [ ] Leaky waterfall with agent, stop marker, later tool and chat, plus trace ID.
- [ ] Post-stop chat details showing model, usage, duration and ghostwork.after_cancel.
- [ ] Fixed waterfall at the matched scenario with the interrupted span and parent counters.
- [ ] Conversations view if available, or run ID and trace ID linking the JSONL record.
- [ ] Uninterrupted control, final decision and paired benchmark rows.
- [ ] Redact credentials and unrelated project data. Confirm no simulated run appears in submission evidence.
