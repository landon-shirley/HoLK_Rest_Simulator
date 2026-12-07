# Brunik's Lighthouse policy design (D40, D41)

Status: design approved by Landon 2026-11-23. v0, v1 and v2 built 2026-11-24 on Landon's go-ahead (D62, D64, D65).

## Source

Brunik's Lighthouse is adapted from the agents in an earlier private prototype (the "Brunik" app). Those agents run on hard-coded sample values; their logic is kept where it fits the simulator and adjusted where it does not.

| Source agent | Source logic | In the simulator |
| --- | --- | --- |
| Forecasting | (7-day moving average + 3-day trend + 0.1 × exponential smoothing, α = 0.3) × seasonality bump (1.12 if yesterday beat the day before, else 1.05); confidence = 1 − variance / 1000, clamped to 0.5–0.95 | Kept: moving average and exponential smoothing. Replaced: the 7-day window, the trend and the seasonality bump work by weekday, because a plain 7-day window mixes in closed Sundays and the weekly swing reads as momentum. Added: stockout-aware demand (below). |
| Inventory | Reorder point = daily usage × lead time + 2 days of safety stock; order = reorder point − stock | Kept: reorder point and order-up-to. Adjusted: uses each vendor's delivery days and lead time, and each ingredient's shelf life. Replaced: 2 days of safety stock (which wastes most of a 3-day perishable) by safety stock scaled to forecast uncertainty. Keeps the D18 perishable cap and D23 storage capacity. |
| Governance | Rejects a forecast with confidence below 0.70; approves the rest | Guardrail: where an ingredient's forecast confidence is below 0.70, Brunik's Lighthouse uses the baseline's order for that ingredient. |
| Operations Director | Runs the agents; health score; human approval below 50 | Runs the agents in order each day and logs a reason for every order line. No health score or human approval in a simulation run. |
| Anomaly | Flags agent runs slower than 2 × the average | Repurposed in v1 to vendor late-delivery detection (not in v0). |
| Scheduling | Staffing | Out of scope: labor is Phase 2 (D1). |

## Versions (D41, D62)

- **v0: stockout-aware demand only.** When the 86'd log shows an item sold out partway through a daypart, estimate its uncensored demand for that daypart from its sales before the stockout and the share of the daypart's guests served by then. Example: 30 sold before it ran out at guest 120 of about 200 counts as about 50. The forecast uses the uncensored figures, so it does not drift down after stockouts.
- **v1: v0 plus lead-time variance buffering.** The anomaly agent tracks each vendor's late deliveries from observed order history and adds safety stock ahead of that vendor's deliveries, sized to absorb delays it cannot prevent (D17 left this for agents).

Each version is measured paired against the one before it with the M6 runner: v0 vs. baseline isolates stockout-aware demand; v1 vs. v0 isolates lead-time variance buffering.

D62 (Landon 2026-11-24): every version adds exactly one edge. v0 keeps the baseline's ordering and pull rules and its D19 projection floor, and only replaces the sales history it forecasts from with uncensored demand. The other parts of the table above (weekday forecast blend with smoothing, uncertainty-scaled safety stock with the 0.70 governance fallback, dropping the D19 floor) are later versions, one edge each, in an order Landon sets. v0 counts a daypart's guests as entrees sold, since the observation has no cover counts, and scales only when at least 10% of the daypart had been served (min_observed_share).

## Rules

- Brunik's Lighthouse reads only the observation every policy receives; isolation tests apply as for the baseline.
- It also decides frozen-chicken thaw pulls (PullLine, D47). Until it has its own pull logic it uses the baseline's pull rule, so v0 and v1 differences stay limited to their named edges.
- Tuning uses development seeds 1000–1999 only (D5); benchmark seeds are never used before the freeze.
- Detectability (D39) is re-run with Brunik's Lighthouse v0 before Benchmark v1 is frozen.
- Settings live in config under a `lighthouse` section, overridable per policy instance (as D21 does for the baseline).
- It plugs into the M6 runner as `simulator.lighthouse:LighthousePolicy(config, settings_overrides=..., name=...)`.

## Built versions (D62-D65)

| Version | Edge over the previous version | Development seeds 1001-1030, against the previous version |
| --- | --- | --- |
| v0 | Stockout-aware demand (D62) | +$6,512 per seed against the baseline, 30/30 |
| v1 | No D19 floor for chicken (D64; dropping it everywhere lost $73,727, D63) | +$2,134, 27/30 |
| v2 | Lead-time variance buffering, late rates learned from its own orders (D65) | +$50,954, 30/30 |

v2 against the baseline: +$59,599 per seed (95% CI [$56,184, $63,014]). Still open from D40: the weekday forecast blend with smoothing, and uncertainty-scaled safety stock with the 0.70 confidence fallback.

## H1 (D67)

Lighthouse v2 passed H1 on Benchmark30_v1 (seeds 9001-9030, tag benchmark-v1): +$57,576 adjusted profit per seed over the baseline, 95% CI [$54,604, $60,548], 30/30 seeds; accepted by Landon 2026-11-24. See reports/benchmark_v1_h1.md.
