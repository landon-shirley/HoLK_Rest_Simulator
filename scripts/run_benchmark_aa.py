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


def _frozen_code_matches() -> str:
    """The tag's commit, if simulator/ and config/ match it exactly."""
    commit = subprocess.run(
        ["git", "rev-parse", f"{TAG}^{{commit}}"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.strip()
    changed = subprocess.run(
        ["git", "diff", "--quiet", TAG, "--", "simulator", "config"], cwd=ROOT
    ).returncode
    dirty = subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--", "simulator", "config"], cwd=ROOT
    ).returncode
    if changed or dirty:
        raise SystemExit(f"simulator/ or config/ differ from {TAG}; refusing to run")
    return commit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--db", default="results/benchmark_v1_aa.sqlite")
    parser.add_argument("--report", default="reports/benchmark_v1_aa.md")
    args = parser.parse_args()

    frozen_commit = _frozen_code_matches()
    config = load_config()
    benchmark = config["benchmark_v1"]
    seeds = list(benchmark["seeds"])

    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    started = time.time()
    results = run_many(
        connection,
        seeds,
        config,
        LABEL,
        [BASELINE, AA_POLICY, VARIANT],
        seed_set="benchmark",
        workers=args.workers,
    )
    elapsed = time.time() - started
    aa = summarize(connection, results, LABEL, AA_POLICY.name, seed_set="benchmark")
    power = summarize(connection, results, LABEL, VARIANT.name, seed_set="benchmark")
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
        "# Benchmark v1 A/A test (D10)",
        "",
        f"- Benchmark: {benchmark['version']} (tag {TAG}, commit {frozen_commit}); "
        f"simulator/ and config/ match the tag",
        f"- Seeds: Benchmark30_v1, {seeds[0]}-{seeds[-1]} ({len(seeds)} seeds); "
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
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
