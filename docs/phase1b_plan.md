# Phase 1B plan (proposal)

Status: proposal by Claude, 2026-11-24. Nothing here is decided; each item
needs Landon's call before it goes into the decision log.

## What Phase 1B is

Phase 1A answered H1 on a small world: 10 items, 20 ingredients, 3 vendors.
Lighthouse v2 beat the baseline by +$57,576 per seed on Benchmark v1 (D67).
Phase 1B asks whether that holds on a world closer to a real restaurant.

The Spec already places two things in Phase 1B:

- **Scale (D7):** about 40 menu items and 60 ingredients.
- **Catering (D32):** its own demand, bulk recipes (D31), its own revenue and
  a linked capacity increase (D23).

Any change to the world, baseline, evaluator or seed sets makes Benchmark v2
(D9). Benchmark v1 and its H1 result stay valid as they are, and every
policy reruns on v2.

## Proposed scope

| # | Item | Why | Landon's input needed | Recommendation |
| --- | --- | --- | --- | --- |
| 1 | Menu scale to ~40 items / ~60 ingredients (D7) | The main point of 1B: more shared ingredients, more ways to run short | Full menu, recipes, costs, prices, shelf lives, vendors, daypart mix, substitution groups | In |
| 2 | Order in case packs, with vendor minimum orders | Orders are any quantity today, which no vendor allows; v1 froze minimums at none | Case size per ingredient; minimum order per vendor | In: cheap to build and changes ordering a lot |
| 3 | Shrink and spoilage variation | v1 froze both at none; the Phase 1A world text still says both exist | Shrink rate by category; how much shelf life varies | In, small. Needs its own named RNG stream (M1 rule) |
| 4 | Storage capacities calibrated | Dry 14 / walk-in 7 storage days are placeholders accepted for v1 | Real walk-in, freezer and dry space | In if the numbers are easy to get |
| 5 | Catering (D32, D31) | Large lumpy orders the guest model can't produce | How often, party sizes, menu, lead time, price | Later in 1B, or 1C: new mechanics, and it overlaps item 1 |
| 6 | Fix the three known issues (Spec, open items) | Metric and validation clean-up before a new version | None | In, first |
| 7 | Vendor reliability with memory (D13 assumes none) | Real vendors have bad stretches; Lighthouse's lead-time variance buffer would be tested harder | Whether streaks matter in practice | Optional: a fairer test of the H1 edge |
| 8 | Demand memory: stockouts lose future guests (D3) | Logged for Phase 3 loyalty work | None now | Out: Phase 3 per the Spec |
| 9 | Labor and scheduling (D1) | Phase 2 per the Spec | None now | Out |

## Open Phase 1B tasks (D71-D73)

Implementation is deferred to Phase 1B; these decisions apply from Benchmark
v2, with Benchmark v1 unchanged:

- Correct the substitution-rate numerator to count successful substitutions
  only (D71).
- Tighten `policy_days` validation and align the `world.py` and `inventory.py`
  defaults so explicit and implicit defaults match (D72).
- Compute the opening-inventory average over all 395 simulated days, not only
  policy days (D73).

## Lighthouse in Phase 1B

Lighthouse is not part of the benchmark and can keep developing on
development seeds at any time:

- The D40 parts not built yet: the weekday forecast blend with smoothing,
  and safety stock scaled to forecast uncertainty with the 0.70 confidence
  fallback.
- New edges a bigger world opens up: short-shipment hedging, and
  shared-ingredient planning across dishes.

**Suggested test of generalization.** On Benchmark v2, run Lighthouse v2
exactly as frozen for H1 v1, before any retuning on the new world. If it
still passes, the H1 edge isn't specific to the small world. Then allow
development-seed tuning and test the tuned version separately.

## Engineering before the world grows

- **Run time:** one seed-year takes about 1.1 minutes per policy (A/A: 30
  seeds x 3 policies in 24.8 minutes on 4 workers). Service checks every
  item for every guest, so 4x the items and 3x the ingredients could push
  a 30-seed run past an hour. Profile and speed up first.
- **Test suite:** 238 tests take about 10 minutes. Split it into fast and
  slow sets so the everyday check stays short.
- **Config:** 60 ingredients and 40 recipes in one YAML file gets hard to
  review. Consider separate files for menu, recipes and ingredients, loaded
  into the same config.
- **Spec tidy-up:** the "Phase 1A world" section still says shrink, spoilage
  and minimum orders exist; under v1 they are none (D66). Reword it when
  1B is scoped.

## Proposed order

1. **1B-M0 Groundwork:** known issues (item 6), speed-up, fast/slow test
   split, config split, Spec tidy-up. No world change.
2. **1B-M1 Ordering realism:** case packs and minimums (2), shrink and
   spoilage variation (3), storage capacities (4). Small menu still.
3. **1B-M2 Scaled menu:** item 1, with Landon's data.
4. **1B-M3 Catering:** item 5, if in scope.
5. **Calibrate and freeze:** recalibrate the baseline on development seeds,
   freeze Benchmark v2, run A/A.
6. **H1 on v2:** frozen Lighthouse v2 first (generalization), then any tuned
   version.

Doing ordering realism (step 2) on the small menu first keeps each change
measurable on its own, as with the one-edge Lighthouse versions.

## Ducks in a row: what Landon gathers

The menu data is the long pole. The restaurant is A Night on the Moors,
fictional. In rough order of need:

1. **Menu:** about 40 items with course, price and lunch/dinner mix.
2. **Recipes:** per-plate quantities for each item, noting which ingredients
   are garnish, side or staple (D53, D59, D60 rules).
3. **Ingredients:** unit, cost, shelf life (or shelf-stable or frozen), vendor.
4. **Vendors:** delivery days and times, lead time, case sizes, minimum order,
   and your sense of their reliability.
5. **Substitution groups:** what guests switch to when an item is 86'd.
6. **Storage:** walk-in, freezer and dry space, if available.
7. **Shrink:** rough rates by category.
8. **Catering, if in scope:** frequency, size, menu, lead time.

The menu of A Night on the Moors, a fictional restaurant modelled on typical American casual dining, is the source for 1-5 (about 40 items, to be drafted, plus the 10 Phase 1A dishes).

## Decisions for Landon

1. Which scope items are in (table above)?
2. Catering in 1B, or a later phase?
3. Run frozen Lighthouse v2 on Benchmark v2 before retuning?
4. Start 1B-M0 groundwork now? It changes no results.
