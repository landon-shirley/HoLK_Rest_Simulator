"""M5b tests: dated events, opening closed days, D30 holidays, realized impact."""

import copy
import json
import sqlite3

import pytest

from simulator import (
    BaselinePolicy,
    create_schema,
    generate_world,
    load_config,
    persist_world,
    run_simulation,
)
from simulator.events import EventValidationError, events_from_dicts, load_events

SEED = 1001
VALENTINES, MOTHERS_DAY, NEW_YEARS_EVE, NEW_YEARS_DAY = 45, 129, 365, 366
HOLIDAY_DAYS = {VALENTINES, NEW_YEARS_EVE, NEW_YEARS_DAY}
HOLIDAY_IDS = [
    "valentines_day_2027",
    "new_years_eve_2027",
    "new_years_day_2028",
]


@pytest.fixture(scope="module")
def worlds():
    config = load_config()
    return (
        config,
        generate_world(SEED, config, events=()),
        generate_world(SEED, config),
    )


def _strip(rows, excluded=()):
    excluded = set(excluded) | {"world_id"}
    return [tuple((k, v) for k, v in row.items() if k not in excluded) for row in rows]


def _guests(world, day, daypart):
    return [g for g in world.guests if g["day_number"] == day and g["daypart"] == daypart]


# --- Load-time validation of the M5b additions ---------------------------


def test_dated_events_convert_to_day_numbers():
    config = load_config()
    (event,) = events_from_dicts(
        [
            {
                "event_id": "dated",
                "start_date": "2027-02-19",
                "end_date": "2027-02-25",
                "impacts": [
                    {"target": "demand.covers", "operation": "multiply", "value": 1.1}
                ],
            }
        ],
        config,
    )
    assert (event.start_day, event.end_day) == (50, 56)


@pytest.mark.parametrize(
    "fields, fragment",
    [
        ({"start_day": 1, "end_day": 2, "start_date": "2027-01-01", "end_date": "2027-01-02"}, "either"),
        ({}, "either"),
        ({"start_date": "2027-02-30", "end_date": "2027-03-01"}, "ISO dates"),
        ({"start_date": "2027-03-02", "end_date": "2027-03-01"}, "not be after"),
        # Starts inside the world (day 395 is 2028-01-30) but ends after it.
        ({"start_date": "2028-01-29", "end_date": "2028-02-02"}, "end_day <= 395"),
    ],
)
def test_bad_event_dates_fail_at_load(fields, fragment):
    raw = {
        "event_id": "bad_dates",
        "impacts": [{"target": "demand.covers", "operation": "multiply", "value": 1.1}],
        **fields,
    }
    with pytest.raises(EventValidationError) as error:
        events_from_dicts([raw], load_config())
    assert "bad_dates" in str(error.value) and fragment in str(error.value)


def test_dated_event_wholly_outside_the_world_is_skipped():
    config = load_config()
    raw = {
        "event_id": "valentines_2029",
        "start_date": "2029-02-14",
        "end_date": "2029-02-14",
        "impacts": [{"target": "demand.covers", "operation": "multiply", "value": 1.35}],
    }
    assert events_from_dicts([raw], config) == ()
    short = copy.deepcopy(config)
    short["world"]["day_count"] = 60
    short["world"]["policy_days"] = 50
    assert [e.event_id for e in load_events(config=short)] == ["valentines_day_2027"]


@pytest.mark.parametrize(
    "impacts, fragment",
    [
        (
            [{"target": "calendar.open.dinner", "operation": "set", "value": True}],
            "needs a demand.covers.dinner set impact",
        ),
        (
            [
                {"target": "calendar.open.dinner", "operation": "set", "value": True},
                {"target": "demand.covers.dinner", "operation": "multiply", "value": 2},
            ],
            "needs a demand.covers.dinner set impact",
        ),
        (
            [{"target": "calendar.open.dinner", "operation": "set", "value": False}],
            "set takes value true",
        ),
        (
            [{"target": "calendar.open.brunch", "operation": "set", "value": True}],
            "unknown daypart id",
        ),
        (
            [{"target": "calendar.open.dinner", "operation": "disable"}],
            "not allowed",
        ),
        (
            [{"target": "demand.covers.dinner", "operation": "set",
              "value": {"weekday_average": "Saturday", "weeks": 6}}],
            "exactly",
        ),
        (
            [{"target": "demand.covers.dinner", "operation": "set",
              "value": {"weekday_average": "Caturday", "weeks": 6, "multiplier": 1}}],
            "weekday name",
        ),
        (
            [{"target": "demand.covers.dinner", "operation": "set",
              "value": {"weekday_average": "Saturday", "weeks": 0, "multiplier": 1}}],
            "positive integer",
        ),
        (
            [{"target": "demand.covers.dinner", "operation": "multiply",
              "value": {"weekday_average": "Saturday", "weeks": 1, "multiplier": 1}}],
            "finite number",
        ),
        (
            [{"target": "demand.covers", "operation": "set",
              "value": {"weekday_average": "Saturday", "weeks": 1, "multiplier": 1}}],
            "finite number",
        ),
        (
            # Day 10 (a Sunday) has only two Saturdays (days 9 and 2) before it.
            [{"target": "demand.covers.dinner", "operation": "set",
              "value": {"weekday_average": "Saturday", "weeks": 3, "multiplier": 1}}],
            "needs 3 Saturdays before day 10",
        ),
    ],
)
def test_open_and_reference_value_rules_fail_at_load(impacts, fragment):
    raw = {"event_id": "bad_open", "start_day": 10, "end_day": 10, "impacts": impacts}
    with pytest.raises(EventValidationError) as error:
        events_from_dicts([raw], load_config())
    assert "bad_open" in str(error.value) and fragment in str(error.value)
    assert impacts[0]["target"] in str(error.value)


# --- Default world with the D30 holidays ----------------------------------


def test_default_world_loads_the_holidays(worlds):
    config, base, world = worlds
    assert [e.event_id for e in world.events] == HOLIDAY_IDS
    assert world.world_id.startswith(base.world_id + "-events-")
    assert generate_world(SEED, config) == world


def test_valentines_sunday_opens_for_dinner_at_six_saturday_average(worlds):
    _, base, world = worlds
    day = world.daily[VALENTINES - 1]
    assert (day["calendar_date"], day["day_of_week"]) == ("2027-02-14", "Sunday")
    assert base.daily[VALENTINES - 1]["is_open"] == 0
    assert day["is_open"] == 1
    saturdays = [44, 37, 30, 23, 16, 9]
    assert {world.daily[d - 1]["day_of_week"] for d in saturdays} == {"Saturday"}
    average = sum(world.daily[d - 1]["expected_dinner_covers"] for d in saturdays) / 6
    assert day["expected_dinner_covers"] == average * 1.35
    assert day["expected_lunch_covers"] == 0.0 and day["true_lunch_covers"] == 0
    assert day["true_dinner_covers"] > 250
    assert len(_guests(world, VALENTINES, "dinner")) == day["true_dinner_covers"]
    assert _guests(world, VALENTINES, "lunch") == []


def test_mothers_day_stays_closed(worlds):
    """D36: Mother's Day is an ordinary closed Sunday, identical to no events."""
    _, base, world = worlds
    day = world.daily[MOTHERS_DAY - 1]
    assert (day["calendar_date"], day["day_of_week"]) == ("2027-05-09", "Sunday")
    assert _strip([day]) == _strip([base.daily[MOTHERS_DAY - 1]])
    assert day["is_open"] == 0
    assert _guests(world, MOTHERS_DAY, "lunch") == _guests(world, MOTHERS_DAY, "dinner") == []


def _delivery_flags(world, day):
    return [r["is_delivery_day"] for r in world.vendor_daily if r["day_number"] == day]


def test_new_years_eve_halves_lunch_closes_dinner_and_has_no_deliveries(worlds):
    _, base, world = worlds
    day, before = world.daily[NEW_YEARS_EVE - 1], base.daily[NEW_YEARS_EVE - 1]
    assert day["calendar_date"] == "2027-12-31"
    assert day["is_open"] == 1
    assert _delivery_flags(base, NEW_YEARS_EVE) == [1, 1, 1]  # Friday: all three deliver (D45)
    assert _delivery_flags(world, NEW_YEARS_EVE) == [0, 0, 0]
    assert day["expected_lunch_covers"] == before["expected_lunch_covers"] * 0.5
    assert day["expected_dinner_covers"] == 0.0 and day["true_dinner_covers"] == 0
    assert _guests(world, NEW_YEARS_EVE, "dinner") == []
    assert len(_guests(world, NEW_YEARS_EVE, "lunch")) == day["true_lunch_covers"]


def test_new_years_day_2028_is_closed_without_deliveries(worlds):
    _, base, world = worlds
    day = world.daily[NEW_YEARS_DAY - 1]
    assert (day["calendar_date"], day["day_of_week"]) == ("2028-01-01", "Saturday")
    assert base.daily[NEW_YEARS_DAY - 1]["is_open"] == 1
    assert day["is_open"] == 0
    assert day["true_lunch_covers"] == day["true_dinner_covers"] == 0
    assert day["expected_lunch_covers"] == day["expected_dinner_covers"] == 0.0
    assert [g for g in world.guests if g["day_number"] == NEW_YEARS_DAY] == []
    assert _delivery_flags(base, NEW_YEARS_DAY) == [1, 1, 0]
    assert _delivery_flags(world, NEW_YEARS_DAY) == [0, 0, 0]


def test_closing_and_opening_in_one_event_fails_at_load():
    raw = {
        "event_id": "both",
        "start_day": 10,
        "end_day": 10,
        "impacts": [
            {"target": "calendar.closed", "operation": "set", "value": True},
            {"target": "calendar.open.dinner", "operation": "set", "value": True},
            {"target": "demand.covers.dinner", "operation": "set", "value": 10},
        ],
    }
    with pytest.raises(EventValidationError, match="'both', target 'calendar.closed'"):
        events_from_dicts([raw], load_config())


def test_holidays_change_nothing_outside_their_days(worlds):
    _, base, world = worlds
    for before, after in zip(base.daily, world.daily):
        if before["day_number"] in HOLIDAY_DAYS:
            for column in ("actual_weather", "weather_forecast"):
                assert before[column] == after[column]
        else:
            assert _strip([before]) == _strip([after])
    outside = lambda w: [g for g in w.guests if g["day_number"] not in HOLIDAY_DAYS]
    assert _strip(outside(base)) == _strip(outside(world))
    # Vendors still never deliver on the opened Sundays; only the two
    # no-delivery holidays change vendor rows, and only is_delivery_day.
    for before, after in zip(base.vendor_daily, world.vendor_daily):
        if before["day_number"] in (NEW_YEARS_EVE, NEW_YEARS_DAY):
            assert _strip([before], {"is_delivery_day"}) == _strip([after], {"is_delivery_day"})
        else:
            assert _strip([before]) == _strip([after])


def test_realized_impact_matches_a_generated_no_event_world(worlds):
    _, base, world = worlds
    impacts = {(r["event_id"], r["metric"]): r for r in world.realized_impacts}
    for event in world.events:
        days = range(event.start_day, event.end_day + 1)
        for daypart in ("lunch", "dinner"):
            for kind in ("expected", "true"):
                column = f"{kind}_{daypart}_covers"
                row = impacts[(event.event_id, column)]
                assert row["with_events"] == sum(world.daily[d - 1][column] for d in days)
                assert row["without_events"] == sum(base.daily[d - 1][column] for d in days)
                assert row["difference"] == row["with_events"] - row["without_events"]
        for vendor_id in ("seafood", "produce", "meat_dry_goods"):
            for column in ("is_late", "is_short"):
                row = impacts[(event.event_id, f"{vendor_id}_{column}_days")]
                assert row["difference"] == 0
    assert impacts[("valentines_day_2027", "open_days")]["difference"] == 1
    assert impacts[("new_years_eve_2027", "expected_dinner_covers")]["difference"] < -300
    assert impacts[("new_years_day_2028", "open_days")]["difference"] == -1
    for event_id in ("new_years_eve_2027", "new_years_day_2028"):
        assert impacts[(event_id, "seafood_delivery_days")]["difference"] == -1
        assert impacts[(event_id, "produce_delivery_days")]["difference"] == -1
    # Meat delivers Monday, Wednesday, Friday (D45): New Year's Eve (Friday)
    # loses a meat delivery; New Year's Day (Saturday) has none to lose.
    assert impacts[("new_years_eve_2027", "meat_dry_goods_delivery_days")]["difference"] == -1
    assert impacts[("new_years_day_2028", "meat_dry_goods_delivery_days")]["difference"] == 0


def test_realized_vendor_impact_matches_no_event_world():
    config = load_config()
    events = events_from_dicts(
        [
            {
                "event_id": "late_week",
                "start_day": 50,
                "end_day": 56,
                "impacts": [
                    {"target": "vendor.seafood.late_delivery_rate", "operation": "set", "value": 1.0}
                ],
            }
        ],
        config,
    )
    base = generate_world(SEED, config, events=())
    world = generate_world(SEED, config, events=events)
    row = next(
        r for r in world.realized_impacts if r["metric"] == "seafood_is_late_days"
    )
    base_late = sum(
        r["is_late"] for r in base.vendor_daily
        if r["vendor_id"] == "seafood" and 50 <= r["day_number"] <= 56
    )
    assert (row["with_events"], row["without_events"]) == (7, base_late)
    assert row["difference"] == 7 - base_late > 0


def test_realized_impact_persisted(worlds):
    _, base, world = worlds
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    persist_world(connection, world, "holidays", code_version="x")
    persist_world(connection, base, "no-events", code_version="x")
    rows = connection.execute(
        "SELECT event_id, metric, difference FROM event_realized_impact "
        "WHERE world_id = ? AND metric = 'true_dinner_covers' ORDER BY event_id",
        (world.world_id,),
    ).fetchall()
    assert [r[0] for r in rows] == sorted(HOLIDAY_IDS)
    assert dict((r[0], r[2]) for r in rows)["valentines_day_2027"] == world.daily[VALENTINES - 1]["true_dinner_covers"]
    assert connection.execute(
        "SELECT COUNT(*) FROM event_realized_impact WHERE world_id = ?", (base.world_id,)
    ).fetchone()[0] == 0
    connection.close()


# --- Observations and a run over Valentine's Sunday -----------------------


class RecordingPolicy:
    name = "recording_baseline"

    def __init__(self, config):
        self.inner = BaselinePolicy(config)
        self.observations = []

    def decide(self, observation):
        self.observations.append(copy.deepcopy(observation))
        return self.inner.decide(observation)


def _short_config():
    config = load_config()
    config["world"]["day_count"] = 60
    config["world"]["policy_days"] = 50
    return config


def _horizon_day(observation, day_number):
    return next(
        (d for d in observation["calendar"]["horizon"] if d["day_number"] == day_number),
        None,
    )


@pytest.mark.slow
def test_announced_opening_shows_valentines_open_within_horizon_and_runs():
    config = _short_config()
    world = generate_world(SEED, config)
    assert [e.event_id for e in world.events] == ["valentines_day_2027"]
    policy = RecordingPolicy(config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "vday", policy, policy)
    for observation in policy.observations:
        entry = _horizon_day(observation, VALENTINES)
        in_horizon = observation["day_number"] <= VALENTINES <= observation["day_number"] + 14
        assert (entry is not None) == in_horizon
        if entry is not None:
            assert entry["is_open"] is True
            assert "valentines_day_2027" in [e["event_id"] for e in entry["known_events"]]
    served = connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM sales_daily "
        "WHERE run_id = 'vday' AND day_number = ? AND daypart = 'dinner'",
        (VALENTINES,),
    ).fetchone()[0]
    turned_away = connection.execute(
        "SELECT COUNT(*) FROM substitutions WHERE run_id = 'vday' AND day_number = ? "
        "AND course = 'entree'",
        (VALENTINES,),
    ).fetchone()[0]
    assert served + turned_away > 0  # guests were served or went through substitution
    connection.close()


@pytest.mark.slow
def test_hidden_opening_never_makes_a_day_look_open():
    config = _short_config()
    (valentines,) = load_events(config=config)
    hidden = {
        "event_id": "secret_opening",
        "start_day": valentines.start_day,
        "end_day": valentines.end_day,
        "visibility": "hidden",
        "impacts": [
            {"target": i.target, "operation": i.operation, "value": i.value}
            for i in valentines.impacts
        ],
    }
    world = generate_world(SEED, config, events=events_from_dicts([hidden], config))
    assert world.daily[VALENTINES - 1]["is_open"] == 1
    policy = RecordingPolicy(config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "hidden", policy, policy)
    connection.close()
    for observation in policy.observations:
        assert "secret_opening" not in json.dumps(observation)
        entry = _horizon_day(observation, VALENTINES)
        if entry is not None and observation["day_number"] < VALENTINES:
            assert entry["is_open"] is False


def test_capacity_and_opening_stock_ignore_holiday_openings(worlds):
    from simulator.inventory import _average_daily_use

    config, base, world = worlds
    assert _average_daily_use(config, world) == _average_daily_use(config, base)


def test_only_the_two_holiday_sundays_open_and_no_sunday_has_deliveries(worlds):
    _, _, world = worlds
    vendor_days = {}
    for row in world.vendor_daily:
        vendor_days.setdefault(row["day_number"], []).append(row["is_delivery_day"])
    open_sundays = [
        row["day_number"]
        for row in world.daily
        if row["day_of_week"] == "Sunday" and row["is_open"]
    ]
    assert open_sundays == [VALENTINES]
    for row in world.daily:
        if row["day_of_week"] == "Sunday":
            assert vendor_days[row["day_number"]] == [0, 0, 0]
        if row["calendar_date"] in {"2027-11-25", "2027-12-25"}:
            assert row["is_open"] == 0


def test_january_seasonality_reaches_only_january_and_valentines(worlds):
    config, _, world = worlds
    modified = copy.deepcopy(config)
    modified["world"]["demand"]["seasonality"]["January"] = 0.90
    after = generate_world(SEED, modified)
    for before_row, after_row in zip(world.daily, after.daily):
        in_january = before_row["calendar_date"][5:7] == "01"
        if before_row["day_number"] == VALENTINES:
            assert after_row["expected_dinner_covers"] > before_row["expected_dinner_covers"]
        elif not (in_january and before_row["is_open"]):
            assert _strip([before_row]) == _strip([after_row])


# --- D33: the baseline plans for announced holidays -------------------------


def _baseline_observation(config, world, day):
    from simulator.inventory import _observe

    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    daily = world.daily[day - 1]
    caps = {ingredient: 1e9 for ingredient in config["inventory"]["ingredients"]}
    observation = _observe(
        "x", day, daily, config, {i: [] for i in caps}, [], connection, caps, world.events
    )
    connection.close()
    return observation


def test_baseline_projects_holiday_covers_from_announced_events(worlds):
    config, base, world = worlds
    policy = BaselinePolicy(config)
    for day, open_without in ((VALENTINES, False), (NEW_YEARS_EVE, True)):
        with_holiday = _horizon_day(_baseline_observation(config, world, day - 3), day)
        without = _horizon_day(_baseline_observation(config, base, day - 3), day)
        assert with_holiday["is_open"] is True and without["is_open"] is open_without
        salmon_with = policy._config_expected_usage("salmon", with_holiday)
        salmon_without = policy._config_expected_usage("salmon", without)
        if day == NEW_YEARS_EVE:
            # Half lunch, no dinner: far below a normal Friday.
            covers = policy._config_covers(day)
            lunch_share = covers["lunch"] / (covers["lunch"] + covers["dinner"])
            assert 0 < salmon_with < salmon_without * lunch_share
        else:
            assert salmon_without == 0.0 and salmon_with > 0
    # Valentine's dinner = 6-Saturday config average x 1.35, as in the world rule.
    valentines = _horizon_day(_baseline_observation(config, world, 40), VALENTINES)
    saturdays = [44, 37, 30, 23, 16, 9]
    average = sum(policy._config_covers(d)["dinner"] for d in saturdays) / 6
    assert policy._apply_announced_events(valentines, "dinner", 0.0) == average * 1.35
    assert policy._apply_announced_events(valentines, "lunch", 0.0) == 0.0


@pytest.mark.slow
def test_baseline_never_plans_a_delivery_on_no_delivery_holidays():
    config = load_config()
    world = generate_world(SEED, config)
    connection = sqlite3.connect(":memory:")
    create_schema(connection)
    run_simulation(connection, world, config, "holiday-run", BaselinePolicy(config))
    planned = connection.execute(
        "SELECT COUNT(*) FROM purchase_orders WHERE run_id = 'holiday-run' "
        "AND planned_delivery_day IN (?, ?)",
        (NEW_YEARS_EVE, NEW_YEARS_DAY),
    ).fetchone()[0]
    delivered = connection.execute(
        "SELECT COUNT(*) FROM deliveries WHERE run_id = 'holiday-run' "
        "AND delivery_day IN (?, ?)",
        (NEW_YEARS_EVE, NEW_YEARS_DAY),
    ).fetchone()[0]
    sold_valentines = connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM sales_daily WHERE run_id = 'holiday-run' "
        "AND day_number = ? AND daypart = 'dinner'",
        (VALENTINES,),
    ).fetchone()[0]
    connection.close()
    assert planned == 0 and delivered == 0
    # The baseline now stocks Saturday for Valentine's Sunday dinner.
    assert sold_valentines > 200
