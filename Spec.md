# Brunik's Lighthouse Simulator — Phase 1 Spec

Nov 3, 2026 · @Landon

## Status

Phase 1A is complete: Benchmark v1 is frozen (D66), the A/A test passed on Benchmark30\_v1, and H1 passed and was accepted by Landon on 2026-11-24 (D67). Benchmark v2 (A Night on the Moors) is frozen (D83); its A/A passed and H1 passed and was accepted by Landon on 2026-12-03 (D84). This doc is the single source of truth: if anything here conflicts with earlier conversations or prompts, this doc wins.

- **Owner:** Landon. Only Landon changes the decision log or approves milestones.
- **How changes happen:** proposed changes are raised as comments on this doc, decided by Landon, then recorded in the decision log and change history.
- **Benchmark version:** Benchmark v2, frozen 2026-12-01 (D83) at the main commit tagged benchmark-v2. Benchmark30_v2 = seeds 9031-9060. Benchmark v1 (frozen 2026-11-24, D66; Benchmark30_v1 = seeds 9001-9030) is kept for the record.

## Project roles

Landon decides, Claude specs and reviews, Copilot builds. Whoever builds something never approves it.

| Role | Who | Authority | Responsibilities | Limits |
| --- | --- | --- | --- | --- |
| Owner and domain authority | Landon | Final say on scope, design, spec changes, milestone acceptance, benchmark freeze, and H1 results | Calibrates operational realism; resolves disagreements; maintains the decision log | None |
| Architect and independent reviewer | Claude | Recommends only | Maintains this spec and the testing strategy; reviews each milestone against the spec; audits fairness (leaks, world independence, seeds, evaluator) | Never approves; never treats its own review as final |
| Implementer | Copilot | Implementation details within the spec | Writes code, tests, schema, and run scripts in small increments; flags spec problems with a proposed fix | Never changes the spec, decisions, criteria, seeds, or baseline; never declares a milestone complete |

**Workflow:** spec (Claude) → build (Copilot) → review (Claude) → decision (Landon). Any proposed change to the decision log or specification goes to Landon before implementation.

**When the spec is silent,** Copilot chooses the simplest option, documents it as an assumption, and lists it in the milestone report.

**Milestone report** (Copilot delivers at the end of every milestone, then stops):

1. What was built
2. Files created or changed
3. Tests written and their results
4. Deviations from the spec, with reasons
5. Assumptions made where the spec was silent
6. Open questions for Landon

## Decision log

Thirteen decisions are frozen for Phase 1; changing any of them requires Landon. All were decided by Landon on 2026-11-03.

| ID | Decision |
| --- | --- |
| D1 | Phase 1 scope is inventory only. Labor and scheduling are deferred to Phase 2. |
| D2 | Business valuations and penalties live in the evaluator, not the simulator. The simulator records world facts only. |
| D3 | Customer demand has no memory. Stockouts do not affect future demand. |
| D4 | H1: The Brunik's Lighthouse inventory policy produces higher mean adjusted profit than the baseline par-level inventory policy across 30 paired seeds. |
| D5 | A fixed benchmark set (Benchmark30\_v1, 30 seeds) is used only for formal evaluation. A separate development seed set is used for building and tuning. Policies are never tuned on benchmark seeds. |
| D6 | H1 passes only if (a) the lower bound of the 95% confidence interval of per-seed paired differences (Brunik's Lighthouse − baseline) is above zero, and (b) the mean improvement is at least 0.5% of mean baseline revenue over the scored period. |
| D7 | H1 is tested on the Phase 1A world: 10 menu items, 20 ingredients. Scaling to about 40 items and 60 ingredients is Phase 1B. |
| D8 | After the 365-day policy period, every policy hands off to the baseline for 30 settlement days (days 366–395). Scoring covers all 395 days. Leftover inventory is valued at cost (shelf-stable) or cost × remaining shelf-life fraction (perishable). |
| D9 | Once H1 testing begins, H1, success criteria, seed sets, evaluator formulas, and baseline logic freeze as Benchmark v1. Any permitted change creates a new version, every policy reruns, and results cite the version. |
| D10 | An A/A test (baseline vs. baseline on benchmark seeds) must pass before H1 runs: mean difference near zero, CI spanning zero. It also checks whether 30 seeds can detect a 0.5% improvement. |
| D11 | Bug (code ≠ spec): fix, version, rerun all. Result (a policy underperforms): stands, no changes. Spec revision (spec is wrong): only with Landon's approval, as a new version decided without regard to which policy benefits, all rerun. |
| D12 | The baseline represents competent contemporary restaurant practice, not the best possible policy. Landon calibrates it on development seeds before the freeze; after that it does not change. |
| D13 | Documented assumptions: stationary world (no evolving preferences, competitors, or vendor learning); vendor performance has no memory; no vendor capacity limits; labor does not constrain sales. |

| ID | Decision |
| --- | --- |
| D14 | Days are keyed by day\_number (1–395). Calendar dates are derived from a configurable start\_date and stored in world\_daily; day of week, seasonality, and holidays use the derived date. start\_date 2027-01-01 is a development placeholder. |
| D15 | Development seeds come only from 1000–1999. The range 9000–9999 is reserved for Benchmark30\_v1, which stays undefined until calibration. |
| D16 | Vendor failures are modeled as short shipments, late deliveries, or both, at per-vendor rates, with an optional hotshot recovery for short shipments. Replaces the delay-only model. World generation pre-draws each vendor's short, late, fill-fraction, and hotshot outcomes per day. |
| D17 | 2026-11-21: Baseline intentionally does not cover vendor late-delivery risk; this is left for agents to detect and handle. |
| D18 | 2026-11-21: An order for a perishable ingredient is capped at what it can sell before its own last usable day. This is a baseline bug fix under D12: a competent manager does not order 8 days of an ingredient that keeps 3. Shelf-stable ingredients are not capped. |
| D19 | 2026-11-21: Expected usage for each open day = max(trailing 4-week same-weekday average usage, cover projection). The cover projection is the existing cold-start calculation: expected covers × menu mix × recipes, using config base covers, day-of-week factors, monthly seasonality and average weather. Reason: a trailing average of stockout-censored sales reaches zero and stays there; a competent manager does not let the projection fall below what the covers say (D12). Note: the projection uses the world's mean-demand parameters, so policies can beat the baseline only on deviations from the mean (weather, events, vendor failures), not on average demand. |
| D20 | 2026-11-21: M4 scoring rules. A1. Ingredient purchases = cost of what was actually delivered (deliveries table: regular plus hotshot), at unit_cost. Short-shipped quantity is not charged. Orders not delivered by day 395 are not charged and not valued. Opening inventory is not a purchase. A2. Starting inventory value = cost of the opening inventory at unit_cost, from the opening_inventory table. A3. Ending inventory value after service on day 395 uses each lot's remaining quantity: shelf-stable lots at remaining qty × unit_cost; perishable lots at remaining qty × unit_cost × (last_usable_day - 395) / shelf_life_days, floored at 0. Example: salmon received day 395 (last usable 397, shelf life 3) is worth 2/3 of cost; a lot whose last usable day is 395 is worth 0. A4. Adjusted profit = revenue - ingredient purchases + (ending inventory value - starting inventory value), over days 1-395. No penalties for waste, stockouts or lost sales (D2; penalties are Phase 2). Lost sales $ is a supporting metric only. A5. The paired confidence interval is a two-sided 95% paired t-interval with t values from scipy.stats.t.ppf (scipy is a pinned dependency); t values are never hard-coded. A6. Lost sales $ = the menu price of original_item for each substitutions row whose outcome is a lost sale (left, lost_sale, unavailable_substitute, no_entree). When a guest leaves, each starter or dessert they had ordered is recorded as its own "left" row, so its price is counted once through that row. |
| D21 | 2026-11-21: The settlement baseline always uses the default config baseline settings. Test policies set their own parameters on the policy instance, never by changing the run config. |
| D22 | 2026-11-21: For shelf-stable ingredients, usable supply is all on-hand stock plus all open orders arriving inside the coverage window, with no sell-through limit, because it never expires. Perishables keep the day-by-day sell-through count (D1) and the order cap (D18). |
| D23 | 2026-11-21: Every ingredient has a storage capacity. Superseded: ~~no policy may order past it at order time.~~ Capacity is checked when each regular or hotshot delivery arrives, after expired lots are removed: accept min(delivered quantity, max(0, capacity - quantity on hand)); refuse any excess at the door, without charging for it, and record the refused quantity and reason. The baseline projects on-hand quantity at the expected arrival day from current lots, open orders, forecast sales, and expiry, then limits its order to capacity minus that projected quantity, never below zero. Capacity = storage_days × average daily use. Shelf-stable ingredients use dry storage (14 days); all other ingredients use the walk-in cooler (7 days). Both capacities are placeholders for Landon to calibrate. Special events such as catering may raise capacity for their dates in M5; the event must also include its own demand. Catering is deferred out of M5 (D32). |
| D24 | 2026-11-22: The baseline represents a typical competent manager (D12) using a 10% general safety buffer and a 5% protein safety buffer. Protein ingredients are tuna, calamari, salmon, tenderloin, short rib, and chicken. Both buffers are configurable; settings overrides affect the policy instance only. The Saturday seafood buffer remains unchanged. |
| D25 | 2026-11-23: Claude Code implements M5a; review independence noted. Claude both builds and reviews this milestone, so the usual builder/reviewer separation does not hold for M5a. Landon asked for an extra review pass, and Landon's acceptance remains the independent check. The roles table is unchanged for other milestones. |
| D26 | 2026-11-23: An announced event appears in the observation calendar (today plus the next 14 days) with its event_id, description, days and impacts, including their size. Hidden events never appear in any observation. |
| D27 | 2026-11-23: An event's lead_time_days change is in calendar days, the same unit as the vendor lead time; the delivery then moves to the vendor's next delivery day. A Saturday seafood order with +1 day still lands Monday, because Sunday has no delivery. |
| D28 | 2026-11-23: A run on a world with events records scenario "events-<digest>" on simulation_runs, matching the world_id suffix; a run with no events records "base". |
| D29 | 2026-11-23: Realized event impact is split. M5b records world-level realized impact per event: the change inside its window against the same seed with no events (covers, late and short deliveries). Run-level impact (sales, waste, adjusted profit per policy) is measured in M6 with the paired multi-seed runner. Supersedes "realized impact is deferred to a later phase" in Event injection. |
| D30 | 2026-11-23: Holiday events (M5b). Valentine's Day: dinner sales +35%; when it falls on a closed Sunday (as in 2027), the restaurant opens for dinner only, with expected dinner covers = the average expected dinner covers of the 6 Saturdays before it, × 1.35. Vendors do not deliver on Sundays, so its extra stock arrives Saturday. New Year's Eve: lunch sales -50%, closed for dinner. ~~Mother's Day (second Sunday in May): a special lunch-only opening on a normally closed Sunday, about $3,000 in food sales (about 83 lunch covers at the $36 average lunch check).~~ Superseded by D36: closed on Mother's Day. Sales changes are applied as covers changes. Holiday events are announced (visible 14 days ahead, like football) and are part of every default world. |
| D31 | 2026-11-23: Catering (M5b) is cooked in bulk pans: ingredient use per person is 25% less than the same dishes served à la carte. |
| D32 | 2026-11-23: Catering is deferred out of M5 (proposed for Phase 1B) because it needs new mechanics: its own demand outside the guest model, bulk recipes (D31), its own revenue, and a linked capacity increase (D23). D31 is kept for when catering is built. M5b covers holiday events (D30) and world-level realized impact (D29). |
| D33 | 2026-11-23: Baseline change under D12, made before the benchmark freeze: the baseline plans for announced events. Its cover projection applies announced cover changes and daypart openings the same way world generation does, using config-mean covers for a weekday-average value (the 6-Saturday Valentine's rule). On those days the trailing average is scaled by the announced change, or ignored on a normally closed day. It never plans a delivery on a day an announced event closes or stops deliveries, so stock for an opened Sunday arrives Saturday. Football calendar adjustment stays off (open question in the M3 design). |
| D34 | 2026-11-23: New Year's Eve dinner is closed and there are no vendor deliveries that day; lunch runs at -50% (D30). |
| D35 | 2026-11-23: The restaurant is closed on New Year's Day (2028-01-01, a settlement day), with no service and no deliveries. |
| D36 | 2026-11-23: The restaurant stays closed on Mother's Day, like any other Sunday. Supersedes the Mother's Day lunch opening in D30: opening special days is often a struggle and is not worth it here. |
| D37 | 2026-11-23: Claude Code implements M6. M5b was also built by Claude Code under the same arrangement, without a separate approval at the time; recorded here. Review independence noted as in D25: Landon's acceptance remains the independent check. |
| D38 | 2026-11-23: The M6 A/A run on development seeds uses 30 seeds, 1001-1030, matching the size of Benchmark30\_v1. |
| D39 | 2026-11-23: The simulator is deterministic, so baseline vs. baseline gives exactly zero difference on every seed. The A/A test therefore requires every paired difference to be exactly zero (pairing and determinism check). Detectability (D10) is estimated from a nearby variant instead: the baseline against itself with the general safety buffer ~~at 12% instead of 10%~~ two points above the baseline's (32% against 30% since D58), using the spread of those paired differences to estimate the smallest improvement 30 seeds can detect. |
| D40 | 2026-11-23: The Brunik's Lighthouse policy is adapted from the agents in landon-shirley/Multi-Agent-Operations-Platform, as set out in docs/lighthouse_design.md: weekday-aware forecasting (moving average and smoothing kept; the 7-day trend and the 1.12/1.05 seasonality bump replaced), order-up-to ordering with safety stock scaled to forecast uncertainty (replacing 2 days of safety stock), a governance guardrail that falls back to the baseline's order when forecast confidence is below 0.70, and a director that logs a reason per order line. Brunik's Lighthouse sees only the observation and is tuned on development seeds only. |
| D41 | 2026-11-23: Brunik's Lighthouse v0 adds one edge over the baseline: stockout-aware (uncensored) demand. v1 adds vendor late-delivery hedging. Each version is measured paired against the previous one, so each edge's value is isolated. |
| D42 | 2026-11-23: For now the policy under test and the project are named Brunik's Lighthouse; the earlier name is removed from the repository. |
| D43 | 2026-11-23: Baseline fix under D12, made before the benchmark freeze. The Saturday seafood buffer is a share of Saturday's expected seafood usage, added to the order that arrives in time for Saturday service (normally Friday's); a Saturday order lands Monday (D27) and carries none. The sell-through cap (sellable before expiry × (1 + safety buffer)) also allows the Saturday amount, so the buffer is not cut away. Before this fix the buffer applied to Saturday's own order and the cap always removed it, so it had no effect on any order (calibration sweep, development seeds 1001-1030). |
| D44 | 2026-11-23: Baseline calibration from the development sweep (seeds 1001-1030): trailing window 3 weeks (was 4); protein safety buffer stays 5%; football calendar adjustment stays off. The general safety buffer is not set yet: profit rose at every step up to 16%, so a second sweep tests 16-30% (after D43 and the 3-week window) before Landon chooses. |
| D45 | 2026-11-23: World change: the meat and dry goods vendor is replaced by one that delivers Monday, Wednesday and Friday (was Monday and Thursday). A late Thursday delivery slipped to Monday and left 3-day chicken out Thursday to Saturday, which Landon judged unacceptable in practice. Lead time, short and late rates and no hotshot recovery are unchanged pending Landon's review. Round-1 and round-2 calibration sweeps describe the old schedule. |
| D46 | 2026-11-23: World change: meat and dry goods deliveries arrive in the afternoon, after lunch and before dinner (the hotshot slot); seafood and produce still arrive in the morning. An afternoon delivery is not in the morning observation's stock (it is still an open order due today) and cannot serve that day's lunch. A Friday delivery serves Friday dinner, Saturday and Monday lunch. A late afternoon delivery is found to be late that afternoon. |
| D47 | 2026-11-23: World change: chicken arrives frozen and goes into a freezer of 7 storage days of chicken use; frozen chicken does not expire. Chicken only: beef comes vacuum-sealed and stays fresh; seafood stays fresh on purpose so one area stays hard. Each day the policy decides how much frozen chicken to pull (a pull line next to its orders). Pulled chicken thaws in the walk-in for 48 hours, so it is usable from 2 days after the pull, and ~~keeps 4 days counted from the pull (it takes 24 hours just to reach 32F): a Saturday pull serves Monday and Tuesday~~ (superseded by D51: usable 3 days once thawed, 5 days from the pull). Thawing and thawed chicken do not use freezer space. Pulls cannot exceed the frozen stock. Scoring (A3): frozen lots are valued at full cost like shelf-stable stock; thawing and thawed lots use the life counted from the pull (5 days, D51). Baseline pull rule: pull the expected use of the days the pull will serve, plus the protein buffer, less thawed or thawing chicken that will still serve those days, so slow prior shifts mean a smaller pull. Baseline chicken order: order up to the expected use through the day before the delivery after next plus the 2 thaw days, plus the protein buffer, crediting frozen, thawing and thawed stock and open orders in full, limited by freezer room when the order lands. |
| D48 | 2026-11-23: Orders come in before opening day. Each ingredient opens with enough average use to last until the first delivery a day-1 order can bring (counting that day when the vendor delivers in the afternoon): at least starting_inventory_days (2), and no more than its shelf life. Chicken opens with 2 days thawed and ready plus a full freezer (7 days). For the default world (day 1 a Friday) meat-vendor items open with 3 days (Friday, Saturday, Monday lunch); seafood and produce keep 2 days. |
| D49 | 2026-11-23: World calibration. Tenderloin and short rib keep 7 days (vacuum-sealed; the average of opened and unopened; was 5). The meat and dry goods vendor is late 7% of the time (was 25%). |
| D50 | 2026-11-23: Baseline change under D12, amending D17: the baseline keeps ~~one day of average chicken use~~ (superseded by D51: 2 cases) in the freezer as backup against a late delivery, added to its chicken order target. It still does not otherwise cover vendor late-delivery risk. |
| D51 | 2026-11-23: Thawed chicken is usable for 3 days once thawed: pulled day d, usable days d+2 to d+4 (shelf_life_days 5 counted from the pull; was 4). The baseline's frozen backup is 2 cases (was 1 day of use, D50); case size is a 40 lb placeholder pending Landon (set to 40 lb by D52). The baseline's chicken order covers expected use through the last day its pulls before the delivery after next can serve. |
| D52 | 2026-11-23: Chicken case size is 40 lb (Landon), so the baseline's 2-case frozen backup is 80 lb. The baseline keeps the D19 forecast floor for chicken as is, although it overstates chicken use about 19% and about 16% of pulled chicken expires on development seed 1001; the gap is left for agents to show. |
| D53 | 2026-11-23: World change. A dish is 86'd only when an ingredient other than a garnish or side is short. Garnishes (herbs, arugula, lemons; confirmed by Landon 2026-11-24): the dish sells without them, using whatever is on hand. Sides (potatoes): when short, the side is swapped ~~for a rice side (arborio 0.15 lb, butter 0.02 lb per plate; placeholder)~~ (superseded by D60: for a side borrowed from other dishes) when that is on hand; otherwise the dish is 86'd. Full menu price either way. Each changed plate is logged in plate_changes. Reason: before D53, $268k of seed 1001's $457k lost dish sales had only a garnish or side short. |
| D54 | 2026-11-23: Baseline change under D12. Long-life ingredients (shelf-stable, or shelf life of at least 14 days: potatoes, lemons, eggs, parmesan, butter, arborio, chocolate, sugar) are ordered to cover at least 7 days, not just until the delivery after next; still limited by storage room on arrival (D23). Settings long_life_cover_days 7 and long_life_min_shelf_days 14. Reason: potatoes (21-day life, $1/lb) were short on $161k of lost sales on seed 1001 with a 2-day window from the daily produce vendor. |
| D55 | 2026-11-23: Fix so the code matches D20 A6: a guest who leaves after a lost entree (any entree, not only the salmon "leave" outcome) gets a "left" row for each starter and dessert they had ordered. Lost sales $ only; revenue and adjusted profit are unchanged. About $35k a year on seed 1001 had been missing from lost sales $. |
| D56 | 2026-11-23: General safety buffer set to 30% (was 10%, D24), from the round-5 development sweep (seeds 1001-1030, after D53 and D54): +$12,376 per seed against 10%, better on 30/30 seeds. Profit still rises slowly past 30% (+$19,088 at 50%) because overstock costs only waste (no carrying cost, D20 A4); Landon chose 30% as a plausible manager's buffer, leaving about $7k per seed to 50%. Protein buffer stays 5%. |
| D57 | 2026-11-24: Saturday seafood buffer stays 10% (Landon), from the round-5 sweep: 0% lost money on 30/30 seeds and 5% on 26/30. |
| D58 | 2026-11-24: Detectability (D39) compares the baseline with the baseline at 32% general safety buffer (two points above the 30% of D56; was 12% against 10%). |
| D59 | 2026-11-24: World change. Base staples with a long shelf life (butter, arborio, sugar; chocolate added by D61; produce excluded; salt, pepper and oil are not modeled) are easy to hold and to get more of, so their outages are cut by about 90%. When a staple drops below the most one plate can use during a daypart, a pre-drawn world draw per day, daypart and staple (one stream per staple, staple_recovery_<ingredient>, rate 0.90) decides whether the kitchen gets more right away: one day of average use at unit cost, recorded in staple_top_ups and counted in ingredient purchases (amends D20 A1). At most one top-up per staple per daypart; without one the staple stays out for the rest of the daypart. |
| D60 | 2026-11-24: World change, replacing D53's rice side. When a side (potatoes) is short, the guest is offered sides borrowed from other dishes until those run out: a risotto side (arborio 0.1 lb, mushrooms 0.1 lb, parmesan 0.03 lb, butter 0.03 lb, cream 0.025 qt) or sauteed mushrooms (mushrooms 0.15 lb, butter 0.02 lb); portions confirmed by Landon (D61). Guests split evenly among the options on hand, by a pre-drawn number per guest (side_pick_u, its own stream). With no option on hand the dish is 86'd. |
| D61 | 2026-11-24: Chocolate (shelf-stable) is a staple under D59; eggs and parmesan are not. Borrowed-side portions in D60 confirmed. |
| D62 | 2026-11-24: Resolves a conflict between D40 and D41: each Brunik's Lighthouse version adds one edge and is measured paired against the version before it. v0 = the baseline plus stockout-aware demand only: a sold-out item's daypart sales are scaled to sold / share of the daypart's guests served when it ran out (guests counted as entrees sold, since the observation has no cover counts; scaled only when at least 10% had been served, setting min_observed_share). The baseline's ordering and pull rules, D19 projection floor included, then run unchanged on that history. The other D40 parts (weekday forecast blend with smoothing, safety stock scaled to forecast uncertainty with the 0.70 confidence fallback, dropping the D19 floor) and v1's lateness hedging become later versions, one edge each. Code: simulator/lighthouse.py, config section lighthouse. |
| D63 | 2026-11-24: Brunik's Lighthouse v1 = v0 without the D19 projection floor (Landon). Where the 86'd log shows an item ran out with too little of the daypart served to scale from, that item-daypart uses its config projection instead. Result on development seeds 1001-1030: v1 - v0 = -$73,727 per seed (95% CI [-$75,459, -$71,996], 0/30 seeds better); v1 - baseline = -$67,216. Config lighthouse.version is 1; v0 stays available as version 0. Superseded by D64. |
| D64 | 2026-11-24: Brunik's Lighthouse v1 redefined (Landon, replacing D63): v0 without the D19 projection floor for chicken only (setting no_floor_ingredients); every other ingredient keeps the floor, since the projection uses the world's mean demand and three weeks of sales cannot beat it. For items that use chicken, a stockout with too little of the daypart served to scale from uses the item's config projection. Development seeds 1001-1030: v1 - v0 = +$2,134 per seed (95% CI [$1,478, $2,790], 27/30 better). Correction to D52: on seed 1001 removing the floor cuts chicken waste only from $19.4k to $16.0k, so the floor is a minor cause of chicken waste. |
| D65 | 2026-11-24: Brunik's Lighthouse v2 = v1 plus vendor late-delivery hedging (D41's v1 edge, from the D40 anomaly agent). Lighthouse scores each delivery day it ordered for as late or on time from its own orders and their late status in open orders, and estimates each vendor's late rate with a prior (late_prior_rate 0.10 over late_prior_deliveries 10; placeholders). Each fresh order adds that rate x the expected use of the days the next order would serve (only days the new stock is still usable), to the order target and to the sell-through cap. Frozen chicken, shelf-stable and long-life (D54) ingredients get no hedge. The baseline gets a hook that adds nothing (D17 unchanged; baseline results identical). Development seeds 1001-1030: v2 - v1 = +$50,954 per seed (95% CI [$47,609, $54,298], 30/30 better); v2 - baseline = +$59,599 (95% CI [$56,184, $63,014]), above the D6 threshold of $18,627 on development seeds (not an H1 result). Control on seed 1001 with all late rates set to 0: v2 - v1 = +$10,100 (about a fifth of the gain, mostly from the prior before deliveries are seen). Config lighthouse.version is 2. |
| D66 | 2026-11-24: Benchmark v1 frozen (Landon) at the main commit tagged benchmark-v1. Benchmark30_v1 = seeds 9001-9030 (a fixed contiguous block, chosen without looking at outcomes), in config benchmark_v1; runs on them record benchmark_version v1, and no other benchmark seed can be run. Frozen under D9: H1, success criteria, seed sets, evaluator formulas, baseline logic and the world model. Remaining placeholders are accepted as the Benchmark v1 values: no shrink, no spoilage variation, dry storage 14 storage days, walk-in 7, no vendor minimum orders, football schedule and weather parameters as configured. Baseline calibration is closed, including Saturday sell-through (D57). Brunik's Lighthouse is not part of the benchmark and is developed on development seeds only. Next: A/A on Benchmark30_v1 (D10), then H1. |
| D67 | 2026-11-24: H1 accepted (Landon). On Benchmark30\_v1 at tag benchmark-v1, Brunik's Lighthouse v2 earned +$57,576 adjusted profit per seed over the baseline (95% CI [$54,604, $60,548], 30/30 seeds; threshold $18,690), meeting D6 (a) and (b). Caveats recorded with the result: about $51k of the gain is the lateness hedge (D65), a risk the baseline leaves out by design (D17); the forecasting edges are small (v0 +$6.5k, v1 +$2.1k on development seeds) because the D19 floor uses the world's mean demand; and on one development seed the hedge still added about $10k with no lateness, mostly from its prior. Any later change to the benchmark makes Benchmark v2 and every policy reruns (D9). |
| D68 | 2026-11-24: The Phase 1B menu is the menu of A Night on the Moors, a fictional ~40-item restaurant menu written for this project, plus the 10 Phase 1A dishes. Missing recipe detail is proposed by Claude and approved by Landon. Other Phase 1B scope (docs/phase1b_plan.md) is still open. Amended 2026-11-27 (Landon): v2 is Moors-only; the Phase 1A dishes stay in Benchmark v1 unchanged. |
| D69 | 2026-11-25: Ingredient costs can come from a cost source instead of the unit_cost values in config (simulator/costs.py; config key cost_source, type config by default or price_list). The first price list is a market-rate price list (config/costs/market_rate_2026-11.csv): price per unit = pack price / pack quantity, converted to the sim's unit (burrata 0.5 lb per 8 oz ball) and divided by yield for trim loss (salmon 0.60 from whole fish, tenderloin 0.75 untrimmed; Claude's estimates, accepted by Landon). A vendor feed can replace the price list by writing the same CSV. The default stays the Phase 1A costs so Benchmark v1 (D66) is unchanged; using market-rate costs by default is part of Benchmark v2. On development seeds 1001-1010 market-rate costs raise adjusted profit by about $297k per seed for both policies, food cost from 30.8% to 23.1%, and Lighthouse v2 - baseline from +$59,887 to +$61,463; quantities and decisions are identical (reports/cost_source_comparison.md). Note (D75): with salmon re-estimated at $8.00/lb the market-rate food cost is now 29.3% (was 29.1%). |
| D70 | 2026-11-25: Price check on the market-rate costs (D69). Estimates corrected: chocolate $10.45/lb, prep-trim yields (tuna 0.85, heirloom tomatoes, arugula and mushrooms 0.90, herbs 0.60, potatoes 0.85) and tenderloin yield 0.75 to 0.65 (center-cut filets only). Whole chicken priced as fresh air-chilled, $3.75/lb (Landon; was $1.99 frozen commodity; the sim still stores it frozen per D47). A cost source may set per_entree_allowance, a flat $ per entree sold for what recipes leave out (oil, salt, stock, wine, sauce, bread; the Q factor), counted as food used and bought on the day of the sale; $1.00 with the market-rate costs (Landon). Default 0, so Benchmark v1 is unchanged. On development seeds 1001-1010 sheet costs now give food cost 29.1% (was 23.1%) vs Phase 1A 30.8%, and Lighthouse v2 - baseline +$61,587; quantities and decisions identical (reports/cost_source_comparison.md). Note (D75): with salmon re-estimated at $8.00/lb the market-rate food cost is now 29.3% (was 29.1%). |
| D71 | Applies from Benchmark v2; v1 unchanged. Count only successful substitutions in the substitution-rate numerator. Seed 1001 reference: current rate 0.1609; corrected rate 0.0387 (3,827 successful substitutions of 98,827 covers). |
| D72 | Applies from Benchmark v2; v1 unchanged. Tighten policy_days validation and align the world.py and inventory.py defaults so explicit and implicit defaults match. |
| D73 | Applies from Benchmark v2; v1 unchanged. Compute the opening-inventory average over all 395 simulated days, not only policy days. |
| D74 | Applies from Benchmark v2; v1 unchanged. D66 wording correction only: Benchmark v1 has no shrink, no spoilage variation, and no vendor minimum orders. This clarification does not change any v1 rule or result. |
| D75 | 2026-11-27: Real-restaurant material removed for public release: the source menu, product sheet, bar menu and vendor references. The project's fictional restaurant is A Night on the Moors. Cost source is a synthetic market-rate price list; salmon re-estimated at $8.00/lb (Landon). |
| D76 | 2026-11-27: **Vendor failure types for Benchmark v2 (lateness is weather).** Vendor failures are outside conditions the agent can't control. Both arms get the same frozen rates from outside sources. Rates are never tuned to the world or credited to an agent.<br>**Same-day late:** The truck arrives after lunch, same day. Planned rate about 5% of deliveries (outside estimate; no measured national data exists; plausible range 2-8%). Meat (afternoon truck) must arrive by 6 PM to be processed for dinner, otherwise it is a next-day miss.<br>**Next-day miss:** Today's "late" (truck moves to the vendor's next delivery day) is renamed next-day miss and also covers vendor out-of-stock. Planned rate 1% of deliveries (outside estimate, plausible range 0.3-2%; no public data separates whole-day misses from same-day late; no specialty seafood/produce data). Robustness sweep 0.3-2%. Current world rates (seafood/produce 10%, meat 7%) are about 10x harsher than the outside estimate. Benchmark v1 stays frozen as is; write-ups must note v1's weather was harsher than reality. Keep a 7-10% stress run so v1 and v2 can be compared like for like.<br>**Short shipments / mis-pulls:** Outside net unfilled rate ~1.5-2% (fill-rate SLAs 97-99%) is consistent with current config, so short shipments are unchanged. Item-level mis-pulls with ~90% same-day fix are a possible later refinement, based on operator experience (Landon); no public data.<br>**Cutoff:** Orders placed after cutoff are a restaurant error, not weather, and are not a world rate. Any "never misses cutoff" claim needs its own baseline arm and pre-registration.<br>**Sources (unverified links pending check):** [Sysco 97% on-time claim](https://www.sysco.com/become-a-customer); [MA GRO38 fill-rate SLA](https://www.statewidecontractuserguide.mass.gov/CUG/Guide/GRO38/E); [WA DES fill-rate SLA](https://apps.des.wa.gov/contracting/05315s.docx); [PFG 99.5% fill claim, Virginia Tech contract VTF-2986-2026](https://www.procurement.vt.edu/content/dam/procurement_vt_edu/contracts/documents/VTF-2986-2026.pdf); [Berger & Ludwig mis-pick study](https://core.ac.uk/download/149233460.pdf).<br>**Status:** Planned for the Benchmark v2 freeze (D9). Benchmark v1 is unchanged. Exploratory work on dev seeds only. |
| D77 | 2026-11-27: **Benchmark v2 H1 pre-registration.** Primary comparison: Lighthouse v2 policy (current policy) vs baseline, as in Benchmark v1. D65 describes the Lighthouse v2 policy as "v1 plus vendor late-delivery hedging"; the baseline does not hedge vendor lateness (D17). Agent-only and par+agent override arms are future work; each needs its own pre-registration once implemented and cannot be added to the v2 H1 result.<br>**Seeds:** Under D9, Benchmark v2 uses 30 paired seeds 9031-9060; D15 and D66 remain unchanged and apply to v1 only. Scripts select the benchmark via `--benchmark v1|v2`. Run H1 once after the v2 freeze; use development seeds 1001-1030 for exploratory work. Before H1, an A/A test must pass as in D10 and D39.<br>**Metric and test:** Score adjusted profit over all 395 days, including the 30-day baseline settlement (D8, D20). As in D6 and D20, use a two-sided 95% paired t-interval; H1 passes only if its lower bound for Lighthouse v2 policy minus baseline is above zero and mean improvement is at least 0.5% of mean baseline revenue.<br>**World and prior:** Under D76, same-day late is ~5% and next-day miss is 1%, identical across arms. Every arm that estimates lateness uses the same fixed initial prior: 5% same-day late and 1% next-day miss, each weighted as 10 delivery days; learning from observed deliveries is allowed. The prior uses outside rates, not rates tuned to the simulated world. The baseline does not hedge and shares the same world.<br>**Attribution and robustness:** Run an ablation of the Lighthouse v2 policy with its late-delivery hedge disabled on the same seeds. The gap between the Lighthouse v2 policy and the ablation is weather hedging; the ablation's gain over baseline is the policy-controlled remainder (non-hedge). This attribution is descriptive only and does not affect H1 pass/fail. Run the 0.3-2% miss-rate sweep and 7-10% stress run on development seeds as robustness checks only, not as the H1 result. Benchmark v1 remains unchanged. | **Assumption (added 2026-12-01, before freeze):** H1 assumes every late delivery is logged; the Lighthouse policy sees the late status of 100% of its own deliveries. Partial logging (about 78%) is tested later in the Seasoned Manager track, not in v2 H1.
| D78 | 2026-11-29: **Benchmark v2 sides course (Moors).** Sides (DSH-25 to DSH-30) are an add-on course like starters and desserts: each guest orders at most one side, drawn independently at the daypart add-on rate (lunch 10%, dinner 25%) from the daypart side mix. A side that can't be made goes through the normal substitution rule (substitution share, side groups); with no substitute it is a lost sale and the guest stays. A guest who leaves also loses their side. In moors_v2 all add-on mixes are per daypart; v1 mixes stay flat. Side guest data is in its own table (world_guest_sides) and its own random streams, so v1 worlds and fingerprints are unchanged. D53 and D60 (garnish rule, borrowed potato sides) do not apply to the Moors menu. Revenue and lost sales count sides at menu price. **Status:** development only; Moors stays a non-runnable preview until storage/thaw and D76 delivery behavior land. Benchmark v1 is unchanged. |
| D79 | 2026-11-29: **Benchmark v2 storage, thaw and D76 delivery split (Moors).** Storage: each Moors ingredient uses its listed storage area (cooler, dry or freezer) and that area's storage days. Thaw: frozen proteins and puff pastry are pulled to thaw as in D47; shelf life counts from the pull: lamb 5 days (2 thaw + 3 usable), venison, sausages, black pudding, duck legs and puff pastry 4 (1 + 3), smoked haddock 3 (1 + 2). These are proposed values (Claude), approved by Landon. Pulled-to-thaw stock does not expire while frozen. Peas, ice cream and blackberries are used straight from the freezer with no pull and keep for their frozen shelf life. No frozen backup cases for Moors (no case sizes). Delivery split (D76): each delivery day draws a next-day miss (1%; truck moves to the vendor's next delivery day) and a same-day late (5%); a next-day miss wins if both. A late morning truck arrives after lunch and serves dinner. A late afternoon meat truck misses the 6 PM cutoff and is used from the next morning. New world data is in its own tables and random streams, so v1 worlds and fingerprints are unchanged. Policies see both late types; Lighthouse two-rate learning (D77 prior) comes in part 3. **Status:** development only; Moors stays a non-runnable preview. Benchmark v1 is unchanged. |
| D80 | 2026-11-29: **Platform-independent vendor fill fractions.** On Windows ARM64 (Python 3.13.1, numpy 2.5.4), numpy's `uniform()` computes `low + (high - low) * draw` as one fused multiply-add, so 93 of 1,185 v1 fill fractions (seed 1001) differ by the last binary digit and the v1 fingerprints fail on that machine. Covers, guests and all other world values matched. The fill fraction now uses plain Python arithmetic on the same random draw (`low + (high - low) * rng.random()`), which is bit-identical to the old values on Linux x86-64, so v1 worlds and the pinned v1 fingerprints are unchanged there; the benchmark-v1 tag is not moved. A fast golden-value test (tests/test_platform_determinism.py) fails on any machine where this fusing happens. Rule from now on: world and simulation code uses only `rng.random()`, `rng.choice`, `rng.poisson` and plain Python arithmetic; any other numpy float distribution or vectorized `np.log`/`np.exp` needs a cross-platform golden test first. **Status:** applies to main from this commit; Benchmark v2 is built on it. |
| D81 | 2026-11-29: **Lighthouse v2 two-rate lateness and Benchmark v2 runner (Moors).** For Benchmark v2, Lighthouse v2 estimates each vendor's same-day late rate and next-day miss rate separately from its own deliveries, starting from the D77 prior (5% and 1%, each weighted as 10 delivery days). Next-day hedge: as D65, using the next-day estimate. Same-day hedge: the same-day estimate x expected use of one daypart on the next delivery day (lunch for a morning vendor, dinner for the afternoon meat vendor, which misses the 6 PM cutoff when late). Pulled-frozen, shelf-stable and long-life items get no hedge, as in D65. A late_hedge setting turns both off for the D77 descriptive ablation. The baseline does not hedge (D17). Benchmark scripts take --benchmark v1|v2 (default v1, unchanged); v2 uses the Moors profile, seeds 9031-9060 (D77) and tag benchmark-v2, and refuses to run until Landon freezes v2. The Moors profile is runnable on development seeds. Benchmark v1 is unchanged. |
| D82 | 2026-11-30: **Moors v2 development runs and hedge ablation.** Moors v2 development runs compare three arms: baseline, Lighthouse v2, and Lighthouse v2 with late_hedge off. The hedge-off arm is descriptive only and is excluded from H1 pass/fail (D77). The same-day hedge uses the relevant daypart of the scheduled delivery that follows the order being placed, limited by the current stock's usable life. Each vendor's planned delivery day counts as one observation, and a next-day miss takes precedence over a same-day late on that day. late_hedge defaults to true for the Moors profile. **Status:** development only; Benchmark v2 remains unfrozen, and no benchmark seeds were run. |
| D83 | 2026-12-01: Benchmark v2 frozen (Landon) at the main commit tagged benchmark-v2. Benchmark30_v2 = seeds 9031-9060 (a fixed contiguous block, chosen without looking at outcomes); runs select it with `--benchmark v2`, record benchmark_version v2, and no other benchmark seed can be run. Frozen under D9: the v2 H1 (D77, including its logging assumption), success criteria, seed sets, evaluator formulas, baseline logic and the world model: the Moors menu with sides (D78), storage and thaw (D79), and D76 vendor rates (same-day late 5%, next-day miss 1%). Also frozen: the Lighthouse v2 policy as the H1 arm (rules, two-rate prior 5%/1% weighted as 10 delivery days, late hedge on); the hedge-off run is a descriptive ablation only (D82). **Pinned environment:** GitHub Actions runner image ubuntu-26.04 (x86-64; image 20261122.9.1 at freeze), CPython 3.13.18, numpy 2.5.4, scipy 1.16.3, PyYAML 6.0.3, from requirements.txt at the tagged commit; the formal A/A and H1 run only there, started by Landon. Fingerprints are never pinned from Landon's Windows ARM machine. Benchmark v1 (D66) is unchanged. Next: A/A on Benchmark30_v2 (D10), then H1. |
| D84 | 2026-12-03: Benchmark v2 H1 accepted (Landon). On Benchmark30\_v2 (seeds 9031-9060) at tag benchmark-v2 (commit af26a04), in the pinned D83 environment (GitHub Actions ubuntu-26.04, CPython 3.13.18, numpy 2.5.4, scipy 1.16.3, PyYAML 6.0.3), Brunik's Lighthouse v2 earned +$18,729.71 adjusted profit per seed over the baseline (95% CI [$17,572.53, $19,886.89]; threshold $15,810.46 = 0.5% of mean baseline revenue; 30/30 seeds; sd of paired differences $3,098.98), meeting D6 (a) and (b). The A/A ran first (D10): workflow run 46966683773, every paired difference exactly $0; 30 seeds detect a $172.37 improvement against the $15,810.46 threshold (reports/benchmark_v2_aa.md). H1: workflow run 47009811363 (reports/benchmark_v2_h1.md); baseline mean profit $2,135,668.67, matching the A/A. Supporting means per seed: revenue +$29,608.70, lost sales -$28,957.70, ingredient purchases +$10,877.80, waste +$1,838.91, stockouts 2,560.8 to 2,092.1. Descriptive only, not part of H1 (D82): weather hedging $13,252.72 (95% CI [$12,146.95, $14,358.49]), about 71% of the gain; policy-controlled remainder $5,476.99 (95% CI [$5,090.01, $5,863.97]). Caveats recorded with the result: most of the gain is the late-delivery hedge, a risk the baseline leaves out by design (D17); H1 assumes every late delivery is logged (D77); the world is synthetic (fictional Moors menu, market-rate price list, outside-estimate vendor rates, D75-D76); v1 and v2 results are not comparable (D76). Any later change to the benchmark makes Benchmark v3 and every policy reruns (D9). |
| D85 | 2026-12-09 | Not used. A duplicate of D86 was recorded here by mistake on 2026-12-08 and removed; see D86. | `Spec.md` |
| D86 | 2026-12-08 | SM-1 vendor drift world pre-registration: same-dice new-threshold drift on scheduled deliveries across 395 days (normal 5%, yellow 7.5% +2.5%/late on 2 lates/7d, orange/red 20% for 7d then reset; max 2 episodes/vendor, 1 vendor drifting at a time, no spontaneous yellow recovery, next-day misses 1% flags-only, world-side only with no padding); SM-1c storm variant doubles bad-weather late odds and excuses bad-weather lates from drift; answer key in `world_vendor_drift` hidden from observations; seeds 9061-9090 (dev 1001-1030); H-SM1 tests frozen D83 Lighthouse v2 vs baseline under D6 bar after passing A/A. | `Spec.md`, `sm1-prereg/sm1_preregistration.md` |
| D87 | 2026-12-09 | Terminology: the Lighthouse late-delivery hedge is called **lead-time variance buffering** from now on, replacing "weather hedging". The hedge buffers stock against late vendor deliveries (variance in lead time); in Benchmark v2 weather changes demand only, and in SM-1c weather also raises lateness, so "weather hedging" misdescribes it. "Weather hedging" in D77, D84 and reports/benchmark_v2_h1.md means lead-time variance buffering; those records are not reworded (they are the pre-registration and the accepted result). The code setting `late_hedge` keeps its name. Meaning, scoring and results are unchanged. | `Spec.md` |
| D88 | 2026-12-11 | SM-1 frozen (Landon) at main commit 1cda337, tagged sm1-v1. Benchmark seeds 9061-9090 (a fixed contiguous block chosen without looking at outcomes); runs select them with `--benchmark sm1`, record benchmark_version sm1, and no other benchmark seed can be run with that selector. Frozen under D9: the D86 pre-registration including P1-P11 and H-SM1, the pass rule (as D6/D77), the seed sets, the evaluator, the D83 baseline and Lighthouse v2 arms (not re-tuned), and the world model (Moors v2 plus the D86 drift ladder). Pinned environment: GitHub Actions ubuntu-26.04 (x86-64, 4 CPUs on a public repository), CPython 3.13.18, packages from requirements.txt at the tagged commit; each run records its environment. Runs use `.github/workflows/benchmark-sm1.yml`, one job per phase. The prereg (section 10) planned to split seeds across jobs because private runners have 2 CPUs; the repository is public for these runs, so no split is needed. Development check: workflow run 48728779948 (seeds 1001-1003) passed in about 36 minutes, with results identical to the same run on Landon's Windows ARM machine. Fingerprints are never pinned from Landon's machine. Order: A/A on 9061-9090 first (D10); H-SM1 runs only if the A/A passes; then the descriptive runs, once. | `Spec.md` |

## Specification

Phase 1 is a policy evaluation framework that uses one restaurant as its environment, optimized for determinism, measurability, and fair comparison rather than realism.

### Design principles

1. **Deterministic, pre-generated world.** Each run takes a master seed. Before any policy runs, the full outside world for all 395 days is generated from separate seeded streams and stored as fixed world tables. The same seed produces the same world regardless of policy.
2. **Hidden ground truth.** True demand is hidden; sales are censored by stockouts.
3. **Closed loop.** Under-ordering causes stockouts and lost or substituted sales; over-ordering causes spoilage and waste.
4. **Baseline before AI.** Every policy is compared to the baseline on the same seeds.
5. **World and valuation are separate.** The simulator records facts; the evaluator computes scores.
6. **Small and inspectable.**

The world tables hold: expected and true covers per day and daypart; each guest's first-choice item; a pre-drawn random number per guest for substitution and one for a borrowed side (D60); a staple recovery draw per day, daypart and staple (D59); actual weather and noisy forecasts; vendor delay values per vendor per day; and active events. Spoilage variation is planned (see Calibration) but not yet present. Policies cannot modify these tables or consume their random draws.

### Phase 1A world

- One full-service restaurant: 10 menu items, 20 ingredients, recipes linking them
- Perishables with shelf life, spoilage, and shrink; some shelf-stable ingredients
- 3 vendors with lead time, minimum order, and delay risk
- Lunch and dinner dayparts, each with its own menu mix
- Days 1–365 under the tested policy; days 366–395 under the baseline
- All parameters in one config file for Landon's calibration

### Demand model

1. expected covers = base × day of week × seasonality × weather × promotion × event
2. true covers = Poisson draw around expected covers
3. Each guest's first-choice item is sampled from the daypart menu mix (pre-generated)
4. If the first choice is in stock, it sells; a short garnish does not stop it selling (D53), and a short side is swapped for one borrowed from another dish when one is on hand (D60). A staple that runs out is usually topped up at once (D59). If not, the guest's pre-drawn number decides between substituting within a substitution group (at a configured share) or a lost sale.
5. Ingredient usage = recipes × items actually sold, less garnish not served and with any swapped side (D53)

### Daily timeline

The policy always acts before that day's demand is revealed.

1. Apply active events
2. Receive deliveries
3. Remove expired inventory (logged as waste); thawing chicken whose usable day has come becomes usable (D47)
4. Build observation
5. Policy decides (baseline on settlement days)
6. Place purchase orders and pull frozen chicken to thaw (D47)
7. Reveal the day's pre-generated demand
8. Lunch service
9. Afternoon deliveries (meat and dry goods, D46) and hotshot recoveries
10. Dinner service
11. Record stockouts and substitutions
12. Update inventory
13. Save observations, decisions, and results

### Observations and policy interface

Every policy receives the identical observation object.

| Visible to policies | Never visible |
| --- | --- |
| Sales history | True demand |
| Inventory levels and expiry dates | Future events |
| 86'd log (item, time sold out) | Actual future weather |
| Open orders and vendor status | Any world-table value not yet observable |
| Calendar (holidays, planned promotions) |  |
| Noisy weather forecast |  |

Interface: `Policy.decide(observation) -> decisions`. Decisions are purchase orders (OrderLine) and frozen-chicken thaw pulls (PullLine, D47), each validated and logged with type, payload, reason, and an observation hash. For chicken the observation also shows frozen stock, thawing lots and freezer capacity; servable stock is what has finished thawing.

### Event injection

Events are JSON files applied at world generation, using generic operations (add, multiply, set, disable). Every target is checked against a registry of allowed parameters at load time, so an unknown target fails loudly. Each event logs start, end, and intended impact; realized impact is split between M5b (world level) and M6 (run level) per D29.
M5 design note: `inventory.<ingredient>.storage_capacity` must be a registry target, and a catering event also needs its own demand.

```json
{
  "event_id": "vendor_delay_001",
  "start_day": 120,
  "end_day": 135,
  "impacts": [
    {"target": "vendor.seafood.lead_time_days", "operation": "add", "value": 5}
  ]
}
```

### Baseline policy

Par levels and reorder points from trailing average usage floored at the cover projection (D19), accounting for lead time and minimum orders. All parameters configurable.

### Evaluator

```latex
\text{adjusted profit} = \text{revenue} - \text{ingredient purchases} + (\text{ending inventory value} - \text{starting inventory value})
```

- Scored over days 1–395, with ending inventory valued per D8
- Per-seed records stored permanently: seed, baseline profit, policy profit, difference
- Paired comparison: mean difference, spread, 95% confidence interval (paired t-interval by default), and the D6 pass/fail result
- Daily metrics derived from raw tables, so we can see when a policy wins
- Built to accept Phase 2 penalties with sensitivity analysis
- Scored by simulator/evaluator.py from database tables only (D2, D20).

### Database (SQLite)

Every row ties to a run\_id; world tables are hidden from policies.

- **Runs:** simulation\_runs (run\_id, seed, seed set, policy, scenario, config hash, code version, benchmark version)
- **World (hidden):** world\_daily, world\_guests, events, event\_realized\_impact (world-level realized impact per event, D29)
- **Reference:** menu\_items, ingredients, recipes, vendors
- **Operations:** opening\_inventory, inventory\_daily, sales\_daily, item\_stockouts, substitutions, purchase\_orders, deliveries, refused\_deliveries, waste\_log, decisions, event\_log (each injected event's start and end day per run)
- **Evaluation:** policy\_metrics\_daily, seed\_results, run\_metrics (each run's evaluator metrics), paired\_summaries (paired comparison, A/A and detectability results, D39), event\_run\_impact (run-level event impact, D29)

### Metrics

Primary: adjusted profit. Supporting: revenue, food cost %, waste $, inventory turnover, stockout count, lost sales $, substitution rate, fill rate, and forecast error (MAPE) for any policy that forecasts.

### Required tests

- **Determinism:** same seed and policy give identical results
- **World independence:** world tables are identical across policies on the same seed
- **Policy isolation:** a policy cannot read hidden values, modify world tables, or consume world random draws
- **Closed loop:** a forced stockout reduces sales; over-ordering increases waste
- **Substitution consistency:** the same guest makes the same substitution choice across policies when facing the same stockout
- **Settlement:** every policy hands off to the baseline on day 366
- **Evaluator correctness:** adjusted profit reconciles on a small hand-checked case
- **Event validation:** an unknown event target fails at load time
- **A/A harness:** baseline vs. baseline gives a mean difference near zero and a CI spanning zero

## M3 design: baseline policy and observations

The baseline is a competent manager ordering from trailing averages floored at the cover projection (D19). Every number below is a configurable placeholder that Landon calibrates on development seeds before the benchmark freeze (D12).

**Baseline ordering rule (order-up-to)**

1. Expected usage per ingredient for each upcoming open day = max(trailing 3-week (D44) same-weekday average usage, cover projection); closed days have zero usage (D19).
2. Coverage window = from today through the day before this vendor's delivery after next, so stock lasts until the next order can land. Long-life ingredients (shelf-stable or 14+ days of shelf life) cover at least 7 days (D54).
3. Target stock = expected usage over the coverage window × (1 + safety buffer), plus for seafood the Saturday seafood buffer × Saturday's expected usage when this order arrives in time for Saturday (D43).
4. Order quantity = target stock − usable on-hand stock − open orders, never below zero. Usable on-hand counts only lots that will still be usable on the day they are needed.
5. Cold start: until the trailing window's weeks of history exist, expected usage comes from config (expected covers × menu mix × recipes).

| Setting | Placeholder | Notes |
| --- | --- | --- |
| Safety buffer, all ingredients | 30% | Set by Landon 2026-11-23 (D56; was 10%) |
| Saturday seafood buffer | +10% on Saturday seafood usage | Set by Landon 2026-11-13 as a starting point; reflects reluctance to 86 seafood on the busiest night. Applied to the order that serves Saturday (D43); kept at 10% by Landon 2026-11-24 (D57) |
| Trailing window | 3 weeks by day of week | Set by Landon 2026-11-23 (D44) |
| Long-life cover | At least 7 days for shelf-stable or 14+ day items | Set by Landon 2026-11-23 (D54) |
| Frozen chicken backup | 2 cases in the freezer | Set by Landon 2026-11-23 (D51; was 1 day, D50). Case size 40 lb (D52) |
| Calendar adjustment (football, holidays) | Football off; announced holidays and other announced events on (D33) | Football stays off (D44): turning it on lost about $4,800 per seed in the development sweep |

**Observation upgrade (applies to every policy)**

- Calendar: known events (closures, football games with home/away and kickoff) for today and the next 14 days.
- Weather forecasts for each of the next 7 days, using the most recent forecast available today: for day D+k, the forecast with the smallest lead time of at least k days. Actual weather is never visible.
- Policies receive a copy of the observation; changing it cannot affect the simulation.
- Observations never contain true covers, guest rows, actual weather, or vendor outcomes.

## Phase 1A milestones

Six milestones, each ending with a milestone report, Claude's review, and Landon's acceptance. Benchmark seeds stay unused until Landon calibrates the baseline and freezes Benchmark v1.

- [x] **M1a — Config, RNG factory, world\_daily and world\_vendor\_daily generation, SQLite persistence, determinism and stream-independence tests. M1b — world\_guests, guest choices, substitution draws, remaining M1 tests**
- [x] **M2** — Inventory mechanics and daily timeline: deliveries, expiry, service, stockouts, substitution, closed-loop tests
- [x] **M3** — Baseline policy, policy interface, observation builder, isolation tests
- [x] **M4** — Evaluator, settlement period, seed\_results, reconciliation test
- [x] **M5** — Event injection with registry validation (M5a accepted at 4bd62bb; M5b accepted at d6919fa: holidays, world-level realized impact; catering deferred per D32)
- [x] **M6** — Multi-seed runner and A/A harness on development seeds (accepted at 8ebd267; A/A passed on seeds 1001-1030)
- [x] **Calibration world changes** — meat vendor Monday/Wednesday/Friday (D45), afternoon meat deliveries (D46), frozen chicken and thaw pulls (D47), pre-opening stock (D48), beef shelf life and meat lateness (D49), baseline frozen backup (D50, D51), 3-day thawed window (D51), garnish and side rule (D53), long-life cover (D54), lost-sales fix (D55), safety buffer 30% (D56); approved by Landon 2026-11-24. Staple top-ups (D59), borrowed sides (D60) and chocolate as a staple (D61) approved by Landon 2026-11-24

After M6: Landon calibrates the baseline on development seeds, freezes Benchmark v1, runs the A/A test on benchmark seeds, then H1.
- [x] **Brunik's Lighthouse v0-v2** — stockout-aware demand (D62), no D19 floor for chicken (D64), vendor late-delivery hedging (D65); built and measured on development seeds
- [x] **Benchmark v1 freeze** — tag benchmark-v1, Benchmark30\_v1 = seeds 9001-9030 (D66)
- [x] **A/A on Benchmark30\_v1** — PASS (reports/benchmark\_v1\_aa.md)
- [x] **H1** — PASS, accepted by Landon 2026-11-24 (D67; reports/benchmark\_v1\_h1.md)

## M1 review checklist (Claude)

M1 passes review only if every item below holds; any failure goes back to Copilot with the specific item named. Landon still makes the acceptance call.

**Random streams**

- [ ] Each subsystem (covers, guest choice, substitution draws, weather, forecast, vendor delays, spoilage) has its own stream derived from the master seed
- [ ] Streams are derived by name, not by order of creation, so adding a new subsystem later does not shift existing ones
- [ ] No module calls a global or unseeded random function (`random.random()`, `np.random.rand()` without a generator)

**World generation**

- [ ] All 395 days are generated before any policy code exists or runs
- [ ] Every world-table column listed in the spec is present
- [ ] Forecasts are noisier the further ahead they look, and come from their own stream, not from actual weather plus a reused draw
- [ ] Vendor delays are stored per vendor per day, independent of whether an order exists
- [ ] Guest counts are non-negative integers; guest choices only use items on that daypart's menu
- [ ] World tables carry world\_id and are physically separate from operational tables; runs reference a world by world\_id, so several policies can share one world

**Config**

- [ ] Every parameter Landon will calibrate lives in the config, with no magic numbers in code
- [ ] The config hash is stored on simulation\_runs
- [ ] The 10-item, 20-ingredient menu is realistic enough for a restaurant operator to sanity-check (Landon's review)

**Tests**

- [ ] Determinism: generating the same seed twice gives byte-identical world tables
- [ ] Different seeds give different worlds
- [ ] Stream independence: changing one subsystem's parameter (for example, vendor delay rate) leaves every other subsystem's values unchanged
- [ ] Tests run from one command and pass on a clean checkout

**Report**

- [ ] Milestone report has all six parts
- [ ] Every assumption made where the spec was silent is listed
- [ ] No spec changes were made without being flagged

## Calibration (Phase 1A world)

Values set by Landon for config.yaml; in progress.

| Parameter | Value | Notes |
| --- | --- | --- |
| Concept | Upscale casual | Perishable proteins and seafood weigh heavily in inventory |
| Total covers per day | 250–350 | Lunch + dinner |
| Daypart split | 30% lunch / 70% dinner |  |
| Average check per guest (food) | $35–$50 | Raised from $25–$35; implies roughly $3.2M–$6.4M annual food revenue |
| Menu structure | 3 starters / 5 entrées / 2 desserts | 10 items total |
| Target food cost | 30–32% | Used to sanity-check recipe costs and prices |
| Dry storage capacity | 14 storage days | Placeholder; dry-storage capacity pending Landon's calibration |
| Walk-in cooler capacity | 7 storage days | Placeholder; cooler capacity pending Landon's calibration |
| Freezer capacity (chicken) | 7 storage days | Set by Landon 2026-11-23 (D47); thawing chicken sits in the walk-in and does not use it |

**Menu (approved by Landon)**

| Course | Item | Substitution group |
| --- | --- | --- |
| Starter | Tuna tartare | Seafood |
| Starter | Crispy calamari | Seafood |
| Starter | Burrata with heirloom tomatoes | None (86'd = lost sale) |
| Entrée | Pan-seared salmon | Seafood |
| Entrée | Filet mignon | Red meat |
| Entrée | Roasted half chicken | Lighter |
| Entrée | Braised short rib | Red meat |
| Entrée | Wild mushroom risotto | Lighter |
| Dessert | Chocolate torte | Desserts |
| Dessert | Crème brûlée | Desserts |

**Vendors**

| Vendor | Supplies | Delivery frequency | Lead time | Short shipments | Late deliveries |
| --- | --- | --- | --- | --- | --- |
| Seafood | Tuna, calamari, salmon | Daily, 6 days/week | Next day | 20%; 75% chance of a hotshot recovery | 10% |
| Produce | Produce, dairy | Daily, 6 days/week | Next day | 20%; 75% chance of a hotshot recovery | 10% |
| Meat and dry goods | Beef, short rib, chicken (frozen, D47), dry goods | 3x per week: Monday, Wednesday, Friday (D45; was 2x, Monday and Thursday), in the afternoon (D46) | 2 days | 2% | 7% (D49; was 25%) |

Short shipments fill 70–90% of the order. A hotshot recovery delivers the shortfall the same day, after lunch and before dinner, at no extra cost. Dairy comes from the produce vendor. Seafood and produce arrive in the morning, before lunch; meat and dry goods arrive in the afternoon, before dinner (D46).

- **Substitution share:** when a first choice is 86'd, about 60% of guests order another item in the same group; 40% are lost sales.
- **Vendor failures (D16):** vendors can deliver short, late, or both, at the rates above. Short seafood and produce orders may be recovered by a hotshot delivery. This replaces the delay-only vendor model in the spec.

**Salmon 86'd rule (set by Landon)**

Salmon is the only seafood entrée, so its substitution is set explicitly rather than by group. Guests are unhappy when salmon is 86'd.

| Outcome | Share of guests |
| --- | --- |
| Leave (lost sale) | 40% |
| Switch to roasted half chicken | 31% |
| Switch to tuna tartare as their main | 12% |
| Switch to wild mushroom risotto | 12% |
| Stay but order no entrée (keep any starter or dessert) | 5% |

- Switching to tuna tartare draws on the same seafood vendor, so a salmon 86 raises the risk of a tuna 86.
- Guest unhappiness has no effect on future demand in Phase 1 (D3); logged as an input for Phase 3 loyalty effects.

**Recipes and ingredient costs (approved by Landon)**

Blended food cost across the approved sales mix: 30.8%.

| Ingredient | Unit | Cost |
| --- | --- | --- |
| Tuna (sushi grade) | lb | $26.00 |
| Calamari | lb | $9.00 |
| Salmon | lb | $16.00 |
| Beef tenderloin | lb | $32.00 |
| Short rib | lb | $11.00 |
| Whole chicken | lb | $4.00 |
| Arborio rice | lb | $3.00 |
| Chocolate | lb | $10.00 |
| Sugar | lb | $1.00 |
| Heirloom tomatoes | lb | $5.00 |
| Arugula | lb | $8.00 |
| Mushrooms | lb | $12.00 |
| Fresh herbs | oz | $1.00 |
| Lemons | each | $0.50 |
| Potatoes | lb | $1.00 |
| Burrata | 8 oz ball | $6.00 |
| Heavy cream | qt | $5.00 |
| Eggs | each | $0.30 |
| Parmesan | lb | $16.00 |
| Butter | lb | $5.00 |

| Item | Recipe (per plate) | Plate cost | Food cost |
| --- | --- | --- | --- |
| Tuna tartare | tuna 0.25 lb, arugula 0.05 lb, lemon 0.25, herbs 0.1 oz | $7.12 | 39.6% |
| Crispy calamari | calamari 0.4 lb, egg 1, lemon 0.25, herbs 0.1 oz | $4.12 | 25.8% |
| Burrata | burrata 0.5 ball, tomatoes 0.3 lb, arugula 0.03 lb, herbs 0.05 oz | $4.79 | 31.9% |
| Filet mignon | tenderloin 0.5 lb, potatoes 0.4 lb, butter 0.06 lb, herbs 0.1 oz | $16.80 | 35.0% |
| Braised short rib | short rib 1.0 lb, potatoes 0.4 lb, butter 0.05 lb, herbs 0.1 oz, mushrooms 0.05 lb | $12.35 | 34.3% |
| Pan-seared salmon | salmon 0.5 lb, lemon 0.5, arugula 0.05 lb, butter 0.05 lb, potatoes 0.3 lb | $9.20 | 28.7% |
| Roasted half chicken | chicken 1.75 lb, potatoes 0.4 lb, lemon 0.5, herbs 0.1 oz, butter 0.05 lb | $8.00 | 30.8% |
| Wild mushroom risotto | arborio 0.2 lb, mushrooms 0.3 lb, parmesan 0.06 lb, butter 0.06 lb, cream 0.05 qt, herbs 0.05 oz | $5.76 | 24.0% |
| Chocolate torte (flourless) | chocolate 0.15 lb, eggs 1.5, butter 0.06 lb, sugar 0.05 lb, cream 0.03 qt | $2.45 | 22.3% |
| Crème brûlée | cream 0.25 qt, eggs 2, sugar 0.06 lb | $1.91 | 19.1% |

**Ingredients and shelf lives (approved by Landon)**

| Vendor | Ingredient | Shelf life |
| --- | --- | --- |
| Seafood | Tuna (sushi grade) | 3 days (48-60 hours from morning receipt) |
| Seafood | Calamari | 3 days (48-60 hours from morning receipt) |
| Seafood | Salmon | 3 days (48-60 hours from morning receipt) |
| Meat and dry goods | Beef tenderloin | 7 days (vacuum-sealed, D49; was 5) |
| Meat and dry goods | Short rib | 7 days (vacuum-sealed, D49; was 5) |
| Meat and dry goods | Whole chicken | Frozen; no expiry in the freezer. Pulled to thaw: usable 2 days after the pull, then 3 days (5 days from the pull, D47, D51; was 3 days fresh) |
| Meat and dry goods | Arborio rice | Shelf-stable |
| Meat and dry goods | Chocolate | Shelf-stable |
| Meat and dry goods | Sugar | Shelf-stable |
| Produce | Heirloom tomatoes | 4 days |
| Produce | Arugula | 3 days |
| Produce | Mushrooms | 5 days |
| Produce | Fresh herbs | 3 days |
| Produce | Lemons | 14 days |
| Produce | Potatoes | 21 days |
| Produce | Burrata | 5 days |
| Produce | Heavy cream | 10 days |
| Produce | Eggs | 21 days |
| Produce | Parmesan | 30 days |
| Produce | Butter | 30 days |

The chocolate torte is flourless.

**Sales mix (approved by Landon)**

Every guest orders one entrée; starters and desserts are add-ons.

| Add-on | Lunch | Dinner |
| --- | --- | --- |
| Starter (share of guests) | 25% | 40% |
| Dessert (share of guests) | 10% | 25% |

| Entrée | Lunch | Dinner |
| --- | --- | --- |
| Pan-seared salmon | 28% | 25% |
| Roasted half chicken | 27% | 20% |
| Wild mushroom risotto | 20% | 15% |
| Braised short rib | 15% | 18% |
| Filet mignon | 10% | 22% |

- Starter mix (both dayparts): crispy calamari 40%, tuna tartare 30%, burrata 30%
- Dessert mix: chocolate torte 55%, crème brûlée 45%

**Prices (approved by Landon)**

| Item | Price |
| --- | --- |
| Tuna tartare | $18 |
| Crispy calamari | $16 |
| Burrata with heirloom tomatoes | $15 |
| Filet mignon | $48 |
| Braised short rib | $36 |
| Pan-seared salmon | $32 |
| Roasted half chicken | $26 |
| Wild mushroom risotto | $24 |
| Chocolate torte | $11 |
| Crème brûlée | $10 |

With the approved sales mix, the food check averages about $36 at lunch, $43 at dinner, and $41 blended, inside the $35–$50 target.

**Weekly rhythm (approved by Landon)**

Closed Sundays, matching the local Birmingham restaurant model. Vendors do not deliver on Sundays.

| Day | Demand factor |
| --- | --- |
| Monday | 0.75 |
| Tuesday | 0.80 |
| Wednesday | 0.90 |
| Thursday | 1.00 |
| Friday | 1.30 |
| Saturday | 1.40 |
| Sunday | Closed |

- On closed days there is no service and no delivery, but spoilage still advances. A 2-day seafood item received Saturday expires before Monday service.
- Orders placed Saturday arrive Monday for next-day vendors.

**Weekend seafood goal (set by Landon)**

Operators aim to sell out seafood by the end of Saturday night and start fresh on Monday. In practice few operators pull this off, so the baseline should aim for the goal but struggle realistically. Solving it is a problem for the data.

**Baseline realism (approved by Landon)**

- Realism should come from two honest sources, not artificial mistakes: Saturday demand noise in the world, and a configurable Saturday safety buffer in the baseline that reflects managers' reluctance to 86 seafood on the busiest night.
- Add two diagnostic metrics: seafood waste at Saturday close, and seafood stockouts at Monday lunch.

**Seasonality (approved by Landon)**

| Month | Factor | Month | Factor |
| --- | --- | --- | --- |
| January | 0.85 | July | 0.90 |
| February | 0.90 | August | 0.90 |
| March | 1.00 | September | 0.95 |
| April | 1.05 | October | 1.00 |
| May | 1.10 | November | 1.05 |
| June | 0.95 | December | 1.15 |

- Holiday spikes (Valentine's Day, Mother's Day, New Year's Eve) come from the event system, not the monthly factors.
- Closed on Thanksgiving and Christmas, matching local practice.
- College football Saturdays cause major slowdowns, with home games declining further because of tailgating. Modeled as calendar events on game Saturdays using the factors below (share of a normal Saturday). The game schedule is public in advance, so policies may see it.

| Kickoff | Away game | Home game |
| --- | --- | --- |
| Evening | 60% all day | 45% all day |
| Early | Lunch 60%, dinner 80% | 45% all day (no dinner recovery because fans are traveling) |

**Parked idea: the value of operator judgment (Phase 2+)**

Landon's theory, from experience: balancing 86'd items against waste takes a rare talent, and market oversaturation has spread that talent thin across individual units. The simulator cannot test whether talent is scarce, but it can measure how much that judgment is worth. Run the baseline at several Saturday buffer settings, representing weaker to stronger managers, and compare adjusted profit. A later test: does a Brunik's Lighthouse policy close the gap between an average and a top manager?

**Parked idea: management training simulator (speculative)**

Landon's observation: many restaurants do the best they can with the staff they have, and training programs are often weak, especially for management. The simulator could double as a training tool: trainee managers make ordering decisions on seeded worlds, are scored against the baseline and a strong policy, and replay hard weeks such as the Saturday seafood cliff. It reuses the Phase 1 build without new world mechanics.

## Open items and change history

No decisions are open. The calibration tasks below were closed at the Benchmark v1 freeze (D66); placeholders were accepted as the v1 values.

Known issues (not fixed in the M4 review follow-up):

- The policy_days validation allows policy_days == day_count unless day_count is 395, and world.py and inventory.py use different defaults.
- Substitution rate counts lost sales and walked-out add-on rows as substitutions.
- Opening inventory averages expected covers over policy days only (a change from M2 behavior, made so days 1-365 stay identical).

- [x] Confirm the 10 menu items and 20 ingredients
- [x] Recipes and ingredient costs (approved by Landon 2026-11-10; see Calibration)
- [x] Set shelf lives
- [x] Set spoilage variation and shrink rates: none in Benchmark v1 (accepted at the freeze, D66; a later version would need its own named RNG stream)
- [x] Calibrate dry storage capacity (14 storage days, accepted for Benchmark v1, D66)
- [x] Calibrate walk-in cooler capacity (7 storage days, accepted for Benchmark v1, D66)
- [x] Set vendor lead times and failure rates (D16)
- [x] Set vendor minimum orders (none, accepted for Benchmark v1, D66)
- [x] Set substitution groups and substitution share
- [x] Set the baseline's Saturday safety buffer (10%, confirmed by Landon 2026-11-24, D57)
- [x] Football schedule and weather parameters (as configured, accepted for Benchmark v1, D66)
- [x] Calibrate baseline par levels and reorder logic on development seeds (buffers D24, trailing window D44, general safety buffer 30% D56, Saturday seafood buffer D57; closed at the freeze, D66)
- [x] Choose the 30 benchmark seeds (9001-9030, D66)

| Date | Change | By |
| --- | --- | --- |
| 2026-11-03 | Implementer set to GitHub Copilot agent mode in VS Code, pinned to a non-Anthropic model; M1 split into M1a and M1b; AGENTS.md added to the repo | Landon |
| 2026-11-03 | M1 resubmitted as a partial checkpoint; not accepted as complete | Landon |
| 2026-11-03 | D14 (day numbering) and D15 (seed ranges) added | Landon |
| 2026-11-03 | M1 first submission accepted as project skeleton only | Landon |
| 2026-11-03 | Phase 1 spec finalized; decisions D1–D13 recorded | Landon |
| 2026-11-21 | D17: baseline stays exposed to late deliveries | Landon |
| 2026-11-21 | Fresh seafood shelf life set to 3 days (48-60 hours from morning receipt) | Landon |
| 2026-11-21 | D18: cap perishable orders at forecast sell-through before expiry | Landon |
| 2026-11-21 | D19: expected usage is the greater of trailing usage and cover projection | Landon |
| 2026-11-21 | M3 accepted at commit 17a5bb5 (baseline, observations, D17-D19; 10-seed check passed) | Landon |
| 2026-11-21 | M1 (M1a, M1b) accepted at 0fb50af after checklist review; supersedes the 2026-11-03 skeleton-only acceptance | Landon |
| 2026-11-21 | M2 accepted at 0fb50af (deliveries, expiry, service, stockouts, substitution, closed-loop tests) | Landon |
| 2026-11-21 | M1 checklist wording: world tables keyed by world_id, not run_id | Landon |
| 2026-11-21 | D20: M4 scoring rules | Landon |
| 2026-11-21 | D21: settlement baseline uses default config baseline settings | Landon |
| 2026-11-21 | M4 review fixes (settlement settings, hand-checked reconciliation, settlement-observation test) | Landon |
| 2026-11-21 | M4 accepted at commit 8422ce1 (evaluator, settlement, seed_results, reconciliation; D20-D21) | Landon |
| 2026-11-21 | D22: shelf-stable supply receives full credit for all on-hand stock and open orders within the coverage window | Landon |
| 2026-11-21 | D23: all policies are constrained by storage capacity, based on average daily use and storage-area days | Landon |
| 2026-11-21 | D23 revised: capacity checked at delivery; baseline projects room at arrival | Landon |
| 2026-11-22 | D24: typical-manager baseline buffers set to 10% general and 5% for proteins | Landon |
| 2026-11-23 | D25: Claude Code approved as implementer for M5a; review independence noted | Landon |
| 2026-11-23 | D26: announced events show their impacts in the observation calendar | Landon |
| 2026-11-23 | D27: event lead-time changes are calendar days; Saturday seafood +1 still lands Monday | Landon |
| 2026-11-23 | D28: event runs record an "events-<digest>" scenario on simulation_runs | Landon |
| 2026-11-23 | Event injection example target corrected to vendor.seafood.lead_time_days (registry name) | Landon |
| 2026-11-23 | M5a accepted at commit 4bd62bb (event injection core, registry validation, D25-D28) after a final review; M5 stays open for M5b | Landon |
| 2026-11-23 | D29: realized impact split between M5b (world level) and M6 (run level) | Landon |
| 2026-11-23 | D30: holiday events for Valentine's Day, New Year's Eve and Mother's Day | Landon |
| 2026-11-23 | D31: catering uses 25% less ingredient per person (bulk pans) | Landon |
| 2026-11-23 | D30 revised: Valentine's Sunday opens for dinner only; Mother's Day about 83 lunch covers; sales changes applied as covers; holidays announced and in every default world | Landon |
| 2026-11-23 | D30 revised: Valentine's Sunday dinner = 6-Saturday average dinner × 1.35; its stock arrives Saturday | Landon |
| 2026-11-23 | D32: catering deferred out of M5; D23 note updated | Landon |
| 2026-11-23 | D33: baseline plans for announced events (holiday covers, openings, no-delivery days) | Landon |
| 2026-11-23 | D34: New Year's Eve dinner closed with no deliveries | Landon |
| 2026-11-23 | D35: closed on New Year's Day 2028 | Landon |
| 2026-11-23 | D36: closed on Mother's Day; supersedes the D30 lunch opening | Landon |
| 2026-11-23 | M5b accepted at commit d6919fa (dated events, closed-day openings, D30 holidays, world-level realized impact, D33-D36); M5 complete | Landon |
| 2026-11-23 | D37: Claude Code implements M6; M5b built under the same arrangement | Landon |
| 2026-11-23 | D38: M6 A/A uses development seeds 1001-1030 | Landon |
| 2026-11-23 | D39: A/A requires exactly zero differences; detectability estimated from a 12% safety-buffer variant | Landon |
| 2026-11-23 | M6 accepted at commit 8ebd267 (multi-seed runner, A/A and detectability harness, run-level event impact; A/A passed and 30 seeds detect a 0.5% improvement on development seeds 1001-1030). Detectability to be re-run with a Brunik's Lighthouse prototype before the Benchmark v1 freeze | Landon |
| 2026-11-23 | D40: Brunik's Lighthouse design adapted from Multi-Agent-Operations-Platform (docs/lighthouse_design.md) | Landon |
| 2026-11-23 | D41: Brunik's Lighthouse v0 is stockout-aware demand only; v1 adds vendor late-delivery hedging | Landon |
| 2026-11-23 | D42: renamed to Brunik's Lighthouse throughout (Spec, AGENTS.md, design note, code and tests; D4, D6, D40 and D41 reworded with the new name only) | Landon |
| 2026-11-23 | D20 reworded as a plain decision (substance of A1-A6 unchanged); world-tables sentence notes spoilage variation is planned, not present | Landon |
| 2026-11-23 | D43: Saturday seafood buffer applied to the order that serves Saturday, and allowed through the sell-through cap | Landon |
| 2026-11-23 | D44: calibration — trailing window 3 weeks; protein buffer 5% and football adjustment off confirmed; safety buffer pending a 16-30% sweep | Landon |
| 2026-11-23 | D45: meat and dry goods vendor delivers Monday, Wednesday, Friday (world change) | Landon |
| 2026-11-23 | D46: meat and dry goods deliveries arrive in the afternoon (world change) | Landon |
| 2026-11-23 | D47: frozen chicken with policy thaw pulls (48-hour thaw, 4 days from pull, 7-day freezer); chicken only | Landon |
| 2026-11-23 | D48: opening stock covers until the first delivery; chicken opens with a full freezer | Landon |
| 2026-11-23 | D49: tenderloin and short rib shelf life 7 days; meat vendor late rate 7% | Landon |
| 2026-11-23 | D50: baseline keeps a 1-day frozen chicken backup (amends D17) | Landon |
| 2026-11-23 | D51: thawed chicken usable 3 days after thaw (5 from pull); baseline backup 2 cases (40 lb case placeholder) | Landon |
| 2026-11-23 | D52: chicken case size 40 lb; D19 forecast floor kept for chicken despite chicken waste | Landon |
| 2026-11-23 | D53: dishes sell without a short garnish; a short side is swapped for a rice side when possible | Landon |
| 2026-11-23 | D54: baseline covers at least 7 days of long-life ingredients | Landon |
| 2026-11-23 | D55: guests who leave get "left" rows for their starter and dessert (code now matches D20 A6) | Landon |
| 2026-11-23 | D56: general safety buffer 30% (was 10%) | Landon |
| 2026-11-24 | D45-D56 calibration world and baseline changes reviewed and approved | Landon |
| 2026-11-24 | D53: garnish list herbs, arugula, lemons confirmed | Landon |
| 2026-11-24 | D57: Saturday seafood buffer stays 10% | Landon |
| 2026-11-24 | D58: detectability variant 32% against the 30% baseline (amends D39) | Landon |
| 2026-11-24 | D59: staple top-ups cut butter, arborio and sugar outages by about 90% | Landon |
| 2026-11-24 | D60: short sides borrowed from other dishes, split evenly (replaces D53's rice side) | Landon |
| 2026-11-24 | D61: chocolate added to staples (not eggs or parmesan); side portions confirmed | Landon |
| 2026-11-24 | D57-D61 approved; calibration-d43 merged to main | Landon |
| 2026-11-24 | D62: one edge per Lighthouse version; v0 = baseline + stockout-aware demand with the D19 floor kept | Landon |
| 2026-11-24 | D63: Lighthouse v1 drops the D19 floor (measured: -$73,727 per seed against v0) | Landon |
| 2026-11-24 | D64: Lighthouse v1 redefined as no D19 floor for chicken only (+$2,134 per seed against v0) | Landon |
| 2026-11-24 | D65: Lighthouse v2 adds vendor late-delivery hedging (+$50,954 per seed against v1) | Landon |
| 2026-11-24 | D66: Benchmark v1 frozen (tag benchmark-v1); Benchmark30_v1 = seeds 9001-9030; placeholders accepted; baseline calibration closed | Landon |
| 2026-11-24 | claude/happy-fermi-kk61ui (Lighthouse v0-v2, D62-D66) merged to main | Landon |
| 2026-11-24 | A/A on Benchmark30_v1 (seeds 9001-9030, tag benchmark-v1): PASS, every paired difference exactly zero; 30 seeds detect a $246 improvement against the $18,690 threshold (reports/benchmark_v1_aa.md). H1 may run | Landon |
| 2026-11-24 | H1 run once on Benchmark30_v1 (tag benchmark-v1): Brunik's Lighthouse v2 - baseline = +$57,576 per seed, 95% CI [$54,604, $60,548], 30/30 seeds; D6 (a) and (b) met, result PASS (reports/benchmark_v1_h1.md) | Landon |
| 2026-11-24 | D67: H1 accepted; Phase 1A complete; README rewritten; A/A and H1 scripts and reports merged to main | Landon |
| 2026-11-24 | D68: Phase 1B menu is the menu of A Night on the Moors, a fictional restaurant, plus the 10 Phase 1A dishes | Landon |
| 2026-11-25 | D69: ingredient cost sources; market-rate price list with salmon and tenderloin trim-loss yields; default unchanged (Phase 1A costs) | Landon |
| 2026-11-25 | D70: market-rate price check (chocolate, prep-trim yields, tenderloin 0.65, fresh chicken $3.75/lb) and $1.00 per-entree allowance with market-rate costs; default unchanged | Landon |
| 2026-11-26 | D71-D74: Benchmark v2 substitution rate, policy_days validation/defaults, opening-inventory average, and D66 wording clarification; v1 unchanged | Landon |
| 2026-11-27 | D75: real-restaurant material removed for public release; fictional restaurant A Night on the Moors; synthetic market-rate price list; salmon $8.00/lb | Landon |
| 2026-11-27 | D76: Benchmark v2 vendor failure types, outside-rate estimates, robustness and stress runs, and sources pending verification; lateness is weather; v1 unchanged | Landon |
| 2026-11-27 | D77: Benchmark v2 H1 pre-registration, benchmark seeds, outside-rate prior and descriptive hedge ablation; v1 unchanged | Landon |
| 2026-11-27 | D68 amended: Moors-only v2 menu | Landon |
| 2026-11-29 | D78: Benchmark v2 sides course for the Moors menu; v1 unchanged | Landon |
| 2026-11-29 | D79: Benchmark v2 storage, thaw and D76 delivery split for Moors; v1 unchanged | Landon |
| 2026-11-29 | D80: platform-independent vendor fill fractions (Windows ARM64 fused multiply-add); v1 unchanged on Linux; cross-platform golden test | Landon |
| 2026-11-29 | D81: Lighthouse v2 two-rate lateness (D77 prior), --benchmark v1|v2 switch, Moors runnable on development seeds; v1 unchanged | Landon |
| 2026-11-30 | D82: Moors v2 three-arm development runner (baseline, Lighthouse v2, hedge-off ablation); ablation descriptive only; v2 unfrozen | Landon |
| 2026-12-01 | D77: state H1 assumes every late delivery is logged (clarification before v2 freeze; no change to the test) | Landon |
| 2026-12-01 | D83: Benchmark v2 freeze and pinned environment | Landon |
| 2026-12-02 | A/A on Benchmark30_v2 (seeds 9031-9060, tag benchmark-v2, workflow run 46966683773): PASS, every paired difference exactly zero; 30 seeds detect a $172 improvement against the $15,810 threshold (reports/benchmark_v2_aa.md). H1 may run | Landon |
| 2026-12-02 | H1 run once on Benchmark30_v2 (tag benchmark-v2, workflow run 47009811363): Brunik's Lighthouse v2 - baseline = +$18,730 per seed, 95% CI [$17,573, $19,887], 30/30 seeds; D6 (a) and (b) met, result PASS (reports/benchmark_v2_h1.md) | Landon |
| 2026-12-03 | D84: Benchmark v2 H1 accepted; A/A and H1 reports added to main | Landon |
| 2026-12-09 | D85 left unused: removed duplicate copy of D86 | Landon |
| 2026-12-08 | D86: SM-1 vendor drift world pre-registration (world-side drift ladder, 1-vendor concurrency cap, SM-1c storm forgiveness, hidden `world_vendor_drift` and `world_lesson_records` tables, seeds 9061–9090; no order padding) | Landon |
| 2026-12-09 | D87: "weather hedging" renamed lead-time variance buffering (terminology only; D77, D84 and the v2 H1 report left as recorded) | Landon |
| 2026-12-11 | D88: SM-1 frozen at tag sm1-v1 (commit 1cda337); dev run 48728779948 passed; no seed split (public 4-CPU runners) | Landon |