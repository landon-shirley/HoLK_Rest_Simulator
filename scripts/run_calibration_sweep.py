"""Baseline calibration sweep on development seeds (D12, D24).

Each variant changes one baseline setting from the current config and is
compared, seed by seed, against the current baseline on the same worlds.
This measures options only; Landon chooses the calibrated values.

Usage: python scripts/run_calibration_sweep.py [--first 1001] [--count 30]
           [--workers 4] [--chunk-size 3] [--round 5] [--db results/calibration_sweep.sqlite]
           [--report reports/calibration_sweep_development.md]

Variants run in chunks (the baseline plus --chunk-size variants per chunk);
each chunk is saved to results/calibration_sweep/ when it finishes, and a
rerun skips chunks already saved, so a stopped sweep resumes. The baseline
is deterministic, so every chunk's baseline run must be identical.
"""

import argparse
import json
import sqlite3
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulator import load_config
from simulator.database import _git_code_version, create_schema
from simulator.runner import BASELINE, PolicySpec, run_many, summarize

LABEL = "calibration-sweep"
ROUNDS = {
    # Round 1: first sweep around the placeholder settings (report in
    # reports/calibration_sweep_development.md, commit 32f4128).
    1: (
        [("safety_buffer", v) for v in (0.06, 0.08, 0.12, 0.14, 0.16)]
        + [("protein_safety_buffer", v) for v in (0.0, 0.10)]
        + [("saturday_seafood_buffer", v) for v in (0.0, 0.05, 0.15, 0.20)]
        + [("trailing_weeks", v) for v in (3, 6)]
        + [("calendar_adjustment", True)]
    ),
    # Round 2 (D44): after the D43 Saturday fix and the 3-week window, find
    # where the general safety buffer peaks and re-check the Saturday level.
    2: (
        [("safety_buffer", v) for v in (0.16, 0.18, 0.20, 0.22, 0.25, 0.30)]
        + [("saturday_seafood_buffer", v) for v in (0.0, 0.05, 0.15, 0.20)]
    ),
    # Round 3: after the world changes D45-D51 (meat vendor, frozen chicken,
    # 7-day beef, 7% meat lateness, 2-case chicken backup).
    3: (
        [("safety_buffer", v) for v in (0.12, 0.15, 0.18, 0.22, 0.26, 0.30)]
        + [("saturday_seafood_buffer", v) for v in (0.0, 0.05)]
        + [("protein_safety_buffer", v) for v in (0.0, 0.10)]
    ),
    # Round 4: the round-3 safety-buffer curve still rose at 0.30; find its peak.
    4: [("safety_buffer", v) for v in (0.35, 0.40, 0.45, 0.50, 0.60, 0.75)],
    # Round 5: after D53 (garnish and side rule) and D54 (7-day long-life
    # cover), re-find the safety-buffer peak and re-check Saturday seafood.
    5: (
        [("safety_buffer", v) for v in (0.05, 0.15, 0.20, 0.30, 0.40, 0.50)]
        + [("saturday_seafood_buffer", v) for v in (0.0, 0.05)]
    ),
}


def _spec(setting: str, value) -> PolicySpec:
    tag = str(value).replace(".", "p").lower()
    return PolicySpec(f"{setting}_{tag}", settings={setting: value})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=1001)
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--chunk-size", type=int, default=3)
    parser.add_argument("--round", type=int, default=5, choices=sorted(ROUNDS))
    parser.add_argument("--db", default=None)
    parser.add_argument("--report", default=None)
    args = parser.parse_args()
    suffix = "" if args.round == 1 else f"_round{args.round}"
    args.db = args.db or f"results/calibration_sweep{suffix}.sqlite"
    args.report = args.report or f"reports/calibration_sweep{suffix}_development.md"
    VARIANTS = ROUNDS[args.round]

    config = load_config()
    seeds = list(range(args.first, args.first + args.count))
    dev = config["seed_policy"]["development"]
    if not all(dev["minimum"] <= s <= dev["maximum"] for s in seeds):
        raise SystemExit("Development seeds only")
    specs = [BASELINE] + [_spec(setting, value) for setting, value in VARIANTS]

    chunk_dir = Path(args.db).with_suffix("")
    chunk_dir.mkdir(parents=True, exist_ok=True)
    variants = specs[1:]
    chunks = [
        variants[i : i + args.chunk_size]
        for i in range(0, len(variants), args.chunk_size)
    ]
    elapsed = 0.0
    chunk_results = []
    for index, chunk in enumerate(chunks):
        path = chunk_dir / f"chunk_{index:02d}.json"
        names = [spec.name for spec in chunk]
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["seeds"] == seeds and saved["policies"] == names:
                print(f"chunk {index}: reusing {path}", flush=True)
                chunk_results.append(saved["results"])
                elapsed += saved["elapsed"]
                continue
        started = time.time()
        raw = run_many(
            sqlite3.connect(":memory:"),
            seeds,
            config,
            LABEL,
            [BASELINE, *chunk],
            workers=args.workers,
        )
        taken = time.time() - started
        kept = [
            {"seed": r["seed"], "runs": r["runs"], "comparisons": r["comparisons"]}
            for r in raw
        ]
        path.write_text(
            json.dumps(
                {"seeds": seeds, "policies": names, "elapsed": taken, "results": kept}
            ),
            encoding="utf-8",
        )
        print(f"chunk {index}: {names} done in {taken / 60:.1f} min", flush=True)
        chunk_results.append(kept)
        elapsed += taken

    results = []
    for position, seed in enumerate(seeds):
        per_seed = [chunk[position] for chunk in chunk_results]
        assert all(r["seed"] == seed for r in per_seed)
        baselines = [
            next(run for run in r["runs"] if run["policy"] == "baseline")["metrics"]
            for r in per_seed
        ]
        if any(b != baselines[0] for b in baselines):
            raise SystemExit(f"Seed {seed}: baseline differs between chunks")
        runs = [per_seed[0]["runs"][0]] + [
            run for r in per_seed for run in r["runs"] if run["policy"] != "baseline"
        ]
        comparisons = [c for r in per_seed for c in r["comparisons"]]
        results.append({"seed": seed, "runs": runs, "comparisons": comparisons})

    db_path = Path(args.db)
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    create_schema(connection)

    def mean_metric(policy: str, key: str) -> float:
        return statistics.mean(
            next(r for r in result["runs"] if r["policy"] == policy)["metrics"][key]
            for result in results
        )

    current = {k: config["baseline"][k] for k, _ in VARIANTS}
    lines = [
        f"# Baseline calibration sweep, round {args.round} (development seeds)",
        "",
        f"- Seeds: {seeds[0]}-{seeds[-1]} ({len(seeds)} seeds); worlds include the D30 holidays",
        f"- Code version: {_git_code_version()}",
        f"- Runtime: {elapsed / 60:.1f} min with {args.workers} worker(s), "
        f"in chunks of {args.chunk_size} variants",
        f"- Current baseline settings: {json.dumps(current)}",
        "- Each row changes one setting; differences are variant minus current "
        "baseline, paired by seed. Means are per seed over 395 days.",
        "",
        "| Variant | Mean profit difference | 95% CI | Seeds better | Revenue | Waste | Lost sales | Stockouts |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
        f"| current baseline | — | — | — | ${mean_metric('baseline', 'revenue'):,.0f} "
        f"| ${mean_metric('baseline', 'waste'):,.0f} "
        f"| ${mean_metric('baseline', 'lost_sales_dollars'):,.0f} "
        f"| {mean_metric('baseline', 'stockout_count'):,.0f} |",
    ]
    for spec in specs[1:]:
        summary = summarize(connection, results, LABEL, spec.name)
        better = sum(
            c["difference"] > 0
            for r in results
            for c in r["comparisons"]
            if c["policy"] == spec.name
        )
        (setting, value), = spec.settings.items()
        lines.append(
            f"| {setting} = {value} | ${summary['mean_difference']:,.0f} "
            f"| [${summary['ci_lower']:,.0f}, ${summary['ci_upper']:,.0f}] "
            f"| {better}/{summary['n']} "
            f"| ${mean_metric(spec.name, 'revenue'):,.0f} "
            f"| ${mean_metric(spec.name, 'waste'):,.0f} "
            f"| ${mean_metric(spec.name, 'lost_sales_dollars'):,.0f} "
            f"| {mean_metric(spec.name, 'stockout_count'):,.0f} |"
        )
    connection.close()
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
