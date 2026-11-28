# Brunik's Lighthouse Simulator

A deterministic restaurant inventory simulator for comparing ordering
policies fairly. One full-service restaurant (10 menu items, 20 ingredients,
three vendors) runs a 395-day year: 365 scored policy days plus a 30-day
settlement period. Every random draw (guests, choices, weather, vendor
failures) is generated before any policy runs, so two policies on the same
seed face exactly the same world and their profit difference is the policy's
effect alone.

`Spec.md` is the single source of truth: design, decision log (D1-D67),
calibration and change history. `AGENTS.md` holds the working rules.

## Result: H1 passed on Benchmark v1

H1 (D4): the Brunik's Lighthouse policy earns more adjusted profit than a
competent par-level baseline across 30 paired seeds. It passes only if the
95% confidence interval of the per-seed differences is above zero and the
mean gain is at least 0.5% of baseline revenue (D6).

On Benchmark30_v1 (seeds 9001-9030, git tag `benchmark-v1`), Lighthouse v2
earned **+$57,576 per seed** over the baseline (95% CI [$54,604, $60,548],
better on 30/30 seeds; threshold $18,690). The A/A test passed first: the
baseline against itself gave exactly zero on every seed. Accepted by Landon
on 2026-11-24 (D67). Reports: `reports/benchmark_v1_aa.md`,
`reports/benchmark_v1_h1.md`.

Where the gain comes from (development seeds, each version against the one
before it; `docs/lighthouse_design.md`):

| Version | Edge | Gain |
| --- | --- | --- |
| v0 | Stockout-aware demand: sales cut short by a sell-out are scaled up to estimated demand | +$6,512 |
| v1 | No forecast floor for chicken (dropping it everywhere lost $73,727) | +$2,134 |
| v2 | Vendor late-delivery hedging, with late rates learned from its own orders | +$50,954 |

Most of the gain is the lateness hedge, a risk the baseline leaves out by
design (D17). The baseline's forecast floor uses the world's true mean
demand, so ordinary forecasting improvements are small.

## Setup

Python 3 with the pinned packages:

```
pip install -r requirements.txt
```

Run the fast tests from the repository root:

```
python -m pytest -m "not slow" -q -p no:cacheprovider
```

Run the complete suite, including slow full-year simulations:

```
python -m pytest -q -p no:cacheprovider
```

## Layout

| Path | Contents |
| --- | --- |
| `config/config.yaml` | Every calibrated value: world, vendors, menu, recipes, baseline, Lighthouse, seed sets, Benchmark v1 seeds |
| `simulator/world.py` | Deterministic world generation from named RNG streams |
| `simulator/inventory.py` | Daily timeline: deliveries, thaw pulls, service, stockouts, substitution, waste |
| `simulator/baseline.py` | Baseline order-up-to policy (D12, D19, D24, D43-D57) |
| `simulator/lighthouse.py` | Brunik's Lighthouse v0-v2 (D62-D65) |
| `simulator/evaluator.py` | Scoring: adjusted profit and supporting metrics (D20) |
| `simulator/runner.py` | Multi-seed paired runner, summaries, detectability |
| `scripts/` | Development runs and the benchmark scripts below |
| `reports/` | Committed results of every sweep and run |
| `results/` | Local SQLite outputs (not committed) |

## Running

Development seeds are 1000-1999. Tune and compare only on these.

```
python scripts/run_m6.py --workers 4
```

This runs A/A, detectability and Lighthouse v0-v2 against the baseline on
seeds 1001-1030, and writes `reports/m6_development.md` by default (use
`--report` to write elsewhere). `scripts/run_calibration_sweep.py` runs
baseline setting sweeps.

For the Benchmark v2 **development preview**, compare both cost sources on
development seeds 1001-1010 using the cost-only profile:

```
python scripts/compare_cost_sources.py --first 1001 --count 10 --workers 4 --cost-profile config/benchmark_v2_preview.yaml --report reports/benchmark_v2_development_preview.md
```

The profile selects the market-rate prices and D70's $1 per-entree allowance. It
does not change the default config or define a formal benchmark, seed set,
freeze, A/A test, or H1 result.

The Moors menu data can be inspected with `load_config(menu_profile="moors_v2")`.
This is a non-runnable data preview: sides, the D76 vendor failure types,
storage and frozen-item handling still require implementation. It does not
change the default Phase 1A configuration. Its recipe quantities include the
BOM's prep-loss adjustment, and its per-entree allowance is zero.

Benchmark seeds 9001-9030 are used only by the two benchmark scripts. Both
refuse to run unless `simulator/` and `config/` match the `benchmark-v1` tag,
and the simulator refuses any other benchmark seed:

```
python scripts/run_benchmark_aa.py --workers 4
python scripts/run_h1.py --workers 4
```

`run_h1.py` runs once: it stops if its report already exists.

## Writing a policy

A policy is any object with `name` and `decide(observation)`, returning
`simulator.OrderLine` purchase orders and `simulator.policy.PullLine` thaw
pulls for frozen chicken. The observation holds operational history (sales,
the 86'd log), current lots, open orders, the calendar with announced events,
noisy weather forecasts and vendor schedules, never raw world tables. Run it
with `simulator.run_simulation(connection, world, config, run_id, policy)`
after `simulator.create_schema(connection)`, or pass a
`simulator.runner.PolicySpec` to `run_many` for paired multi-seed runs.

## Changing the benchmark

Benchmark v1 is frozen (D9, D66). Any change to the world, the baseline,
the evaluator or the seed sets makes Benchmark v2: record the decision in
`Spec.md`, tag the new version, rerun every policy and cite the version.
