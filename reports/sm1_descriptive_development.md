# SM-1 descriptive development report (D86)

## Descriptive, not part of H-SM1

- Mode: development (no tag check; all three worlds run)
- Seeds: 1001-1003 (3 seed(s))
- Code version: 3b94998fe7ae3eb1996a4f620803802e37023992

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

Plain totals for drifting-vendor items; no paired confidence interval.

| Vendor | Arm | Stockouts inside | Lost sales inside | Stockouts outside | Lost sales outside |
| --- | --- | ---: | ---: | ---: | ---: |
| VND-03 | baseline | 44.0 | $1,189.00 | 2345.0 | $105,537.00 |
| VND-03 | lighthouse_v2 | 29.0 | $771.00 | 1965.0 | $83,190.00 |


## 3d. Lighthouse v2 late-rate estimate speed

The offline replay feeds delivery observations into `LighthousePolicy.d76_late_rate`; it does not copy the estimator formula. Each checkpoint is end-of-day inclusive.

| Seed | Vendor | Episode | Checkpoint | Day | Estimate | True rate |
| ---: | --- | ---: | --- | ---: | ---: | ---: |
| 1001 | VND-03 | 1 | trigger | 144 | 8.712% | 20.000% |
| 1001 | VND-03 | 1 | hold_end | 151 | 8.333% | 20.000% |
| 1001 | VND-03 | 1 | plus_30 | 174 | 7.911% | 5.000% |
| 1002 | VND-03 | 1 | trigger | 153 | 6.786% | 20.000% |
| 1002 | VND-03 | 1 | hold_end | 160 | 7.877% | 20.000% |
| 1002 | VND-03 | 1 | plus_30 | 183 | 7.530% | 5.000% |
| 1003 | VND-03 | 1 | trigger | 256 | 8.114% | 20.000% |
| 1003 | VND-03 | 1 | hold_end | 263 | 8.761% | 20.000% |
| 1003 | VND-03 | 1 | plus_30 | 286 | 8.071% | 5.000% |

Plain checkpoint summaries (no confidence interval):

- trigger: estimate mean 7.871%, median 8.114%, range 6.786%-8.712%; true-rate range 20.000%-20.000%.
- hold_end: estimate mean 8.324%, median 8.333%, range 7.877%-8.761%; true-rate range 20.000%-20.000%.
- plus_30: estimate mean 7.837%, median 7.911%, range 7.530%-8.071%; true-rate range 5.000%-5.000%.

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

Plain totals during each orange/red episode; no paired confidence interval. Lesson records present: 3.

Per lesson:
- Seed 1001, VND-03, episode 1, days 144-151: baseline stockouts 20.0, waste $145.48; lighthouse_v2 stockouts 17.0, waste $164.16; VND-03 entered Orange same_day_late episode.
- Seed 1002, VND-03, episode 1, days 153-160: baseline stockouts 12.0, waste $341.84; lighthouse_v2 stockouts 5.0, waste $477.87; VND-03 entered Orange same_day_late episode.
- Seed 1003, VND-03, episode 1, days 256-263: baseline stockouts 12.0, waste $493.28; lighthouse_v2 stockouts 7.0, waste $621.22; VND-03 entered Orange same_day_late episode.

## Timing

Wall time per arm on one seed; development run only.

| World mode | Seed | Seconds per arm |
| --- | ---: | ---: |
| sm1a | 1001 | 668.669 |
| sm1a | 1002 | 672.138 |
| sm1a | 1003 | 673.531 |
| sm1a | mean | 671.446 |
| drift-off | 1001 | 673.875 |
| drift-off | 1002 | 674.528 |
| drift-off | 1003 | 674.794 |
| drift-off | mean | 674.399 |
| sm1c | 1001 | 608.067 |
| sm1c | 1002 | 638.009 |
| sm1c | 1003 | 608.820 |
| sm1c | mean | 618.299 |

## Assumptions

- No episode checkpoint fell outside day 395 or before the first observation.
- Lighthouse observes only delivery days on which it placed an order. An outcome for planned day d is finalized at the start of day d+1; therefore an end-of-day-d reconstruction uses ordered planned days through d, while a policy read on day d sees outcomes through d-1.

## Deviations

- None. No policy or world behavior changed.
