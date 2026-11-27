# M6 development run: A/A, detectability, event impact

- Seeds: 1001-1030 (30 development seeds, D38)
- Code version: 2e1f76b305ff7897b96578a3b965ffdf9b72c36f
  (the run started at 3fc8c09; 2e1f76b adds only tests and Spec text, so the simulator code is identical)
- Runtime: 17.7 min with 4 worker(s)
- Baseline adjusted profit per seed: mean $2,078,695.00, sd $60,510.18

## A/A: baseline vs. baseline (D10, D39)

- Result: **PASS**
- Every paired difference exactly zero: True
- Mean difference $0.00; 95% CI [$0.00, $0.00]; spans zero: True

## Detectability: baseline vs. baseline with 12% safety buffer (D39)

- Mean paired difference (variant - baseline): $7,273.76
- Spread of paired differences (sd): $837.11
- 95% CI [$6,961.18, $7,586.35]
- D6 threshold, 0.5% of mean baseline revenue: $15,830.04
- Smallest improvement detectable with 30 seeds (two-sided 95%, 80% power): $443.13
- 30 seeds can detect a 0.5% improvement at this spread: **YES**

## Per-seed paired differences

| Seed | Baseline profit | A/A difference | 12% buffer difference |
| --- | --- | --- | --- |
| 1001 | $2,107,138.16 | $0.00 | $6,885.23 |
| 1002 | $2,008,226.26 | $0.00 | $8,537.05 |
| 1003 | $2,073,793.06 | $0.00 | $6,571.17 |
| 1004 | $2,114,580.67 | $0.00 | $7,641.43 |
| 1005 | $2,200,631.34 | $0.00 | $6,736.03 |
| 1006 | $2,135,784.37 | $0.00 | $6,622.75 |
| 1007 | $2,076,077.32 | $0.00 | $6,841.29 |
| 1008 | $2,085,732.72 | $0.00 | $7,195.69 |
| 1009 | $2,083,070.86 | $0.00 | $6,525.30 |
| 1010 | $2,050,993.58 | $0.00 | $6,930.55 |
| 1011 | $1,979,315.57 | $0.00 | $6,506.58 |
| 1012 | $2,034,106.19 | $0.00 | $7,167.06 |
| 1013 | $2,099,304.83 | $0.00 | $6,610.26 |
| 1014 | $2,090,957.58 | $0.00 | $7,511.60 |
| 1015 | $1,989,212.19 | $0.00 | $7,843.85 |
| 1016 | $2,054,312.83 | $0.00 | $7,860.75 |
| 1017 | $2,045,547.13 | $0.00 | $8,312.31 |
| 1018 | $2,109,083.97 | $0.00 | $6,793.17 |
| 1019 | $2,020,020.12 | $0.00 | $7,935.13 |
| 1020 | $2,062,160.64 | $0.00 | $8,545.33 |
| 1021 | $2,045,344.36 | $0.00 | $8,452.32 |
| 1022 | $2,032,653.11 | $0.00 | $7,367.26 |
| 1023 | $2,041,796.31 | $0.00 | $8,496.90 |
| 1024 | $2,066,763.41 | $0.00 | $6,915.12 |
| 1025 | $2,108,719.88 | $0.00 | $5,589.17 |
| 1026 | $2,266,817.09 | $0.00 | $5,944.71 |
| 1027 | $2,010,028.29 | $0.00 | $8,190.25 |
| 1028 | $2,113,569.93 | $0.00 | $5,874.77 |
| 1029 | $2,155,952.10 | $0.00 | $7,980.99 |
| 1030 | $2,099,156.23 | $0.00 | $7,828.87 |

## Run-level event impact on the baseline (D29)

Same seed and policy, holiday world minus no-event world. Window rows cover the event's own days; `all_events` is the whole-run adjusted profit difference, since stock carries over after an event.

| Event | Metric | Mean | Min | Max |
| --- | --- | --- | --- | --- |
| all_events | adjusted_profit | $-10,475.80 | $-25,225.58 | $10,905.03 |
| new_years_day_2028 | window_lost_sales | $-3,827.90 | $-12,563.00 | $0.00 |
| new_years_day_2028 | window_purchases | $-1,763.38 | $-2,480.52 | $0.00 |
| new_years_day_2028 | window_revenue | $-9,924.00 | $-15,964.00 | $-158.00 |
| new_years_day_2028 | window_stockouts | -6.4 | -16.0 | 0.0 |
| new_years_day_2028 | window_waste | $248.97 | $-42.83 | $1,931.00 |
| new_years_eve_2027 | window_lost_sales | $-2,625.67 | $-12,206.00 | $2,741.00 |
| new_years_eve_2027 | window_purchases | $-2,097.79 | $-2,838.44 | $-498.14 |
| new_years_eve_2027 | window_revenue | $-12,763.57 | $-18,922.00 | $-193.00 |
| new_years_eve_2027 | window_stockouts | -2.2 | -16.0 | 7.0 |
| new_years_eve_2027 | window_waste | $0.00 | $0.00 | $0.00 |
| valentines_day_2027 | window_lost_sales | $4,987.93 | $1,140.00 | $13,709.00 |
| valentines_day_2027 | window_purchases | $0.00 | $0.00 | $0.00 |
| valentines_day_2027 | window_revenue | $8,230.40 | $0.00 | $13,566.00 |
| valentines_day_2027 | window_stockouts | 4.2 | 2.0 | 10.0 |
| valentines_day_2027 | window_waste | $6.46 | $-15.05 | $49.00 |

Seed 1013 sells nothing on Valentine's Sunday: the produce vendor's pre-drawn late delivery lands on the Saturday before (day 44), so herbs, butter and potatoes arrive Monday and every dish is unavailable. The baseline is intentionally exposed to late deliveries (D17).
