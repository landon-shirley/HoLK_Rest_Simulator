"""H1 on Benchmark30_v1 (D4, D6, D10, D66).

Brunik's Lighthouse (the version set in the frozen config) against the
baseline on the frozen benchmark seeds, paired by seed. H1 passes only if the
95% CI lower bound of the paired differences is above zero and the mean is at
least 0.5% of mean baseline revenue (D6; evaluator.paired_summary "pass").

Runs once: refuses if the report already exists, if the A/A report is missing
or did not pass, or if simulator/ or config/ differ from the benchmark-v1 tag.

Usage: python scripts/run_h1.py [--workers 4]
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
from simulator.runner import BASELINE, PolicySpec, run_many, summarize

LABEL = "benchmark-v1-h1"
TAG = "benchmark-v1"
AA_REPORT = ROOT / "reports" / "benchmark_v1_aa.md"
REPORT = ROOT / "reports" / "benchmark_v1_h1.md"
DB = ROOT / "results" / "benchmark_v1_h1.sqlite"


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _frozen_commit() -> str:
    commit = subprocess.run(
        ["git", "rev-parse", f"{TAG}^{{commit}}"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.strip()
    for base in (TAG, "HEAD"):
        if subprocess.run(
            ["git", "diff", "--quiet", base, "--", "simulator", "config"], cwd=ROOT
        ).returncode:
            raise SystemExit(f"simulator/ or config/ differ from {base}; refusing to run")
    return commit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    if REPORT.exists():
        raise SystemExit(f"{REPORT.name} exists: H1 runs once (D9)")
    if not AA_REPORT.exists() or "- Result: **PASS**" not in AA_REPORT.read_text():
        raise SystemExit("The Benchmark v1 A/A test must pass before H1 (D10)")
    frozen_commit = _frozen_commit()

    config = load_config()
    benchmark = config["benchmark_v1"]
    seeds = list(benchmark["seeds"])
    version = config["lighthouse"]["version"]
    lighthouse = PolicySpec(
        f"lighthouse_v{version}", factory="simulator.lighthouse:LighthousePolicy"
    )

    DB.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        DB.unlink()
    connection = sqlite3.connect(DB)
    started = time.time()
    results = run_many(
        connection, seeds, config, LABEL, [BASELINE, lighthouse],
        seed_set="benchmark", workers=args.workers,
    )
    elapsed = time.time() - started
    summary = summarize(connection, results, LABEL, lighthouse.name, seed_set="benchmark")
    versions = sorted(
        {row[0] for row in connection.execute("SELECT DISTINCT benchmark_version FROM simulation_runs")}
    )
    connection.close()

    runs = {
        policy: [
            next(r for r in result["runs"] if r["policy"] == policy)["metrics"]
            for result in results
        ]
        for policy in ("baseline", lighthouse.name)
    }

    def mean(policy: str, key: str) -> float:
        return statistics.mean(m[key] for m in runs[policy])

    better = sum(
        c["difference"] > 0 for r in results for c in r["comparisons"]
    )
    lines = [
        "# H1 on Benchmark v1 (D4, D6)",
        "",
        f"- Benchmark: {benchmark['version']} (tag {TAG}, commit {frozen_commit}); "
        "simulator/ and config/ match the tag",
        f"- Seeds: Benchmark30_v1, {seeds[0]}-{seeds[-1]} ({len(seeds)} seeds); "
        f"benchmark_version on every run: {versions}",
        f"- Policy under test: Brunik's Lighthouse v{version} (frozen config); reference: baseline",
        f"- Code version: {_git_code_version()}",
        f"- Runtime: {elapsed / 60:.1f} min with {args.workers} worker(s)",
        "",
        "## Result",
        "",
        f"- H1: **{'PASS' if summary['pass'] else 'FAIL'}**",
        f"- (a) 95% CI lower bound above zero: [{_money(summary['ci_lower'])}, "
        f"{_money(summary['ci_upper'])}] -> **{'YES' if summary['ci_lower'] > 0 else 'NO'}**",
        f"- (b) Mean improvement {_money(summary['mean_difference'])} at least 0.5% of mean "
        f"baseline revenue ({_money(summary['threshold'])}) -> "
        f"**{'YES' if summary['mean_difference'] >= summary['threshold'] else 'NO'}**",
        f"- Seeds where Lighthouse earned more: {better}/{len(seeds)}; "
        f"sd of paired differences {_money(summary['sample_standard_deviation'])}",
        "",
        "## Supporting metrics (mean per seed, days 1-395)",
        "",
        "| Metric | Baseline | Lighthouse | Difference |",
        "| --- | --- | --- | --- |",
    ]
    for key, label in (
        ("adjusted_profit", "Adjusted profit"),
        ("revenue", "Revenue"),
        ("purchases", "Ingredient purchases"),
        ("waste", "Waste"),
        ("lost_sales_dollars", "Lost sales"),
        ("stockout_count", "Stockouts (86'd item-dayparts)"),
    ):
        base, light = mean("baseline", key), mean(lighthouse.name, key)
        fmt = (lambda v: f"{v:,.1f}") if key == "stockout_count" else _money
        lines.append(f"| {label} | {fmt(base)} | {fmt(light)} | {fmt(light - base)} |")
    lines += [
        "",
        "## Per-seed paired differences",
        "",
        "| Seed | Baseline profit | Lighthouse - baseline |",
        "| --- | --- | --- |",
    ]
    for result in results:
        c = result["comparisons"][0]
        lines.append(
            f"| {result['seed']} | {_money(c['baseline_profit'])} | {_money(c['difference'])} |"
        )
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
