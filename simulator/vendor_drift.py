"""D86 world-side vendor drift for SM-1 benchmark scenarios."""

import json
from typing import Any


DRIFT_OFF = "drift-off"
SM1A = "sm1a"
SM1C = "sm1c"
WORLD_MODES = (DRIFT_OFF, SM1A, SM1C)

SM1_DEVELOPMENT_SEEDS = tuple(range(1001, 1031))

_NORMAL_RATE = 0.05
_YELLOW_RATE = 0.075
_YELLOW_INCREMENT = 0.025
_EPISODE_RATE = 0.20
_MISS_RATE = 0.01
_EPISODE_DAYS = 7
_MAX_EPISODES = 2


def validate_world_mode(world_mode: str) -> str:
    if world_mode not in WORLD_MODES:
        raise ValueError(
            f"Unknown world mode {world_mode!r}; expected one of {WORLD_MODES}"
        )
    return world_mode


def validate_sm1_seed(
    seed: int, seed_set: str, benchmark_seeds: list[int] | tuple[int, ...] | None = None
) -> None:
    if seed_set == "development":
        if seed not in SM1_DEVELOPMENT_SEEDS:
            raise ValueError(
                f"SM-1 development seed {seed} is not in "
                f"{SM1_DEVELOPMENT_SEEDS[0]}-{SM1_DEVELOPMENT_SEEDS[-1]}"
            )
        return
    if seed_set == "benchmark":
        if benchmark_seeds is None:
            raise ValueError("SM-1 benchmark seeds require the benchmark_sm1 set")
        if seed not in benchmark_seeds:
            raise ValueError(f"SM-1 benchmark seed {seed} is not in benchmark_sm1")
        return
    raise ValueError(f"SM-1 world modes do not accept seed set {seed_set!r}")


class VendorDriftEngine:
    """Apply D86 drift thresholds to pre-drawn vendor outcomes."""

    def __init__(self, world_id: str, vendor_ids: list[str], world_mode: str):
        self.world_id = world_id
        self.world_mode = validate_world_mode(world_mode)
        self.vendor_ids = tuple(vendor_ids)
        self.active_vendor_id: str | None = None
        self.states = {
            vendor_id: {
                "stage": "normal",
                "stage_started_day": 1,
                "yellow_extra_lates": 0,
                "episode_count": 0,
                "episode_until_day": None,
                "drift_complete": False,
                "same_day_lates": [],
                "next_day_misses": [],
                "miss_flag": "normal",
                "rate_path": [{"day": 1, "rate": _NORMAL_RATE}],
            }
            for vendor_id in self.vendor_ids
        }
        self.records: list[dict[str, Any]] = []
        self.daily_records: list[dict[str, Any]] = []
        self.lesson_records: list[dict[str, Any]] = []
        self._record_sequence = 0

    def same_day_rate(self, vendor_id: str, actual_weather: str) -> float:
        state = self.states[vendor_id]
        if state["stage"] == "yellow":
            rate = min(
                _YELLOW_RATE + _YELLOW_INCREMENT * state["yellow_extra_lates"],
                _EPISODE_RATE,
            )
        elif state["stage"] in ("orange", "red"):
            rate = _EPISODE_RATE
        else:
            rate = _NORMAL_RATE
        if self.world_mode == SM1C and actual_weather == "bad":
            rate *= 2.0
        return min(rate, 1.0)

    @property
    def next_day_miss_rate(self) -> float:
        return _MISS_RATE

    def begin_day(self, day_number: int) -> None:
        for vendor_id in self.vendor_ids:
            state = self.states[vendor_id]
            until_day = state["episode_until_day"]
            if until_day is None or day_number <= until_day:
                continue
            prior = state["stage"]
            if self.active_vendor_id == vendor_id:
                self.active_vendor_id = None
            state["stage"] = "normal"
            state["stage_started_day"] = day_number
            state["yellow_extra_lates"] = 0
            state["episode_until_day"] = None
            state["same_day_lates"].clear()
            state["drift_complete"] = state["episode_count"] >= _MAX_EPISODES
            self._append_rate_change(state, day_number, _NORMAL_RATE)
            self._record(
                day_number,
                vendor_id,
                "reset",
                trigger_type="episode",
                from_stage=prior,
                to_stage="normal",
                detail={
                    "final_reset": state["drift_complete"],
                    "episodes": state["episode_count"],
                },
            )

    def record_outcomes(
        self,
        day_number: int,
        vendor_id: str,
        *,
        is_delivery_day: bool,
        is_same_day_late: bool,
        is_next_day_miss: bool,
        actual_weather: str,
    ) -> None:
        if not is_delivery_day:
            return
        state = self.states[vendor_id]

        storm_forgiven = (
            self.world_mode == SM1C
            and actual_weather == "bad"
            and is_same_day_late
        )
        if is_same_day_late:
            self._record_trigger(
                day_number,
                vendor_id,
                "same_day_late",
                state["stage"],
                counted=not storm_forgiven,
                detail={"storm_forgiven": storm_forgiven},
            )
            if not storm_forgiven:
                state["same_day_lates"].append(day_number)
                if not state["drift_complete"]:
                    self._apply_same_day_late(day_number, vendor_id)

        if is_next_day_miss:
            self._record_trigger(
                day_number,
                vendor_id,
                "next_day_miss",
                state["miss_flag"],
                counted=True,
            )
            state["next_day_misses"].append(day_number)
            self._apply_next_day_miss(day_number, vendor_id)

    def record_daily(
        self, day_number: int, same_day_rates_used: dict[str, float]
    ) -> None:
        for vendor_id in self.vendor_ids:
            state = self.states[vendor_id]
            stage = "done" if state["drift_complete"] else state["stage"]
            self.daily_records.append(
                {
                    "world_id": self.world_id,
                    "day_number": day_number,
                    "vendor_id": vendor_id,
                    "stage": stage,
                    "same_day_rate_in_force": same_day_rates_used[vendor_id],
                    "next_day_flag": state["miss_flag"],
                    "episode_number": state["episode_count"],
                    "is_active_vendor": int(self.active_vendor_id == vendor_id),
                }
            )

    def _apply_same_day_late(self, day_number: int, vendor_id: str) -> None:
        state = self.states[vendor_id]
        count_7d = self._count_since(state["same_day_lates"], day_number, 7)
        if state["stage"] == "normal" and count_7d >= 2:
            self._request_transition(
                day_number,
                vendor_id,
                "same_day_late",
                "yellow",
                count_7d,
            )
        elif state["stage"] == "yellow":
            if count_7d > 2:
                target = "red" if state["episode_count"] else "orange"
                self._request_transition(
                    day_number,
                    vendor_id,
                    "same_day_late",
                    target,
                    count_7d,
                )
                return
            state["yellow_extra_lates"] += 1
            next_rate = self.same_day_rate(vendor_id, "average")
            self._append_rate_change(state, day_number, next_rate)
            self._record(
                day_number,
                vendor_id,
                "flag",
                trigger_type="same_day_late",
                from_stage="yellow",
                to_stage="yellow",
                rolling_7_count=count_7d,
                threshold=self.same_day_rate(vendor_id, "average"),
                detail={
                    "yellow_extra_lates": state["yellow_extra_lates"],
                    "next_rate": self.same_day_rate(vendor_id, "average"),
                },
            )

    def _apply_next_day_miss(self, day_number: int, vendor_id: str) -> None:
        state = self.states[vendor_id]
        count_7d = self._count_since(state["next_day_misses"], day_number, 7)
        count_30d = self._count_since(state["next_day_misses"], day_number, 30)
        if count_7d >= 2:
            flag = "red"
        elif count_30d >= 2:
            flag = "orange"
        elif count_7d >= 1:
            flag = "yellow"
        else:
            return
        if flag == state["miss_flag"]:
            return
        from_stage = state["miss_flag"]
        state["miss_flag"] = flag
        self._record(
            day_number,
            vendor_id,
            "flag",
            trigger_type="next_day_miss",
            from_stage=from_stage,
            to_stage=flag,
            rolling_7_count=count_7d,
            rolling_30_count=count_30d,
            threshold=_MISS_RATE,
            detail={"episode_rate_unchanged": True},
        )

    def _request_transition(
        self,
        day_number: int,
        vendor_id: str,
        trigger_type: str,
        to_stage: str,
        rolling_7_count: int,
        rolling_30_count: int = 0,
    ) -> None:
        if self.active_vendor_id not in (None, vendor_id):
            self._record(
                day_number,
                vendor_id,
                "blocked",
                trigger_type=trigger_type,
                from_stage=self.states[vendor_id]["stage"],
                to_stage=to_stage,
                rolling_7_count=rolling_7_count,
                rolling_30_count=rolling_30_count,
                detail={"blocked_by": self.active_vendor_id},
            )
            self.states[vendor_id]["same_day_lates"].clear()
            return
        state = self.states[vendor_id]
        from_stage = state["stage"]
        trigger_days = [
            late_day
            for late_day in state["same_day_lates"]
            if day_number - 6 <= late_day <= day_number
        ]
        yellow_days = day_number - state["stage_started_day"] if from_stage == "yellow" else 0
        state["stage"] = to_stage
        state["stage_started_day"] = day_number
        state["same_day_lates"].clear()
        self.active_vendor_id = vendor_id
        if to_stage == "yellow":
            state["yellow_extra_lates"] = 0
            self._append_rate_change(state, day_number, _YELLOW_RATE)
        if to_stage in ("orange", "red"):
            state["episode_count"] += 1
            state["episode_until_day"] = day_number + _EPISODE_DAYS
            self._append_rate_change(state, day_number, _EPISODE_RATE)
        self._record(
            day_number,
            vendor_id,
            "transition",
            trigger_type=trigger_type,
            from_stage=from_stage,
            to_stage=to_stage,
            rolling_7_count=rolling_7_count,
            rolling_30_count=rolling_30_count,
            detail={"episode_days": _EPISODE_DAYS},
        )
        self._record(
            day_number,
            vendor_id,
            "flag",
            trigger_type=trigger_type,
            from_stage=from_stage,
            to_stage=to_stage,
            rolling_7_count=rolling_7_count,
            rolling_30_count=rolling_30_count,
            threshold=self.same_day_rate(vendor_id, "average"),
            detail={"active_vendor_id": vendor_id},
        )
        if to_stage in ("orange", "red"):
            self._append_lesson_record(
                day_number,
                vendor_id,
                trigger_type,
                state["episode_count"],
                trigger_days=trigger_days,
                yellow_days=yellow_days,
            )

    def _append_lesson_record(
        self,
        day_number: int,
        vendor_id: str,
        trigger_type: str,
        episode_number: int,
        trigger_days: list[int],
        yellow_days: int,
    ) -> None:
        sequence = len(self.lesson_records) + 1
        self.lesson_records.append(
            {
                "lesson_id": f"{self.world_id}-lesson-{sequence}",
                "world_id": self.world_id,
                "day_number": day_number,
                "vendor_id": vendor_id,
                "episode_number": episode_number,
                "trigger_type": trigger_type,
                "stage": self.states[vendor_id]["stage"],
                "title": (
                    f"{vendor_id} entered "
                    f"{self.states[vendor_id]['stage'].title()} {trigger_type} episode"
                ),
                "lesson": (
                    f"Same-day late episode {episode_number}: trigger late days "
                    f"{trigger_days}; nominal rate path "
                    f"{json.dumps(self.states[vendor_id]['rate_path'])}; "
                    f"{yellow_days} calendar days spent in yellow; hold ends on "
                    f"day {self.states[vendor_id]['episode_until_day']}. "
                    "Arm stockouts and waste are computed after policy runs and "
                    "are omitted from this world-side record."
                ),
            }
        )

    @staticmethod
    def _append_rate_change(
        state: dict[str, Any], day_number: int, rate: float
    ) -> None:
        rounded_rate = round(rate, 3)
        if state["rate_path"][-1]["rate"] != rounded_rate:
            state["rate_path"].append(
                {"day": day_number, "rate": rounded_rate}
            )

    @staticmethod
    def _count_since(days: list[int], day_number: int, width: int) -> int:
        lower = day_number - width + 1
        return sum(lower <= value <= day_number for value in days)

    def _record_trigger(
        self,
        day_number: int,
        vendor_id: str,
        trigger_type: str,
        stage: str,
        *,
        counted: bool,
        detail: dict[str, Any] | None = None,
    ) -> None:
        payload = {"counted": counted}
        if detail:
            payload.update(detail)
        self._record(
            day_number,
            vendor_id,
            "trigger",
            trigger_type=trigger_type,
            from_stage=stage,
            to_stage=stage,
            detail=payload,
        )

    def _record(
        self,
        day_number: int,
        vendor_id: str,
        event_type: str,
        *,
        trigger_type: str | None,
        from_stage: str,
        to_stage: str,
        rolling_7_count: int = 0,
        rolling_30_count: int = 0,
        threshold: float = 0.0,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self._record_sequence += 1
        state = self.states[vendor_id]
        self.records.append(
            {
                "world_id": self.world_id,
                "record_sequence": self._record_sequence,
                "day_number": day_number,
                "vendor_id": vendor_id,
                "event_type": event_type,
                "trigger_type": trigger_type,
                "from_stage": from_stage,
                "to_stage": to_stage,
                "rolling_7_count": rolling_7_count,
                "rolling_30_count": rolling_30_count,
                "episode_number": state["episode_count"],
                "active_vendor_id": self.active_vendor_id,
                "threshold": threshold,
                "detail": json.dumps(
                    detail or {}, sort_keys=True, separators=(",", ":")
                ),
            }
        )
