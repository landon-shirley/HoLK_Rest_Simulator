"""M6: A/A harness, detectability estimate and run-level event impact on
development seeds (D10, D29, D38, D39).

Usage: python scripts/run_m6.py [--first 1001] [--count 30] [--workers 4]
           [--db results/m6_development.sqlite] [--report reports/m6_development.md]

Development seeds only. Benchmark seeds (9000-9999) are refused.
"""

import argparse
import sqlite3
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulator import load_config
from simulator.database import _git_code_version
from simulator.runner import BASELINE, PolicySpec, aa_test, run_many, summarize
from simulator.vendor_drift import DRIFT_OFF, WORLD_MODES

LABEL = "m6-development"
AA_POLICY = PolicySpec("baseline_b")
VARIANT = PolicySpec("baseline_buffer_32", settings={"safety_buffer": 0.32})  # D58: baseline 30% (D56) + 2 points
# D39/D40: detectability is re-run with Brunik's Lighthouse v0 before the freeze.
LIGHTHOUSE_V0 = PolicySpec(
    "lighthouse_v0", factory="simulator.lighthouse:LighthousePolicy", settings={"version": 0}
)
# D64: v1 = v0 without the D19 projection floor for chicken; measured against v0.
LIGHTHOUSE_V1 = PolicySpec(
    "lighthouse_v1", factory="simulator.lighthouse:LighthousePolicy", settings={"version": 1}
)
# D65: v2 = v1 plus vendor late-delivery hedging; measured against v1.
LIGHTHOUSE_V2 = PolicySpec(
    "lighthouse_v2", factory="simulator.lighthouse:LighthousePolicy", settings={"version": 2}
)


def paired_summary_from_differences(differences: list[float]) -> dict:
    """Mean and two-sided 95% paired t-interval (D20 A5) of differences."""
    from scipy.stats import t

    n = len(differences)
    mean = statistics.mean(differences)
    half = t.ppf(0.975, n - 1) * statistics.stdev(differences) / n**0.5
    return {
        "mean": mean,
        "ci_lower": mean - half,
        "ci_upper": mean + half,
        "better": sum(d > 0 for d in differences),
    }


def _money(value: float) -> str:
    return f"${value:,.2f}"


def run_moors(args, config, seeds):
    ablation = PolicySpec(
        "lighthouse_v2_no_late_hedge",
        factory="simulator.lighthouse:LighthousePolicy",
        settings={"version": 2, "late_hedge": False},
    )
    db_path = Path(args.db or "results/m6_moors_v2_development.sqlite")
    report = Path(args.report or "reports/m6_moors_v2_development.md")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    started = time.time()
    results = run_many(
        connection, seeds, config, "m6-moors-v2-development",
        [BASELINE, LIGHTHOUSE_V2, ablation],
        workers=args.workers,
        world_mode=args.world_mode,
    )
    elapsed = time.time() - started
    connection.close()
    lines = [
        "# Moors v2 development run (not a benchmark result)",
        "",
        f"- Seeds: {seeds[0]}-{seeds[-1]}",
        f"- Code version: {_git_code_version()}",
        f"- Runtime: {elapsed:.2f} seconds with {args.workers} worker(s)",
        "",
        "| Seed | Seconds | Arm | Adjusted profit | Revenue | Food cost % | Lost sales | Waste | Lighthouse v2 - baseline |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for result in results:
        runs = {run["policy"]: run["metrics"] for run in result["runs"]}
        difference = runs[LIGHTHOUSE_V2.name]["adjusted_profit"] - runs["baseline"]["adjusted_profit"]
        for policy in ("baseline", LIGHTHOUSE_V2.name, ablation.name):
            metrics = runs[policy]
            lines.append(
                f"| {result['seed']} | {result['elapsed_seconds']:.2f} | {policy} "
                f"| {_money(metrics['adjusted_profit'])} | {_money(metrics['revenue'])} "
                f"| {metrics['food_cost_pct']:.2f}% | {_money(metrics['lost_sales_dollars'])} "
                f"| {_money(metrics['waste'])} | {_money(difference)} |"
            )
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=1001)
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--db")
    parser.add_argument("--report")
    parser.add_argument("--menu-profile", choices=("moors_v2",))
    parser.add_argument(
        "--world-mode",
        choices=WORLD_MODES,
        default=DRIFT_OFF,
    )
    args = parser.parse_args()

    if args.world_mode != DRIFT_OFF and args.menu_profile is None:
        args.menu_profile = "moors_v2"
    config = load_config(menu_profile=args.menu_profile)
    seeds = list(range(args.first, args.first + args.count))
    dev = config["seed_policy"]["development"]
    if not all(dev["minimum"] <= seed <= dev["maximum"] for seed in seeds):
        raise SystemExit(
            f"Seeds must be development seeds {dev['minimum']}-{dev['maximum']}"
        )
    if args.menu_profile == "moors_v2":
        run_moors(args, config, seeds)
        return
    db_path = Path(args.db or "results/m6_development.sqlite")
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
        [BASELINE, AA_POLICY, VARIANT, LIGHTHOUSE_V0, LIGHTHOUSE_V1, LIGHTHOUSE_V2],
        event_impact=["baseline"],
        workers=args.workers,
    )
    elapsed = time.time() - started
    aa = summarize(connection, results, LABEL, AA_POLICY.name)
    power = summarize(connection, results, LABEL, VARIANT.name)
    v0 = summarize(connection, results, LABEL, LIGHTHOUSE_V0.name)
    v0_better = sum(
        c["difference"] > 0
        for result in results
        for c in result["comparisons"]
        if c["policy"] == LIGHTHOUSE_V0.name
    )
    versions = [LIGHTHOUSE_V0, LIGHTHOUSE_V1, LIGHTHOUSE_V2]
    version_summaries = {
        spec.name: summarize(connection, results, LABEL, spec.name) for spec in versions
    }
    # Each version against the one before it, paired by seed: the difference
    # of their differences against the same baseline run (D41).
    by_seed = [
        {c["policy"]: c["difference"] for c in result["comparisons"]}
        for result in results
    ]
    steps = {
        later.name: paired_summary_from_differences(
            [row[later.name] - row[earlier.name] for row in by_seed]
        )
        for earlier, later in zip(versions, versions[1:])
    }

    impact_rows = connection.execute(
        """
        SELECT event_id, metric, AVG(difference), MIN(difference), MAX(difference)
        FROM event_run_impact WHERE policy = 'baseline'
        GROUP BY event_id, metric ORDER BY event_id, metric
        """
    ).fetchall()
    connection.close()

    baseline_profits = [
        next(r for r in result["runs"] if r["policy"] == "baseline")["metrics"][
            "adjusted_profit"
        ]
        for result in results
    ]
    lines = [
        "# M6 development run: A/A, detectability, Lighthouse v0-v2, event impact",
        "",
        f"- Seeds: {seeds[0]}-{seeds[-1]} ({len(seeds)} development seeds, D38)",
        f"- Code version: {_git_code_version()}",
        f"- Runtime: {elapsed / 60:.1f} min with {args.workers} worker(s)",
        f"- Baseline adjusted profit per seed: mean {_money(statistics.mean(baseline_profits))}, "
        f"sd {_money(statistics.stdev(baseline_profits))}",
        "",
        "## A/A: baseline vs. baseline (D10, D39)",
        "",
        f"- Result: **{'PASS' if aa_test(aa) else 'FAIL'}**",
        f"- Every paired difference exactly zero: {aa['all_differences_zero']}",
        f"- Mean difference {_money(aa['mean_difference'])}; 95% CI "
        f"[{_money(aa['ci_lower'])}, {_money(aa['ci_upper'])}]; spans zero: {aa['ci_spans_zero']}",
        "",
        "## Detectability: baseline vs. baseline with 32% safety buffer (D39, D58)",
        "",
        f"- Mean paired difference (variant - baseline): {_money(power['mean_difference'])}",
        f"- Spread of paired differences (sd): {_money(power['sample_standard_deviation'])}",
        f"- 95% CI [{_money(power['ci_lower'])}, {_money(power['ci_upper'])}]",
        f"- D6 threshold, 0.5% of mean baseline revenue: {_money(power['threshold'])}",
        f"- Smallest improvement detectable with {power['n']} seeds "
        f"(two-sided 95%, {power['detection_power']:.0%} power): "
        f"{_money(power['minimum_detectable_effect'])}",
        f"- 30 seeds can detect a 0.5% improvement at this spread: "
        f"**{'YES' if power['can_detect_threshold'] else 'NO'}**",
        "",
        "## Brunik's Lighthouse v0 vs. baseline (D41: stockout-aware demand only)",
        "",
        f"- Mean paired difference (v0 - baseline): {_money(v0['mean_difference'])}; "
        f"better on {v0_better}/{v0['n']} seeds",
        f"- 95% CI [{_money(v0['ci_lower'])}, {_money(v0['ci_upper'])}]",
        f"- Spread of paired differences (sd): {_money(v0['sample_standard_deviation'])}",
        f"- Smallest improvement detectable at v0's spread with {v0['n']} seeds "
        f"(two-sided 95%, {v0['detection_power']:.0%} power): "
        f"{_money(v0['minimum_detectable_effect'])}",
        f"- D6 test shape (development seeds, not an H1 result): CI lower bound above zero "
        f"**{'YES' if v0['ci_lower'] > 0 else 'NO'}**; mean at least 0.5% of baseline revenue "
        f"({_money(v0['threshold'])}) **{'YES' if v0['mean_difference'] >= v0['threshold'] else 'NO'}**",
        "",
    ]
    edges = {
        LIGHTHOUSE_V1.name: ("v0", "D64: no D19 floor for chicken"),
        LIGHTHOUSE_V2.name: ("v1", "D65: vendor late-delivery hedging"),
    }
    for spec in versions[1:]:
        summary = version_summaries[spec.name]
        step = steps[spec.name]
        previous, edge = edges[spec.name]
        version = spec.name.removeprefix("lighthouse_")
        lines += [
            f"## Brunik's Lighthouse {version} ({edge})",
            "",
            f"- {version} - {previous} (the edge it adds, D41): {_money(step['mean'])}; "
            f"95% CI [{_money(step['ci_lower'])}, {_money(step['ci_upper'])}]; "
            f"better on {step['better']}/{len(by_seed)} seeds",
            f"- {version} - baseline: {_money(summary['mean_difference'])}; "
            f"95% CI [{_money(summary['ci_lower'])}, {_money(summary['ci_upper'])}]; "
            f"sd {_money(summary['sample_standard_deviation'])}",
            f"- D6 test shape (development seeds, not an H1 result): CI lower bound above zero "
            f"**{'YES' if summary['ci_lower'] > 0 else 'NO'}**; mean at least 0.5% of baseline revenue "
            f"({_money(summary['threshold'])}) **{'YES' if summary['mean_difference'] >= summary['threshold'] else 'NO'}**",
            "",
        ]
    lines += [
        "## Per-seed paired differences",
        "",
        "| Seed | Baseline profit | A/A difference | 32% buffer difference | Lighthouse v0 difference | Lighthouse v1 difference | Lighthouse v2 difference |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        by_policy = {c["policy"]: c for c in result["comparisons"]}
        lines.append(
            f"| {result['seed']} | {_money(by_policy[AA_POLICY.name]['baseline_profit'])} "
            f"| {_money(by_policy[AA_POLICY.name]['difference'])} "
            f"| {_money(by_policy[VARIANT.name]['difference'])} "
            f"| {_money(by_policy[LIGHTHOUSE_V0.name]['difference'])} "
            f"| {_money(by_policy[LIGHTHOUSE_V1.name]['difference'])} "
            f"| {_money(by_policy[LIGHTHOUSE_V2.name]['difference'])} |"
        )
    lines += [
        "",
        "## Run-level event impact on the baseline (D29)",
        "",
        "Same seed and policy, holiday world minus no-event world. Window rows "
        "cover the event's own days; `all_events` is the whole-run adjusted "
        "profit difference, since stock carries over after an event.",
        "",
        "| Event | Metric | Mean | Min | Max |",
        "| --- | --- | --- | --- | --- |",
    ]
    for event_id, metric, mean, low, high in impact_rows:
        fmt = (lambda v: f"{v:,.1f}") if metric.endswith("stockouts") else _money
        lines.append(f"| {event_id} | {metric} | {fmt(mean)} | {fmt(low)} | {fmt(high)} |")
    report = Path(args.report or "reports/m6_development.md")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
