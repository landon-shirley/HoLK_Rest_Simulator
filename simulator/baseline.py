"""Baseline order-up-to policy driven only by config and observations."""

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from simulator.events import (
    closes_day,
    disables_deliveries,
    opened_dayparts,
    weekday_reference_days,
)
from simulator.inventory import consume_quantity_fifo, needs_thaw_pull
from simulator.policy import OrderLine, PullLine
from simulator.world import _apply_cover_impacts, add_on_courses, add_on_mix


class BaselinePolicy:
    name = "baseline"

    def __init__(
        self,
        config: dict[str, Any],
        settings_overrides: dict[str, Any] | None = None,
        name: str = "baseline",
    ):
        self.config = config
        self.settings = {**config["baseline"], **(settings_overrides or {})}
        self.name = name
        self.ingredients = config["inventory"]["ingredients"]
        self.recipes = config["inventory"]["recipes"]
        self.vendor_config = {
            vendor["vendor_id"]: vendor for vendor in config["vendors"]
        }

    def decide(self, observation: dict[str, Any]) -> list[OrderLine | PullLine]:
        today = observation["calendar"]["horizon"][0]
        today_number = today["day_number"]
        horizon = observation["calendar"]["horizon"]
        history = observation["sales_history"]
        orders = observation["open_orders"]
        lines: list[OrderLine | PullLine] = []

        for ingredient_id, ingredient in self.ingredients.items():
            vendor = self.vendor_config[ingredient["vendor_id"]]
            if needs_thaw_pull(ingredient):
                lines.extend(
                    self._frozen_decisions(
                        ingredient_id, ingredient, vendor, observation
                    )
                )
                continue
            coverage_days, delivery_after_next = self._coverage_days(
                today_number, horizon, vendor
            )
            if self._is_long_life(ingredient):
                # D54: cheap long-life stock covers at least a week, so one
                # short or late delivery does not 86 the dishes it goes in.
                cover_end = today_number + self.settings["long_life_cover_days"]
                if cover_end > delivery_after_next:
                    delivery_after_next = cover_end
                    coverage_days = [
                        day
                        for day in horizon
                        if today_number <= day["day_number"] < cover_end
                        and day["is_open"]
                    ]
            usage_details = {
                calendar_day["day_number"]: self._expected_usage_with_source(
                    ingredient_id, calendar_day, today_number, history
                )
                for calendar_day in coverage_days
            }
            expected_by_day = {
                day_number: expected
                for day_number, (expected, _) in usage_details.items()
            }
            projection_floor_days = sum(
                is_floored for _, is_floored in usage_details.values()
            )
            expected_usage = sum(expected_by_day.values())
            planned_delivery_day = self._planned_delivery_day(
                today_number, horizon, vendor
            )
            target, safety_amount, saturday_amount = self._order_target(
                expected_usage,
                saturday_usage=self._saturday_usage_served(
                    coverage_days, expected_by_day, planned_delivery_day
                ),
                is_seafood=ingredient["vendor_id"] == "seafood",
                is_protein=ingredient.get("protein", False),
            )
            # Hook for policies built on the baseline (Lighthouse v2 lateness
            # hedge, D65). The baseline adds nothing.
            extra_cover, extra_note = self._extra_cover(
                ingredient_id,
                ingredient,
                vendor,
                today_number,
                horizon,
                history,
                planned_delivery_day,
                delivery_after_next,
            )
            target += extra_cover
            candidate = None
            if not ingredient.get("shelf_stable", False):
                candidate = {
                    "order_line_id": "baseline-candidate",
                    "quantity": expected_usage,
                    "expected_delivery_day": planned_delivery_day,
                }
            usable_by_source, usable_by_supply, _ = self._usable_supply_details(
                ingredient_id,
                ingredient,
                today_number,
                delivery_after_next - 1,
                coverage_days,
                expected_by_day,
                observation["inventory"][ingredient_id]["lots"],
                orders,
                candidate_order=candidate,
            )
            usable_on_hand = usable_by_source["on_hand"]
            usable_open_orders = usable_by_source["open"]
            usable_supply = usable_on_hand + usable_open_orders
            candidate_id = str(candidate["order_line_id"]) if candidate else ""
            candidate_sellable = usable_by_supply.get(
                ("candidate", candidate_id), 0.0
            )
            order_quantity, was_capped, order_cap = self._order_quantity(
                target,
                usable_supply,
                candidate_sellable,
                ingredient,
                saturday_amount + extra_cover,
            )
            projected_on_hand = self._projected_on_hand_at_arrival(
                ingredient_id,
                ingredient,
                today_number,
                planned_delivery_day,
                expected_by_day,
                observation["inventory"][ingredient_id]["lots"],
                orders,
            )
            room_on_shelf = max(
                0.0,
                observation["inventory"][ingredient_id]["storage_capacity"]
                - projected_on_hand,
            )
            limited_by_shelf = order_quantity > room_on_shelf + 1e-12
            if limited_by_shelf:
                order_quantity = room_on_shelf
            if order_quantity <= 1e-12:
                continue
            unit = ingredient["unit"]
            days_covered = delivery_after_next - today_number
            saturday_note = (
                f"; Saturday seafood buffer "
                f"{self.settings['saturday_seafood_buffer']:.0%}="
                f"{saturday_amount:.1f} {unit}"
                if saturday_amount
                else "; Saturday seafood buffer 0.0"
            )
            reason = (
                f"par: expected {expected_usage:.1f} {unit} over "
                f"{days_covered} days; safety buffer "
                f"{self._ingredient_safety_buffer(ingredient):.0%}="
                f"{safety_amount:.1f} {unit}{saturday_note}; "
                + (
                    f"on hand {usable_on_hand:.1f} + open "
                    f"{usable_open_orders:.1f} (shelf-stable, full credit); "
                    if ingredient.get("shelf_stable", False)
                    else (
                        f"usable lots {usable_on_hand:.1f} {unit} + "
                        f"usable open orders {usable_open_orders:.1f} {unit}; "
                    )
                )
                + f"order {order_quantity:.1f} {unit}"
            )
            if extra_note:
                reason += extra_note
            if projection_floor_days:
                reason += (
                    f"; forecast floored at projection on "
                    f"{projection_floor_days} of {len(coverage_days)} days"
                )
            if was_capped:
                expiry_day = (
                    planned_delivery_day
                    + self._usable_shelf_life_days(ingredient)
                    - 1
                )
                reason += (
                    f"; capped at {order_cap:.1f} {unit}: sells "
                    f"{candidate_sellable:.1f} {unit} before expiry day "
                    f"{self._date_for_day_number(expiry_day)}"
                )
            if limited_by_shelf:
                reason += (
                    f"; limited to room on shelf: {order_quantity:.1f}"
                )
            lines.append(OrderLine(ingredient_id, order_quantity, reason))
        return lines

    def _earliest_open_arrival(
        self, ingredient: dict[str, Any], today_number: int
    ) -> int:
        """First day an open order can still add stock: tomorrow for morning
        vendors (today's delivery is already in), today for afternoon ones."""
        vendor = self.vendor_config[ingredient["vendor_id"]]
        afternoon = vendor.get("delivery_time", "morning") == "afternoon"
        return today_number if afternoon else today_number + 1

    def _frozen_decisions(
        self,
        ingredient_id: str,
        ingredient: dict[str, Any],
        vendor: dict[str, Any],
        observation: dict[str, Any],
    ) -> list[OrderLine | PullLine]:
        """D47 baseline for a frozen ingredient (chicken).

        Pull: today's pull is usable thaw_days from now and keeps until
        shelf_life_days - 1 after today. Pull that window's expected use plus
        the protein buffer, less thawed and thawing stock still left for the
        window after the days before it are served.

        Order: frozen stock does not expire, so order up to expected use
        through the last day the pulls before the delivery after next can
        serve (that day - 1 + shelf_life_days - 1), plus the buffer, crediting
        everything on hand (frozen, thawing, thawed) and open orders; limited
        by freezer room at arrival. Plus frozen_backup_cases cases as backup
        against a late delivery (D50, D51).
        """
        horizon = observation["calendar"]["horizon"]
        today_number = horizon[0]["day_number"]
        history = observation["sales_history"]
        inventory = observation["inventory"][ingredient_id]
        unit = ingredient["unit"]
        thaw = ingredient["thaw_days"]
        life = ingredient["shelf_life_days"]
        buffer = self._ingredient_safety_buffer(ingredient)
        by_number = {day["day_number"]: day for day in horizon}

        def expected(day_number: int) -> float:
            day = by_number.get(day_number)
            if day is None:
                return 0.0
            return self._expected_usage_with_source(
                ingredient_id, day, today_number, history
            )[0]

        lines: list[OrderLine | PullLine] = []

        # Pull.
        window = range(today_number + thaw, today_number + life)
        window_use = sum(expected(day) for day in window)
        supplies = [
            {
                "lot_id": lot["lot_id"],
                "received_day": lot["received_day"],
                "quantity": float(lot["quantity"]),
                "last_usable_day": lot["last_usable_day"],
                "usable_from_day": today_number,
            }
            for lot in inventory["lots"]
        ] + [
            {
                "lot_id": lot["lot_id"],
                "received_day": lot["received_day"],
                "quantity": float(lot["quantity"]),
                "last_usable_day": lot["last_usable_day"],
                "usable_from_day": lot["usable_from_day"],
            }
            for lot in inventory.get("thawing_lots", [])
        ]
        for day_number in range(today_number, today_number + thaw):
            ready = [
                supply
                for supply in supplies
                if supply["usable_from_day"] <= day_number
                and supply["last_usable_day"] >= day_number
            ]
            consume_quantity_fifo(ready, expected(day_number))
        # Leftover counts only where it serves an open window day: what the
        # window's expected use takes from it, plus any still usable on the
        # last open window day (that covers the buffer).
        open_window = [day for day in window if by_number.get(day, {}).get("is_open")]
        left_for_window = 0.0
        for day_number in open_window:
            ready = [
                supply
                for supply in supplies
                if supply["usable_from_day"] <= day_number
                and supply["last_usable_day"] >= day_number
            ]
            left_for_window += sum(
                used for _, used in consume_quantity_fifo(ready, expected(day_number))
            )
        if open_window:
            last_open = open_window[-1]
            left_for_window += sum(
                supply["quantity"]
                for supply in supplies
                if supply["usable_from_day"] <= last_open <= supply["last_usable_day"]
            )
        frozen = float(inventory.get("frozen_quantity", 0.0))
        pull_target = window_use * (1 + buffer)
        pull = min(frozen, max(0.0, pull_target - left_for_window))
        if pull > 1e-9:
            lines.append(
                PullLine(
                    ingredient_id,
                    pull,
                    f"pull: expected {window_use:.1f} {unit} on days "
                    f"{window.start}-{window.stop - 1}; buffer {buffer:.0%}; "
                    f"thawed/thawing left for them {left_for_window:.1f} {unit}; "
                    f"frozen {frozen:.1f} {unit}; pull {pull:.1f} {unit}",
                )
            )

        # Order.
        coverage_days, delivery_after_next = self._coverage_days(
            today_number, horizon, vendor
        )
        planned_delivery_day = self._planned_delivery_day(
            today_number, horizon, vendor
        )
        # Pulls made until the delivery after next lands serve up to
        # shelf_life_days - 1 ahead, so frozen stock must cover through then.
        order_window = range(today_number, delivery_after_next - 1 + life)
        target_use = sum(expected(day) for day in order_window)
        # D50, D51: keep frozen_backup_cases cases in the freezer as backup
        # against a late delivery.
        backup_cases = self.settings.get("frozen_backup_cases", 0)
        backup = backup_cases * ingredient.get("case_size", 0)
        target = target_use * (1 + buffer) + backup
        earliest = self._earliest_open_arrival(ingredient, today_number)
        open_orders = [
            order
            for order in observation["open_orders"]
            if order["ingredient_id"] == ingredient_id
            and earliest <= order["expected_delivery_day"] < delivery_after_next
        ]
        on_order = sum(float(order["quantity"]) for order in open_orders)
        thawed = float(inventory["quantity"]) + sum(
            float(lot["quantity"]) for lot in inventory.get("thawing_lots", [])
        )
        position = frozen + thawed + on_order
        order_quantity = max(0.0, target - position)
        # Freezer room when this order lands: frozen now plus orders landing
        # first, less what is pulled before it (pulls serve thaw_days ahead).
        afternoon = vendor.get("delivery_time", "morning") == "afternoon"
        last_pull_day = planned_delivery_day if afternoon else planned_delivery_day - 1
        pulled_before = sum(
            expected(day) for day in range(today_number + thaw, last_pull_day + life)
        )
        arriving_first = sum(
            float(order["quantity"])
            for order in open_orders
            if order["expected_delivery_day"] <= planned_delivery_day
        )
        projected_frozen = max(0.0, frozen + arriving_first - pulled_before)
        room = max(0.0, float(inventory["storage_capacity"]) - projected_frozen)
        limited = order_quantity > room + 1e-12
        order_quantity = min(order_quantity, room)
        if order_quantity > 1e-9:
            reason = (
                f"par (frozen): expected {target_use:.1f} {unit} on days "
                f"{order_window.start}-{order_window.stop - 1}; safety buffer "
                f"{buffer:.0%}={target_use * buffer:.1f} {unit}; backup "
                f"{backup_cases:g} cases={backup:.1f} {unit}; frozen "
                f"{frozen:.1f} + thawed/thawing {thawed:.1f} + open {on_order:.1f} "
                f"(no expiry while frozen, full credit); order {order_quantity:.1f} {unit}"
            )
            if limited:
                reason += f"; limited to freezer room: {order_quantity:.1f}"
            lines.append(OrderLine(ingredient_id, order_quantity, reason))
        return lines

    def _projected_on_hand_at_arrival(
        self,
        ingredient_id: str,
        ingredient: dict[str, Any],
        today_number: int,
        arrival_day: int,
        expected_by_day: dict[int, float],
        on_hand_lots: list[dict[str, Any]],
        open_orders: list[dict[str, Any]],
    ) -> float:
        shelf_life = self._usable_shelf_life_days(ingredient)
        coverage_end = arrival_day - 1
        coverage_days = [
            {"day_number": day_number}
            for day_number in range(today_number, arrival_day)
            if day_number in expected_by_day
        ]
        _, _, used_by_supply_by_day = self._usable_supply_details(
            ingredient_id,
            ingredient,
            today_number,
            coverage_end,
            coverage_days,
            expected_by_day,
            on_hand_lots,
            open_orders,
        )
        used_by_supply: dict[tuple[str, str], float] = defaultdict(float)
        for (source, supply_id, _), quantity in used_by_supply_by_day.items():
            used_by_supply[(source, supply_id)] += quantity

        remaining = 0.0
        for index, lot in enumerate(on_hand_lots):
            last_usable_day = lot["last_usable_day"]
            if lot["quantity"] <= 0 or (
                last_usable_day is not None
                and last_usable_day < arrival_day
            ):
                continue
            lot_id = str(lot.get("lot_id", f"on-hand-{index}"))
            remaining += max(
                0.0,
                float(lot["quantity"])
                - used_by_supply[("on_hand", lot_id)],
            )
        for index, order in enumerate(open_orders):
            order_day = order["expected_delivery_day"]
            if (
                order["ingredient_id"] != ingredient_id
                or not self._earliest_open_arrival(ingredient, today_number)
                <= order_day
                <= arrival_day
            ):
                continue
            last_usable_day = (
                None if shelf_life is None else order_day + shelf_life - 1
            )
            if last_usable_day is not None and last_usable_day < arrival_day:
                continue
            order_id = str(order.get("order_line_id", order_day))
            remaining += max(
                0.0,
                float(order["quantity"])
                - used_by_supply[("open", order_id)],
            )
        return remaining

    @staticmethod
    def _saturday_usage_served(
        coverage_days: list[dict[str, Any]],
        expected_by_day: dict[int, float],
        planned_delivery_day: int,
    ) -> float:
        """Expected usage on Saturdays this order arrives in time to serve
        (D43): Saturdays in the coverage window on or after the planned
        delivery. A Friday order covers Saturday; a Saturday order lands
        Monday and serves no Saturday."""
        return sum(
            expected_by_day[day["day_number"]]
            for day in coverage_days
            if day["day_of_week"] == "Saturday"
            and day["day_number"] >= planned_delivery_day
        )

    def _order_target(
        self,
        expected_usage: float,
        *,
        saturday_usage: float = 0.0,
        is_seafood: bool,
        is_protein: bool = False,
    ) -> tuple[float, float, float]:
        """Target = expected usage + safety buffer + Saturday seafood buffer.
        The Saturday buffer is a share of Saturday's expected seafood usage
        only (D43), not of the whole coverage window."""
        safety_amount = expected_usage * (
            self.settings["protein_safety_buffer"]
            if is_protein
            else self.settings["safety_buffer"]
        )
        saturday_amount = (
            saturday_usage * self.settings["saturday_seafood_buffer"]
            if is_seafood
            else 0.0
        )
        return (
            expected_usage + safety_amount + saturday_amount,
            safety_amount,
            saturday_amount,
        )

    def _coverage_days(
        self,
        today_number: int,
        calendar_horizon: list[dict[str, Any]],
        vendor: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], int]:
        delivery_weekdays = set(vendor["delivery_weekdays"])
        lead_time = vendor["lead_time_days"]
        arrivals = [
            day
            for day in calendar_horizon
            if day["day_number"] >= today_number + lead_time
            and day["is_open"]
            and day["day_of_week"] in delivery_weekdays
            and not disables_deliveries(day["known_events"])
        ]
        if len(arrivals) < 2:
            raise ValueError(
                f"Calendar observation lacks two upcoming delivery dates for "
                f"{vendor['vendor_id']}"
            )
        delivery_after_next = arrivals[1]["day_number"]
        coverage_days = [
            day
            for day in calendar_horizon
            if today_number <= day["day_number"] < delivery_after_next
            and day["is_open"]
        ]
        return coverage_days, delivery_after_next

    def _planned_delivery_day(
        self,
        today_number: int,
        calendar_horizon: list[dict[str, Any]],
        vendor: dict[str, Any],
    ) -> int:
        delivery_weekdays = set(vendor["delivery_weekdays"])
        lead_time = vendor["lead_time_days"]
        arrivals = [
            day["day_number"]
            for day in calendar_horizon
            if day["day_number"] >= today_number + lead_time
            and day["is_open"]
            and day["day_of_week"] in delivery_weekdays
            and not disables_deliveries(day["known_events"])
        ]
        if not arrivals:
            raise ValueError(
                f"Calendar observation lacks an upcoming delivery date for "
                f"{vendor['vendor_id']}"
            )
        return arrivals[0]

    def _order_quantity(
        self,
        target: float,
        usable_supply: float,
        candidate_sellable: float,
        ingredient: dict[str, Any],
        saturday_amount: float = 0.0,
    ) -> tuple[float, bool, float]:
        """Order up to target, capped at what is expected to sell before
        expiry plus the safety buffer. The Saturday seafood buffer is added
        to the cap too (D43): it is deliberate extra for Saturday night, so
        the sell-through cap must not remove it."""
        uncapped = max(0.0, target - usable_supply)
        if ingredient.get("shelf_stable", False):
            return uncapped, False, uncapped
        cap = candidate_sellable * (
            1 + self._ingredient_safety_buffer(ingredient)
        ) + saturday_amount
        return min(uncapped, cap), uncapped > cap + 1e-12, cap

    def _extra_cover(
        self,
        ingredient_id: str,
        ingredient: dict[str, Any],
        vendor: dict[str, Any],
        today_number: int,
        horizon: list[dict[str, Any]],
        history: list[dict[str, Any]],
        planned_delivery_day: int,
        delivery_after_next: int,
    ) -> tuple[float, str]:
        """Extra stock added to the order target and to the sell-through cap,
        with a reason note. None for the baseline (D17)."""
        return 0.0, ""

    def _is_long_life(self, ingredient: dict[str, Any]) -> bool:
        """D54: shelf-stable, or a shelf life of at least
        long_life_min_shelf_days. Frozen chicken has its own rule (D47)."""
        if ingredient.get("shelf_stable", False):
            return True
        shelf_life = self._usable_shelf_life_days(ingredient)
        return shelf_life is not None and shelf_life >= self.settings[
            "long_life_min_shelf_days"
        ]

    @staticmethod
    def _usable_shelf_life_days(ingredient: dict[str, Any]) -> int | None:
        if "shelf_life_days" in ingredient:
            return int(ingredient["shelf_life_days"])
        if ingredient.get("usable_from_frozen", False):
            return int(ingredient["frozen_shelf_life_days"])
        return None

    def _ingredient_safety_buffer(
        self, ingredient: dict[str, Any]
    ) -> float:
        if ingredient.get("protein", False):
            return self.settings["protein_safety_buffer"]
        return self.settings["safety_buffer"]

    @staticmethod
    def _day_by_number(
        calendar_horizon: list[dict[str, Any]], day_number: int
    ) -> dict[str, Any]:
        return next(day for day in calendar_horizon if day["day_number"] == day_number)

    def _expected_usage(
        self,
        ingredient_id: str,
        calendar_day: dict[str, Any],
        today_number: int,
        sales_history: list[dict[str, Any]],
    ) -> float:
        return self._expected_usage_with_source(
            ingredient_id, calendar_day, today_number, sales_history
        )[0]

    def _expected_usage_with_source(
        self,
        ingredient_id: str,
        calendar_day: dict[str, Any],
        today_number: int,
        sales_history: list[dict[str, Any]],
    ) -> tuple[float, bool]:
        if not calendar_day["is_open"]:
            return 0.0, False
        if today_number - 1 >= self.settings["trailing_weeks"] * 7:
            history_start = today_number - self.settings["trailing_weeks"] * 7
            sample_days = [
                day_number
                for day_number in range(history_start, today_number)
                if self._weekday_for_day_number(day_number)
                == calendar_day["day_of_week"]
            ]
            usage_by_day: dict[int, float] = defaultdict(float)
            for sale in sales_history:
                day_number = sale["day_number"]
                if day_number not in sample_days:
                    continue
                for recipe_ingredient, amount in self.recipes[
                    sale["item_id"]
                ].items():
                    if recipe_ingredient == ingredient_id:
                        usage_by_day[day_number] += sale["quantity"] * amount
            trailing_average = sum(usage_by_day.values()) / max(len(sample_days), 1)
            projection = self._config_expected_usage(ingredient_id, calendar_day)
            if self._announced_demand_change(calendar_day):
                # D33: scale the trailing average by the announced change, so
                # a half-lunch, no-dinner day is not ordered like a full one.
                # A normally closed day has no trailing history to scale.
                usual = self._config_expected_usage(
                    ingredient_id, calendar_day, apply_events=False
                )
                trailing_average = (
                    trailing_average * projection / usual if usual > 0 else 0.0
                )
            return self._floor_usage(trailing_average, projection, ingredient_id)
        return self._config_expected_usage(ingredient_id, calendar_day), False

    @staticmethod
    def _floor_usage(
        trailing_average: float, projection: float, ingredient_id: str = ""
    ) -> tuple[float, bool]:
        """D19: expected usage never drops below the cover projection.
        Returns (expected usage, whether the projection floor applied)."""
        return max(trailing_average, projection), projection > trailing_average

    def _weekday_for_day_number(self, day_number: int) -> str:
        start_date = date.fromisoformat(self.config["world"]["start_date"])
        return (start_date + timedelta(days=day_number - 1)).strftime("%A")

    def _date_for_day_number(self, day_number: int) -> str:
        start_date = date.fromisoformat(self.config["world"]["start_date"])
        return (start_date + timedelta(days=day_number - 1)).isoformat()

    @staticmethod
    def _announced_demand_change(calendar_day: dict[str, Any]) -> bool:
        """True when an announced event changes covers or opens a daypart."""
        return any(
            impact["target"].startswith(("demand.covers", "calendar.open."))
            for event in calendar_day["known_events"]
            if event["type"] == "injected"
            for impact in event["impacts"]
        )

    def _config_covers(self, day_number: int) -> dict[str, float]:
        """Config-mean covers per daypart for a day, ignoring events."""
        world_config = self.config["world"]
        demand = world_config["demand"]
        day_date = date.fromisoformat(self._date_for_day_number(day_number))
        weather_factor = sum(
            state["probability"] * state["demand_factor"]
            for state in world_config["weather"]["states"].values()
        )
        return {
            daypart: demand["base_covers"]
            * demand["daypart_share"][daypart]
            * demand["day_of_week_factors"][day_date.strftime("%A")]
            * demand["seasonality"][day_date.strftime("%B")]
            * weather_factor
            for daypart in world_config["dayparts"]
        }

    def _apply_announced_events(
        self, calendar_day: dict[str, Any], daypart: str, covers: float
    ) -> float:
        """D33: apply announced injected cover changes and openings to the
        projection, through the same function world generation uses. A
        weekday-average value uses config-mean covers of the reference days."""
        known = calendar_day["known_events"]
        if closes_day(known):
            return 0.0
        normally_open = not any(event["type"] == "closure" for event in known)
        if not (normally_open or daypart in opened_dayparts(known)):
            return 0.0
        day_number = calendar_day["day_number"]
        history: dict[int, dict[str, float]] = {}
        for event in known:
            if event["type"] != "injected":
                continue
            for impact in event["impacts"]:
                if isinstance(impact["value"], dict):
                    for reference_day in weekday_reference_days(
                        day_number, impact["value"], self.config
                    ):
                        history[reference_day] = self._config_covers(reference_day)
        return _apply_cover_impacts(
            self.config, known, daypart, covers, day_number, history
        )

    def _config_expected_usage(
        self,
        ingredient_id: str,
        calendar_day: dict[str, Any],
        apply_events: bool = True,
    ) -> float:
        world_config = self.config["world"]
        demand = world_config["demand"]
        day_date = date.fromisoformat(calendar_day["date"])
        seasonality = demand["seasonality"][day_date.strftime("%B")]
        weather_factor = sum(
            state["probability"] * state["demand_factor"]
            for state in world_config["weather"]["states"].values()
        )
        expected_usage = 0.0
        for daypart in world_config["dayparts"]:
            covers = (
                demand["base_covers"]
                * demand["daypart_share"][daypart]
                * demand["day_of_week_factors"][calendar_day["day_of_week"]]
                * seasonality
                * weather_factor
            )
            if self.settings["calendar_adjustment"]:
                for event in calendar_day["known_events"]:
                    if event["type"] == "football":
                        covers *= self.config["world"]["calendar"]["football"][
                            "factors"
                        ][event["status"]][event["kickoff"]][daypart]
            if apply_events and self._announced_demand_change(calendar_day):
                covers = self._apply_announced_events(calendar_day, daypart, covers)
            mixes = [(1.0, self.config["sales_mix"]["entree"][daypart])]
            mixes.extend(
                (
                    self.config["sales_mix"]["add_on_rates"][daypart][course],
                    add_on_mix(self.config, course, daypart),
                )
                for course in add_on_courses(self.config)
            )
            for attach_rate, mix in mixes:
                for item_id, item_share in mix.items():
                    amount = self.recipes[item_id].get(ingredient_id, 0)
                    expected_usage += covers * attach_rate * item_share * amount
        return expected_usage

    def _usable_supply(
        self,
        ingredient_id: str,
        ingredient: dict[str, Any],
        today_number: int,
        coverage_end: int,
        coverage_days: list[dict[str, Any]],
        expected_by_day: dict[int, float],
        on_hand_lots: list[dict[str, Any]],
        open_orders: list[dict[str, Any]],
    ) -> tuple[float, float]:
        usable_by_source, _, _ = self._usable_supply_details(
            ingredient_id,
            ingredient,
            today_number,
            coverage_end,
            coverage_days,
            expected_by_day,
            on_hand_lots,
            open_orders,
        )
        return usable_by_source["on_hand"], usable_by_source["open"]

    def _usable_supply_details(
        self,
        ingredient_id: str,
        ingredient: dict[str, Any],
        today_number: int,
        coverage_end: int,
        coverage_days: list[dict[str, Any]],
        expected_by_day: dict[int, float],
        on_hand_lots: list[dict[str, Any]],
        open_orders: list[dict[str, Any]],
        candidate_order: dict[str, Any] | None = None,
    ) -> tuple[
        dict[str, float],
        dict[tuple[str, str], float],
        dict[tuple[str, str, int], float],
    ]:
        shelf_life = self._usable_shelf_life_days(ingredient)
        supplies = []
        for index, lot in enumerate(on_hand_lots):
            if lot["quantity"] <= 0:
                continue
            lot_id = str(lot.get("lot_id", f"on-hand-{index}"))
            supplies.append(
                {
                    "lot_id": lot_id,
                    "received_day": lot.get("received_day", today_number),
                    "quantity": float(lot["quantity"]),
                    "last_usable_day": lot["last_usable_day"],
                    "source": "on_hand",
                    "supply_id": lot_id,
                }
            )

        orders_by_day: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for order in open_orders:
            if order["ingredient_id"] != ingredient_id:
                continue
            arrival_day = order["expected_delivery_day"]
            # Morning deliveries due today are already in on-hand lots; an
            # afternoon delivery due today is still to come (D46).
            if arrival_day < self._earliest_open_arrival(ingredient, today_number) or (
                arrival_day > coverage_end
            ):
                continue
            last_usable_day = (
                None if shelf_life is None else arrival_day + shelf_life - 1
            )
            order_id = str(order.get("order_line_id", arrival_day))
            orders_by_day[arrival_day].append(
                {
                    "lot_id": f"~open-{order_id}",
                    "received_day": arrival_day,
                    "quantity": float(order["quantity"]),
                    "last_usable_day": last_usable_day,
                    "source": "open",
                    "supply_id": order_id,
                }
            )
        if candidate_order is not None:
            arrival_day = candidate_order["expected_delivery_day"]
            if today_number <= arrival_day <= coverage_end:
                candidate_id = str(candidate_order["order_line_id"])
                orders_by_day[arrival_day].append(
                    {
                        "lot_id": f"~zz-candidate-{candidate_id}",
                        "received_day": arrival_day,
                        "quantity": float(candidate_order["quantity"]),
                        "last_usable_day": (
                            None
                            if shelf_life is None
                            else arrival_day + shelf_life - 1
                        ),
                        "source": "candidate",
                        "supply_id": candidate_id,
                    }
                )

        usable_by_source = {"on_hand": 0.0, "open": 0.0, "candidate": 0.0}
        usable_by_supply: dict[tuple[str, str], float] = defaultdict(float)
        usable_by_supply_by_day: dict[tuple[str, str, int], float] = defaultdict(float)
        if ingredient.get("shelf_stable", False):
            stable_supplies = list(supplies)
            earliest = self._earliest_open_arrival(ingredient, today_number)
            for arrival_day, arrival_supplies in orders_by_day.items():
                if earliest <= arrival_day <= coverage_end:
                    stable_supplies.extend(arrival_supplies)
            for supply in stable_supplies:
                if supply["source"] == "on_hand" or (
                    earliest <= supply["received_day"] <= coverage_end
                ):
                    quantity = supply["quantity"]
                    usable_by_source[supply["source"]] += quantity
                    usable_by_supply[(supply["source"], supply["supply_id"])] += (
                        quantity
                    )
            service_days = {day["day_number"] for day in coverage_days}
            sales_supplies = list(supplies)
            for day_number in range(today_number, coverage_end + 1):
                sales_supplies.extend(orders_by_day.get(day_number, ()))
                if day_number not in service_days:
                    continue
                for supply, quantity in consume_quantity_fifo(
                    sales_supplies,
                    expected_by_day.get(day_number, 0.0),
                ):
                    usable_by_supply_by_day[
                        (supply["source"], supply["supply_id"], day_number)
                    ] += quantity
            return usable_by_source, usable_by_supply, usable_by_supply_by_day
        service_days = {day["day_number"] for day in coverage_days}
        for day_number in range(today_number, coverage_end + 1):
            supplies.extend(orders_by_day.get(day_number, ()))
            supplies = [
                supply
                for supply in supplies
                if supply["last_usable_day"] is None
                or supply["last_usable_day"] >= day_number
            ]
            for supply, quantity in consume_quantity_fifo(
                supplies,
                expected_by_day.get(day_number, 0.0)
                if day_number in service_days
                else 0.0,
            ):
                usable_by_source[supply["source"]] += quantity
                usable_by_supply[(supply["source"], supply["supply_id"])] += quantity
                usable_by_supply_by_day[
                    (supply["source"], supply["supply_id"], day_number)
                ] += quantity
        return usable_by_source, usable_by_supply, usable_by_supply_by_day
