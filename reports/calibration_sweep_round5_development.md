# Baseline calibration sweep, round 5 (development seeds)

- Seeds: 1001-1030 (30 seeds); worlds include the D30 holidays
- Code version: 2dd5bd3fdcfc58c3988a3f0a43c566ec80a2d60d
- Runtime: 75.2 min with 4 worker(s), in chunks of 3 variants
- Current baseline settings: {"safety_buffer": 0.1, "saturday_seafood_buffer": 0.1}
- Each row changes one setting; differences are variant minus current baseline, paired by seed. Means are per seed over 395 days.

| Variant | Mean profit difference | 95% CI | Seeds better | Revenue | Waste | Lost sales | Stockouts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| current baseline | — | — | — | $3,707,147 | $22,720 | $323,753 | 1,199 |
| safety_buffer = 0.05 | $-5,179 | [$-5,509, $-4,849] | 0/30 | $3,699,933 | $22,575 | $331,811 | 1,275 |
| safety_buffer = 0.15 | $3,917 | [$3,671, $4,163] | 30/30 | $3,712,592 | $22,852 | $317,706 | 1,141 |
| safety_buffer = 0.2 | $7,196 | [$6,836, $7,556] | 30/30 | $3,717,155 | $22,959 | $312,626 | 1,096 |
| safety_buffer = 0.3 | $12,376 | [$11,729, $13,023] | 30/30 | $3,724,449 | $23,161 | $304,574 | 1,035 |
| safety_buffer = 0.4 | $16,128 | [$15,349, $16,907] | 30/30 | $3,729,778 | $23,334 | $298,707 | 995 |
| safety_buffer = 0.5 | $19,088 | [$18,256, $19,921] | 30/30 | $3,734,094 | $23,536 | $293,932 | 969 |
| saturday_seafood_buffer = 0.0 | $-1,938 | [$-2,252, $-1,623] | 0/30 | $3,702,941 | $21,685 | $327,611 | 1,222 |
| saturday_seafood_buffer = 0.05 | $-695 | [$-869, $-521] | 4/30 | $3,705,364 | $22,155 | $325,375 | 1,208 |
