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


def _report_title(benchmark: str) -> str:
    if benchmark == "sm1":
        return "# H-SM1 on the SM-1 benchmark (D86)"
    return f"# H1 on Benchmark {benchmark} (D4, D6)"


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _frozen_commit(tag: str = TAG) -> str:
    commit = subprocess.run(
        ["git", "rev-parse", f"{tag}^{{commit}}"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if commit.returncode:
        raise SystemExit(f"Benchmark tag {tag} does not exist; refusing to run")
    commit = commit.stdout.strip()
    for base in (tag, "HEAD"):
        if subprocess.run(
            ["git", "diff", "--quiet", base, "--", "simulator", "config"], cwd=ROOT
        ).returncode:
            raise SystemExit(f"simulator/ or config/ differ from {base}; refusing to run")
    return commit


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", choices=("v1", "v2", "sm1"), default="v1")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()

    tag = "sm1-v1" if args.benchmark == "sm1" else f"benchmark-{args.benchmark}"
    label = f"{tag}-h1"
    report = ROOT / "reports" / f"benchmark_{args.benchmark}_h1.md"
    aa_report = ROOT / "reports" / f"benchmark_{args.benchmark}_aa.md"
    db = ROOT / "results" / f"benchmark_{args.benchmark}_h1.sqlite"
    if args.benchmark in ("v2", "sm1"):
        frozen_commit = _frozen_commit(tag)
    if report.exists():
        raise SystemExit(f"{report.name} exists: H1 runs once (D9)")
    if not aa_report.exists() or "- Result: **PASS**" not in aa_report.read_text():
        raise SystemExit(f"The Benchmark {args.benchmark} A/A test must pass before H1 (D10)")
    if args.benchmark == "v1":
        frozen_commit = _frozen_commit(tag)

    config = load_config(
        menu_profile="moors_v2" if args.benchmark in ("v2", "sm1") else None
    )
    benchmark = config[f"benchmark_{args.benchmark}"]
    seeds = list(benchmark["seeds"])
    version = config["lighthouse"]["version"]
    lighthouse = PolicySpec(
        f"lighthouse_v{version}", factory="simulator.lighthouse:LighthousePolicy"
    )

    policies = [BASELINE, lighthouse]
    ablation = PolicySpec(
        "lighthouse_v2_no_late_hedge",
        factory="simulator.lighthouse:LighthousePolicy",
        settings={"late_hedge": False},
    )
    if args.benchmark in ("v2", "sm1"):
        policies.append(ablation)
    db.parent.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    connection = sqlite3.connect(db)
    started = time.time()
    results = run_many(
        connection, seeds, config, label, policies,
        seed_set="benchmark", workers=args.workers,
        world_mode="sm1a" if args.benchmark == "sm1" else "drift-off",
        selected_benchmark=args.benchmark,
        keep_item_rows=args.benchmark == "sm1",
    )
    elapsed = time.time() - started
    summary = summarize(connection, results, label, lighthouse.name, seed_set="benchmark")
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
        if c["policy"] == lighthouse.name
    )
    lines = [
        _report_title(args.benchmark),
        "",
        f"- Benchmark: {benchmark['version']} (tag {tag}, commit {frozen_commit}); "
        "simulator/ and config/ match the tag",
        f"- Seeds: Benchmark30_{args.benchmark}, {seeds[0]}-{seeds[-1]} ({len(seeds)} seeds); "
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
    if args.benchmark in ("v2", "sm1"):
        from simulator.evaluator import paired_summary
        comparisons = [{c["policy"]: c for c in result["comparisons"]} for result in results]
        buffering = [
            row[lighthouse.name]["difference"] - row[ablation.name]["difference"]
            for row in comparisons
        ]
        remainder = [row[ablation.name]["difference"] for row in comparisons]
        revenues = [row[lighthouse.name]["baseline_revenue"] for row in comparisons]
        lines += ["", "## Descriptive, not part of H1", ""]
        for title, differences in (("Lead-time variance buffering", buffering), ("Other policy rules", remainder)):
            part = paired_summary(differences, revenues)
            lines.append(
                f"- {title}: mean {_money(part['mean_difference'])}; 95% CI "
                f"[{_money(part['ci_lower'])}, {_money(part['ci_upper'])}]"
            )
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
