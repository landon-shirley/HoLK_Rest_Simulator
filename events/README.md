# Event files

Each `*.json` file in this folder holds one event. `simulator.events.load_events()`
reads them in file-name order and validates every impact against
`TARGET_REGISTRY` in `simulator/events.py`; any error stops the load and names
the event and the target. Pass the result to `generate_world(seed, config, events=...)`.
With no JSON files here the world is identical to a no-event world.

```json
{
  "event_id": "seafood_slow_001",
  "start_day": 50,
  "end_day": 56,
  "description": "Seafood vendor adds a day of lead time",
  "visibility": "hidden",
  "impacts": [
    {"target": "vendor.seafood.lead_time_days", "operation": "add", "value": 1}
  ]
}
```

- Days: `1 <= start_day <= end_day <= world.day_count`, inclusive.
- `visibility`: `hidden` (default; never in any observation) or `announced`
  (shown in the observation calendar up to 14 days ahead, like football).
- Overlapping impacts on one target apply in event order, then impact order.

| Target | Operations | Value |
| --- | --- | --- |
| `demand.covers` | multiply, set | number >= 0; `set` is the day total, split by daypart share |
| `demand.covers.<daypart>` | multiply, set | number >= 0 |
| `vendor.<vendor_id>.lead_time_days` | add, set | integer; result must stay >= 1 |
| `vendor.<vendor_id>.late_delivery_rate` | set, multiply | number; result must stay in [0, 1] |
| `vendor.<vendor_id>.short_shipment_rate` | set, multiply | number; result must stay in [0, 1] |
| `menu.<item_id>` | disable | `true` or omitted |
| `inventory.<ingredient_id>.storage_capacity` | multiply, set | number >= 0 |
| `inventory.<ingredient_id>.unit_cost` | multiply, set | number >= 0 |

An ingredient unit-cost shock applies to orders placed while the event is
active; that quoted cost is retained through regular and hotshot delivery.
Same-day staple top-ups also use the active unit cost. Opening inventory keeps
its original cost. For example, an event can double salmon's unit cost with
`{"target": "inventory.salmon.unit_cost", "operation": "multiply", "value": 2}`.
