# Baseline calibration sweep, round 4 (development seeds)

- Seeds: 1001-1030 (30 seeds); worlds include the D30 holidays
- Code version: 72491c60d3f87e65f816efa1c0f7ca70c0638804
- Runtime: 36.6 min with 4 worker(s), in chunks of 3 variants
- Current baseline settings: {"safety_buffer": 0.1}
- Each row changes one setting; differences are variant minus current baseline, paired by seed. Means are per seed over 395 days.

| Variant | Mean profit difference | 95% CI | Seeds better | Revenue | Waste | Lost sales | Stockouts |
| --- | --- | --- | --- | --- | --- | --- | --- |
| current baseline | — | — | — | $3,480,424 | $39,687 | $460,627 | 1,532 |
| safety_buffer = 0.35 | $55,618 | [$52,842, $58,393] | 30/30 | $3,552,763 | $35,625 | $400,423 | 1,174 |
| safety_buffer = 0.4 | $62,167 | [$59,022, $65,311] | 30/30 | $3,561,355 | $35,185 | $393,314 | 1,140 |
| safety_buffer = 0.45 | $67,799 | [$64,310, $71,288] | 30/30 | $3,568,778 | $34,834 | $387,265 | 1,118 |
| safety_buffer = 0.5 | $72,661 | [$68,885, $76,436] | 30/30 | $3,575,227 | $34,541 | $381,992 | 1,102 |
| safety_buffer = 0.6 | $80,802 | [$76,516, $85,089] | 30/30 | $3,586,120 | $34,097 | $373,257 | 1,075 |
| safety_buffer = 0.75 | $87,670 | [$82,612, $92,729] | 30/30 | $3,595,589 | $33,963 | $365,639 | 1,053 |
