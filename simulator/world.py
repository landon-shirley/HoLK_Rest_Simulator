"""Pre-generate the hidden daily world and vendor outcomes."""

import json
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from simulator.config import config_hash, validate_benchmark_seed
from simulator.events import (
    DEFAULT_EVENTS_DIR,
    Event,
    closes_day,
    disables_deliveries,
    events_digest,
    load_events,
    opened_dayparts,
    resolve,
    weekday_reference_days,
)
from simulator.rng import make_rng
from simulator.vendor_drift import (
    DRIFT_OFF,
    VendorDriftEngine,
    validate_sm1_seed,
    validate_world_mode,
)


DAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
MONTH_NAMES = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class World:
    world_id: str
    seed: int
    seed_set: str
    config_hash: str
    daily: tuple[dict[str, Any], ...]
    vendor_daily: tuple[dict[str, Any], ...]
    guests: tuple[dict[str, Any], ...]
    # Injected events (M5a), in application order. Empty for a no-event world.
    events: tuple[Event, ...] = ()
    # Expected covers per day with no injected event applied, keyed by
    # day_number then daypart. Used for capacity and opening stock so an event
    # changes nothing outside its window. Empty for a no-event world.
    event_free_expected_covers: tuple[tuple[int, tuple[tuple[str, float], ...]], ...] = ()
    # World-level realized impact per event (D29): each metric inside the
    # event's window, with events and for the same seed with no events.
    realized_impacts: tuple[dict[str, Any], ...] = ()
    # D59: per day, daypart and staple ingredient, whether the kitchen gets
    # more of a staple right away when it runs out (pre-drawn, like vendor
    # outcomes, so every policy faces the same draws).
    staple_recovery: tuple[dict[str, Any], ...] = ()
    # D76: same-day late flags for v2 vendors; empty for v1 worlds.
    vendor_same_day_late: tuple[dict[str, Any], ...] = ()
    # D86 SM-1 answer-key data. These rows are never included in observations.
    vendor_drift: tuple[dict[str, Any], ...] = ()
    vendor_drift_daily: tuple[dict[str, Any], ...] = ()
    lesson_records: tuple[dict[str, Any], ...] = ()
    world_mode: str = DRIFT_OFF


def _validate_config(config: dict[str, Any]) -> None:
    world_config = config["world"]
    day_count = int(world_config["day_count"])
    policy_days = int(world_config.get("policy_days", 365))
    if policy_days < 1 or policy_days > day_count:
        raise ValueError(
            "world.policy_days must be between 1 and world.day_count - 1"
        )
    if day_count == 395 and policy_days >= day_count:
        raise ValueError(
            "world.policy_days must be less than world.day_count"
        )
    for seed_set, seed_range in config["seed_policy"].items():
        if seed_range["minimum"] > seed_range["maximum"]:
            raise ValueError(f"{seed_set} seed range is invalid")
    demand = config["world"]["demand"]
    shares = demand["daypart_share"]
    if abs(sum(shares.values()) - 1.0) > 1e-12:
        raise ValueError("Daypart shares must sum to 1")
    weather_states = config["world"]["weather"]["states"]
    probability_total = sum(state["probability"] for state in weather_states.values())
    if abs(probability_total - 1.0) > 1e-12:
        raise ValueError("Weather probabilities must sum to 1")
    for vendor in config["vendors"]:
        lower, upper = vendor["short_fill_fraction"]
        if lower > upper:
            raise ValueError(f"Invalid short-fill range for {vendor['vendor_id']}")
        for rate_key in ("same_day_late_rate", "next_day_miss_rate"):
            if rate_key in vendor and not 0 <= vendor[rate_key] <= 1:
                raise ValueError(f"{vendor['vendor_id']} {rate_key} must be in [0, 1]")
        if ("same_day_late_rate" in vendor) != ("next_day_miss_rate" in vendor):
            raise ValueError(
                f"{vendor['vendor_id']} must define both D76 vendor failure rates"
            )
    menu_items = config["menu_items"]
    sales_mix = config["sales_mix"]
    for daypart in config["world"]["dayparts"]:
        _validate_mix(
            sales_mix["entree"][daypart],
            menu_items,
            "entree",
            f"{daypart} entree mix",
        )
        rates = sales_mix["add_on_rates"][daypart]
        for course in add_on_courses(config):
            if not 0 <= rates[course] <= 1:
                raise ValueError(f"{daypart} {course} add-on rate must be in [0, 1]")
            _validate_mix(
                add_on_mix(config, course, daypart),
                menu_items,
                course,
                f"{daypart} {course} mix",
            )
    if not 0 <= config["substitution"]["share"] <= 1:
        raise ValueError("Substitution share must be in [0, 1]")


def _validate_mix(
    mix: dict[str, float],
    menu_items: dict[str, dict[str, Any]],
    course: str,
    description: str,
) -> None:
    if (
        not mix
        or any(not 0 <= probability <= 1 for probability in mix.values())
        or abs(sum(mix.values()) - 1.0) > 1e-12
    ):
        raise ValueError(f"{description} probabilities must sum to 1")
    if any(
        item_id not in menu_items or menu_items[item_id]["course"] != course
        for item_id in mix
    ):
        raise ValueError(f"{description} contains an item from another course")


def _sample_choices(rng: Any, mix: dict[str, float], count: int) -> list[str]:
    choices = tuple(mix)
    probabilities = tuple(mix[item_id] for item_id in choices)
    return [str(item) for item in rng.choice(choices, size=count, p=probabilities)]


def add_on_courses(config: dict[str, Any]) -> tuple[str, ...]:
    """Return configured add-on courses in service order."""
    if "side" in config["sales_mix"]:
        return ("starter", "side", "dessert")
    return ("starter", "dessert")


def add_on_mix(
    config: dict[str, Any], course: str, daypart: str
) -> dict[str, float]:
    """Get an add-on mix, supporting legacy flat and daypart-specific shapes."""
    mix = config["sales_mix"][course]
    if daypart in mix and isinstance(mix[daypart], dict):
        return mix[daypart]
    return mix


def _generate_guests(
    seed: int,
    world_id: str,
    day_number: int,
    daypart: str,
    count: int,
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    sales_mix = config["sales_mix"]
    prefix = f"guests_{daypart}_day{day_number}"
    entree_choices = _sample_choices(
        make_rng(seed, f"{prefix}_entree"),
        sales_mix["entree"][daypart],
        count,
    )
    rates = sales_mix["add_on_rates"][daypart]
    orders_starter = (
        make_rng(seed, f"{prefix}_starter_addon").random(count) < rates["starter"]
    )
    orders_dessert = (
        make_rng(seed, f"{prefix}_dessert_addon").random(count) < rates["dessert"]
    )
    sampled_starters = _sample_choices(
        make_rng(seed, f"{prefix}_starter_choice"),
        add_on_mix(config, "starter", daypart),
        int(orders_starter.sum()),
    )
    sampled_desserts = _sample_choices(
        make_rng(seed, f"{prefix}_dessert_choice"),
        add_on_mix(config, "dessert", daypart),
        int(orders_dessert.sum()),
    )
    starter_iter = iter(sampled_starters)
    dessert_iter = iter(sampled_desserts)
    has_side_course = "side" in sales_mix
    if has_side_course:
        orders_side = (
            make_rng(seed, f"{prefix}_side_course_addon").random(count)
            < rates["side"]
        )
        sampled_sides = _sample_choices(
            make_rng(seed, f"{prefix}_side_course_choice"),
            add_on_mix(config, "side", daypart),
            int(orders_side.sum()),
        )
        side_iter = iter(sampled_sides)
    # D60: which borrowed side a guest picks when their side is swapped.
    side_draws = make_rng(seed, f"{prefix}_side_choice").random(count)
    substitution_draws = {
        course: make_rng(seed, f"{prefix}_substitution_{course}").random((count, 2))
        for course in ("entree", "starter", "dessert")
    }
    if has_side_course:
        substitution_draws["side"] = make_rng(
            seed, f"{prefix}_substitution_side"
        ).random((count, 2))

    guests = []
    for guest_index in range(count):
        orders_starter_for_guest = bool(orders_starter[guest_index])
        orders_dessert_for_guest = bool(orders_dessert[guest_index])
        guest = {
            "world_id": world_id,
            "day_number": day_number,
            "daypart": daypart,
            "guest_index": guest_index,
            "entree_choice": entree_choices[guest_index],
            "orders_starter": int(orders_starter_for_guest),
            "starter_choice": next(starter_iter) if orders_starter_for_guest else None,
            "orders_dessert": int(orders_dessert_for_guest),
            "dessert_choice": next(dessert_iter) if orders_dessert_for_guest else None,
        }
        if has_side_course:
            orders_side_for_guest = bool(orders_side[guest_index])
            guest["orders_side"] = int(orders_side_for_guest)
            guest["side_choice"] = (
                next(side_iter) if orders_side_for_guest else None
            )
        for course, draws in substitution_draws.items():
            guest[f"{course}_sub_decision_u"] = float(draws[guest_index, 0])
            guest[f"{course}_sub_pick_u"] = float(draws[guest_index, 1])
        guest["side_pick_u"] = float(side_draws[guest_index])
        guests.append(guest)
    return guests


def _active_events(
    config: dict[str, Any],
    calendar_date: date,
    day_number: int | None = None,
    injected_events: tuple[Event, ...] = (),
) -> tuple[list[dict[str, Any]], bool]:
    """Calendar events active on a date: closures, football, injected events.

    Injected events are matched by day_number and carry their visibility;
    callers that build observations must drop the hidden ones. An injected
    calendar.open impact opens an otherwise closed day (D30).
    """
    calendar = config["world"]["calendar"]
    day_name = DAY_NAMES[calendar_date.weekday()]
    events: list[dict[str, Any]] = []
    is_open = day_name not in calendar["weekly_closed_days"]
    if not is_open:
        events.append({"event_id": "weekly_closure", "type": "closure"})

    for closure in calendar["closure_dates"]:
        if calendar_date.isoformat() == closure["date"]:
            events.append({"event_id": closure["event_id"], "type": "closure"})
            is_open = False

    for game in calendar["football"]["schedule"]:
        if calendar_date.isoformat() == game["date"]:
            events.append(
                {
                    "event_id": f"football_{game['date']}",
                    "type": "football",
                    "status": game["status"],
                    "kickoff": game["kickoff"],
                }
            )
    if day_number is not None:
        for event in injected_events:
            if event.is_active(day_number):
                events.append(event.calendar_entry())
        if not is_open and opened_dayparts(events):
            is_open = True
        if closes_day(events):
            is_open = False
    return events, is_open


def _event_factor(
    config: dict[str, Any], events: list[dict[str, Any]], daypart: str
) -> float:
    factor = 1.0
    football_factors = config["world"]["calendar"]["football"]["factors"]
    for event in events:
        if event["type"] == "football":
            factor *= football_factors[event["status"]][event["kickoff"]][daypart]
    return factor


def _apply_cover_impacts(
    config: dict[str, Any],
    events: list[dict[str, Any]],
    daypart: str,
    expected: float,
    day_number: int | None = None,
    history: dict[int, dict[str, float]] | None = None,
) -> float:
    """Apply injected demand.covers impacts after all calendar factors.

    demand.covers set gives the day total, split by daypart share;
    demand.covers.<daypart> set gives that daypart's covers directly, or, with
    a weekday_average value, the mean expected covers of that daypart on the
    last N matching weekdays (as generated, before this day) x multiplier.
    """
    share = config["world"]["demand"]["daypart_share"][daypart]
    for event in events:
        if event["type"] != "injected":
            continue
        for impact in event["impacts"]:
            if impact["target"] == "demand.covers":
                operand = (
                    impact["value"] * share
                    if impact["operation"] == "set"
                    else impact["value"]
                )
            elif impact["target"] == f"demand.covers.{daypart}":
                operand = impact["value"]
                if isinstance(operand, dict):
                    days = weekday_reference_days(day_number, operand, config)
                    operand = (
                        sum(history[day][daypart] for day in days) / len(days)
                    ) * operand["multiplier"]
            else:
                continue
            if impact["operation"] == "multiply":
                expected = expected * operand
            else:
                expected = float(operand)
    return expected


def _forecast_weather(
    weather_config: dict[str, Any],
    actual_weather: str,
    forecast_rngs: dict[Any, Any],
) -> str:
    states = tuple(weather_config["states"])
    forecasts: dict[str, str] = {}
    accuracies = weather_config["forecast_accuracy_by_lead_days"]
    for lead_days, accuracy in accuracies.items():
        forecasts[str(lead_days)] = _forecast_for_day(
            forecast_rngs[lead_days], states, actual_weather, accuracy
        )
    return json.dumps(forecasts, sort_keys=True, separators=(",", ":"))


def _forecast_for_day(
    rng: Any, states: tuple[str, ...], actual_weather: str, accuracy: float
) -> str:
    if rng.random() < accuracy:
        return actual_weather
    alternatives = tuple(state for state in states if state != actual_weather)
    return str(rng.choice(alternatives))


def generate_world(
    seed: int,
    config: dict[str, Any],
    seed_set: str = "development",
    events: tuple[Event, ...] | None = None,
    *,
    world_mode: str = DRIFT_OFF,
    selected_benchmark: str | None = None,
) -> World:
    """Generate the full world.

    events=None loads the repository events/ folder (the default world,
    including holidays per D30); pass () for a world with no injected events.
    """
    _validate_config(config)
    if events is None:
        events = load_events(DEFAULT_EVENTS_DIR, config)
    events = tuple(events)
    if seed_set not in config["seed_policy"]:
        raise ValueError(f"Unknown seed set: {seed_set}")
    seed_policy = config["seed_policy"][seed_set]
    if not seed_policy["minimum"] <= seed <= seed_policy["maximum"]:
        raise ValueError(
            f"{seed_set.capitalize()} seed must be in "
            f"{seed_policy['minimum']}..{seed_policy['maximum']}"
        )
    validate_world_mode(world_mode)
    if seed_set == "benchmark" and selected_benchmark is not None:
        validate_benchmark_seed(seed, config, selected_benchmark)
    if world_mode != DRIFT_OFF:
        benchmark_seeds = (
            config["benchmark_sm1"]["seeds"]
            if seed_set == "benchmark"
            else None
        )
        validate_sm1_seed(seed, seed_set, benchmark_seeds)
        if not all(
            "same_day_late_rate" in vendor and "next_day_miss_rate" in vendor
            for vendor in config["vendors"]
        ):
            raise ValueError("SM-1 drift requires D76 v2 vendor failure rates")

    world_config = config["world"]
    demand_config = world_config["demand"]
    weather_config = world_config["weather"]
    start_date = date.fromisoformat(world_config["start_date"])
    digest = config_hash(config)
    world_id = f"{seed}-{digest}"
    if events:
        world_id = f"{world_id}-events-{events_digest(events)[:16]}"
    if world_mode != DRIFT_OFF:
        world_id = f"{world_id}-{world_mode}"
    event_free_covers: list[tuple[int, tuple[tuple[str, float], ...]]] = []
    weather_states = tuple(weather_config["states"])
    weather_probabilities = tuple(
        weather_config["states"][state]["probability"] for state in weather_states
    )
    daily_rows: list[dict[str, Any]] = []
    guest_rows: list[dict[str, Any]] = []
    expected_history: dict[int, dict[str, float]] = {}
    no_delivery_days: set[int] = set()

    for day_number in range(1, world_config["day_count"] + 1):
        calendar_date = start_date + timedelta(days=day_number - 1)
        day_name = DAY_NAMES[calendar_date.weekday()]
        month_name = MONTH_NAMES[calendar_date.month - 1]
        day_events, is_open = _active_events(
            config, calendar_date, day_number, events
        )
        weather_rng = make_rng(seed, f"weather_day{day_number}")
        actual_weather = str(
            weather_rng.choice(weather_states, p=weather_probabilities)
        )
        forecast_rngs = {
            lead_days: make_rng(
                seed, f"weather_forecast_{lead_days}d_day{day_number}"
            )
            for lead_days in weather_config["forecast_accuracy_by_lead_days"]
        }
        weather_forecast = _forecast_weather(
            weather_config, actual_weather, forecast_rngs
        )

        day_factor = demand_config["day_of_week_factors"][day_name]
        seasonal_factor = demand_config["seasonality"][month_name]
        weather_factor = weather_config["states"][actual_weather]["demand_factor"]
        expected_covers: dict[str, float] = {}
        true_covers: dict[str, int] = {}
        event_free: list[tuple[str, float]] = []
        base_open = not any(event["type"] == "closure" for event in day_events)
        opened = opened_dayparts(day_events)
        closed_by_event = closes_day(day_events)
        if disables_deliveries(day_events):
            no_delivery_days.add(day_number)
        for daypart in world_config["dayparts"]:
            daypart_open = not closed_by_event and (base_open or daypart in opened)
            cover_rng = make_rng(seed, f"covers_{daypart}_day{day_number}")
            expected = (
                demand_config["base_covers"]
                * demand_config["daypart_share"][daypart]
                * day_factor
                * seasonal_factor
                * weather_factor
                * _event_factor(config, day_events, daypart)
            )
            if not base_open:
                expected = 0.0
            event_free.append((daypart, expected))
            if not daypart_open:
                expected = 0.0
            if daypart_open:
                expected = _apply_cover_impacts(
                    config,
                    day_events,
                    daypart,
                    expected,
                    day_number,
                    expected_history,
                )
            expected_covers[daypart] = expected
            sampled_covers = int(cover_rng.poisson(expected))
            true_covers[daypart] = sampled_covers if daypart_open else 0
            if daypart_open:
                guest_rows.extend(
                    _generate_guests(
                        seed,
                        world_id,
                        day_number,
                        daypart,
                        true_covers[daypart],
                        config,
                    )
                )

        daily_rows.append(
            {
                "world_id": world_id,
                "day_number": day_number,
                "calendar_date": calendar_date.isoformat(),
                "day_of_week": day_name,
                "is_open": int(is_open),
                "actual_weather": actual_weather,
                "weather_forecast": weather_forecast,
                "active_calendar_events": json.dumps(
                    day_events, sort_keys=True, separators=(",", ":")
                ),
                "expected_lunch_covers": expected_covers["lunch"],
                "true_lunch_covers": true_covers["lunch"],
                "expected_dinner_covers": expected_covers["dinner"],
                "true_dinner_covers": true_covers["dinner"],
            }
        )
        event_free_covers.append((day_number, tuple(event_free)))
        expected_history[day_number] = dict(expected_covers)

    vendor_rows: list[dict[str, Any]] = []
    vendor_same_day_late_rows: list[dict[str, Any]] = []
    vendor_draws: dict[tuple[int, str], tuple[float, float]] = {}
    for vendor in config["vendors"]:
        vendor_id = vendor["vendor_id"]
        lower_fill, upper_fill = vendor["short_fill_fraction"]
        delivery_weekdays = set(vendor["delivery_weekdays"])

        for row in daily_rows:
            day_number = row["day_number"]
            short_rng = make_rng(seed, f"vendor_{vendor_id}_short_day{day_number}")
            fill_rng = make_rng(seed, f"vendor_{vendor_id}_fill_day{day_number}")
            late_rng = make_rng(seed, f"vendor_{vendor_id}_late_day{day_number}")
            hotshot_rng = make_rng(
                seed, f"vendor_{vendor_id}_hotshot_day{day_number}"
            )
            day_name = row["day_of_week"]
            date_is_closed = row["is_open"] == 0
            short_rate = resolve(
                events,
                f"vendor.{vendor_id}.short_shipment_rate",
                vendor["short_shipment_rate"],
                day_number,
            )
            late_rate = resolve(
                events,
                f"vendor.{vendor_id}."
                f"{'next_day_miss_rate' if 'next_day_miss_rate' in vendor else 'late_delivery_rate'}",
                vendor.get("next_day_miss_rate", vendor.get("late_delivery_rate")),
                day_number,
            )
            delivery_day = int(
                not date_is_closed
                and day_name in delivery_weekdays
                and day_number not in no_delivery_days
            )
            late_draw = float(late_rng.random())
            is_late = int(late_draw < late_rate)
            if "same_day_late_rate" in vendor:
                same_day_late_rate = resolve(
                    events,
                    f"vendor.{vendor_id}.same_day_late_rate",
                    vendor["same_day_late_rate"],
                    day_number,
                )
                same_day_late_draw = make_rng(
                    seed, f"vendor_{vendor_id}_same_day_late_day{day_number}"
                ).random()
                vendor_draws[(day_number, vendor_id)] = (
                    late_draw,
                    float(same_day_late_draw),
                )
                same_day_late = int(
                    delivery_day and not is_late and same_day_late_draw < same_day_late_rate
                )
                vendor_same_day_late_rows.append(
                    {
                        "world_id": world_id,
                        "day_number": day_number,
                        "vendor_id": vendor_id,
                        "is_same_day_late": same_day_late,
                    }
                )
            vendor_rows.append(
                {
                    "world_id": world_id,
                    "day_number": day_number,
                    "vendor_id": vendor_id,
                    "is_delivery_day": delivery_day,
                    "is_short": int(short_rng.random() < short_rate),
                    # Plain Python arithmetic: numpy's uniform can fuse multiply-add on some builds (Windows ARM64), changing the last bit.
                    "fill_fraction": lower_fill + (upper_fill - lower_fill) * float(fill_rng.random()),
                    "is_late": is_late,
                    "hotshot_recovers": int(
                        hotshot_rng.random() < vendor["hotshot_recovery_rate"]
                    ),
                }
            )

    drift_records: tuple[dict[str, Any], ...] = ()
    drift_daily_records: tuple[dict[str, Any], ...] = ()
    lesson_records: tuple[dict[str, Any], ...] = ()
    if world_mode != DRIFT_OFF:
        engine = VendorDriftEngine(
            world_id,
            [vendor["vendor_id"] for vendor in config["vendors"]],
            world_mode,
        )
        vendor_by_key = {
            (row["day_number"], row["vendor_id"]): row for row in vendor_rows
        }
        same_day_by_key = {
            (row["day_number"], row["vendor_id"]): row
            for row in vendor_same_day_late_rows
        }
        for daily in daily_rows:
            day_number = daily["day_number"]
            engine.begin_day(day_number)
            same_day_rates_used: dict[str, float] = {}
            for vendor in config["vendors"]:
                vendor_id = vendor["vendor_id"]
                key = (day_number, vendor_id)
                late_draw, same_day_late_draw = vendor_draws[key]
                vendor_row = vendor_by_key[key]
                same_day_rate = engine.same_day_rate(
                    vendor_id, daily["actual_weather"]
                )
                same_day_rates_used[vendor_id] = same_day_rate
                is_miss = int(late_draw < engine.next_day_miss_rate)
                same_day_late = int(
                    vendor_row["is_delivery_day"]
                    and not is_miss
                    and same_day_late_draw < same_day_rate
                )
                vendor_row["is_late"] = is_miss
                same_day_by_key[key]["is_same_day_late"] = same_day_late
                engine.record_outcomes(
                    day_number,
                    vendor_id,
                    is_delivery_day=bool(vendor_row["is_delivery_day"]),
                    is_same_day_late=bool(same_day_late),
                    is_next_day_miss=bool(is_miss),
                    actual_weather=daily["actual_weather"],
                )
            engine.record_daily(day_number, same_day_rates_used)
        drift_records = tuple(engine.records)
        drift_daily_records = tuple(engine.daily_records)
        lesson_records = tuple(engine.lesson_records)

    if len(daily_rows) != world_config["day_count"]:
        raise RuntimeError("World generation produced an unexpected number of days")
    expected_vendor_rows = world_config["day_count"] * len(config["vendors"])
    if len(vendor_rows) != expected_vendor_rows:
        raise RuntimeError("World generation produced an unexpected vendor row count")
    staple_rows = _staple_recovery_rows(seed, world_id, config)
    return World(
        world_id=world_id,
        seed=seed,
        seed_set=seed_set,
        config_hash=digest,
        daily=tuple(daily_rows),
        vendor_daily=tuple(vendor_rows),
        guests=tuple(guest_rows),
        events=events,
        event_free_expected_covers=tuple(event_free_covers) if events else (),
        realized_impacts=_realized_impacts(
            seed,
            config,
            events,
            daily_rows,
            event_free_covers,
            vendor_rows,
            vendor_same_day_late_rows,
        ),
        staple_recovery=staple_rows,
        vendor_same_day_late=tuple(vendor_same_day_late_rows),
        vendor_drift=drift_records,
        vendor_drift_daily=drift_daily_records,
        lesson_records=lesson_records,
        world_mode=world_mode,
    )


def _staple_recovery_rows(
    seed: int, world_id: str, config: dict[str, Any]
) -> tuple[dict[str, Any], ...]:
    """D59: one draw per day, daypart and staple. Each staple has its own
    stream, so adding a staple (D61) leaves the other staples' draws alone."""
    staples = config["inventory"].get("staple_ingredients", [])
    rate = config["inventory"].get("staple_recovery_rate", 0.0)
    day_count = int(config["world"]["day_count"])
    draws = {
        ingredient_id: make_rng(seed, f"staple_recovery_{ingredient_id}").random(
            (day_count, 2)
        )
        for ingredient_id in staples
    }
    rows = []
    for day_number in range(1, day_count + 1):
        for daypart_index, daypart in enumerate(("lunch", "dinner")):
            for ingredient_id in staples:
                rows.append(
                    {
                        "world_id": world_id,
                        "day_number": day_number,
                        "daypart": daypart,
                        "ingredient_id": ingredient_id,
                        "recovers": int(
                            draws[ingredient_id][day_number - 1, daypart_index] < rate
                        ),
                    }
                )
    return tuple(rows)


def _realized_impacts(
    seed: int,
    config: dict[str, Any],
    events: tuple[Event, ...],
    daily_rows: list[dict[str, Any]],
    event_free_covers: list[tuple[int, tuple[tuple[str, float], ...]]],
    vendor_rows: list[dict[str, Any]],
    vendor_same_day_late_rows: list[dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """World-level realized impact per event over its window (D29).

    The no-event values are redrawn from the same named streams with the
    event-free parameters, so they equal a world generated with events=().
    Overlapping events each count the combined change on their shared days.
    Inventory-side targets (lead time, menu, capacity) have no world-level
    impact; their effect is measured on runs (M6).
    """
    if not events:
        return ()
    dayparts = config["world"]["dayparts"]
    daily = {row["day_number"]: row for row in daily_rows}
    free = {day: dict(covers) for day, covers in event_free_covers}
    vendors = {vendor["vendor_id"]: vendor for vendor in config["vendors"]}
    vendor_by_day = {(r["day_number"], r["vendor_id"]): r for r in vendor_rows}
    same_day_late_by_day = {
        (r["day_number"], r["vendor_id"]): r["is_same_day_late"]
        for r in vendor_same_day_late_rows
    }
    impacts: list[dict[str, Any]] = []
    for event in events:
        days = range(event.start_day, event.end_day + 1)
        totals: dict[str, list[float]] = {}

        def add(metric: str, with_events: float, without_events: float) -> None:
            pair = totals.setdefault(metric, [0.0, 0.0])
            pair[0] += with_events
            pair[1] += without_events

        for day in days:
            row = daily[day]
            for daypart in dayparts:
                free_expected = free[day][daypart]
                free_true = int(
                    make_rng(seed, f"covers_{daypart}_day{day}").poisson(free_expected)
                )
                add(
                    f"expected_{daypart}_covers",
                    row[f"expected_{daypart}_covers"],
                    free_expected,
                )
                add(
                    f"true_{daypart}_covers",
                    row[f"true_{daypart}_covers"],
                    free_true if free_expected > 0 else 0,
                )
            normally_open = not any(
                e["type"] == "closure"
                for e in json.loads(row["active_calendar_events"])
            )
            add("open_days", row["is_open"], int(normally_open))
            for vendor_id, vendor in vendors.items():
                vendor_row = vendor_by_day[(day, vendor_id)]
                add(
                    f"{vendor_id}_delivery_days",
                    vendor_row["is_delivery_day"],
                    int(normally_open and row["day_of_week"] in vendor["delivery_weekdays"]),
                )
                if "next_day_miss_rate" in vendor:
                    with_events_delivery = bool(vendor_row["is_delivery_day"])
                    without_events_delivery = bool(
                        normally_open
                        and row["day_of_week"] in vendor["delivery_weekdays"]
                    )
                    free_miss = int(
                        without_events_delivery
                        and make_rng(seed, f"vendor_{vendor_id}_late_day{day}").random()
                        < vendor["next_day_miss_rate"]
                    )
                    free_same_day_draw = make_rng(
                        seed, f"vendor_{vendor_id}_same_day_late_day{day}"
                    ).random()
                    free_same_day = int(
                        without_events_delivery
                        and not free_miss
                        and free_same_day_draw < vendor["same_day_late_rate"]
                    )
                    add(
                        f"{vendor_id}_next_day_miss_days",
                        int(with_events_delivery and bool(vendor_row["is_late"])),
                        free_miss,
                    )
                    add(
                        f"{vendor_id}_same_day_late_days",
                        int(
                            with_events_delivery
                            and bool(
                                same_day_late_by_day.get((day, vendor_id), 0)
                            )
                        ),
                        free_same_day,
                    )
                    short_specs = (("is_short", "short_shipment_rate", "short"),)
                else:
                    short_specs = (
                        ("is_late", "late_delivery_rate", "late"),
                        ("is_short", "short_shipment_rate", "short"),
                    )
                for column, rate_key, stream in short_specs:
                    free_flag = int(
                        make_rng(seed, f"vendor_{vendor_id}_{stream}_day{day}").random()
                        < vendor[rate_key]
                    )
                    add(f"{vendor_id}_{column}_days", vendor_row[column], free_flag)
        for metric, (with_events, without_events) in totals.items():
            impacts.append(
                {
                    "event_id": event.event_id,
                    "metric": metric,
                    "with_events": with_events,
                    "without_events": without_events,
                    "difference": with_events - without_events,
                }
            )
    return tuple(impacts)
