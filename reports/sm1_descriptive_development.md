# SM-1 descriptive development report (D86)

## Descriptive, not part of H-SM1

- Mode: development (no tag check; all three worlds run)
- Seeds: 1001-1003 (3 seed(s))
- Code version: 6fb05eae6e9781f4dcd3b781af52874e916c7b07

## 3a. Cost of drift per arm

Paired difference: **sm1a minus drift-off**, same seed and arm.

| Arm | Metric | Mean | 95% paired CI |
| --- | --- | ---: | ---: |
| baseline | Adjusted profit | $-5,332.39 | [$-25,988.09, $15,323.31] |
| baseline | Lost sales | $7,548.33 | [$-21,386.94, $36,483.61] |
| baseline | Waste | $-2.32 | [$-163.11, $158.47] |
| baseline | Stockouts | 30.0 | [-155.0, 215.0] |
| lighthouse_v2 | Adjusted profit | $-3,670.28 | [$-17,992.03, $10,651.47] |
| lighthouse_v2 | Lost sales | $5,251.00 | [$-15,665.28, $26,167.28] |
| lighthouse_v2 | Waste | $-61.20 | [$-746.76, $624.35] |
| lighthouse_v2 | Stockouts | 37.0 | [-157.9, 231.9] |

## 3b. Answer-key summary

### SM-1a versus flat reference

Plain counts and stage summaries; no paired confidence interval.

| Vendor | Episodes mean / median / range | Yellow | Orange | Red | Normal days | Yellow days | Orange days | Red days | Extra same-day lates | Yellows not escalated | Slot days |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VND-01 | 0.0 / 0.0 / 0-0 | 0.7 | 0.0 | 0.0 | 313.7 | 81.3 | 0.0 | 0.0 | 4.0 | 0.7 | 81.3 |
| VND-02 | 0.0 / 0.0 / 0-0 | 0.0 | 0.0 | 0.0 | 395.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| VND-03 | 1.0 / 1.0 / 1-1 | 1.3 | 1.0 | 0.0 | 285.7 | 101.3 | 8.0 | 0.0 | 6.0 | 0.3 | 3.7 |
| VND-04 | 0.0 / 0.0 / 0-0 | 0.0 | 0.0 | 0.0 | 395.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

Per seed and vendor:

- Seed 1001, VND-01: 0 episode(s), stages normal/yellow/orange/red 168/227/0/0 days, 12 extra same-day late(s), 1 un-escalated yellow(s) holding the slot for 227 vendor-day(s).
- Seed 1001, VND-02: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1001, VND-03: 1 episode(s), stages normal/yellow/orange/red 294/93/8/0 days, 4 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1001, VND-04: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1002, VND-01: 0 episode(s), stages normal/yellow/orange/red 378/17/0/0 days, 0 extra same-day late(s), 1 un-escalated yellow(s) holding the slot for 17 vendor-day(s).
- Seed 1002, VND-02: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1002, VND-03: 1 episode(s), stages normal/yellow/orange/red 267/120/8/0 days, 7 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1002, VND-04: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1003, VND-01: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1003, VND-02: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1003, VND-03: 1 episode(s), stages normal/yellow/orange/red 296/91/8/0 days, 7 extra same-day late(s), 1 un-escalated yellow(s) holding the slot for 11 vendor-day(s).
- Seed 1003, VND-04: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).

## 3c. During-episode results

Unavailable: the aggregate benchmark database does not retain per-item/per-day stockouts or lost sales. No simulator schema or policy behaviour was changed.

Episodes requiring detail:
- Seed 1001, VND-03, episode 1: days 144-151 (orange/red hold; item-vendor metrics unavailable).
- Seed 1002, VND-03, episode 1: days 153-160 (orange/red hold; item-vendor metrics unavailable).
- Seed 1003, VND-03, episode 1: days 256-263 (orange/red hold; item-vendor metrics unavailable).


## 3d. Lighthouse v2 late-rate estimate speed

The offline replay feeds delivery observations into `LighthousePolicy.d76_late_rate`; it does not copy the estimator formula. Each checkpoint is end-of-day inclusive.

| Seed | Vendor | Episode | Checkpoint | Day | Estimate | True rate |
| ---: | --- | ---: | --- | ---: | ---: | ---: |
| 1001 | VND-03 | 1 | trigger | 144 | 9.398% | 20.000% |
| 1001 | VND-03 | 1 | hold_end | 151 | 8.993% | 20.000% |
| 1001 | VND-03 | 1 | plus_30 | 174 | 8.491% | 5.000% |
| 1002 | VND-03 | 1 | trigger | 153 | 6.738% | 20.000% |
| 1002 | VND-03 | 1 | hold_end | 160 | 7.823% | 20.000% |
| 1002 | VND-03 | 1 | plus_30 | 183 | 7.485% | 5.000% |
| 1003 | VND-03 | 1 | trigger | 256 | 8.079% | 20.000% |
| 1003 | VND-03 | 1 | hold_end | 263 | 8.723% | 20.000% |
| 1003 | VND-03 | 1 | plus_30 | 286 | 8.039% | 5.000% |

Plain checkpoint summaries (no confidence interval):

- trigger: estimate mean 8.072%, median 8.079%, range 6.738%-9.398%; true-rate range 20.000%-20.000%.
- hold_end: estimate mean 8.513%, median 8.723%, range 7.823%-8.993%; true-rate range 20.000%-20.000%.
- plus_30: estimate mean 8.005%, median 8.039%, range 7.485%-8.491%; true-rate range 5.000%-5.000%.

## 3e. Storm variant

Paired difference: **sm1c minus sm1a**, same seed and arm.

| Arm | Metric | Mean | 95% paired CI |
| --- | --- | ---: | ---: |
| baseline | Adjusted profit | $2,561.78 | [$-10,983.44, $16,107.00] |
| baseline | Lost sales | $-3,737.00 | [$-24,372.23, $16,898.23] |
| baseline | Waste | $98.12 | [$-1,092.48, $1,288.71] |
| baseline | Stockouts | 6.7 | [-147.4, 160.7] |
| lighthouse_v2 | Adjusted profit | $2,311.82 | [$-8,658.84, $13,282.48] |
| lighthouse_v2 | Lost sales | $-3,567.00 | [$-21,263.84, $14,129.84] |
| lighthouse_v2 | Waste | $211.18 | [$-1,404.32, $1,826.69] |
| lighthouse_v2 | Stockouts | -26.0 | [-254.3, 202.3] |

### SM-1c versus SM-1a

Plain counts and stage summaries; no paired confidence interval.

| Vendor | Episodes mean / median / range | Yellow | Orange | Red | Normal days | Yellow days | Orange days | Red days | Extra same-day lates | Yellows not escalated | Slot days |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VND-01 | 0.0 / 0.0 / 0-0 | 0.3 | 0.0 | 0.0 | 389.3 | 5.7 | 0.0 | 0.0 | -3.0 | 0.3 | 5.7 |
| VND-02 | 0.0 / 0.0 / 0-0 | 0.0 | 0.0 | 0.0 | 395.0 | 0.0 | 0.0 | 0.0 | 4.0 | 0.0 | 0.0 |
| VND-03 | 1.3 / 1.0 / 1-2 | 1.7 | 1.0 | 0.3 | 214.3 | 168.7 | 8.0 | 2.7 | 9.0 | 0.3 | 3.7 |
| VND-04 | 0.0 / 0.0 / 0-0 | 0.0 | 0.0 | 0.0 | 395.0 | 0.0 | 0.0 | 0.0 | 1.3 | 0.0 | 0.0 |

Per seed and vendor:

- Seed 1001, VND-01: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, -10 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1001, VND-02: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 4 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1001, VND-03: 2 episode(s), stages normal/yellow/orange/red 82/293/8/8 days, 22 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1001, VND-04: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 1 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1002, VND-01: 0 episode(s), stages normal/yellow/orange/red 378/17/0/0 days, 1 extra same-day late(s), 1 un-escalated yellow(s) holding the slot for 17 vendor-day(s).
- Seed 1002, VND-02: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 7 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1002, VND-03: 1 episode(s), stages normal/yellow/orange/red 265/122/8/0 days, 1 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1002, VND-04: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 1 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1003, VND-01: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 0 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1003, VND-02: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 1 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).
- Seed 1003, VND-03: 1 episode(s), stages normal/yellow/orange/red 296/91/8/0 days, 4 extra same-day late(s), 1 un-escalated yellow(s) holding the slot for 11 vendor-day(s).
- Seed 1003, VND-04: 0 episode(s), stages normal/yellow/orange/red 395/0/0/0 days, 2 extra same-day late(s), 0 un-escalated yellow(s) holding the slot for 0 vendor-day(s).

## 3f. Lesson-record follow-up

Unavailable per lesson: the aggregate benchmark database does not retain per-item/per-day stockouts or per-ingredient/per-day waste. Lesson records present: 3.

Per lesson:
- Seed 1001, VND-03, episode 1: stockouts unavailable; waste unavailable; VND-03 entered Orange same_day_late episode.
- Seed 1002, VND-03, episode 1: stockouts unavailable; waste unavailable; VND-03 entered Orange same_day_late episode.
- Seed 1003, VND-03, episode 1: stockouts unavailable; waste unavailable; VND-03 entered Orange same_day_late episode.

## Timing

Wall time per arm on one seed; development run only.

| World mode | Seed | Seconds per arm |
| --- | ---: | ---: |
| sm1a | 1001 | 423.229 |
| sm1a | 1002 | 423.586 |
| sm1a | 1003 | 426.749 |
| sm1a | mean | 424.521 |
| drift-off | 1001 | 375.840 |
| drift-off | 1002 | 375.401 |
| drift-off | 1003 | 392.413 |
| drift-off | mean | 381.218 |
| sm1c | 1001 | 544.269 |
| sm1c | 1002 | 543.657 |
| sm1c | 1003 | 545.700 |
| sm1c | mean | 544.542 |

## Assumptions

- No episode checkpoint fell outside day 395 or before the first observation.
- Offline estimation treats every scheduled delivery outcome through the checkpoint day as observed.

## Deviations

- 3c and 3f cannot be populated from the retained aggregate data. The smallest future change is to persist `item_stockouts`, `substitutions` (for lost sales), and `waste_log` in `run_many`'s aggregate database, retaining item/ingredient IDs and day numbers.
- Milestone-3 reporting did not alter the simulator schema or policy behaviour.
