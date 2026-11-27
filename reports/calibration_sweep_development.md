# Baseline calibration sweep (development seeds)

- Seeds: 1001-1030 (30 seeds); worlds include the D30 holidays
- Code version: 32f4128e9a6f7c98460c0385757e7abac0dbde39
- Runtime: 105.4 min with 4 worker(s), in chunks of 3 variants
- Current baseline settings: {"safety_buffer": 0.1, "protein_safety_buffer": 0.05, "saturday_seafood_buffer": 0.1, "trailing_weeks": 4, "calendar_adjustment": false}
- Each row changes one setting; differences are variant minus current baseline, paired by seed. Means are per seed over 395 days.

| Variant | Mean profit difference | 95% CI | Seeds better | Revenue | Waste | Lost sales | Stockouts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| current baseline | — | — | — | $3,166,009 | $113,772 | $706,101 | 1,618 |
| safety_buffer = 0.06 | $-16,649 | [$-17,175, $-16,123] | 0/30 | $3,145,297 | $115,612 | $723,239 | 1,718 |
| safety_buffer = 0.08 | $-7,928 | [$-8,231, $-7,625] | 0/30 | $3,156,127 | $114,622 | $714,302 | 1,665 |
| safety_buffer = 0.12 | $7,274 | [$6,961, $7,586] | 30/30 | $3,175,067 | $113,004 | $698,667 | 1,579 |
| safety_buffer = 0.14 | $14,161 | [$13,573, $14,748] | 30/30 | $3,183,631 | $112,277 | $691,605 | 1,546 |
| safety_buffer = 0.16 | $20,653 | [$19,734, $21,572] | 30/30 | $3,191,718 | $111,605 | $684,980 | 1,516 |
| protein_safety_buffer = 0.0 | $-3,193 | [$-4,157, $-2,229] | 4/30 | $3,143,627 | $101,587 | $724,300 | 1,657 |
| protein_safety_buffer = 0.1 | $-2,035 | [$-2,864, $-1,205] | 6/30 | $3,181,653 | $126,532 | $693,270 | 1,587 |
| saturday_seafood_buffer = 0.0 | $0 | [$0, $0] | 0/30 | $3,166,009 | $113,772 | $706,101 | 1,618 |
| saturday_seafood_buffer = 0.05 | $0 | [$0, $0] | 0/30 | $3,166,009 | $113,772 | $706,101 | 1,618 |
| saturday_seafood_buffer = 0.15 | $0 | [$0, $0] | 0/30 | $3,166,009 | $113,772 | $706,101 | 1,618 |
| saturday_seafood_buffer = 0.2 | $0 | [$0, $0] | 0/30 | $3,166,009 | $113,772 | $706,101 | 1,618 |
| trailing_weeks = 3 | $768 | [$376, $1,160] | 25/30 | $3,169,257 | $115,276 | $703,421 | 1,608 |
| trailing_weeks = 6 | $-1,128 | [$-1,571, $-686] | 5/30 | $3,162,784 | $112,644 | $708,709 | 1,622 |
| calendar_adjustment = True | $-4,774 | [$-6,932, $-2,616] | 7/30 | $3,146,662 | $104,992 | $721,972 | 1,675 |
