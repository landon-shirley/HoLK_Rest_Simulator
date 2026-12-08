# Brunik's Lighthouse

<!-- VIDEO BANNER PLACEHOLDER: a short video banner replaces the old wordmark here in a later task. -->

**A restaurant inventory simulator for testing whether an ordering assistant
actually helps a kitchen manager, using a pre-registered, frozen benchmark.**

Brunik's Lighthouse is an ordering policy that suggests what to order and
when, so the manager spends less time on spreadsheets and more time with
people. It is built to support managers, not to replace or outperform a
seasoned one. This repository holds the simulator it is tested in and the
rules for testing it fairly.

## The restaurant

The simulated restaurant is **A Night on the Moors**, a fictional
full-service restaurant written for this project (food and kitchen only, no
bar). It has a full menu with sides, four vendors with their own delivery
days, and dry, cooler and freezer storage with thaw times for frozen items.

**All data is synthetic.** The menu, recipes, guests and demand are invented.
Ingredient costs are a market-rate estimate list
(`config/costs/market_rate_2026-11.csv`), not vendor quotes. No data comes
from a real restaurant.

## How the simulation works

- A world is generated in full from a seed before any policy runs: guests,
  menu choices, weather, events and vendor failures. Two policies on the same
  seed face exactly the same year, so their profit difference is the
  policy's effect alone.
- A run is 395 days: 365 scored days plus a 30-day settlement period.
- **Vendor delivery times are exogenous.** Vendors are sometimes late or miss
  a day, and neither the manager nor the policy controls when a truck arrives.
  The policy can only size safety stock and reorder triggers to absorb the
  delay (lead-time variance buffering). Rates come from
  outside estimates (D76) and are never tuned to make a policy look good or
  credited to one.
- A policy sees only what a manager would see: sales, the 86'd log, stock on
  hand, open orders, the calendar, noisy forecasts and vendor schedules. It
  never sees the world's hidden tables.
- The comparison arm is a competent par-level baseline, a careful manager
  following good standard practice.
- The score is **adjusted profit**, not food cost % alone. A low food cost can
  hide empty shelves, so lost sales and waste are counted too.

## Validation method

The project follows a validation protocol written before any benchmark
result was seen:

1. **Pre-registered hypothesis (H1, D77).** Lighthouse v2 earns more adjusted
   profit than the baseline over 30 paired seeds. It passes only if the lower
   bound of the two-sided 95% paired t-interval is above zero **and** the mean
   gain is at least 0.5% of baseline revenue.
2. **Development and benchmark seeds are separate.** Tuning uses development
   seeds 1000-1999 only. Benchmark seeds 9000-9999 are reserved, and the
   simulator refuses any benchmark seed outside the frozen set.
3. **Frozen benchmark (D83).** Benchmark v2 is frozen at the git tag
   `benchmark-v2`: seeds 9031-9060, the world model, the baseline, the
   evaluator, the H1 rule and the Lighthouse v2 policy. Any change creates a
   new benchmark version.
4. **Pinned environment.** Official runs happen only in GitHub Actions on
   `ubuntu-26.04`, CPython 3.13.18, numpy 2.5.4, scipy 1.16.3, PyYAML 6.0.3
   (`.github/workflows/benchmark-v2.yml`).
5. **A/A test first.** The baseline runs against itself on the benchmark
   seeds and must show zero difference before H1 runs.
6. **H1 runs once.** The H1 script stops if its report already exists.

`Spec.md` is the source of truth: design, the dated decision log (D-numbers
above), calibration and change history. `AGENTS.md` holds the rules for AI
coding agents working in the repo.

## Status

| Step | Status |
| --- | --- |
| Benchmark v2 frozen (tag `benchmark-v2`) | Done, 2026-12-01 |
| Benchmark v2 A/A test | **Passed**, 2026-12-02: every paired difference exactly $0 (`reports/benchmark_v2_aa.md`) |
| Benchmark v2 H1 | **Passed**, 2026-12-02; accepted 2026-12-03 (D84, `reports/benchmark_v2_h1.md`) |


**Benchmark v2 result.** On the 30 frozen benchmark seeds (9031-9060),
Lighthouse v2 earned **$18,729.71 more adjusted profit per seed** than the
baseline (95% CI $17,572.53 to $19,886.89). The pass bar was $15,810.46
(0.5% of baseline revenue), and Lighthouse came out ahead on all 30 seeds.
Most of the gain is fewer lost sales: lost sales fell by $28,957.70 per seed,
while waste rose by $1,838.91.


About 71% of the gain ($13,252.72 per seed) comes from lead-time variance
buffering, sizing stock against vendor delays the baseline leaves out by design; the rest ($5,476.99)
comes from the policy's other rules. That split is descriptive and is not
part of the H1 test. H1 assumes every late delivery is logged (D77). Both
runs used the pinned environment in GitHub Actions at tag `benchmark-v2`
(A/A run 46966683773, H1 run 47009811363).


Development runs on seeds 1001-1003 are in
`reports/m6_moors_v2_development.md`; they are for development only and are
not evidence for H1.

**Earlier work (Benchmark v1).** An earlier version of the simulator, with a
different 10-item menu, was benchmarked in a private development repository
(D66, D67). H1 passed there, with most of the gain coming from lead-time
variance buffering. That world used vendor failure rates about 10 times
harsher than the outside estimates adopted for v2 (D76), so v1 is not
comparable to v2. The v1 reports are kept in `reports/benchmark_v1_*.md` for
the record; the `benchmark-v1` tag is not in this repository, so v1 cannot
be re-run from here.

## Setup

Python 3.13 with the pinned packages:

```
pip install -r requirements.txt
```

Run the fast tests from the repository root (the same command CI runs):

```
python -m pytest -m "not slow" -q -p no:cacheprovider
```

Run the complete suite, including slow full-year simulations:

```
python -m pytest -q -p no:cacheprovider
```

## Running development comparisons

Development seeds only (1000-1999). A Moors run compares the baseline,
Lighthouse v2, and Lighthouse v2 with late-delivery planning turned off:

```
python scripts/run_m6.py --menu-profile moors_v2 --first 1001 --count 3 --workers 4
```

Each seed is a full simulated year per arm. The committed development run
took about 18 minutes per seed with 4 workers.

The official Benchmark v2 A/A and H1 are started by hand from the
**Benchmark v2** workflow in GitHub Actions. They check out the
`benchmark-v2` tag and run:

```
python scripts/run_benchmark_aa.py --benchmark v2 --workers 4
python scripts/run_h1.py --benchmark v2 --workers 4
```

Both scripts refuse to run if `simulator/` or `config/` differ from the tag.

## Layout

| Path | Contents |
| --- | --- |
| `config/config.yaml` | World, vendors, baseline, Lighthouse and seed-set settings |
| `config/moors_menu_v2.yaml` | A Night on the Moors menu, recipes, storage and Benchmark v2 seeds |
| `config/costs/` | Synthetic market-rate ingredient costs |
| `simulator/world.py` | Deterministic world generation from named RNG streams |
| `simulator/inventory.py` | Daily timeline: deliveries, thaw pulls, service, stockouts, waste |
| `simulator/baseline.py` | Par-level baseline policy |
| `simulator/lighthouse.py` | Brunik's Lighthouse policy |
| `simulator/evaluator.py` | Scoring: adjusted profit and supporting metrics |
| `simulator/runner.py` | Paired multi-seed runner and summaries |
| `scripts/` | Development runs and the benchmark scripts |
| `reports/` | Committed reports of every development and benchmark run |
| `docs/` | Lighthouse design notes |
| `results/` | Local SQLite outputs (not committed) |

## Writing a policy

A policy is any object with `name` and `decide(observation)`, returning
`simulator.OrderLine` purchase orders and `simulator.policy.PullLine` thaw
pulls for frozen items. Run it with
`simulator.run_simulation(connection, world, config, run_id, policy)` after
`simulator.create_schema(connection)`, or pass a
`simulator.runner.PolicySpec` to `run_many` for paired multi-seed runs. New
policies are developed on development seeds; a benchmark result for a new
policy needs its own pre-registration.

## License

MIT. See `LICENSE`.