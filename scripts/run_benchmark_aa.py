"""A/A test on Benchmark30_v1 (D10, D39, D66).

Runs the baseline against an identical baseline on the frozen benchmark
seeds, and the D39/D58 detectability check (baseline at 32% safety buffer
against the 30% baseline). No Brunik's Lighthouse run: that is H1.

Refuses to run unless simulator/ and config/ match the benchmark-v1 tag.

Usage: python scripts/run_benchmark_aa.py [--workers 4]
           [--db results/benchmark_v1_aa.sqlite] [--report reports/benchmark_v1_aa.md]
"""

import argparse
import sqlite3
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulator import load_config
from simulator.database import _git_code_version
from simulator.runner import BASELINE, PolicySpec, aa_test, run_many, summarize

LABEL = "benchmark-v1-aa"
TAG = "benchmark-v1"
AA_POLICY = PolicySpec("baseline_b")
VARIANT = PolicySpec("baseline_buffer_32", settings={"safety_buffer": 0.32})  # D58


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _frozen_code_matches(tag: str = TAG) -> str:
    """The tag's commit, if simulator/ and config/ match it exactly."""
    commit = subprocess.run(
        ["git", "rev-parse", f"{tag}^{{commit}}"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if commit.returncode:
        raise SystemExit(f"Benchmark tag {tag} does not exist; refusing to run")
    commit = commit.stdout.strip()
    changed = subprocess.run(
        ["git", "diff", "--quiet", tag, "--", "simulator", "config"], cwd=ROOT
    ).returncode
    dirty = subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--", "simulator", "config"], cwd=ROOT
    ).returncode
    if changed or dirty:
        raise SystemExit(f"simulator/ or config/ differ from {tag}; refusing to run")
    return commit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", choices=("v1", "v2", "sm1"), default="v1")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--db")
    parser.add_argument("--report")
    args = parser.parse_args()

    tag = "sm1-v1" if args.benchmark == "sm1" else f"benchmark-{args.benchmark}"
    label = f"{tag}-aa"
    frozen_commit = _frozen_code_matches(tag)
    config = load_config(
        menu_profile="moors_v2" if args.benchmark in ("v2", "sm1") else None
    )
    benchmark = config[f"benchmark_{args.benchmark}"]
    seeds = list(benchmark["seeds"])

    db_path = Path(args.db or f"results/benchmark_{args.benchmark}_aa.sqlite")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    started = time.time()
    results = run_many(
        connection,
        seeds,
        config,
        label,
        [BASELINE, AA_POLICY, VARIANT],
        seed_set="benchmark",
        workers=args.workers,
        world_mode="sm1a" if args.benchmark == "sm1" else "drift-off",
        selected_benchmark=args.benchmark,
        keep_item_rows=False,
    )
    elapsed = time.time() - started
    aa = summarize(connection, results, label, AA_POLICY.name, seed_set="benchmark")
    power = summarize(connection, results, label, VARIANT.name, seed_set="benchmark")
    versions = {
        row[0]
        for row in connection.execute(
            "SELECT DISTINCT benchmark_version FROM simulation_runs"
        )
    }
    connection.close()

    baseline_profits = [
        next(r for r in result["runs"] if r["policy"] == "baseline")["metrics"][
            "adjusted_profit"
        ]
        for result in results
    ]
    passed = aa_test(aa)
    lines = [
        f"# Benchmark {args.benchmark} A/A test (D10)",
        "",
        f"- Benchmark: {benchmark['version']} (tag {tag}, commit {frozen_commit}); "
        f"simulator/ and config/ match the tag",
        f"- Seeds: Benchmark30_{args.benchmark}, {seeds[0]}-{seeds[-1]} ({len(seeds)} seeds); "
        f"benchmark_version recorded on every run: {sorted(versions)}",
        f"- Code version: {_git_code_version()}",
        f"- Runtime: {elapsed / 60:.1f} min with {args.workers} worker(s)",
        f"- Baseline adjusted profit per seed: mean {_money(statistics.mean(baseline_profits))}, "
        f"sd {_money(statistics.stdev(baseline_profits))}",
        "",
        "## A/A: baseline vs. baseline (D10, D39)",
        "",
        f"- Result: **{'PASS' if passed else 'FAIL'}**",
        f"- Every paired difference exactly zero: {aa['all_differences_zero']}",
        f"- Mean difference {_money(aa['mean_difference'])}; 95% CI "
        f"[{_money(aa['ci_lower'])}, {_money(aa['ci_upper'])}]; spans zero: {aa['ci_spans_zero']}",
        "",
        "## Detectability: baseline at 32% vs. 30% safety buffer (D39, D58)",
        "",
        f"- Mean paired difference (variant - baseline): {_money(power['mean_difference'])}",
        f"- Spread of paired differences (sd): {_money(power['sample_standard_deviation'])}",
        f"- D6 threshold, 0.5% of mean baseline revenue: {_money(power['threshold'])}",
        f"- Smallest improvement detectable with {power['n']} seeds "
        f"(two-sided 95%, {power['detection_power']:.0%} power): "
        f"{_money(power['minimum_detectable_effect'])}",
        f"- 30 seeds can detect a 0.5% improvement at this spread: "
        f"**{'YES' if power['can_detect_threshold'] else 'NO'}**",
        "",
        "## Per-seed paired differences",
        "",
        "| Seed | Baseline profit | A/A difference | 32% buffer difference |",
        "| --- | --- | --- | --- |",
    ]
    for result in results:
        by_policy = {c["policy"]: c for c in result["comparisons"]}
        lines.append(
            f"| {result['seed']} | {_money(by_policy[AA_POLICY.name]['baseline_profit'])} "
            f"| {_money(by_policy[AA_POLICY.name]['difference'])} "
            f"| {_money(by_policy[VARIANT.name]['difference'])} |"
        )
    report = Path(args.report or f"reports/benchmark_{args.benchmark}_aa.md")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
