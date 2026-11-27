"""Compare simulator outcomes under two ingredient cost sources (D69).

Usage: python scripts/compare_cost_sources.py [--first 1001] [--count 10]
           [--workers 4] [--price-list config/costs/market_rate_2026-11.csv]
           [--cost-profile config/benchmark_v2_preview.yaml]
           [--report reports/cost_source_comparison.md]

Runs the baseline and Brunik's Lighthouse v2 on the same development seeds
twice: with the Phase 1A costs in config.yaml, and with the price list
(today the market-rate price list). Reports per-policy outcomes, the
Lighthouse - baseline difference under each, per-dish plate cost, and checks
that ordering and sales are identical (costs change dollars, not decisions).

Development seeds only. Benchmark seeds (9000-9999) are refused.
"""

import argparse
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulator import load_config  # noqa: E402
from simulator.costs import entree_items, per_entree_allowance, with_cost_source  # noqa: E402
from simulator.runner import BASELINE, PolicySpec, run_many  # noqa: E402

LIGHTHOUSE_V2 = PolicySpec(
    "lighthouse_v2", factory="simulator.lighthouse:LighthousePolicy", settings={"version": 2}
)
METRICS = (
    ("adjusted_profit", "Adjusted profit", "money"),
    ("revenue", "Revenue", "money"),
    ("purchases", "Purchases", "money"),
    ("waste", "Waste", "money"),
    ("food_cost_pct", "Food cost %", "pct"),
    ("lost_sales_dollars", "Lost sales", "money"),
    ("stockout_count", "Stockouts", "count"),
)
# Metrics that depend only on quantities; they must match across cost sources.
QUANTITY_METRICS = ("revenue", "stockout_count", "lost_sales_count", "fill_rate", "substitution_rate")


def fmt(value: float, kind: str) -> str:
    if kind == "money":
        return f"${value:,.0f}"
    if kind == "pct":
        return f"{value:.1f}%"
    return f"{value:,.1f}"


def signed(value: float, kind: str) -> str:
    sign = "+" if value >= 0 else "-"
    if kind == "pct":
        return f"{sign}{abs(value):.1f} pts"
    return sign + fmt(abs(value), kind)


def plate_costs(config: dict) -> dict[str, float]:
    costs = {i: ing["unit_cost"] for i, ing in config["inventory"]["ingredients"].items()}
    return {
        item: sum(q * costs[i] for i, q in recipe.items())
        for item, recipe in config["inventory"]["recipes"].items()
    }


def run(config: dict, seeds: list[int], label: str, workers: int) -> dict[str, list[dict]]:
    with tempfile.TemporaryDirectory() as tmp:
        connection = sqlite3.connect(Path(tmp) / "runs.sqlite")
        results = run_many(
            connection, seeds, config, label, [BASELINE, LIGHTHOUSE_V2], workers=workers
        )
        connection.close()
    by_policy: dict[str, list[dict]] = {"baseline": [], "lighthouse_v2": []}
    for result in results:
        for item in result["runs"]:
            by_policy[item["policy"]].append(item["metrics"])
    return by_policy


def mean(rows: list[dict], key: str) -> float:
    return statistics.mean(float(row[key]) for row in rows)


def load_cost_profile(config: dict, path: str | Path) -> dict:
    """Apply a cost-only preview profile without modifying the base config."""
    with Path(path).open(encoding="utf-8") as handle:
        profile = yaml.safe_load(handle)
    if not isinstance(profile, dict) or set(profile) != {"cost_source"}:
        raise ValueError("Cost profile must contain only cost_source")
    if not isinstance(profile["cost_source"], dict):
        raise ValueError("Cost profile cost_source must be a mapping")
    return with_cost_source(config, profile["cost_source"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=int, default=1001)
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--price-list", default="config/costs/market_rate_2026-11.csv")
    parser.add_argument(
        "--cost-profile",
        help="YAML cost_source overlay for the market-rate cost development preview",
    )
    parser.add_argument(
        "--per-entree-allowance", type=float, default=1.00,
        help="D70: dollars per entree sold for unmodeled pantry items, market-rate costs only",
    )
    parser.add_argument("--report", default="reports/cost_source_comparison.md")
    args = parser.parse_args()

    phase1a = load_config()
    if phase1a.get("cost_source"):
        raise SystemExit("config.yaml already sets cost_source; this compares against the Phase 1A costs")
    if args.cost_profile:
        sheet = load_cost_profile(phase1a, args.cost_profile)
        if sheet["cost_source"].get("type") != "price_list":
            raise ValueError("Cost preview requires a price_list cost source")
        price_list = sheet["cost_source"]["path"]
        allowance = per_entree_allowance(sheet)
    else:
        price_list = args.price_list
        allowance = args.per_entree_allowance
        sheet = with_cost_source(
            phase1a,
            {
                "type": "price_list",
                "path": price_list,
                "per_entree_allowance": allowance,
            },
        )
    seeds = list(range(args.first, args.first + args.count))
    dev = phase1a["seed_policy"]["development"]
    if not all(dev["minimum"] <= s <= dev["maximum"] for s in seeds):
        raise SystemExit(f"Seeds must be development seeds {dev['minimum']}-{dev['maximum']}")

    started = time.time()
    outcomes = {
        "Phase 1A costs": run(phase1a, seeds, "costs-phase1a", args.workers),
        "Market-rate costs": run(sheet, seeds, "costs-sheet", args.workers),
    }
    elapsed = (time.time() - started) / 60

    a, b = outcomes["Phase 1A costs"], outcomes["Market-rate costs"]
    mismatches = [
        (policy, seeds[i], key)
        for policy in a
        for i, (ra, rb) in enumerate(zip(a[policy], b[policy]))
        for key in QUANTITY_METRICS
        if ra[key] != rb[key]
    ]

    lines = [
        (
            "# Benchmark v2 development preview: cost source comparison"
            if args.cost_profile
            else "# Ingredient cost source comparison (D69)"
        ),
        "",
        f"Development seeds {seeds[0]}-{seeds[-1]} ({len(seeds)} seeds), baseline and "
        f"Brunik's Lighthouse v2, each run with the Phase 1A costs in config.yaml and with "
        f"`{price_list}` (the market-rate price list, 2026-11) plus a "
        f"${allowance:.2f} per-entree allowance for oil, salt, stock, wine, sauce and "
        f"bread (D70; Phase 1A costs have none). Means per seed-year. "
        f"Run time {elapsed:.1f} minutes on {args.workers} workers.",
        *(
            [
                "",
                "The Phase 1A column uses v1's cost source on the same development "
                "seeds; it is not the frozen v1 benchmark result.",
            ]
            if args.cost_profile
            else []
        ),
        "",
        "Command: `python scripts/compare_cost_sources.py "
        f"--first {args.first} --count {args.count} --workers {args.workers} "
        + (
            f"--cost-profile {args.cost_profile} --report {args.report}`"
            if args.cost_profile
            else f"--per-entree-allowance {allowance:.2f}`"
        ),
        "",
        "## Outcomes per policy",
        "",
        "| Metric | Policy | Phase 1A costs | Market-rate costs | Change |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for key, label, kind in METRICS:
        for policy in ("baseline", "lighthouse_v2"):
            x, y = mean(a[policy], key), mean(b[policy], key)
            lines.append(f"| {label} | {policy} | {fmt(x, kind)} | {fmt(y, kind)} | {signed(y - x, kind)} |")

    lines += ["", "## Lighthouse v2 - baseline", "", "| Metric | Phase 1A costs | Market-rate costs |", "| --- | ---: | ---: |"]
    for key, label, kind in METRICS:
        da = mean(a["lighthouse_v2"], key) - mean(a["baseline"], key)
        db = mean(b["lighthouse_v2"], key) - mean(b["baseline"], key)
        lines.append(f"| {label} | {signed(da, kind)} | {signed(db, kind)} |")
    diffs = [
        float(lb["adjusted_profit"]) - float(base["adjusted_profit"])
        for lb, base in zip(b["lighthouse_v2"], b["baseline"])
    ]
    lines += [
        "",
        f"Under market-rate costs Lighthouse v2 beats the baseline on {sum(d > 0 for d in diffs)} of "
        f"{len(diffs)} seeds (adjusted profit). Development seeds, not an H1 result.",
        "",
        "## Per-seed adjusted profit",
        "",
        "| Seed | Phase 1A baseline | Phase 1A Lighthouse | Market-rate baseline | Market-rate Lighthouse |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for i, seed in enumerate(seeds):
        lines.append(
            f"| {seed} | {fmt(a['baseline'][i]['adjusted_profit'], 'money')} "
            f"| {fmt(a['lighthouse_v2'][i]['adjusted_profit'], 'money')} "
            f"| {fmt(b['baseline'][i]['adjusted_profit'], 'money')} "
            f"| {fmt(b['lighthouse_v2'][i]['adjusted_profit'], 'money')} |"
        )

    pa, pb = plate_costs(phase1a), plate_costs(sheet)
    for item in entree_items(sheet):
        pb[item] += per_entree_allowance(sheet)
    prices = {item: spec["price"] for item, spec in phase1a["menu_items"].items()}
    lines += [
        "",
        "## Plate cost per dish (recipe x unit cost)",
        "",
        f"Market-rate plates for entrees include the ${allowance:.2f} allowance.",
        "",
        "| Dish | Price | Phase 1A plate | Market-rate plate | Phase 1A food cost | Market-rate food cost |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in phase1a["menu_items"]:
        lines.append(
            f"| {item} | ${prices[item]} | ${pa[item]:.2f} | ${pb[item]:.2f} | "
            f"{pa[item] / prices[item] * 100:.0f}% | {pb[item] / prices[item] * 100:.0f}% |"
        )

    lines += [
        "",
        "## Unit costs",
        "",
        "| Ingredient | Unit | Phase 1A | Market-rate | Change |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for ingredient_id, ing in phase1a["inventory"]["ingredients"].items():
        x, y = ing["unit_cost"], sheet["inventory"]["ingredients"][ingredient_id]["unit_cost"]
        lines.append(f"| {ingredient_id} | {ing['unit']} | ${x:.2f} | ${y:.2f} | {(y - x) / x * 100:+.0f}% |")

    lines += [
        "",
        "## Check: costs change dollars, not decisions",
        "",
        "Revenue, stockouts, lost-sale counts, fill rate and substitution rate are "
        + (
            "identical under both cost sources for every seed and policy: no policy reads unit cost, and vendor minimum orders are zero."
            if not mismatches
            else f"NOT identical in {len(mismatches)} cases, first: {mismatches[:5]}."
        ),
        "",
    ]
    report = ROOT / args.report
    report.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
