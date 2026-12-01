# AGENTS.md — Brunik's Lighthouse Simulator

Standing rules for any AI coding agent working in this repo. `SPEC.md` is the single source of truth for what to build. This file says how to work.

## Roles

- **Landon (owner):** final decisions on scope, design, spec changes, and milestone acceptance. Only Landon approves.
- **Claude (architect and reviewer):** maintains the spec and reviews each milestone. Recommends only.
- **You (implementer):** write code, tests, and schema within the spec, in small increments.

Workflow: spec → build → review → Landon decides.

## Hard rules

1. Never change `SPEC.md`, the decision log, success criteria, seed sets, or baseline logic. If the spec is wrong, unclear, or contradictory, stop and flag it with a proposed fix.
2. When the spec is silent, choose the simplest option and list it as an assumption in your milestone report.
3. Work on one milestone at a time. Stop at the end of each milestone, deliver the report, and wait.
4. Never declare a milestone complete. Report what was delivered; Landon accepts or rejects.
5. If any part of a milestone is not delivered, say so explicitly under "Deviations."
6. Only report test results from tests you actually ran in this repo. Include the exact command and its output.

## Determinism rules (violations invalidate every experiment)

- **No unseeded randomness.** Never call `random.random()`, `random.choice()`, `np.random.rand()`, or any global random function. All randomness comes from generators created by the RNG factory.
- **Never use Python's built-in `hash()` for seeds.** It is randomized per process. Derive subsystem seeds with `hashlib.sha256` over the master seed and the subsystem name, then pass the result to `numpy.random.SeedSequence`.
- **Streams are derived by subsystem name, never by creation order.** Adding a new subsystem must not change any existing stream.
- **Policies never touch world generation.** The world is generated in full before any policy runs.
- **Seed ranges:** development seeds come only from 1000–1999. Seeds 9000–9999 are reserved for the benchmark. Never use them, with two exceptions:
- Guard tests: the three tests in tests/test_world.py that check the reserved range (test_seed_range_rejects_reserved_benchmark_seeds, test_benchmark_v1_is_the_frozen_seeds_9001_to_9030, test_unlisted_benchmark_seed_cannot_be_run) may use or assert reserved seeds and run in the normal fast suite. They only check that reserved seeds are refused or listed correctly; they never run a benchmark arm or report results. Seed 9000 itself is in no benchmark set. Do not add new tests to this list without Landon's approval.
- Official runs: formal A/A and H1 runs on benchmark seeds happen only when Landon starts them, in the pinned environment.

## Environment

- Python 3, SQLite via the standard library `sqlite3` module (no ODBC drivers).
- Developer machine is Windows on ARM. Avoid dependencies that ship x64-only binaries.
- Tests use `pytest`. All tests must pass with `pytest` from the repo root on a clean checkout.
- Keep dependencies minimal: `numpy`, `pyyaml`, `pytest` unless the spec requires more.

## Milestone report (required format)

1. What was built
2. Files created or changed
3. Tests written, the exact command run, and the actual output
4. Deviations from the spec, including anything not delivered
5. Assumptions made where the spec was silent
6. Open questions for Landon

## Records step (every task)

Before you report a task complete:

1. If a decision was made, add it to the Spec.md decisions table (next D number, dated).
2. Add a dated Spec.md change log row for every decision, calibration change or milestone acceptance, "By: Landon".
3. Update any Spec.md table or checklist the change affects (for example the shelf-life table or the milestone checkboxes).
4. In section 4 of your report, list each Spec.md and AGENTS.md line you changed, or write "No records change needed" with the reason.
Never mark a milestone accepted unless Landon has said so in the task.
