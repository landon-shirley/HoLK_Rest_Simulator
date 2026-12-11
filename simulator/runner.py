"""M6 multi-seed runner: paired policy runs, A/A harness, power, event impact.

Each seed runs in its own in-memory database (optionally in a worker
process). Only the scoring record is kept in the results database:
simulation_worlds and simulation_runs rows, policy_metrics_daily,
run_metrics, seed_results, event_run_impact and paired_summaries. The
operational detail (lots, orders, guests) is discarded after scoring, which
keeps a 30-seed run to a few megabytes instead of gigabytes.

Results are deterministic for a given seed list and do not depend on the
number of workers: each seed's world and runs use only that seed's named
streams, and results are written in seed order.
"""

import importlib
import json
import sqlite3
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from math import sqrt
from typing import Any, Sequence

from scipy.stats import t

from simulator.database import create_schema
from simulator.evaluator import compare_runs, evaluate_run, paired_summary
from simulator.inventory import run_simulation
from simulator.world import generate_world

DAILY_METRICS = ("revenue", "purchases", "waste", "stockouts", "lost_sales")
# Power for the detectability estimate (D39). Not set by the Spec; 80% is the
# conventional choice and is reported with every estimate.
DETECTION_POWER = 0.80


@dataclass(frozen=True)
class PolicySpec:
    """A picklable recipe for building a policy inside a worker process.

    factory: "module:Class"; the class is called as
    factory(config, settings_overrides=settings, name=name).
    """

    name: str
    factory: str = "simulator.baseline:BaselinePolicy"
    settings: dict[str, Any] = field(default_factory=dict)

    def build(self, config: dict[str, Any]) -> Any:
        module_name, class_name = self.factory.split(":")
        cls = getattr(importlib.import_module(module_name), class_name)
        return cls(config, settings_overrides=dict(self.settings), name=self.name)


BASELINE = PolicySpec("baseline")


def _check_seeds(seeds: Sequence[int], seed_set: str, config: dict[str, Any]) -> None:
    if seed_set not in config["seed_policy"]:
        raise ValueError(f"Unknown seed set: {seed_set}")
    bounds = config["seed_policy"][seed_set]
    bad = [s for s in seeds if not bounds["minimum"] <= s <= bounds["maximum"]]
    if bad:
        raise ValueError(
            f"Seeds {bad} are outside the {seed_set} range "
            f"{bounds['minimum']}..{bounds['maximum']}"
        )
    if len(set(seeds)) != len(seeds):
        raise ValueError("Seeds must be unique")


def _rows(connection: sqlite3.Connection, query: str, params: tuple) -> list[dict]:
    cursor = connection.execute(query, params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _run_one(
    connection: sqlite3.Connection,
    world: Any,
    config: dict[str, Any],
    run_id: str,
    spec: PolicySpec,
    selected_benchmark: str | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    run_simulation(
        connection,
        world,
        config,
        run_id,
        spec.build(config),
        selected_benchmark=selected_benchmark,
    )
    metrics = evaluate_run(connection, run_id, config)
    return {
        "run_id": run_id,
        "policy": spec.name,
        "metrics": metrics,
        "elapsed_seconds": time.perf_counter() - started,
    }


def _event_window_impacts(
    connection: sqlite3.Connection,
    world: Any,
    run_id: str,
    reference_run_id: str,
    policy: str,
    seed: int,
) -> list[dict[str, Any]]:
    """Run-level event impact (D29): same seed and policy, world with events
    against the world with no events, per event over its window. State
    diverges after an event, so an all_events row also gives the whole-run
    adjusted-profit difference."""
    daily = {
        rid: {
            row["day_number"]: row
            for row in _rows(
                connection,
                "SELECT * FROM policy_metrics_daily WHERE run_id = ?",
                (rid,),
            )
        }
        for rid in (run_id, reference_run_id)
    }
    impacts = []
    for event in world.events:
        days = range(event.start_day, event.end_day + 1)
        for metric in DAILY_METRICS:
            with_events = sum(daily[run_id][d][metric] for d in days)
            without = sum(daily[reference_run_id][d][metric] for d in days)
            impacts.append(
                {
                    "run_id": run_id,
                    "seed": seed,
                    "policy": policy,
                    "event_id": event.event_id,
                    "metric": f"window_{metric}",
                    "with_events": with_events,
                    "without_events": without,
                    "difference": with_events - without,
                }
            )
    last_day = max(daily[run_id])
    with_total = daily[run_id][last_day]["running_adjusted_profit"]
    without_total = daily[reference_run_id][last_day]["running_adjusted_profit"]
    impacts.append(
        {
            "run_id": run_id,
            "seed": seed,
            "policy": policy,
            "event_id": "all_events",
            "metric": "adjusted_profit",
            "with_events": with_total,
            "without_events": without_total,
            "difference": with_total - without_total,
        }
    )
    return impacts


def run_seed(
    seed: int,
    config: dict[str, Any],
    label: str,
    policies: Sequence[PolicySpec],
    seed_set: str = "development",
    events: Any = None,
    event_impact: Sequence[str] = (),
    world_mode: str = "drift-off",
    selected_benchmark: str | None = None,
    keep_item_rows: bool = False,
) -> dict[str, Any]:
    """Run every policy on one seed's world; compare each to policies[0].

    event_impact names the policies that also run on the same seed's
    no-event world, for run-level event impact (D29).

    Returns plain data only (picklable), for writing to the results database.
    """
    started = time.perf_counter() if config.get("menu_profile") == "moors_v2" else None
    world = generate_world(
        seed,
        config,
        seed_set=seed_set,
        events=events,
        world_mode=world_mode,
        selected_benchmark=selected_benchmark,
    )
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    runs = [
        _run_one(
            connection,
            world,
            config,
            f"{label}-{seed}-{spec.name}",
            spec,
            selected_benchmark,
        )
        for spec in policies
    ]
    reference = runs[0]["run_id"]
    comparisons = [
        {**compare_runs(connection, reference, run["run_id"], config), "policy": run["policy"]}
        for run in runs[1:]
    ]
    impacts: list[dict[str, Any]] = []
    if event_impact and world.events:
        plain = generate_world(
            seed,
            config,
            seed_set=seed_set,
            events=(),
            world_mode=world_mode,
            selected_benchmark=selected_benchmark,
        )
        for spec, run in list(zip(policies, runs)):
            if spec.name not in event_impact:
                continue
            plain_run = _run_one(
                connection,
                plain,
                config,
                f"{label}-{seed}-{spec.name}-noevents",
                spec,
                selected_benchmark,
            )
            runs.append(plain_run)
            impacts.extend(
                _event_window_impacts(
                    connection, world, run["run_id"], plain_run["run_id"], spec.name, seed
                )
            )
    run_ids = tuple(run["run_id"] for run in runs)
    placeholders = ",".join("?" for _ in run_ids)
    result = {
        "seed": seed,
        "worlds": _rows(connection, "SELECT * FROM simulation_worlds", ()),
        "simulation_runs": _rows(
            connection,
            f"SELECT * FROM simulation_runs WHERE run_id IN ({placeholders})",
            run_ids,
        ),
        "policy_metrics_daily": _rows(
            connection,
            f"SELECT * FROM policy_metrics_daily WHERE run_id IN ({placeholders}) "
            "ORDER BY run_id, day_number",
            run_ids,
        ),
        "seed_results": _rows(
            connection, "SELECT * FROM seed_results ORDER BY policy_run_id", ()
        ),
        "world_vendor_drift": _rows(
            connection,
            "SELECT * FROM world_vendor_drift ORDER BY world_id, record_sequence",
            (),
        ),
        "world_vendor_drift_daily": _rows(
            connection,
            "SELECT * FROM world_vendor_drift_daily "
            "ORDER BY world_id, day_number, vendor_id",
            (),
        ),
        "world_lesson_records": _rows(
            connection,
            "SELECT * FROM world_lesson_records ORDER BY world_id, day_number, lesson_id",
            (),
        ),
        "runs": runs,
        "comparisons": comparisons,
        "event_impacts": impacts,
    }
    if keep_item_rows:
        result.update(
            {
                "item_stockouts": _rows(
                    connection,
                    f"SELECT * FROM item_stockouts WHERE run_id IN ({placeholders}) "
                    "ORDER BY run_id, day_number, daypart, item_id",
                    run_ids,
                ),
                "substitutions": _rows(
                    connection,
                    f"SELECT * FROM substitutions WHERE run_id IN ({placeholders}) "
                    "ORDER BY run_id, day_number, daypart, guest_index",
                    run_ids,
                ),
                "waste_log": _rows(
                    connection,
                    f"SELECT * FROM waste_log WHERE run_id IN ({placeholders}) "
                    "ORDER BY run_id, day_number, ingredient_id",
                    run_ids,
                ),
                "purchase_orders": _rows(
                    connection,
                    f"SELECT * FROM purchase_orders WHERE run_id IN ({placeholders}) "
                    "ORDER BY run_id, placed_day, order_line_id",
                    run_ids,
                ),
            }
        )
    connection.close()
    if started is not None:
        result["elapsed_seconds"] = time.perf_counter() - started
    return result


def _insert(connection: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    if not rows:
        return
    columns = list(rows[0])
    connection.executemany(
        f"INSERT OR IGNORE INTO {table} ({', '.join(columns)}) "
        f"VALUES ({', '.join('?' for _ in columns)})",
        [tuple(row[c] for c in columns) for row in rows],
    )


def _store(connection: sqlite3.Connection, result: dict[str, Any]) -> None:
    with connection:
        _insert(connection, "simulation_worlds", result["worlds"])
        _insert(connection, "simulation_runs", result["simulation_runs"])
        _insert(connection, "policy_metrics_daily", result["policy_metrics_daily"])
        _insert(connection, "item_stockouts", result.get("item_stockouts", []))
        _insert(connection, "substitutions", result.get("substitutions", []))
        _insert(connection, "waste_log", result.get("waste_log", []))
        _insert(connection, "purchase_orders", result.get("purchase_orders", []))
        _insert(connection, "seed_results", result["seed_results"])
        _insert(connection, "world_vendor_drift", result["world_vendor_drift"])
        _insert(
            connection,
            "world_vendor_drift_daily",
            result["world_vendor_drift_daily"],
        )
        _insert(connection, "world_lesson_records", result["world_lesson_records"])
        _insert(
            connection,
            "run_metrics",
            [
                {
                    "run_id": run["run_id"],
                    "metrics": json.dumps(run["metrics"], sort_keys=True),
                }
                for run in result["runs"]
            ],
        )
        _insert(connection, "event_run_impact", result["event_impacts"])


def run_many(
    connection: sqlite3.Connection,
    seeds: Sequence[int],
    config: dict[str, Any],
    label: str,
    policies: Sequence[PolicySpec],
    seed_set: str = "development",
    events: Any = None,
    event_impact: Sequence[str] = (),
    workers: int = 1,
    world_mode: str = "drift-off",
    selected_benchmark: str | None = None,
    keep_item_rows: bool = False,
) -> list[dict[str, Any]]:
    """Run policies on every seed, store scoring rows, return per-seed results
    in seed order. policies[0] is the reference every other policy is
    compared against."""
    seeds = [int(seed) for seed in seeds]
    _check_seeds(seeds, seed_set, config)
    if len(policies) < 2:
        raise ValueError("run_many needs a reference policy and at least one other")
    if len({spec.name for spec in policies}) != len(policies):
        raise ValueError("Policy names must be unique")
    unknown = set(event_impact) - {spec.name for spec in policies}
    if unknown:
        raise ValueError(f"event_impact names unknown policies {sorted(unknown)}")
    create_schema(connection)
    args = (
        config,
        label,
        tuple(policies),
        seed_set,
        events,
        tuple(event_impact),
        world_mode,
        selected_benchmark,
        keep_item_rows,
    )
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_run_seed_star, [(seed, *args) for seed in seeds]))
    else:
        results = [run_seed(seed, *args) for seed in seeds]
    for result in results:
        _store(connection, result)
    return results


def _run_seed_star(arguments: tuple) -> dict[str, Any]:
    return run_seed(*arguments)


def summarize(
    connection: sqlite3.Connection,
    results: Sequence[dict[str, Any]],
    label: str,
    policy: str,
    seed_set: str = "development",
) -> dict[str, Any]:
    """Paired summary (D6) for one policy against the reference, plus the
    minimum detectable effect at the observed spread (D39), stored in
    paired_summaries."""
    pairs = [
        comparison
        for result in results
        for comparison in result["comparisons"]
        if comparison["policy"] == policy
    ]
    differences = [pair["difference"] for pair in pairs]
    revenues = [pair["baseline_revenue"] for pair in pairs]
    summary = paired_summary(differences, revenues)
    n = summary["n"]
    summary["minimum_detectable_effect"] = (
        (t.ppf(0.975, n - 1) + t.ppf(DETECTION_POWER, n - 1))
        * summary["sample_standard_deviation"]
        / sqrt(n)
    )
    summary["detection_power"] = DETECTION_POWER
    summary["can_detect_threshold"] = bool(
        summary["minimum_detectable_effect"] <= summary["threshold"]
    )
    summary["all_differences_zero"] = all(d == 0 for d in differences)
    summary["ci_spans_zero"] = bool(summary["ci_lower"] <= 0 <= summary["ci_upper"])
    summary["seeds"] = [pair["seed"] for pair in pairs]
    with connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO paired_summaries (
                label, policy, seed_set, seeds, summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                label,
                policy,
                seed_set,
                json.dumps(summary["seeds"]),
                json.dumps(summary, sort_keys=True),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    return summary


def aa_test(summary: dict[str, Any]) -> bool:
    """D10/D39 A/A pass: every paired difference exactly zero, so the mean is
    zero and the 95% CI spans zero."""
    return bool(summary["all_differences_zero"] and summary["ci_spans_zero"])
