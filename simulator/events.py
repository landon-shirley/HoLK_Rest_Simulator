"""Event injection: load, validate, and resolve event JSON files (M5a).

Every event impact names a target from TARGET_REGISTRY. Unknown targets,
unknown ids, disallowed operations, bad value types and bad days fail at load
time with an EventValidationError that names the event_id and the target.

Events never draw random numbers. They only change parameter values on the
days inside their window, so every named random stream is untouched.
"""

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence


DEFAULT_EVENTS_DIR = Path(__file__).resolve().parent.parent / "events"
VISIBILITIES = ("hidden", "announced")
EVENT_FIELDS = {
    "event_id",
    "start_day",
    "end_day",
    "start_date",
    "end_date",
    "description",
    "visibility",
    "impacts",
}
IMPACT_FIELDS = {"target", "operation", "value"}
WEEKDAYS = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
)
WEEKDAY_AVERAGE_FIELDS = {"weekday_average", "weeks", "multiplier"}


class EventValidationError(ValueError):
    """An event file failed registry validation at load time."""


@dataclass(frozen=True)
class TargetSpec:
    """One allowed event target.

    pattern: dotted target with at most one <id> placeholder.
    id_kind: which config collection the placeholder must name, or None.
    value_type: "count" (non-negative number), "rate" (probability),
        "days" (integer day count), or "flag" (disable).
    operations: operations allowed on this target.
    """

    pattern: str
    id_kind: str | None
    value_type: str
    operations: tuple[str, ...]


TARGET_REGISTRY: tuple[TargetSpec, ...] = (
    TargetSpec("demand.covers", None, "count", ("multiply", "set")),
    TargetSpec("demand.covers.<daypart>", "daypart", "count", ("multiply", "set")),
    TargetSpec(
        "vendor.<vendor_id>.lead_time_days", "vendor", "days", ("add", "set")
    ),
    TargetSpec(
        "vendor.<vendor_id>.late_delivery_rate", "vendor", "rate", ("set", "multiply")
    ),
    TargetSpec(
        "vendor.<vendor_id>.same_day_late_rate",
        "vendor",
        "rate",
        ("set", "multiply"),
    ),
    TargetSpec(
        "vendor.<vendor_id>.next_day_miss_rate",
        "vendor",
        "rate",
        ("set", "multiply"),
    ),
    TargetSpec(
        "vendor.<vendor_id>.short_shipment_rate", "vendor", "rate", ("set", "multiply")
    ),
    TargetSpec("menu.<item_id>", "menu_item", "flag", ("disable",)),
    # Opens a daypart on a day that is otherwise closed (M5b, D30). The same
    # event must set that daypart's covers, because a closed day has none.
    TargetSpec("calendar.open.<daypart>", "daypart", "flag", ("set",)),
    # Closes the whole day: no service and no vendor deliveries (D35).
    TargetSpec("calendar.closed", None, "flag", ("set",)),
    # No vendor deliveries on an otherwise open day (D34).
    TargetSpec("calendar.deliveries", None, "flag", ("disable",)),
    TargetSpec(
        "inventory.<ingredient_id>.storage_capacity",
        "ingredient",
        "count",
        ("multiply", "set"),
    ),
    TargetSpec(
        "inventory.<ingredient_id>.unit_cost",
        "ingredient",
        "count",
        ("multiply", "set"),
    ),
)


@dataclass(frozen=True)
class Impact:
    target: str
    operation: str
    value: Any


@dataclass(frozen=True)
class Event:
    event_id: str
    start_day: int
    end_day: int
    description: str
    visibility: str
    impacts: tuple[Impact, ...]

    def is_active(self, day_number: int) -> bool:
        return self.start_day <= day_number <= self.end_day

    def impacts_json(self) -> str:
        return json.dumps(
            [
                {"target": i.target, "operation": i.operation, "value": i.value}
                for i in self.impacts
            ],
            sort_keys=True,
            separators=(",", ":"),
        )

    def intended_impact(self) -> str:
        def describe(i: Impact) -> str:
            if i.operation == "disable":
                return f"{i.target} disabled"
            if i.target.startswith("calendar.open."):
                return f"{i.target.rsplit('.', 1)[1]} opened"
            if i.target == "calendar.closed":
                return "day closed (no service, no deliveries)"
            if isinstance(i.value, dict):
                return (
                    f"{i.target} set to the {i.value['weeks']}-"
                    f"{i.value['weekday_average']} average x {i.value['multiplier']!r}"
                )
            return f"{i.target} {i.operation} {i.value!r}"

        parts = [describe(i) for i in self.impacts]
        return f"days {self.start_day}-{self.end_day}: " + "; ".join(parts)

    def calendar_entry(self) -> dict[str, Any]:
        """The event as it appears in a day's active calendar events."""
        return {
            "event_id": self.event_id,
            "type": "injected",
            "visibility": self.visibility,
            "description": self.description,
            "start_day": self.start_day,
            "end_day": self.end_day,
            "impacts": json.loads(self.impacts_json()),
        }


def _ids_for(kind: str, config: dict[str, Any]) -> set[str]:
    if kind == "daypart":
        return set(config["world"]["dayparts"])
    if kind == "vendor":
        return {vendor["vendor_id"] for vendor in config["vendors"]}
    if kind == "menu_item":
        return set(config["menu_items"])
    if kind == "ingredient":
        return set(config["inventory"]["ingredients"])
    raise KeyError(kind)


def _match_target(
    target: str, config: dict[str, Any], fail: Any
) -> TargetSpec:
    parts = target.split(".")
    for spec in TARGET_REGISTRY:
        pattern_parts = spec.pattern.split(".")
        if len(pattern_parts) != len(parts):
            continue
        placeholder = None
        matched = True
        for pattern_part, part in zip(pattern_parts, parts):
            if pattern_part.startswith("<"):
                placeholder = part
            elif pattern_part != part:
                matched = False
                break
        if not matched:
            continue
        if spec.id_kind is not None and placeholder not in _ids_for(
            spec.id_kind, config
        ):
            fail(
                f"unknown {spec.id_kind} id {placeholder!r} "
                f"(allowed: {sorted(_ids_for(spec.id_kind, config))})"
            )
        return spec
    fail(
        "unknown target (allowed patterns: "
        + ", ".join(spec.pattern for spec in TARGET_REGISTRY)
        + ")"
    )
    raise AssertionError("unreachable")


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_weekday_average(value: dict[str, Any], fail: Any) -> None:
    if set(value) != WEEKDAY_AVERAGE_FIELDS:
        fail(f"a reference value needs exactly {sorted(WEEKDAY_AVERAGE_FIELDS)}")
    if value["weekday_average"] not in WEEKDAYS:
        fail(f"weekday_average must be a weekday name, got {value['weekday_average']!r}")
    if not _is_int(value["weeks"]) or value["weeks"] < 1:
        fail("weeks must be a positive integer")
    if not _is_number(value["multiplier"]) or value["multiplier"] < 0:
        fail("multiplier must be a non-negative number")


def _check_value(
    spec: TargetSpec, target: str, operation: str, value: Any, fail: Any
) -> None:
    if spec.value_type == "flag":
        if value is not True:
            fail(f"{operation} takes value true" + (
                " or no value" if operation == "disable" else ""
            ))
        return
    if (
        isinstance(value, dict)
        and spec.pattern == "demand.covers.<daypart>"
        and operation == "set"
    ):
        _check_weekday_average(value, fail)
        return
    if spec.value_type == "days":
        if not _is_int(value):
            fail(f"{operation} value must be an integer number of days")
        if operation == "set" and value < 1:
            fail("lead time must be at least 1 day")
        return
    if not _is_number(value):
        fail(f"{operation} value must be a finite number, got {value!r}")
    if value < 0:
        fail(f"{operation} value must not be negative")
    if spec.value_type == "rate" and operation == "set" and value > 1:
        fail("rate must be between 0 and 1")


def validate_event(
    raw: Any, config: dict[str, Any], source: str = "<event>"
) -> Event | None:
    """Validate one event mapping against the registry and return an Event.

    Returns None for a dated event that falls wholly outside the world.
    """
    event_id = raw.get("event_id") if isinstance(raw, dict) else None
    label = event_id if isinstance(event_id, str) and event_id else source

    def fail_event(message: str) -> None:
        raise EventValidationError(f"event {label!r}: {message}")

    if not isinstance(raw, dict):
        fail_event("event must be a JSON object")
    if not isinstance(event_id, str) or not event_id:
        fail_event("event_id must be a non-empty string")
    unknown_fields = set(raw) - EVENT_FIELDS
    if unknown_fields:
        fail_event(f"unknown fields {sorted(unknown_fields)}")
    day_count = int(config["world"]["day_count"])
    world_start = date.fromisoformat(config["world"]["start_date"])
    has_days = "start_day" in raw or "end_day" in raw
    has_dates = "start_date" in raw or "end_date" in raw
    if has_days == has_dates:
        fail_event("give either start_day/end_day or start_date/end_date")
    if has_dates:
        try:
            start_date = date.fromisoformat(raw.get("start_date"))
            end_date = date.fromisoformat(raw.get("end_date"))
        except (TypeError, ValueError):
            fail_event("start_date and end_date must be ISO dates (YYYY-MM-DD)")
        if start_date > end_date:
            fail_event("start_date must not be after end_date")
        start_day = (start_date - world_start).days + 1
        end_day = (end_date - world_start).days + 1
        # A dated event wholly outside the simulated period (a holiday in
        # another year, or a short test world) simply does not happen.
        if end_day < 1 or start_day > day_count:
            return None
    else:
        start_day = raw.get("start_day")
        end_day = raw.get("end_day")
    if not _is_int(start_day) or not _is_int(end_day):
        fail_event("start_day and end_day must be integers")
    if not 1 <= start_day <= end_day <= day_count:
        fail_event(
            f"days must satisfy 1 <= start_day <= end_day <= {day_count}, "
            f"got start_day={start_day}, end_day={end_day}"
        )
    description = raw.get("description", "")
    if not isinstance(description, str):
        fail_event("description must be a string")
    visibility = raw.get("visibility", "hidden")
    if visibility not in VISIBILITIES:
        fail_event(f"visibility must be one of {VISIBILITIES}, got {visibility!r}")
    raw_impacts = raw.get("impacts")
    if not isinstance(raw_impacts, list) or not raw_impacts:
        fail_event("impacts must be a non-empty list")

    impacts = []
    for raw_impact in raw_impacts:
        target = raw_impact.get("target") if isinstance(raw_impact, dict) else None

        def fail(message: str, target: Any = target) -> None:
            raise EventValidationError(
                f"event {label!r}, target {target!r}: {message}"
            )

        if not isinstance(raw_impact, dict):
            fail("impact must be a JSON object")
        if set(raw_impact) - IMPACT_FIELDS:
            fail(f"unknown impact fields {sorted(set(raw_impact) - IMPACT_FIELDS)}")
        if not isinstance(target, str) or not target:
            fail("target must be a non-empty string")
        spec = _match_target(target, config, fail)
        operation = raw_impact.get("operation")
        if operation not in spec.operations:
            fail(
                f"operation {operation!r} is not allowed "
                f"(allowed: {list(spec.operations)})"
            )
        value = raw_impact.get("value", True if operation == "disable" else None)
        _check_value(spec, target, operation, value, fail)
        if isinstance(value, dict):
            weekday = WEEKDAYS.index(value["weekday_average"])
            for day_number in range(start_day, end_day + 1):
                day = world_start + timedelta(days=day_number - 1)
                back = (day.weekday() - weekday - 1) % 7 + 1
                earliest = day_number - back - 7 * (value["weeks"] - 1)
                if earliest < 1:
                    fail(
                        f"needs {value['weeks']} {value['weekday_average']}s "
                        f"before day {day_number}, but the world starts on day 1"
                    )
        impacts.append(Impact(target=target, operation=operation, value=value))

    targets = {impact.target for impact in impacts}
    if "calendar.closed" in targets and any(
        t.startswith("calendar.open.") for t in targets
    ):
        raise EventValidationError(
            f"event {label!r}, target 'calendar.closed': cannot also open a daypart"
        )
    for impact in impacts:
        if impact.target.startswith("calendar.open."):
            daypart = impact.target.rsplit(".", 1)[1]
            if not any(
                other.operation == "set"
                and other.target in ("demand.covers", f"demand.covers.{daypart}")
                for other in impacts
            ):
                raise EventValidationError(
                    f"event {label!r}, target {impact.target!r}: an opened "
                    f"daypart needs a demand.covers.{daypart} set impact in the "
                    "same event"
                )

    return Event(
        event_id=event_id,
        start_day=start_day,
        end_day=end_day,
        description=description,
        visibility=visibility,
        impacts=tuple(impacts),
    )


def _base_value(target: str, config: dict[str, Any]) -> float | None:
    parts = target.split(".")
    if parts[0] == "vendor":
        vendor = next(v for v in config["vendors"] if v["vendor_id"] == parts[1])
        return vendor[parts[2]]
    if parts[0] == "inventory" and parts[2] == "unit_cost":
        return config["inventory"]["ingredients"][parts[1]]["unit_cost"]
    return None


def validate_events(
    raw_events: Iterable[tuple[str, Any]], config: dict[str, Any]
) -> tuple[Event, ...]:
    """Validate events in order, reject duplicate ids, and check combined values.

    Combined check: on every day, overlapping add/multiply impacts on a vendor
    lead time or rate must still give a lead time of at least 1 day and a rate
    in [0, 1].
    """
    events: list[Event] = []
    seen: set[str] = set()
    for source, raw in raw_events:
        event = validate_event(raw, config, source)
        if event is None:
            continue
        if event.event_id in seen:
            raise EventValidationError(
                f"event {event.event_id!r}: duplicate event_id ({source})"
            )
        seen.add(event.event_id)
        events.append(event)
    result = tuple(events)
    for event in result:
        for impact in event.impacts:
            base = _base_value(impact.target, config)
            if base is None:
                continue
            for day_number in range(event.start_day, event.end_day + 1):
                value = resolve(result, impact.target, base, day_number)
                if impact.target.endswith("lead_time_days") and value < 1:
                    raise EventValidationError(
                        f"event {event.event_id!r}, target {impact.target!r}: "
                        f"lead time falls to {value} on day {day_number}"
                    )
                if impact.target.endswith("_rate") and not 0 <= value <= 1:
                    raise EventValidationError(
                        f"event {event.event_id!r}, target {impact.target!r}: "
                        f"rate becomes {value} on day {day_number}"
                    )
                if impact.target.endswith(".unit_cost") and (
                    not math.isfinite(value) or value < 0
                ):
                    raise EventValidationError(
                        f"event {event.event_id!r}, target {impact.target!r}: "
                        f"unit cost becomes invalid on day {day_number}"
                    )
    return result


def load_events(
    directory: str | Path = DEFAULT_EVENTS_DIR, config: dict[str, Any] | None = None
) -> tuple[Event, ...]:
    """Load every *.json file in a directory, in file-name order, one event each."""
    if config is None:
        from simulator.config import load_config

        config = load_config()
    if not Path(directory).is_dir():
        raise EventValidationError(f"event folder {str(directory)!r} does not exist")
    raw_events = []
    for path in sorted(Path(directory).glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise EventValidationError(f"event file {path.name}: invalid JSON ({error})")
        raw_events.append((path.name, raw))
    return validate_events(raw_events, config)


def events_from_dicts(
    raw_events: Sequence[dict[str, Any]], config: dict[str, Any]
) -> tuple[Event, ...]:
    """Validate in-memory event mappings exactly as load_events would."""
    return validate_events(
        ((f"<event {index}>", raw) for index, raw in enumerate(raw_events)), config
    )


def events_digest(events: Sequence[Event]) -> str:
    canonical = json.dumps(
        [
            {
                "event_id": e.event_id,
                "start_day": e.start_day,
                "end_day": e.end_day,
                "description": e.description,
                "visibility": e.visibility,
                "impacts": json.loads(e.impacts_json()),
            }
            for e in events
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def apply_operation(value: Any, operation: str, operand: Any) -> Any:
    if operation == "add":
        return value + operand
    if operation == "multiply":
        return value * operand
    if operation == "set":
        return operand
    raise ValueError(f"operation {operation!r} cannot be applied to a value")


def resolve(
    events: Sequence[Event], target: str, base: Any, day_number: int
) -> Any:
    """Apply every active impact on target, in event order then impact order."""
    value = base
    for event in events:
        if not event.is_active(day_number):
            continue
        for impact in event.impacts:
            if impact.target == target:
                value = apply_operation(value, impact.operation, impact.value)
    return value


def weekday_reference_days(day_number: int, value: dict[str, Any], config: dict[str, Any]) -> list[int]:
    """Day numbers of the last value['weeks'] matching weekdays before day_number."""
    world_start = date.fromisoformat(config["world"]["start_date"])
    day = world_start + timedelta(days=day_number - 1)
    back = (day.weekday() - WEEKDAYS.index(value["weekday_average"]) - 1) % 7 + 1
    return [day_number - back - 7 * week for week in range(value["weeks"])]


def opened_dayparts(calendar_events: Sequence[dict[str, Any]]) -> set[str]:
    """Dayparts opened by injected calendar entries active on a day."""
    return {
        impact["target"].rsplit(".", 1)[1]
        for event in calendar_events
        if event["type"] == "injected"
        for impact in event["impacts"]
        if impact["target"].startswith("calendar.open.")
    }


def closes_day(calendar_events: Sequence[dict[str, Any]]) -> bool:
    return any(
        impact["target"] == "calendar.closed"
        for event in calendar_events
        if event["type"] == "injected"
        for impact in event["impacts"]
    )


def disables_deliveries(calendar_events: Sequence[dict[str, Any]]) -> bool:
    """True when injected entries stop all vendor deliveries on the day."""
    return closes_day(calendar_events) or any(
        impact["target"] == "calendar.deliveries"
        for event in calendar_events
        if event["type"] == "injected"
        for impact in event["impacts"]
    )


def disabled_items(events: Sequence[Event], day_number: int) -> frozenset[str]:
    return frozenset(
        impact.target.split(".", 1)[1]
        for event in events
        if event.is_active(day_number)
        for impact in event.impacts
        if impact.operation == "disable" and impact.target.startswith("menu.")
    )
