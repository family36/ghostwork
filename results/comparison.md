# Ghostwork comparison

openai / gpt-6.3-astra

Costs are estimates in USD. A dash indicates unavailable or inapplicable data.

| Scenario | Mode | Outcome | Duration ms | Post-stop LLM | Post-stop tools | Wasted tokens | Wasted USD | Halt ms |
|---|---|---|---:|---:|---:|---:|---:|---:|
| stop-1.5s | leaky | completed | 16573.79 | 2 | 6 | 2051 | 0.02156 | 15069.233 |
| stop-1.5s | fixed | cancelled | 1503.154 | 0 | 0 | 0 | 0.0 | 0.454 |
| stop-2.5s | leaky | completed | 13663.51 | 2 | 6 | 2058 | 0.021904 | 11163.179 |
| stop-2.5s | fixed | cancelled | 2515.631 | 0 | 0 | 0 | 0.0 | 0.413 |
| stop-3.5s | leaky | completed | 12718.768 | 2 | 4 | 2073 | 0.021928 | 9208.706 |
| stop-3.5s | fixed | cancelled | 3511.676 | 0 | 0 | 0 | 0.0 | 0.168 |
| complete | leaky | completed | 13457.508 | 0 | 0 | 0 | 0.0 | — |
| complete | fixed | completed | 13547.283 | 0 | 0 | 0 | 0.0 | — |
