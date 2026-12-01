"""Brunik's Lighthouse policy (D40, D41; docs/lighthouse_design.md).

Each version adds one edge over the one before it (D62). The config's
lighthouse.version picks the version; settings_overrides can set another.

v1 (D63, redefined by D64) = v0 without the D19 projection floor for the
ingredients in no_floor_ingredients (chicken): their expected usage is the
uncensored trailing average. Every other ingredient keeps the floor, because
dropping it everywhere lost $73,727 per seed against v0: the projection uses
the world's mean demand, which three weeks of sales cannot beat. For items
that use a no-floor ingredient, where the 86'd log shows the item ran out too
early in a daypart to scale from (less than min_observed_share served, or
nothing sold), that item-daypart's sales are set to its config projection,
because the data says nothing about its demand; without this an item that
keeps selling out at opening would forecast to zero and never be reordered.

v2 (D65) = v1 plus vendor late-delivery hedging (the anomaly agent, D40).
Lighthouse learns each vendor's late rate from what it observes: a planned
delivery day counts as late when an order due that day showed status late.
The estimate starts from a prior (late_prior_rate over late_prior_deliveries).
Each fresh order then also covers, weighted by that rate, the days the next
order would serve (from the delivery after next to the one after that), so
stock lasts if the next delivery slips; only days the new stock is still
usable count. The hedge is added to the sell-through cap too (as D43 does for
the Saturday buffer). Frozen chicken (D50 backup), shelf-stable and long-life
(D54) ingredients get no hedge.

v0 adds one edge over the baseline (D62): stockout-aware demand. When the
86'd log shows an item sold out partway through a daypart, its demand for
that daypart is estimated from its sales before the stockout and the share of
the daypart's guests served by then. The baseline's ordering and pull rules
then run unchanged on the uncensored history, D19 projection floor included,
so v0 against the baseline measures this edge alone.

Lighthouse reads only the observation every policy receives.
"""

from collections import defaultdict
from typing import Any

from simulator.baseline import BaselinePolicy
from simulator.events import disables_deliveries
from simulator.policy import OrderLine, PullLine
from simulator.world import add_on_mix


VERSIONS = (0, 1, 2)


class LighthousePolicy(BaselinePolicy):
    name = "lighthouse"

    def __init__(
        self,
        config: dict[str, Any],
        settings_overrides: dict[str, Any] | None = None,
        name: str | None = None,
    ):
        # Settings: baseline settings, then the lighthouse section, then the
        # instance's overrides (as D21 does for the baseline).
        merged = {**config.get("lighthouse", {}), **(settings_overrides or {})}
        version = merged.get("version", 0)
        if version not in VERSIONS:
            raise ValueError(f"Unknown Brunik's Lighthouse version {version}")
        super().__init__(
            config, settings_overrides=merged, name=name or f"lighthouse_v{version}"
        )
        self.version = version
        # D64: from v1 on, the D19 floor is dropped for these ingredients only.
        self.no_floor = (
            frozenset(self.settings.get("no_floor_ingredients", ())) if version >= 1 else frozenset()
        )
        # Items whose history may be projection-filled (they use a no-floor ingredient).
        self.no_floor_items = frozenset(
            item_id
            for item_id, recipe in self.recipes.items()
            if self.no_floor.intersection(recipe)
        )
        # D65: vendor delivery record learned from observations.
        self._placed: dict[tuple[str, int], dict[str, Any]] = {}
        self._delivery_days: dict[tuple[str, int], bool] = {}
        self._d76_delivery_days: dict[tuple[str, int], str | None] = {}
        self.entrees = {
            item_id
            for item_id, item in config["menu_items"].items()
            if item["course"] == "entree"
        }

    def uncensored_history(
        self, sales_history: list[dict[str, Any]], stockout_history: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Sales history with each sold-out item's daypart quantity replaced
        by its estimated demand, and a record of every adjustment.

        Guests in a daypart are counted as the entrees sold in it (the
        observation has no cover counts; guests who left without an entree are
        not counted, so the share is if anything overstated and the estimate
        conservative). Guests served before the stockout = the 86'd log's
        guest index + 1. Demand = sold / share, using the share only when at
        least min_observed_share of the daypart had been served; otherwise the
        recorded sales are kept (too little seen to scale from)."""
        min_share = self.settings["min_observed_share"]
        guests: dict[tuple[int, str], float] = defaultdict(float)
        for row in sales_history:
            if row["item_id"] in self.entrees:
                guests[(row["day_number"], row["daypart"])] += row["quantity"]
        sold_out_at = {
            (row["day_number"], row["daypart"], row["item_id"]): row["guest_index"]
            for row in stockout_history
        }
        adjusted, adjustments = [], []
        seen = set()
        for row in sales_history:
            key = (row["day_number"], row["daypart"], row["item_id"])
            seen.add(key)
            row = dict(row)
            if key in sold_out_at:
                daypart_guests = guests[(row["day_number"], row["daypart"])]
                served = sold_out_at[key] + 1
                share = min(1.0, served / daypart_guests) if daypart_guests else 1.0
                if row["item_id"] in self.no_floor_items and (
                    share < min_share or row["quantity"] <= 0
                ):
                    projection = self._item_projection(*key)
                    if projection > row["quantity"]:
                        adjustments.append(
                            {
                                "day_number": row["day_number"],
                                "daypart": row["daypart"],
                                "item_id": row["item_id"],
                                "sold": row["quantity"],
                                "estimated_demand": projection,
                                "share_served": share,
                            }
                        )
                        row["quantity"] = projection
                elif row["quantity"] > 0 and min_share <= share < 1.0:
                    estimate = row["quantity"] / share
                    adjustments.append(
                        {
                            "day_number": row["day_number"],
                            "daypart": row["daypart"],
                            "item_id": row["item_id"],
                            "sold": row["quantity"],
                            "estimated_demand": estimate,
                            "share_served": share,
                        }
                    )
                    row["quantity"] = estimate
            adjusted.append(row)
        if self.no_floor_items:
            # An item 86'd before it sold anything has no sales row at all.
            for key in sorted(set(sold_out_at) - seen):
                day_number, daypart, item_id = key
                if item_id not in self.no_floor_items:
                    continue
                projection = self._item_projection(*key)
                if projection <= 0:
                    continue
                adjusted.append(
                    {
                        "day_number": day_number,
                        "daypart": daypart,
                        "item_id": item_id,
                        "quantity": projection,
                        "revenue": 0.0,
                    }
                )
                adjustments.append(
                    {
                        "day_number": day_number,
                        "daypart": daypart,
                        "item_id": item_id,
                        "sold": 0.0,
                        "estimated_demand": projection,
                        "share_served": 0.0,
                    }
                )
        return adjusted, adjustments

    def _item_projection(self, day_number: int, daypart: str, item_id: str) -> float:
        """Config-mean expected sales of one item in one past daypart
        (covers x attach rate x menu share), as in the cold-start projection."""
        covers = self._config_covers(day_number)[daypart]
        course = self.config["menu_items"][item_id]["course"]
        mix = self.config["sales_mix"]
        if course == "entree":
            return covers * mix["entree"][daypart].get(item_id, 0.0)
        return (
            covers
            * mix["add_on_rates"][daypart][course]
            * add_on_mix(self.config, course, daypart).get(item_id, 0.0)
        )

    def _floor_usage(
        self, trailing_average: float, projection: float, ingredient_id: str = ""
    ) -> tuple[float, bool]:
        if ingredient_id in self.no_floor:
            return trailing_average, False  # D64: no floor for this ingredient
        return super()._floor_usage(trailing_average, projection, ingredient_id)

    def _track_deliveries(self, observation: dict[str, Any]) -> None:
        """D65: score each delivery day Lighthouse ordered for as late or on
        time once it has passed. Its own orders are known when placed; an
        order shows status late in open_orders while it is overdue (keyed by
        vendor and placed day). Afternoon deliveries are only settled the next
        morning, so only planned days before today are scored."""
        today = observation["day_number"]
        for order in observation["open_orders"]:
            key = (order["vendor_id"], order["placed_day"])
            if order.get("status") == "late" and key in self._placed:
                self._placed[key]["late"] = True
                if "next_day_miss_rate" in self.vendor_config[key[0]]:
                    late_type = order.get("late_type")
                    if late_type not in ("same_day_late", "next_day_miss"):
                        raise ValueError(f"Unknown D76 late type: {late_type!r}")
                    if self._placed[key].get("late_type") != "next_day_miss":
                        self._placed[key]["late_type"] = late_type
        for key, placed in list(self._placed.items()):
            if placed["planned_day"] < today:
                day_key = (key[0], placed["planned_day"])
                if "next_day_miss_rate" in self.vendor_config[key[0]]:
                    previous = self._d76_delivery_days.get(day_key)
                    late_type = placed.get("late_type")
                    if previous == "next_day_miss" or late_type == "next_day_miss":
                        late_type = "next_day_miss"
                    elif previous == "same_day_late":
                        late_type = previous
                    self._d76_delivery_days[day_key] = late_type
                else:
                    self._delivery_days[day_key] = placed["late"]
                del self._placed[key]

    def _record_placed(self, observation: dict[str, Any], lines: list) -> None:
        today = observation["day_number"]
        horizon = observation["calendar"]["horizon"]
        vendors = {
            self.ingredients[line.ingredient_id]["vendor_id"]
            for line in lines
            if isinstance(line, OrderLine)
        }
        for vendor_id in vendors:
            planned = self._planned_delivery_day(today, horizon, self.vendor_config[vendor_id])
            self._placed[(vendor_id, today)] = {"planned_day": planned, "late": False}

    def late_rate(self, vendor_id: str) -> float:
        """D65: observed late share of a vendor's delivery days, with a prior."""
        days = [late for (v, _), late in self._delivery_days.items() if v == vendor_id]
        prior_n = self.settings["late_prior_deliveries"]
        prior_late = self.settings["late_prior_rate"] * prior_n
        return (sum(days) + prior_late) / (len(days) + prior_n)

    def d76_late_rate(self, vendor_id: str, late_type: str) -> float:
        prior_keys = {
            "same_day_late": "late_prior_same_day_rate",
            "next_day_miss": "late_prior_next_day_rate",
        }
        prior = self.settings[prior_keys[late_type]]
        days = [value for (vendor, _), value in self._d76_delivery_days.items()
                if vendor == vendor_id]
        weight = self.settings["late_prior_deliveries"]
        return (sum(value == late_type for value in days) + prior * weight) / (len(days) + weight)

    def _expected_daypart_usage(
        self, ingredient_id: str, calendar_day: dict[str, Any],
        daypart: str, today_number: int, history: list[dict[str, Any]],
    ) -> float:
        if not calendar_day["is_open"]:
            return 0.0
        world = self.config["world"]
        demand = world["demand"]
        day_date = self._date_for_day_number(calendar_day["day_number"])
        from datetime import date
        month = date.fromisoformat(day_date).strftime("%B")
        covers = (
            demand["base_covers"] * demand["daypart_share"][daypart]
            * demand["day_of_week_factors"][calendar_day["day_of_week"]]
            * demand["seasonality"][month]
            * sum(state["probability"] * state["demand_factor"]
                  for state in world["weather"]["states"].values())
        )
        if self.settings["calendar_adjustment"]:
            for event in calendar_day["known_events"]:
                if event["type"] == "football":
                    covers *= world["calendar"]["football"]["factors"][event["status"]][event["kickoff"]][daypart]
        if self._announced_demand_change(calendar_day):
            covers = self._apply_announced_events(calendar_day, daypart, covers)
        mixes = [(1.0, self.config["sales_mix"]["entree"][daypart])]
        from simulator.world import add_on_courses
        mixes.extend(
            (self.config["sales_mix"]["add_on_rates"][daypart][course],
             add_on_mix(self.config, course, daypart))
            for course in add_on_courses(self.config)
        )
        projection = sum(
            covers * attach * share * self.recipes[item].get(ingredient_id, 0)
            for attach, mix in mixes for item, share in mix.items()
        )
        if today_number - 1 < self.settings["trailing_weeks"] * 7:
            return projection
        sample_days = [
            day for day in range(today_number - self.settings["trailing_weeks"] * 7, today_number)
            if self._weekday_for_day_number(day) == calendar_day["day_of_week"]
        ]
        trailing = sum(
            sale["quantity"] * self.recipes[sale["item_id"]].get(ingredient_id, 0)
            for sale in history
            if sale["day_number"] in sample_days and sale["daypart"] == daypart
        ) / max(len(sample_days), 1)
        if self._announced_demand_change(calendar_day):
            usual_day = dict(calendar_day, known_events=[
                event for event in calendar_day["known_events"] if event["type"] != "injected"
            ])
            usual = self._expected_daypart_usage(ingredient_id, usual_day, daypart, 1, [])
            trailing = trailing * projection / usual if usual > 0 else 0.0
        return self._floor_usage(trailing, projection, ingredient_id)[0]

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
        if (
            self.version < 2
            or ingredient.get("frozen", False)
            or self._is_long_life(ingredient)
            or ("next_day_miss_rate" in vendor and not self.settings.get("late_hedge", True))
        ):
            return 0.0, ""
        arrivals = [
            day["day_number"]
            for day in horizon
            if day["day_number"] > delivery_after_next
            and day["is_open"]
            and day["day_of_week"] in vendor["delivery_weekdays"]
            and not disables_deliveries(day["known_events"])
        ]
        if not arrivals and "next_day_miss_rate" not in vendor:
            return 0.0, ""
        last_usable = planned_delivery_day + ingredient["shelf_life_days"] - 1
        hedge_days = [
            day
            for day in horizon
            if arrivals and delivery_after_next <= day["day_number"] < arrivals[0]
            and day["day_number"] <= last_usable
            and day["is_open"]
        ]
        usage = sum(
            self._expected_usage_with_source(ingredient_id, day, today_number, history)[0]
            for day in hedge_days
        )
        if "next_day_miss_rate" in vendor:
            vendor_id = vendor["vendor_id"]
            miss_rate = self.d76_late_rate(vendor_id, "next_day_miss")
            same_rate = self.d76_late_rate(vendor_id, "same_day_late")
            next_day = next((day for day in horizon
                             if day["day_number"] == delivery_after_next), None)
            part = "dinner" if vendor.get("delivery_time") == "afternoon" else "lunch"
            part_usage = (
                self._expected_daypart_usage(ingredient_id, next_day, part, today_number, history)
                if next_day and delivery_after_next <= last_usable else 0.0
            )
            amount = miss_rate * usage + same_rate * part_usage
            if amount <= 1e-12:
                return 0.0, ""
            return amount, (
                f"; lateness hedge: {vendor_id} next-day {miss_rate:.1%} x {usage:.1f}, "
                f"same-day {same_rate:.1%} x {part_usage:.1f} {ingredient['unit']}"
            )
        rate = self.late_rate(vendor["vendor_id"])
        amount = rate * usage
        if amount <= 1e-12:
            return 0.0, ""
        return amount, (
            f"; lateness hedge: {vendor['vendor_id']} late rate {rate:.1%} x "
            f"{usage:.1f} {ingredient['unit']} next-order use = {amount:.1f} {ingredient['unit']}"
        )

    def decide(self, observation: dict[str, Any]) -> list[OrderLine | PullLine]:
        if self.version >= 2:
            self._track_deliveries(observation)
        history, adjustments = self.uncensored_history(
            observation["sales_history"], observation.get("stockout_history", [])
        )
        lines = super().decide({**observation, "sales_history": history})
        if self.version >= 2:
            self._record_placed(observation, lines)
        window_start = observation["day_number"] - self.settings["trailing_weeks"] * 7
        recent = [a for a in adjustments if a["day_number"] >= window_start]
        if not recent:
            return lines
        noted = []
        for line in lines:
            touching = [
                a for a in recent if line.ingredient_id in self.recipes[a["item_id"]]
            ]
            if not touching:
                noted.append(line)
                continue
            extra = sum(
                (a["estimated_demand"] - a["sold"])
                * self.recipes[a["item_id"]][line.ingredient_id]
                for a in touching
            )
            note = (
                f"; stockout-aware demand: {len(touching)} sold-out daypart(s) in "
                f"the trailing window, +{extra:.1f} {self.ingredients[line.ingredient_id]['unit']} "
                "of estimated demand"
            )
            noted.append(type(line)(line.ingredient_id, line.quantity, line.reason + note))
        return noted
