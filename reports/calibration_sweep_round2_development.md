# Baseline calibration sweep, round 2 (development seeds)

- Seeds: 1001-1030 (30 seeds); worlds include the D30 holidays
- Code version: 5de9c953606fadf1e0069e8fdf5501b3aaa7e6eb
- Runtime: 64.5 min with 4 worker(s), in chunks of 3 variants
- Current baseline settings: {"safety_buffer": 0.1, "saturday_seafood_buffer": 0.1}
- Each row changes one setting; differences are variant minus current baseline, paired by seed. Means are per seed over 395 days.

| Variant | Mean profit difference | 95% CI | Seeds better | Revenue | Waste | Lost sales | Stockouts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| current baseline | — | — | — | $3,171,689 | $117,710 | $701,264 | 1,597 |
| safety_buffer = 0.16 | $21,104 | [$20,257, $21,951] | 30/30 | $3,197,965 | $115,489 | $679,625 | 1,491 |
| safety_buffer = 0.18 | $27,387 | [$26,309, $28,465] | 30/30 | $3,205,771 | $114,824 | $673,193 | 1,463 |
| safety_buffer = 0.2 | $33,210 | [$31,860, $34,561] | 30/30 | $3,212,996 | $114,215 | $667,240 | 1,439 |
| safety_buffer = 0.22 | $38,923 | [$37,295, $40,551] | 30/30 | $3,220,042 | $113,586 | $661,481 | 1,422 |
| safety_buffer = 0.25 | $46,886 | [$44,842, $48,931] | 30/30 | $3,229,907 | $112,755 | $653,441 | 1,393 |
| safety_buffer = 0.3 | $59,132 | [$56,493, $61,772] | 30/30 | $3,245,143 | $111,553 | $641,093 | 1,353 |
| saturday_seafood_buffer = 0.0 | $451 | [$168, $734] | 21/30 | $3,168,996 | $115,357 | $703,645 | 1,610 |
| saturday_seafood_buffer = 0.05 | $427 | [$283, $570] | 25/30 | $3,170,575 | $116,498 | $702,261 | 1,603 |
| saturday_seafood_buffer = 0.15 | $-819 | [$-1,005, $-634] | 0/30 | $3,172,370 | $119,006 | $700,664 | 1,595 |
| saturday_seafood_buffer = 0.2 | $-2,025 | [$-2,344, $-1,706] | 0/30 | $3,172,697 | $120,442 | $700,404 | 1,592 |
