"""SM-1 descriptive reports. These results never affect H-SM1 pass/fail."""

import argparse
import json
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulator import load_config
from simulator.database import _git_code_version, create_schema
from simulator.evaluator import LOST_OUTCOMES, paired_summary
from simulator.lighthouse import LighthousePolicy
from simulator.runner import BASELINE, PolicySpec, run_many
from simulator.vendor_drift import DRIFT_OFF, SM1A, SM1C
from simulator.world import generate_world


TAG = "sm1-v1"
H1_REPORT = ROOT / "reports" / "benchmark_sm1_h1.md"
H1_DB = ROOT / "results" / "benchmark_sm1_h1.sqlite"
OFFICIAL_REPORT = ROOT / "reports" / "benchmark_sm1_descriptive.md"
OFFICIAL_DB = ROOT / "results" / "benchmark_sm1_descriptive.sqlite"
DEVELOPMENT_REPORT = ROOT / "reports" / "sm1_descriptive_development.md"
DEVELOPMENT_DB = ROOT / "results" / "sm1_descriptive_development.sqlite"
DEVELOPMENT_SEEDS = tuple(range(1001, 1031))
POLICY_NAMES = ("baseline", "lighthouse_v2")
METRICS = (
    ("adjusted_profit", "Adjusted profit", "money"),
    ("lost_sales_dollars", "Lost sales", "money"),
    ("waste", "Waste", "money"),
    ("stockout_count", "Stockouts", "number"),
)


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _number(value: float) -> str:
    return f"{value:,.1f}"


def _formatted(value: float, kind: str) -> str:
    return _money(value) if kind == "money" else _number(value)


def _frozen_commit(tag: str = TAG) -> str:
    commit = subprocess.run(
        ["git", "rev-parse", f"{tag}^{{commit}}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if commit.returncode:
        raise SystemExit(f"Benchmark tag {tag} does not exist; refusing to run")
    commit_sha = commit.stdout.strip()
    for base in (tag, "HEAD"):
        if subprocess.run(
            ["git", "diff", "--quiet", base, "--", "simulator", "config"], cwd=ROOT
        ).returncode:
            raise SystemExit(f"simulator/ or config/ differ from {base}; refusing to run")
    return commit_sha


def parse_development_seeds(value: str) -> list[int]:
    seeds: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-")
            if len(bounds) != 2:
                raise ValueError(f"Invalid seed range: {part}")
            lower, upper = (int(bound) for bound in bounds)
            if lower > upper:
                raise ValueError(f"Invalid seed range: {part}")
            seeds.update(range(lower, upper + 1))
        else:
            seeds.add(int(part))
    result = sorted(seeds)
    outside = [seed for seed in result if seed not in DEVELOPMENT_SEEDS]
    if outside or not result:
        raise ValueError(
            "Development seeds must be within 1001-1030 and the selection "
            "must not be empty"
        )
    return result


def _lighthouse_spec() -> PolicySpec:
    return PolicySpec(
        "lighthouse_v2", factory="simulator.lighthouse:LighthousePolicy"
    )


def _policy_metrics(connection: sqlite3.Connection) -> dict[str, dict[int, dict[str, dict]]]:
    result: dict[str, dict[int, dict[str, dict]]] = {
        DRIFT_OFF: {},
        SM1A: {},
        SM1C: {},
    }
    rows = connection.execute(
        """
        SELECT r.world_id, r.seed, r.policy, m.metrics
        FROM simulation_runs r
        JOIN run_metrics m USING (run_id)
        WHERE r.policy IN ('baseline', 'lighthouse_v2')
        ORDER BY r.seed, r.policy
        """
    )
    for world_id, seed, policy, metrics_json in rows:
        if world_id.endswith(f"-{SM1A}"):
            mode = SM1A
        elif world_id.endswith(f"-{SM1C}"):
            mode = SM1C
        else:
            mode = DRIFT_OFF
        result[mode].setdefault(int(seed), {})[policy] = json.loads(metrics_json)
    return result


def _daily_metrics(connection: sqlite3.Connection) -> dict[tuple[str, int, str], list[dict]]:
    result: dict[tuple[str, int, str], list[dict]] = defaultdict(list)
    rows = connection.execute(
        """
        SELECT r.world_id, r.seed, r.policy, m.day_number, m.waste,
               m.stockouts, m.lost_sales, m.running_adjusted_profit
        FROM simulation_runs r
        JOIN policy_metrics_daily m USING (run_id)
        WHERE r.policy IN ('baseline', 'lighthouse_v2')
        ORDER BY r.seed, r.policy, m.day_number
        """
    )
    for world_id, seed, policy, day, waste, stockouts, lost_sales, profit in rows:
        if world_id.endswith(f"-{SM1A}"):
            mode = SM1A
        elif world_id.endswith(f"-{SM1C}"):
            mode = SM1C
        else:
            mode = DRIFT_OFF
        result[(mode, int(seed), policy)].append(
            {
                "day_number": int(day),
                "waste": float(waste),
                "stockouts": int(stockouts),
                "lost_sales": float(lost_sales),
                "adjusted_profit": float(profit),
            }
        )
    return dict(result)


def paired_metric_summary(
    metrics: dict[str, dict[int, dict[str, dict]]],
    target_mode: str,
    reference_mode: str,
    policy: str,
    metric: str,
) -> dict[str, float | int]:
    differences = [
        float(metrics[target_mode][seed][policy][metric])
        - float(metrics[reference_mode][seed][policy][metric])
        for seed in sorted(metrics[target_mode])
        if seed in metrics[reference_mode]
    ]
    if len(differences) < 2:
        return {
            "n": len(differences),
            "mean_difference": statistics.mean(differences) if differences else 0.0,
            "ci_lower": 0.0,
            "ci_upper": 0.0,
            "ci_available": 0,
        }
    summary = paired_summary(differences, [0.0] * len(differences))
    return {
        "n": len(differences),
        "mean_difference": summary["mean_difference"],
        "ci_lower": summary["ci_lower"],
        "ci_upper": summary["ci_upper"],
        "ci_available": 1,
    }


def item_episode_summary(
    detail_rows: Iterable[dict[str, Any]],
    episodes: Iterable[dict[str, Any]],
) -> dict[str, dict[str, dict[str, float]]]:
    episode_days: dict[tuple[int, str], set[int]] = defaultdict(set)
    for row in episodes:
        episode_days[(int(row["seed"]), row["vendor_id"])].update(
            range(int(row["start_day"]), int(row["end_day"]) + 1)
        )
    result: dict[str, dict[str, dict[str, float]]] = defaultdict(
        lambda: {
            "inside": {"stockouts": 0.0, "lost_sales": 0.0, "waste": 0.0},
            "outside": {"stockouts": 0.0, "lost_sales": 0.0, "waste": 0.0},
        }
    )
    for row in detail_rows:
        key = (int(row["seed"]), row["vendor_id"])
        bucket = "inside" if int(row["day_number"]) in episode_days.get(key, set()) else "outside"
        values = result[row["arm"]][bucket]
        values["stockouts"] += float(row.get("stockouts", 0.0))
        values["lost_sales"] += float(row.get("lost_sales", 0.0))
        values["waste"] += float(row.get("waste", 0.0))
    return {
        arm: {
            window: dict(measures)
            for window, measures in windows.items()
        }
        for arm, windows in result.items()
    }


def _item_vendor_map(config: dict[str, Any]) -> dict[str, set[str]]:
    ingredients = config["inventory"]["ingredients"]
    result: dict[str, set[str]] = defaultdict(set)
    for item_id, recipe in config["inventory"]["recipes"].items():
        for ingredient_id in recipe:
            result[item_id].add(ingredients[ingredient_id]["vendor_id"])
    return dict(result)


def operational_episode_details(
    connection: sqlite3.Connection,
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    item_vendors = _item_vendor_map(config)
    ingredients = config["inventory"]["ingredients"]
    prices = {item_id: float(item["price"]) for item_id, item in config["menu_items"].items()}
    details: list[dict[str, Any]] = []
    for seed, arm, item_id, day in connection.execute(
        """
        SELECT r.seed, r.policy, s.item_id, s.day_number
        FROM simulation_runs r
        JOIN item_stockouts s USING (run_id)
        WHERE r.policy IN ('baseline', 'lighthouse_v2')
          AND r.world_id LIKE '%-sm1a'
        ORDER BY r.seed, r.policy, s.day_number, s.item_id
        """
    ):
        for vendor_id in item_vendors.get(item_id, set()):
            details.append(
                {
                    "seed": int(seed),
                    "arm": arm,
                    "vendor_id": vendor_id,
                    "day_number": int(day),
                    "stockouts": 1.0,
                }
            )
    lost_marks = ",".join("?" for _ in LOST_OUTCOMES)
    for seed, arm, item_id, day, outcome in connection.execute(
        f"""
        SELECT r.seed, r.policy, s.original_item, s.day_number, s.outcome
        FROM simulation_runs r
        JOIN substitutions s USING (run_id)
        WHERE r.policy IN ('baseline', 'lighthouse_v2')
          AND r.world_id LIKE '%-sm1a'
          AND s.outcome IN ({lost_marks})
        ORDER BY r.seed, r.policy, s.day_number, s.original_item
        """,
        LOST_OUTCOMES,
    ):
        for vendor_id in item_vendors.get(item_id, set()):
            details.append(
                {
                    "seed": int(seed),
                    "arm": arm,
                    "vendor_id": vendor_id,
                    "day_number": int(day),
                    "lost_sales": prices.get(item_id, 0.0),
                }
            )
    for seed, arm, ingredient_id, day, cost in connection.execute(
        """
        SELECT r.seed, r.policy, w.ingredient_id, w.day_number, w.cost
        FROM simulation_runs r
        JOIN waste_log w USING (run_id)
        WHERE r.policy IN ('baseline', 'lighthouse_v2')
          AND r.world_id LIKE '%-sm1a'
        ORDER BY r.seed, r.policy, w.day_number, w.ingredient_id
        """
    ):
        vendor_id = ingredients[ingredient_id]["vendor_id"]
        details.append(
            {
                "seed": int(seed),
                "arm": arm,
                "vendor_id": vendor_id,
                "day_number": int(day),
                "waste": float(cost),
            }
        )
    return details


def _arm_episode_rows(
    details: Sequence[dict[str, Any]],
    episodes: Sequence[dict[str, Any]],
) -> dict[str, dict[str, dict[str, float]]]:
    result = {}
    for vendor_id in sorted({episode["vendor_id"] for episode in episodes}):
        vendor_episodes = [
            episode for episode in episodes if episode["vendor_id"] == vendor_id
        ]
        vendor_details = [
            row for row in details if row["vendor_id"] == vendor_id
        ]
        summary = item_episode_summary(vendor_details, vendor_episodes)
        for arm in POLICY_NAMES:
            values = summary.get(
                arm,
                {
                    "inside": {"stockouts": 0.0, "lost_sales": 0.0, "waste": 0.0},
                    "outside": {"stockouts": 0.0, "lost_sales": 0.0, "waste": 0.0},
                },
            )
            result.setdefault(vendor_id, {})[arm] = values
    return result


def lesson_followup(
    details: Sequence[dict[str, Any]],
    episode: dict[str, Any],
) -> dict[str, dict[str, float]]:
    result = {
        arm: {"stockouts": 0.0, "waste": 0.0}
        for arm in POLICY_NAMES
    }
    for row in details:
        if (
            row["seed"] != episode["seed"]
            or row["vendor_id"] != episode["vendor_id"]
            or not episode["start_day"] <= row["day_number"] <= episode["end_day"]
        ):
            continue
        result[row["arm"]]["stockouts"] += float(row.get("stockouts", 0.0))
        result[row["arm"]]["waste"] += float(row.get("waste", 0.0))
    return result


def _copy_h1_runs(destination: sqlite3.Connection, source_path: Path) -> None:
    source = sqlite3.connect(source_path)
    tables = (
        "simulation_worlds",
        "simulation_runs",
        "policy_metrics_daily",
        "run_metrics",
        "world_vendor_drift",
        "world_vendor_drift_daily",
        "world_lesson_records",
        "item_stockouts",
        "substitutions",
        "waste_log",
        "purchase_orders",
    )
    try:
        with destination:
            for table in tables:
                columns = [
                    row[1] for row in source.execute(f"PRAGMA table_info({table})")
                ]
                if not columns:
                    continue
                rows = source.execute(
                    f"SELECT {', '.join(columns)} FROM {table}"
                ).fetchall()
                if rows:
                    destination.executemany(
                        f"INSERT OR IGNORE INTO {table} "
                        f"({', '.join(columns)}) VALUES "
                        f"({', '.join('?' for _ in columns)})",
                        rows,
                    )
    finally:
        source.close()


def _h1_seeds(path: Path) -> list[int]:
    with sqlite3.connect(path) as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT seed
            FROM simulation_runs
            WHERE benchmark_version = 'sm1'
              AND policy IN ('baseline', 'lighthouse_v2')
            ORDER BY seed
            """
        ).fetchall()
    return [int(row[0]) for row in rows]


def _worlds(
    config: dict[str, Any],
    seeds: Sequence[int],
    seed_set: str,
    selected_benchmark: str | None,
) -> dict[str, dict[int, Any]]:
    return {
        mode: {
            seed: generate_world(
                seed,
                config,
                seed_set=seed_set,
                world_mode=mode,
                selected_benchmark=selected_benchmark,
            )
            for seed in seeds
        }
        for mode in (SM1A, DRIFT_OFF, SM1C)
    }


def _late_count(world: Any, vendor_id: str) -> int:
    delivery_days = {
        (row["day_number"], row["vendor_id"])
        for row in world.vendor_daily
        if row["is_delivery_day"]
    }
    return sum(
        int(row["is_same_day_late"])
        for row in world.vendor_same_day_late
        if row["vendor_id"] == vendor_id
        and (row["day_number"], row["vendor_id"]) in delivery_days
    )


def answer_key_summary(
    worlds: dict[str, dict[int, Any]],
    target_mode: str,
    reference_mode: str,
) -> list[dict[str, Any]]:
    result = []
    for seed in sorted(worlds[target_mode]):
        target = worlds[target_mode][seed]
        reference = worlds[reference_mode][seed]
        for vendor in sorted({row["vendor_id"] for row in target.vendor_daily}):
            daily = [
                row for row in target.vendor_drift_daily
                if row["vendor_id"] == vendor
            ]
            records = [
                row for row in target.vendor_drift
                if row["vendor_id"] == vendor and row["event_type"] == "transition"
            ]
            yellow_groups: list[list[dict]] = []
            current: list[dict] = []
            for row in daily:
                if row["stage"] == "yellow":
                    current.append(row)
                elif current:
                    yellow_groups.append(current)
                    current = []
            if current:
                yellow_groups.append(current)
            un_escalated = 0
            held_slot_days = 0
            for group in yellow_groups:
                later = [
                    row for row in daily
                    if row["day_number"] > group[-1]["day_number"]
                    and row["stage"] in ("orange", "red")
                ]
                if not later:
                    un_escalated += 1
                    held_slot_days += sum(
                        int(row["is_active_vendor"]) for row in group
                    )
            result.append(
                {
                    "seed": seed,
                    "vendor_id": vendor,
                    "episodes": sum(
                        1 for row in records if row["to_stage"] in ("orange", "red")
                    ),
                    "yellow_count": sum(
                        1 for row in records if row["to_stage"] == "yellow"
                    ),
                    "orange_count": sum(
                        1 for row in records if row["to_stage"] == "orange"
                    ),
                    "red_count": sum(
                        1 for row in records if row["to_stage"] == "red"
                    ),
                    "days_normal": sum(row["stage"] == "normal" for row in daily),
                    "days_yellow": sum(row["stage"] == "yellow" for row in daily),
                    "days_orange": sum(row["stage"] == "orange" for row in daily),
                    "days_red": sum(row["stage"] == "red" for row in daily),
                    "extra_same_day_lates": (
                        _late_count(target, vendor) - _late_count(reference, vendor)
                    ),
                    "yellow_not_escalated": un_escalated,
                    "yellow_slot_days": held_slot_days,
                }
            )
    return result


def _episodes(worlds: dict[int, Any]) -> list[dict[str, Any]]:
    result = []
    for seed, world in sorted(worlds.items()):
        daily_by_vendor: dict[str, list[dict]] = defaultdict(list)
        for row in world.vendor_drift_daily:
            daily_by_vendor[row["vendor_id"]].append(row)
        for lesson in world.lesson_records:
            vendor_daily = daily_by_vendor[lesson["vendor_id"]]
            hold_days = [
                row["day_number"]
                for row in vendor_daily
                if row["episode_number"] == lesson["episode_number"]
                and row["stage"] in ("orange", "red")
            ]
            if not hold_days:
                continue
            result.append(
                {
                    "seed": seed,
                    "vendor_id": lesson["vendor_id"],
                    "episode_number": lesson["episode_number"],
                    "stage": lesson["stage"],
                    "trigger_day": lesson["day_number"],
                    "start_day": min(hold_days),
                    "end_day": max(hold_days),
                }
            )
    return result


def observed_late_types(
    world: Any,
    vendor_id: str,
    day_number: int,
    ordered_delivery_days: Iterable[int],
) -> dict:
    same_day = {
        row["day_number"]: bool(row["is_same_day_late"])
        for row in world.vendor_same_day_late
        if row["vendor_id"] == vendor_id
    }
    observed = {}
    for row in world.vendor_daily:
        if (
            row["vendor_id"] != vendor_id
            or not row["is_delivery_day"]
            or row["day_number"] > day_number
            or row["day_number"] not in ordered_delivery_days
        ):
            continue
        if row["is_late"]:
            late_type = "next_day_miss"
        elif same_day.get(row["day_number"], False):
            late_type = "same_day_late"
        else:
            late_type = None
        observed[(vendor_id, row["day_number"])] = late_type
    return observed


def offline_estimate(
    config: dict[str, Any],
    observations: dict[tuple[str, int], str | None],
    vendor_id: str,
    day_number: int,
) -> float:
    policy = LighthousePolicy(config)
    policy._d76_delivery_days = {
        key: value
        for key, value in observations.items()
        if key[0] == vendor_id and key[1] <= day_number
    }
    return policy.d76_late_rate(vendor_id, "same_day_late")


def estimator_checkpoints(
    connection: sqlite3.Connection,
    config: dict[str, Any],
    worlds: dict[int, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    checkpoints = []
    assumptions = []
    ordered: dict[tuple[int, str], set[int]] = defaultdict(set)
    for seed, vendor_id, planned_day in connection.execute(
        """
        SELECT r.seed, p.vendor_id, p.planned_delivery_day
        FROM simulation_runs r
        JOIN purchase_orders p USING (run_id)
        WHERE r.policy = 'lighthouse_v2'
          AND r.world_id LIKE '%-sm1a'
        """
    ):
        ordered[(int(seed), vendor_id)].add(int(planned_day))
    for episode in _episodes(worlds):
        world = worlds[episode["seed"]]
        vendor_id = episode["vendor_id"]
        days = (
            episode["trigger_day"],
            episode["end_day"],
            episode["trigger_day"] + 30,
        )
        rates = {
            row["day_number"]: row["same_day_rate_in_force"]
            for row in world.vendor_drift_daily
            if row["vendor_id"] == vendor_id
        }
        ordered_days = ordered[(episode["seed"], vendor_id)]
        first_observation = min(ordered_days) if ordered_days else None
        for label, day in zip(("trigger", "hold_end", "plus_30"), days):
            if day > len(world.daily):
                assumptions.append(
                    f"seed {episode['seed']} {vendor_id} episode "
                    f"{episode['episode_number']} {label} checkpoint day {day} "
                    f"is past day {len(world.daily)}; listed as unavailable"
                )
                estimate = true_rate = None
            elif first_observation is None or day < first_observation:
                assumptions.append(
                    f"seed {episode['seed']} {vendor_id} episode "
                    f"{episode['episode_number']} {label} checkpoint is before "
                    f"the first observation; listed as unavailable"
                )
                estimate = true_rate = None
            else:
                observations = observed_late_types(
                    world, vendor_id, day, ordered_days
                )
                estimate = offline_estimate(
                    config, observations, vendor_id, day
                )
                true_rate = float(rates[day])
            checkpoints.append(
                {
                    **episode,
                    "checkpoint": label,
                    "day_number": day,
                    "estimate": estimate,
                    "true_rate": true_rate,
                }
            )
    return checkpoints, assumptions


def _plain_answer_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    vendors: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        vendors[row["vendor_id"]].append(row)
    summary = {}
    for vendor_id, vendor_rows in sorted(vendors.items()):
        values = {
            key: [float(row[key]) for row in vendor_rows]
            for key in (
                "episodes",
                "yellow_count",
                "orange_count",
                "red_count",
                "days_normal",
                "days_yellow",
                "days_orange",
                "days_red",
                "extra_same_day_lates",
                "yellow_not_escalated",
                "yellow_slot_days",
            )
        }
        summary[vendor_id] = {
            f"{key}_mean": statistics.mean(values[key])
            for key in values
        }
        summary[vendor_id]["episodes_range"] = (
            min(values["episodes"]),
            max(values["episodes"]),
        )
        summary[vendor_id]["episodes_median"] = statistics.median(
            values["episodes"]
        )
    return summary


def _report_paired(lines: list[str], metrics: dict, target: str, reference: str) -> None:
    lines.extend(
        [
            "",
            f"Paired difference: **{target} minus {reference}**, same seed and arm.",
            "",
            "| Arm | Metric | Mean | 95% paired CI |",
            "| --- | --- | ---: | ---: |",
        ]
    )
    for policy in POLICY_NAMES:
        for metric, title, kind in METRICS:
            summary = paired_metric_summary(
                metrics, target, reference, policy, metric
            )
            interval = (
                f"[{_formatted(summary['ci_lower'], kind)}, "
                f"{_formatted(summary['ci_upper'], kind)}]"
                if summary["ci_available"]
                else "Unavailable (fewer than 2 seeds)"
            )
            lines.append(
                f"| {policy} | {title} | "
                f"{_formatted(summary['mean_difference'], kind)} | {interval} |"
            )


def _report_answer_key(lines: list[str], rows: list[dict[str, Any]], heading: str) -> None:
    lines.extend(
        [
            "",
            f"### {heading}",
            "",
            "Plain counts and stage summaries; no paired confidence interval.",
            "",
            "| Vendor | Episodes mean / median / range | Yellow | Orange | Red | Normal days | Yellow days | Orange days | "
            "Red days | Extra same-day lates | Yellows not escalated | Slot days |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    summary = _plain_answer_rows(rows)
    for vendor_id, values in summary.items():
        lines.append(
            f"| {vendor_id} | {values['episodes_mean']:.1f} / "
            f"{values['episodes_median']:.1f} / "
            f"{int(values['episodes_range'][0])}-{int(values['episodes_range'][1])} | "
            f"{values['yellow_count_mean']:.1f} | {values['orange_count_mean']:.1f} | "
            f"{values['red_count_mean']:.1f} | {values['days_normal_mean']:.1f} | "
            f"{values['days_yellow_mean']:.1f} | "
            f"{values['days_orange_mean']:.1f} | {values['days_red_mean']:.1f} | "
            f"{values['extra_same_day_lates_mean']:.1f} | "
            f"{values['yellow_not_escalated_mean']:.1f} | "
            f"{values['yellow_slot_days_mean']:.1f} |"
        )
    lines.extend(["", "Per seed and vendor:", ""])
    for row in rows:
        lines.append(
            f"- Seed {row['seed']}, {row['vendor_id']}: "
            f"{row['episodes']} episode(s), stages "
            f"normal/yellow/orange/red {row['days_normal']}/{row['days_yellow']}/"
            f"{row['days_orange']}/{row['days_red']} "
            f"days, {row['extra_same_day_lates']} extra same-day late(s), "
            f"{row['yellow_not_escalated']} un-escalated yellow(s) holding the slot for "
            f"{row['yellow_slot_days']} vendor-day(s)."
        )


def _timing_rows(results: dict[str, list[dict[str, Any]]]) -> list[tuple[str, int, float]]:
    rows = []
    for mode, seed_results in results.items():
        values = [
            float(run["elapsed_seconds"])
            for result in seed_results
            for run in result["runs"]
        ]
        for result in seed_results:
            rows.append(
                (
                    mode,
                    int(result["seed"]),
                    statistics.mean(
                        run["elapsed_seconds"] for run in result["runs"]
                    ),
                )
            )
        if values:
            rows.append((mode, 0, statistics.mean(values)))
    return rows


def build_report(
    *,
    title: str,
    config: dict[str, Any],
    connection: sqlite3.Connection,
    worlds: dict[str, dict[int, Any]],
    timings: list[tuple[str, int, float]],
    mode_label: str,
    frozen_commit: str | None,
) -> str:
    metrics = _policy_metrics(connection)
    sm1a_vs_flat = answer_key_summary(worlds, SM1A, DRIFT_OFF)
    storm_vs_drift = answer_key_summary(worlds, SM1C, SM1A)
    checkpoints, assumptions = estimator_checkpoints(
        connection, config, worlds[SM1A]
    )
    episodes = _episodes(worlds[SM1A])
    episode_details = operational_episode_details(connection, config)
    episode_rows = _arm_episode_rows(episode_details, episodes)
    seeds = sorted(worlds[SM1A])
    lines = [
        title,
        "",
        "## Descriptive, not part of H-SM1",
        "",
        f"- Mode: {mode_label}",
        f"- Seeds: {seeds[0]}-{seeds[-1]} ({len(seeds)} seed(s))",
        f"- Code version: {_git_code_version()}",
    ]
    if frozen_commit:
        lines.append(f"- Frozen tag: {TAG} at {frozen_commit}")
    lines.extend(
        [
            "",
            "## 3a. Cost of drift per arm",
        ]
    )
    _report_paired(lines, metrics, SM1A, DRIFT_OFF)
    lines.extend(["", "## 3b. Answer-key summary"])
    _report_answer_key(lines, sm1a_vs_flat, "SM-1a versus flat reference")
    lines.extend(
        [
            "",
            "## 3c. During-episode results",
            "",
            "Plain totals for drifting-vendor items; no paired confidence interval.",
            "",
            "| Vendor | Arm | Stockouts inside | Lost sales inside | "
            "Stockouts outside | Lost sales outside |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for vendor_id, arms in episode_rows.items():
        for arm in POLICY_NAMES:
            values = arms[arm]
            lines.append(
                f"| {vendor_id} | {arm} | "
                f"{values['inside']['stockouts']:.1f} | "
                f"{_money(values['inside']['lost_sales'])} | "
                f"{values['outside']['stockouts']:.1f} | "
                f"{_money(values['outside']['lost_sales'])} |"
            )
    if not episode_rows:
        lines.append("- None. No drift episodes were generated.")
    lines.extend(
        [
            "",
            "",
            "## 3d. Lighthouse v2 late-rate estimate speed",
            "",
            "The offline replay feeds delivery observations into "
            "`LighthousePolicy.d76_late_rate`; it does not copy the estimator "
            "formula. Each checkpoint is end-of-day inclusive.",
            "",
            "| Seed | Vendor | Episode | Checkpoint | Day | Estimate | True rate |",
            "| ---: | --- | ---: | --- | ---: | ---: | ---: |",
        ]
    )
    for row in checkpoints:
        estimate = "Unavailable" if row["estimate"] is None else f"{row['estimate']:.3%}"
        true_rate = "Unavailable" if row["true_rate"] is None else f"{row['true_rate']:.3%}"
        lines.append(
            f"| {row['seed']} | {row['vendor_id']} | {row['episode_number']} | "
            f"{row['checkpoint']} | {row['day_number']} | {estimate} | {true_rate} |"
        )
    if not checkpoints:
        lines.append("- None. No estimator checkpoints were generated.")
    lines.extend(["", "Plain checkpoint summaries (no confidence interval):", ""])
    for checkpoint in ("trigger", "hold_end", "plus_30"):
        values = [
            float(row["estimate"])
            for row in checkpoints
            if row["checkpoint"] == checkpoint and row["estimate"] is not None
        ]
        true_values = [
            float(row["true_rate"])
            for row in checkpoints
            if row["checkpoint"] == checkpoint and row["true_rate"] is not None
        ]
        if values:
            lines.append(
                f"- {checkpoint}: estimate mean {statistics.mean(values):.3%}, "
                f"median {statistics.median(values):.3%}, "
                f"range {min(values):.3%}-{max(values):.3%}; "
                f"true-rate range {min(true_values):.3%}-{max(true_values):.3%}."
            )
        else:
            lines.append(f"- {checkpoint}: no available checkpoints.")
    lines.extend(["", "## 3e. Storm variant"])
    _report_paired(lines, metrics, SM1C, SM1A)
    _report_answer_key(lines, storm_vs_drift, "SM-1c versus SM-1a")
    lines.extend(
        [
            "",
            "## 3f. Lesson-record follow-up",
            "",
            "Plain totals during each orange/red episode; no paired confidence interval. "
            f"Lesson records present: {sum(len(worlds[SM1A][seed].lesson_records) for seed in seeds)}.",
            "",
            "Per lesson:",
        ]
    )
    for seed in seeds:
        for lesson in worlds[SM1A][seed].lesson_records:
            episode = next(
                row
                for row in episodes
                if row["seed"] == seed
                and row["vendor_id"] == lesson["vendor_id"]
                and row["episode_number"] == lesson["episode_number"]
            )
            followup = lesson_followup(episode_details, episode)
            values = "; ".join(
                f"{arm} stockouts {followup[arm]['stockouts']:.1f}, "
                f"waste {_money(followup[arm]['waste'])}"
                for arm in POLICY_NAMES
            )
            lines.append(
                f"- Seed {seed}, {lesson['vendor_id']}, episode "
                f"{lesson['episode_number']}, days {episode['start_day']}-"
                f"{episode['end_day']}: {values}; {lesson['title']}."
            )
    if not any(worlds[SM1A][seed].lesson_records for seed in seeds):
        lines.append("- None. No lesson records were generated.")
    lines.extend(
        [
            "",
            "## Timing",
            "",
            "Wall time per arm on one seed; development run only.",
            "",
            "| World mode | Seed | Seconds per arm |",
            "| --- | ---: | ---: |",
        ]
    )
    for mode, seed, elapsed in timings:
        label = "mean" if seed == 0 else str(seed)
        lines.append(f"| {mode} | {label} | {elapsed:.3f} |")
    if not timings:
        lines.append("| n/a | n/a | n/a |")
    lines.extend(["", "## Assumptions", ""])
    if assumptions:
        lines.extend(f"- {item}" for item in assumptions)
    else:
        lines.append("- No episode checkpoint fell outside day 395 or before the first observation.")
    lines.append(
        "- Lighthouse observes only delivery days on which it placed an order. "
        "An outcome for planned day d is finalized at the start of day d+1; "
        "therefore an end-of-day-d reconstruction uses ordered planned days "
        "through d, while a policy read on day d sees outcomes through d-1."
    )
    lines.extend(
        ["", "## Deviations", "", "- None. No policy or world behavior changed."]
    )
    return "\n".join(lines) + "\n"


def _run_new_worlds(
    connection: sqlite3.Connection,
    config: dict[str, Any],
    seeds: Sequence[int],
    *,
    seed_set: str,
    selected_benchmark: str | None,
    modes: Sequence[str] = (SM1A, DRIFT_OFF, SM1C),
    workers: int = 1,
) -> dict[str, list[dict[str, Any]]]:
    results = {}
    for mode in modes:
        results[mode] = run_many(
            connection,
            seeds,
            config,
            f"sm1-descriptive-{mode}",
            [BASELINE, _lighthouse_spec()],
            seed_set=seed_set,
            workers=workers,
            world_mode=mode,
            selected_benchmark=selected_benchmark,
            keep_item_rows=True,
        )
    return results


def run_official(workers: int = 1) -> tuple[Path, str]:
    frozen_commit = _frozen_commit()
    if not H1_REPORT.exists() or not H1_DB.exists():
        raise SystemExit(
            "Official descriptive reporting requires both "
            "reports/benchmark_sm1_h1.md and results/benchmark_sm1_h1.sqlite"
        )
    config = load_config(menu_profile="moors_v2")
    seeds = _h1_seeds(H1_DB)
    expected = list(config["benchmark_sm1"]["seeds"])
    if seeds != expected:
        raise SystemExit("The H-SM1 database does not contain the frozen SM-1 seed set")
    OFFICIAL_DB.parent.mkdir(parents=True, exist_ok=True)
    if OFFICIAL_DB.exists():
        OFFICIAL_DB.unlink()
    connection = sqlite3.connect(OFFICIAL_DB)
    create_schema(connection)
    started = time.perf_counter()
    _run_new_worlds(
        connection,
        config,
        seeds,
        seed_set="benchmark",
        selected_benchmark="sm1",
        modes=(DRIFT_OFF, SM1C),
        workers=workers,
    )
    _copy_h1_runs(connection, H1_DB)
    worlds = _worlds(config, seeds, "benchmark", "sm1")
    report = build_report(
        title="# SM-1 descriptive report (D86)",
        config=config,
        connection=connection,
        worlds=worlds,
        timings=[],
        mode_label="official (SM-1a runs reused from the H-SM1 database)",
        frozen_commit=frozen_commit,
    )
    connection.close()
    OFFICIAL_REPORT.parent.mkdir(parents=True, exist_ok=True)
    OFFICIAL_REPORT.write_text(
        report.replace(
            "Wall time per arm on one seed; development run only.",
            f"Official descriptive generation wall time: "
            f"{time.perf_counter() - started:.3f} seconds; "
            "this excludes the reused H-SM1 runs.",
        )
        + "\n",
        encoding="utf-8",
    )
    return OFFICIAL_REPORT, report


def run_development(
    seeds: Sequence[int], workers: int = 1
) -> tuple[Path, str]:
    config = load_config(menu_profile="moors_v2")
    DEVELOPMENT_DB.parent.mkdir(parents=True, exist_ok=True)
    if DEVELOPMENT_DB.exists():
        DEVELOPMENT_DB.unlink()
    connection = sqlite3.connect(DEVELOPMENT_DB)
    results = _run_new_worlds(
        connection,
        config,
        seeds,
        seed_set="development",
        selected_benchmark=None,
        workers=workers,
    )
    worlds = _worlds(config, seeds, "development", None)
    report = build_report(
        title="# SM-1 descriptive development report (D86)",
        config=config,
        connection=connection,
        worlds=worlds,
        timings=_timing_rows(results),
        mode_label="development (no tag check; all three worlds run)",
        frozen_commit=None,
    )
    connection.close()
    DEVELOPMENT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    DEVELOPMENT_REPORT.write_text(report, encoding="utf-8")
    return DEVELOPMENT_REPORT, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--benchmark", choices=("sm1",))
    mode.add_argument("--development", action="store_true")
    parser.add_argument("--seeds", default="1001-1030")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    if args.benchmark:
        if args.seeds != "1001-1030":
            parser.error("--seeds is only valid with --development")
        report_path, report = run_official(workers=args.workers)
    else:
        seeds = parse_development_seeds(args.seeds)
        report_path, report = run_development(seeds, workers=args.workers)
    print(report)
    print(f"Report: {report_path}")


if __name__ == "__main__":
    main()
