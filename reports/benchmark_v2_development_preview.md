# Benchmark v2 development preview: cost source comparison

Development seeds 1001-1010 (10 seeds), baseline and Brunik's Lighthouse v2, each run with the Phase 1A costs in config.yaml and with `config/costs/market_rate_2026-11.csv` (the market-rate price list, 2026-11) plus a $1.00 per-entree allowance for oil, salt, stock, wine, sauce and bread (D70; Phase 1A costs have none). Means per seed-year. Run time 17.1 minutes on 4 workers.

The Phase 1A column uses v1's cost source on the same development seeds; it is not the frozen v1 benchmark result.

Command: `python scripts/compare_cost_sources.py --first 1001 --count 10 --workers 4 --cost-profile config/benchmark_v2_preview.yaml --report reports/benchmark_v2_development_preview.md`

## Outcomes per policy

| Metric | Policy | Phase 1A costs | Market-rate costs | Change |
| --- | --- | ---: | ---: | ---: |
| Adjusted profit | baseline | $2,559,634 | $2,616,670 | +$57,036 |
| Adjusted profit | lighthouse_v2 | $2,619,521 | $2,678,049 | +$58,529 |
| Revenue | baseline | $3,733,263 | $3,733,263 | +$0 |
| Revenue | lighthouse_v2 | $3,815,136 | $3,815,136 | +$0 |
| Purchases | baseline | $1,164,345 | $1,108,080 | -$56,265 |
| Purchases | lighthouse_v2 | $1,186,332 | $1,128,575 | -$57,757 |
| Waste | baseline | $23,349 | $21,697 | -$1,651 |
| Waste | lighthouse_v2 | $19,315 | $17,879 | -$1,437 |
| Food cost % | baseline | 30.8% | 29.3% | -1.5 pts |
| Food cost % | lighthouse_v2 | 30.8% | 29.3% | -1.5 pts |
| Lost sales | baseline | $288,804 | $288,804 | +$0 |
| Lost sales | lighthouse_v2 | $208,702 | $208,702 | +$0 |
| Stockouts | baseline | 1,005.3 | 1,005.3 | +0.0 |
| Stockouts | lighthouse_v2 | 655.1 | 655.1 | +0.0 |

## Lighthouse v2 - baseline

| Metric | Phase 1A costs | Market-rate costs |
| --- | ---: | ---: |
| Adjusted profit | +$59,887 | +$61,379 |
| Revenue | +$81,873 | +$81,873 |
| Purchases | +$21,987 | +$20,495 |
| Waste | -$4,033 | -$3,819 |
| Food cost % | +0.0 pts | +0.0 pts |
| Lost sales | -$80,102 | -$80,102 |
| Stockouts | -350.2 | -350.2 |

Under market-rate costs Lighthouse v2 beats the baseline on 10 of 10 seeds (adjusted profit). Development seeds, not an H1 result.

## Per-seed adjusted profit

| Seed | Phase 1A baseline | Phase 1A Lighthouse | Market-rate baseline | Market-rate Lighthouse |
| --- | ---: | ---: | ---: | ---: |
| 1001 | $2,570,446 | $2,636,491 | $2,627,033 | $2,695,099 |
| 1002 | $2,556,510 | $2,623,143 | $2,613,348 | $2,681,660 |
| 1003 | $2,581,653 | $2,634,067 | $2,638,799 | $2,692,590 |
| 1004 | $2,576,567 | $2,630,670 | $2,634,329 | $2,689,646 |
| 1005 | $2,559,760 | $2,616,372 | $2,617,075 | $2,674,852 |
| 1006 | $2,594,681 | $2,647,583 | $2,652,604 | $2,706,714 |
| 1007 | $2,535,402 | $2,598,352 | $2,592,145 | $2,656,523 |
| 1008 | $2,559,224 | $2,620,151 | $2,617,110 | $2,679,740 |
| 1009 | $2,509,112 | $2,584,886 | $2,565,203 | $2,642,611 |
| 1010 | $2,552,986 | $2,603,491 | $2,609,057 | $2,661,060 |

## Plate cost per dish (recipe x unit cost)

Market-rate plates for entrees include the $1.00 allowance.

| Dish | Price | Phase 1A plate | Market-rate plate | Phase 1A food cost | Market-rate food cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| tuna_tartare | $18 | $7.12 | $7.42 | 40% | 41% |
| crispy_calamari | $16 | $4.12 | $3.05 | 26% | 19% |
| burrata_with_heirloom_tomatoes | $15 | $4.79 | $3.31 | 32% | 22% |
| pan_seared_salmon | $32 | $9.20 | $8.46 | 29% | 26% |
| filet_mignon | $48 | $16.80 | $15.33 | 35% | 32% |
| roasted_half_chicken | $26 | $8.00 | $8.25 | 31% | 32% |
| braised_short_rib | $36 | $12.35 | $13.54 | 34% | 38% |
| wild_mushroom_risotto | $24 | $5.76 | $5.27 | 24% | 22% |
| chocolate_torte | $11 | $2.45 | $2.24 | 22% | 20% |
| creme_brulee | $10 | $1.91 | $1.61 | 19% | 16% |

## Unit costs

| Ingredient | Unit | Phase 1A | Market-rate | Change |
| --- | --- | ---: | ---: | ---: |
| tuna | lb | $26.00 | $27.65 | +6% |
| calamari | lb | $9.00 | $6.50 | -28% |
| salmon | lb | $16.00 | $13.33 | -17% |
| tenderloin | lb | $32.00 | $27.54 | -14% |
| short_rib | lb | $11.00 | $11.50 | +5% |
| chicken | lb | $4.00 | $3.75 | -6% |
| arborio | lb | $3.00 | $2.73 | -9% |
| chocolate | lb | $10.00 | $10.45 | +5% |
| sugar | lb | $1.00 | $0.76 | -24% |
| tomatoes | lb | $5.00 | $4.67 | -7% |
| arugula | lb | $8.00 | $6.11 | -24% |
| mushrooms | lb | $12.00 | $10.00 | -17% |
| herbs | oz | $1.00 | $1.25 | +25% |
| lemons | each | $0.50 | $0.30 | -40% |
| potatoes | lb | $1.00 | $0.75 | -25% |
| burrata | 8 oz ball | $6.00 | $3.33 | -44% |
| cream | qt | $5.00 | $4.25 | -15% |
| eggs | each | $0.30 | $0.25 | -17% |
| parmesan | lb | $16.00 | $5.35 | -67% |
| butter | lb | $5.00 | $2.19 | -56% |

## Check: costs change dollars, not decisions

Revenue, stockouts, lost-sale counts, fill rate and substitution rate are identical under both cost sources for every seed and policy: no policy reads unit cost, and vendor minimum orders are zero.
