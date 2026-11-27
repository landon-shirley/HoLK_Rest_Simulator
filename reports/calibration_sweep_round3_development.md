# Baseline calibration sweep, round 3 (development seeds)

- Seeds: 1001-1030 (30 seeds); worlds include the D30 holidays
- Code version: 7b29e7020a7996c48be830b032fdaaf59f5f39f0
- Runtime: 64.6 min with 4 worker(s), in chunks of 3 variants
- Current baseline settings: {"safety_buffer": 0.1, "saturday_seafood_buffer": 0.1, "protein_safety_buffer": 0.05}
- Each row changes one setting; differences are variant minus current baseline, paired by seed. Means are per seed over 395 days.

| Variant | Mean profit difference | 95% CI | Seeds better | Revenue | Waste | Lost sales | Stockouts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| current baseline | — | — | — | $3,480,424 | $39,687 | $460,627 | 1,532 |
| safety_buffer = 0.12 | $6,903 | [$6,540, $7,266] | 30/30 | $3,489,451 | $39,222 | $453,079 | 1,480 |
| safety_buffer = 0.15 | $16,037 | [$15,260, $16,813] | 30/30 | $3,501,311 | $38,560 | $443,176 | 1,413 |
| safety_buffer = 0.18 | $24,125 | [$22,964, $25,286] | 30/30 | $3,511,827 | $37,973 | $434,421 | 1,355 |
| safety_buffer = 0.22 | $33,181 | [$31,639, $34,723] | 30/30 | $3,523,581 | $37,293 | $424,580 | 1,295 |
| safety_buffer = 0.26 | $40,984 | [$39,014, $42,955] | 30/30 | $3,533,705 | $36,706 | $416,222 | 1,245 |
| safety_buffer = 0.3 | $47,913 | [$45,595, $50,230] | 30/30 | $3,542,699 | $36,179 | $408,691 | 1,208 |
| saturday_seafood_buffer = 0.0 | $524 | [$246, $802] | 22/30 | $3,478,094 | $37,538 | $462,756 | 1,546 |
| saturday_seafood_buffer = 0.05 | $477 | [$337, $617] | 26/30 | $3,479,482 | $38,555 | $461,500 | 1,537 |
| protein_safety_buffer = 0.0 | $-1,217 | [$-1,888, $-546] | 8/30 | $3,464,067 | $29,849 | $474,755 | 1,573 |
| protein_safety_buffer = 0.1 | $-5,076 | [$-5,573, $-4,578] | 0/30 | $3,490,882 | $51,792 | $451,398 | 1,504 |
