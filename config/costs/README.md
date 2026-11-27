<!--
Yield notes (usable share of what is bought; the sim's recipes are plated
weight):
- tuna 0.85: loin trimmed of bloodline, skin and sinew for tartare.
- salmon 0.60: the price is for a whole fish; recipes plate 0.5 lb of
  fillet, so 0.60 is the fillet yield.
- tenderloin 0.65: untrimmed PSMO. Cleaning off the side muscle, chain and
  silver skin and cutting center filets leaves about 60-70% as steaks, and
  the menu has no use for the tips.
- Prep-trim yields: heirloom tomatoes 0.90 (coring and bruised tops),
  arugula 0.90 (wilted leaves picked out), mushrooms 0.90 (shiitake stems
  and trimmed ends), herbs 0.60 (thyme and tarragon picked off the stem),
  potatoes 0.85 (peeled russets).
All yields are estimates.
-->

# Cost price list

`market_rate_2026-11.csv` is a synthetic market-rate price list: estimates
from public US wholesale foodservice prices, Nov 2026. It is not a vendor
quote. Select it with the `cost_source` config key (see `simulator/costs.py`
and `config/benchmark_v2_preview.yaml`).

## Columns

| Column | Meaning |
| --- | --- |
| `ingredient_id` | Simulator ingredient. |
| `unit_cost` | Dollars per usable simulator unit. This is the only price the simulator reads (with `ingredient_id`). |
| `product` | Product priced. |
| `price_per_unit` | Market price per `price_unit`. |
| `price_unit` | Unit the price is quoted in (lb, oz, qt, each). |
| `price_units_per_sim_unit` | Price units in one simulator unit (burrata: the sim counts 8 oz balls and the price is per lb, so 0.5). |
| `yield` | Usable share of what is bought (trim loss). |
| `estimate` | `yes` for every row. |
| `source`, `as_of` | Where the price comes from, and its date. |

## Derivation

    unit_cost = price_per_unit * price_units_per_sim_unit / yield

Recipes are written in plated weight, so cost per usable unit is the
purchase price divided by the yield.

A vendor feed can replace this file by writing the same columns.
