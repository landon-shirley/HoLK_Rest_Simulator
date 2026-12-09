"""SQLite schema and persistence for generated worlds."""

import sqlite3
import subprocess
from pathlib import Path

from simulator.world import World


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS simulation_runs (
    run_id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL,
    seed INTEGER NOT NULL,
    seed_set TEXT NOT NULL,
    policy TEXT NOT NULL,
    scenario TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    code_version TEXT NOT NULL,
    benchmark_version TEXT,
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id)
);

CREATE TABLE IF NOT EXISTS simulation_worlds (
    world_id TEXT PRIMARY KEY,
    seed INTEGER NOT NULL,
    seed_set TEXT NOT NULL,
    config_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS world_daily (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    calendar_date TEXT NOT NULL,
    day_of_week TEXT NOT NULL,
    is_open INTEGER NOT NULL CHECK (is_open IN (0, 1)),
    actual_weather TEXT NOT NULL,
    weather_forecast TEXT NOT NULL,
    active_calendar_events TEXT NOT NULL,
    expected_lunch_covers REAL NOT NULL,
    true_lunch_covers INTEGER NOT NULL CHECK (true_lunch_covers >= 0),
    expected_dinner_covers REAL NOT NULL,
    true_dinner_covers INTEGER NOT NULL CHECK (true_dinner_covers >= 0),
    PRIMARY KEY (world_id, day_number),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS world_vendor_daily (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    vendor_id TEXT NOT NULL,
    is_delivery_day INTEGER NOT NULL CHECK (is_delivery_day IN (0, 1)),
    is_short INTEGER NOT NULL CHECK (is_short IN (0, 1)),
    fill_fraction REAL NOT NULL CHECK (fill_fraction >= 0.0 AND fill_fraction <= 1.0),
    is_late INTEGER NOT NULL CHECK (is_late IN (0, 1)),
    hotshot_recovers INTEGER NOT NULL CHECK (hotshot_recovers IN (0, 1)),
    PRIMARY KEY (world_id, day_number, vendor_id),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS world_vendor_same_day_late (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    vendor_id TEXT NOT NULL,
    is_same_day_late INTEGER NOT NULL CHECK (is_same_day_late IN (0, 1)),
    PRIMARY KEY (world_id, day_number, vendor_id),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

-- D86 SM-1 answer-key records. Policies never receive or query this table.
CREATE TABLE IF NOT EXISTS world_vendor_drift (
    world_id TEXT NOT NULL,
    record_sequence INTEGER NOT NULL,
    day_number INTEGER NOT NULL,
    vendor_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    trigger_type TEXT,
    from_stage TEXT NOT NULL,
    to_stage TEXT NOT NULL,
    rolling_7_count INTEGER NOT NULL,
    rolling_30_count INTEGER NOT NULL,
    episode_number INTEGER NOT NULL,
    active_vendor_id TEXT,
    threshold REAL NOT NULL,
    detail TEXT NOT NULL,
    PRIMARY KEY (world_id, record_sequence),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS world_vendor_drift_daily (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    vendor_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    same_day_rate_in_force REAL NOT NULL,
    next_day_flag TEXT NOT NULL,
    episode_number INTEGER NOT NULL,
    is_active_vendor INTEGER NOT NULL CHECK (is_active_vendor IN (0, 1)),
    PRIMARY KEY (world_id, day_number, vendor_id),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS world_lesson_records (
    lesson_id TEXT PRIMARY KEY,
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    vendor_id TEXT NOT NULL,
    episode_number INTEGER NOT NULL,
    trigger_type TEXT NOT NULL,
    stage TEXT NOT NULL,
    title TEXT NOT NULL,
    lesson TEXT NOT NULL,
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

-- D59: pre-drawn staple recovery (does the kitchen get more right away).
CREATE TABLE IF NOT EXISTS world_staple_recovery (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    recovers INTEGER NOT NULL CHECK (recovers IN (0, 1)),
    PRIMARY KEY (world_id, day_number, daypart, ingredient_id)
);

-- D59: staple top-ups bought during service; counted as purchases.
CREATE TABLE IF NOT EXISTS staple_top_ups (
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    lot_id TEXT NOT NULL,
    PRIMARY KEY (run_id, day_number, daypart, ingredient_id),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS world_guests (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    guest_index INTEGER NOT NULL CHECK (guest_index >= 0),
    entree_choice TEXT NOT NULL,
    orders_starter INTEGER NOT NULL CHECK (orders_starter IN (0, 1)),
    starter_choice TEXT,
    orders_dessert INTEGER NOT NULL CHECK (orders_dessert IN (0, 1)),
    dessert_choice TEXT,
    entree_sub_decision_u REAL NOT NULL
        CHECK (entree_sub_decision_u >= 0.0 AND entree_sub_decision_u < 1.0),
    entree_sub_pick_u REAL NOT NULL
        CHECK (entree_sub_pick_u >= 0.0 AND entree_sub_pick_u < 1.0),
    starter_sub_decision_u REAL NOT NULL
        CHECK (starter_sub_decision_u >= 0.0 AND starter_sub_decision_u < 1.0),
    starter_sub_pick_u REAL NOT NULL
        CHECK (starter_sub_pick_u >= 0.0 AND starter_sub_pick_u < 1.0),
    dessert_sub_decision_u REAL NOT NULL
        CHECK (dessert_sub_decision_u >= 0.0 AND dessert_sub_decision_u < 1.0),
    dessert_sub_pick_u REAL NOT NULL
        CHECK (dessert_sub_pick_u >= 0.0 AND dessert_sub_pick_u < 1.0),
    side_pick_u REAL NOT NULL CHECK (side_pick_u >= 0.0 AND side_pick_u < 1.0),
    PRIMARY KEY (world_id, day_number, daypart, guest_index),
    CHECK (
        (orders_starter = 0 AND starter_choice IS NULL)
        OR (orders_starter = 1 AND starter_choice IS NOT NULL)
    ),
    CHECK (
        (orders_dessert = 0 AND dessert_choice IS NULL)
        OR (orders_dessert = 1 AND dessert_choice IS NOT NULL)
    ),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS world_guest_sides (
    world_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    guest_index INTEGER NOT NULL CHECK (guest_index >= 0),
    side_choice TEXT NOT NULL,
    side_sub_decision_u REAL NOT NULL
        CHECK (side_sub_decision_u >= 0.0 AND side_sub_decision_u < 1.0),
    side_sub_pick_u REAL NOT NULL
        CHECK (side_sub_pick_u >= 0.0 AND side_sub_pick_u < 1.0),
    PRIMARY KEY (world_id, day_number, daypart, guest_index),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS events (
    world_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    start_day INTEGER NOT NULL,
    end_day INTEGER NOT NULL,
    visibility TEXT NOT NULL CHECK (visibility IN ('hidden', 'announced')),
    description TEXT NOT NULL,
    impacts TEXT NOT NULL,
    intended_impact TEXT NOT NULL,
    PRIMARY KEY (world_id, event_id),
    CHECK (1 <= start_day AND start_day <= end_day),
    FOREIGN KEY (world_id) REFERENCES simulation_worlds(world_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS event_realized_impact (
    world_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    with_events REAL NOT NULL,
    without_events REAL NOT NULL,
    difference REAL NOT NULL,
    PRIMARY KEY (world_id, event_id, metric),
    FOREIGN KEY (world_id, event_id) REFERENCES events(world_id, event_id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS event_log (
    run_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('start', 'end')),
    PRIMARY KEY (run_id, event_id, phase),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
);

CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    policy TEXT NOT NULL,
    decision_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    reason TEXT NOT NULL,
    observation_hash TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS inventory_lots (
    lot_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity >= 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    received_day INTEGER NOT NULL,
    last_usable_day INTEGER,
    -- D47: fresh (usable now), frozen (in the freezer, never expires) or
    -- thawing (pulled; usable from usable_from_day).
    state TEXT NOT NULL DEFAULT 'fresh' CHECK (state IN ('fresh', 'frozen', 'thawing')),
    usable_from_day INTEGER,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS thaw_pulls (
    pull_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    ingredient_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity > 0),
    thawed_lot_id TEXT NOT NULL,
    usable_from_day INTEGER NOT NULL,
    last_usable_day INTEGER NOT NULL,
    reason TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    order_line_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    vendor_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    placed_day INTEGER NOT NULL,
    planned_delivery_day INTEGER NOT NULL,
    actual_delivery_day INTEGER,
    status TEXT NOT NULL,
    reason TEXT NOT NULL,
    observation_hash TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS deliveries (
    delivery_id TEXT PRIMARY KEY,
    order_line_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    delivery_day INTEGER NOT NULL,
    stage TEXT NOT NULL CHECK (stage IN ('regular', 'hotshot')),
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    FOREIGN KEY (order_line_id) REFERENCES purchase_orders(order_line_id)
        ON DELETE CASCADE,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS refused_deliveries (
    refused_delivery_id TEXT PRIMARY KEY,
    order_line_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    delivery_day INTEGER NOT NULL,
    stage TEXT NOT NULL CHECK (stage IN ('regular', 'hotshot')),
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    reason TEXT NOT NULL,
    FOREIGN KEY (order_line_id) REFERENCES purchase_orders(order_line_id)
        ON DELETE CASCADE,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS inventory_daily (
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    ingredient_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity >= 0),
    inventory_cost REAL NOT NULL CHECK (inventory_cost >= 0),
    PRIMARY KEY (run_id, day_number, ingredient_id),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sales_daily (
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0),
    revenue REAL NOT NULL CHECK (revenue >= 0),
    usage_cost REAL NOT NULL CHECK (usage_cost >= 0),
    PRIMARY KEY (run_id, day_number, daypart, item_id),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS item_stockouts (
    stockout_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    guest_index INTEGER NOT NULL,
    UNIQUE (run_id, item_id, day_number, daypart),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

-- D53: plates sold with a garnish short or a side swapped.
CREATE TABLE IF NOT EXISTS plate_changes (
    plate_change_id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    guest_index INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    ingredient_id TEXT NOT NULL,
    change TEXT NOT NULL CHECK (change IN ('garnish_short', 'side_substituted')),
    quantity_short REAL NOT NULL,
    detail TEXT,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS substitutions (
    substitution_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    daypart TEXT NOT NULL,
    guest_index INTEGER NOT NULL,
    course TEXT NOT NULL,
    original_item TEXT NOT NULL,
    result_item TEXT,
    outcome TEXT NOT NULL,
    decision_u REAL NOT NULL,
    pick_u REAL NOT NULL,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS waste_log (
    waste_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    ingredient_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    cost REAL NOT NULL CHECK (cost >= 0),
    reason TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS opening_inventory (
    run_id TEXT NOT NULL,
    lot_id TEXT PRIMARY KEY,
    ingredient_id TEXT NOT NULL,
    quantity REAL NOT NULL CHECK (quantity >= 0),
    unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
    last_usable_day INTEGER,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS policy_metrics_daily (
    run_id TEXT NOT NULL,
    day_number INTEGER NOT NULL,
    revenue REAL NOT NULL CHECK (revenue >= 0),
    purchases REAL NOT NULL CHECK (purchases >= 0),
    inventory_value REAL NOT NULL CHECK (inventory_value >= 0),
    waste REAL NOT NULL CHECK (waste >= 0),
    stockouts INTEGER NOT NULL CHECK (stockouts >= 0),
    lost_sales REAL NOT NULL CHECK (lost_sales >= 0),
    running_adjusted_profit REAL NOT NULL,
    PRIMARY KEY (run_id, day_number),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS run_metrics (
    run_id TEXT PRIMARY KEY,
    metrics TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
);

CREATE TABLE IF NOT EXISTS event_run_impact (
    run_id TEXT NOT NULL,
    seed INTEGER NOT NULL,
    policy TEXT NOT NULL,
    event_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    with_events REAL NOT NULL,
    without_events REAL NOT NULL,
    difference REAL NOT NULL,
    PRIMARY KEY (run_id, event_id, metric),
    FOREIGN KEY (run_id) REFERENCES simulation_runs(run_id)
);

CREATE TABLE IF NOT EXISTS paired_summaries (
    label TEXT NOT NULL,
    policy TEXT NOT NULL,
    seed_set TEXT NOT NULL,
    seeds TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (label, policy)
);

CREATE TABLE IF NOT EXISTS seed_results (
    comparison_id TEXT PRIMARY KEY,
    seed INTEGER NOT NULL,
    world_id TEXT NOT NULL,
    baseline_run_id TEXT NOT NULL,
    policy_run_id TEXT NOT NULL,
    baseline_profit REAL NOT NULL,
    policy_profit REAL NOT NULL,
    difference REAL NOT NULL,
    baseline_revenue REAL NOT NULL,
    config_hash TEXT NOT NULL,
    code_version TEXT NOT NULL,
    benchmark_version TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (baseline_run_id, policy_run_id),
    FOREIGN KEY (baseline_run_id) REFERENCES simulation_runs(run_id),
    FOREIGN KEY (policy_run_id) REFERENCES simulation_runs(run_id)
);
"""


def _git_code_version() -> str:
    repository_root = Path(__file__).resolve().parent.parent
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repository_root,
            check=True,
            capture_output=True,
            text=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return "unknown"
    return result.stdout.strip()


def create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)


def world_scenario(world: World) -> str:
    """Scenario label for a run: "base" with no events, else the events digest
    (the same suffix as the world_id), so event runs are distinguishable."""
    if not world.events:
        return "base"
    return "events-" + world.world_id.rsplit("-events-", 1)[1]


def persist_world(
    connection: sqlite3.Connection,
    world: World,
    run_id: str,
    seed_set: str | None = None,
    policy: str = "unassigned",
    scenario: str | None = None,
    code_version: str | None = None,
    benchmark_version: str | None = None,
) -> None:
    if not run_id:
        raise ValueError("run_id must not be empty")
    if seed_set is not None and seed_set != world.seed_set:
        raise ValueError("seed_set must match the generated world's seed_set")
    seed_set = world.seed_set
    if scenario is None:
        scenario = world_scenario(world)
    if code_version is None:
        code_version = _git_code_version()
    with connection:
        connection.execute(
            """
            INSERT INTO simulation_worlds (world_id, seed, seed_set, config_hash)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(world_id) DO NOTHING
            """,
            (world.world_id, world.seed, world.seed_set, world.config_hash),
        )
        connection.execute(
            """
            INSERT INTO simulation_runs (
                run_id, world_id, seed, seed_set, policy, scenario, config_hash,
                code_version, benchmark_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                world.world_id,
                world.seed,
                world.seed_set,
                policy,
                scenario,
                world.config_hash,
                code_version,
                benchmark_version,
            ),
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_daily (
                world_id, day_number, calendar_date, day_of_week, is_open,
                actual_weather, weather_forecast, active_calendar_events,
                expected_lunch_covers, true_lunch_covers,
                expected_dinner_covers, true_dinner_covers
            ) VALUES (
                :world_id, :day_number, :calendar_date, :day_of_week, :is_open,
                :actual_weather, :weather_forecast, :active_calendar_events,
                :expected_lunch_covers, :true_lunch_covers,
                :expected_dinner_covers, :true_dinner_covers
            )
            """,
            world.daily,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_vendor_daily (
                world_id, day_number, vendor_id, is_delivery_day, is_short,
                fill_fraction, is_late, hotshot_recovers
            ) VALUES (
                :world_id, :day_number, :vendor_id, :is_delivery_day, :is_short,
                :fill_fraction, :is_late, :hotshot_recovers
            )
            """,
            world.vendor_daily,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_vendor_same_day_late (
                world_id, day_number, vendor_id, is_same_day_late
            ) VALUES (
                :world_id, :day_number, :vendor_id, :is_same_day_late
            )
            """,
            world.vendor_same_day_late,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_vendor_drift (
                world_id, record_sequence, day_number, vendor_id, event_type,
                trigger_type, from_stage, to_stage, rolling_7_count,
                rolling_30_count, episode_number, active_vendor_id, threshold,
                detail
            ) VALUES (
                :world_id, :record_sequence, :day_number, :vendor_id, :event_type,
                :trigger_type, :from_stage, :to_stage, :rolling_7_count,
                :rolling_30_count, :episode_number, :active_vendor_id,
                :threshold, :detail
            )
            """,
            world.vendor_drift,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_vendor_drift_daily (
                world_id, day_number, vendor_id, stage, same_day_rate_in_force,
                next_day_flag, episode_number, is_active_vendor
            ) VALUES (
                :world_id, :day_number, :vendor_id, :stage,
                :same_day_rate_in_force, :next_day_flag, :episode_number,
                :is_active_vendor
            )
            """,
            world.vendor_drift_daily,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_lesson_records (
                lesson_id, world_id, day_number, vendor_id, episode_number,
                trigger_type, stage, title, lesson
            ) VALUES (
                :lesson_id, :world_id, :day_number, :vendor_id,
                :episode_number, :trigger_type, :stage, :title, :lesson
            )
            """,
            world.lesson_records,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_guests (
                world_id, day_number, daypart, guest_index, entree_choice,
                orders_starter, starter_choice, orders_dessert, dessert_choice,
                entree_sub_decision_u, entree_sub_pick_u,
                starter_sub_decision_u, starter_sub_pick_u,
                dessert_sub_decision_u, dessert_sub_pick_u, side_pick_u
            ) VALUES (
                :world_id, :day_number, :daypart, :guest_index, :entree_choice,
                :orders_starter, :starter_choice, :orders_dessert, :dessert_choice,
                :entree_sub_decision_u, :entree_sub_pick_u,
                :starter_sub_decision_u, :starter_sub_pick_u,
                :dessert_sub_decision_u, :dessert_sub_pick_u, :side_pick_u
            )
            """,
            world.guests,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_guest_sides (
                world_id, day_number, daypart, guest_index, side_choice,
                side_sub_decision_u, side_sub_pick_u
            ) VALUES (
                :world_id, :day_number, :daypart, :guest_index, :side_choice,
                :side_sub_decision_u, :side_sub_pick_u
            )
            """,
            [
                guest
                for guest in world.guests
                if guest.get("orders_side")
            ],
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO world_staple_recovery (
                world_id, day_number, daypart, ingredient_id, recovers
            ) VALUES (:world_id, :day_number, :daypart, :ingredient_id, :recovers)
            """,
            world.staple_recovery,
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO events (
                world_id, event_id, start_day, end_day, visibility,
                description, impacts, intended_impact
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    world.world_id,
                    event.event_id,
                    event.start_day,
                    event.end_day,
                    event.visibility,
                    event.description,
                    event.impacts_json(),
                    event.intended_impact(),
                )
                for event in world.events
            ],
        )
        connection.executemany(
            """
            INSERT OR IGNORE INTO event_realized_impact (
                world_id, event_id, metric, with_events, without_events,
                difference
            ) VALUES (
                :world_id, :event_id, :metric, :with_events, :without_events,
                :difference
            )
            """,
            [{"world_id": world.world_id, **row} for row in world.realized_impacts],
        )
