# M6 development run: A/A, detectability, Lighthouse v0 and v1, event impact

- Seeds: 1001-1030 (30 development seeds, D38)
- Code version: 2e9ce37e66fa1530f4bf4b72e2e1edff0c07cd4d
- Runtime: 56.8 min with 3 worker(s)
- Baseline adjusted profit per seed: mean $2,554,566.29, sd $23,343.47

## A/A: baseline vs. baseline (D10, D39)

- Result: **PASS**
- Every paired difference exactly zero: True
- Mean difference $0.00; 95% CI [$0.00, $0.00]; spans zero: True

## Detectability: baseline vs. baseline with 32% safety buffer (D39, D58)

- Mean paired difference (variant - baseline): $811.21
- Spread of paired differences (sd): $380.20
- 95% CI [$669.24, $953.18]
- D6 threshold, 0.5% of mean baseline revenue: $18,627.25
- Smallest improvement detectable with 30 seeds (two-sided 95%, 80% power): $201.26
- 30 seeds can detect a 0.5% improvement at this spread: **YES**

## Brunik's Lighthouse v0 vs. baseline (D41: stockout-aware demand only)

- Mean paired difference (v0 - baseline): $6,511.55; better on 30/30 seeds
- 95% CI [$6,050.52, $6,972.57]
- Spread of paired differences (sd): $1,234.65
- Smallest improvement detectable at v0's spread with 30 seeds (two-sided 95%, 80% power): $653.57
- D6 test shape (development seeds, not an H1 result): CI lower bound above zero **YES**; mean at least 0.5% of baseline revenue ($18,627.25) **NO**

## Brunik's Lighthouse v1 vs. baseline (D63: v0 without the D19 floor)

- Mean paired difference (v1 - baseline): $-67,215.86; 95% CI [$-68,931.14, $-65,500.59]
- Spread of paired differences (sd): $4,593.60
- D6 test shape (development seeds, not an H1 result): CI lower bound above zero **NO**; mean at least 0.5% of baseline revenue ($18,627.25) **NO**

## v1 vs. v0 (the edge v1 adds, D41)

- Mean paired difference (v1 - v0): $-73,727.41; 95% CI [$-75,459.21, $-71,995.62]; better on 0/30 seeds

## Per-seed paired differences

| Seed | Baseline profit | A/A difference | 32% buffer difference | Lighthouse v0 difference | Lighthouse v1 difference |
| --- | --- | --- | --- | --- | --- |
| 1001 | $2,570,446.32 | $0.00 | $848.09 | $7,874.61 | $-61,918.41 |
| 1002 | $2,556,510.28 | $0.00 | $578.12 | $9,159.79 | $-61,725.13 |
| 1003 | $2,581,653.10 | $0.00 | $408.04 | $7,120.53 | $-57,412.90 |
| 1004 | $2,576,566.51 | $0.00 | $1,247.84 | $5,209.54 | $-76,347.69 |
| 1005 | $2,559,759.86 | $0.00 | $1,301.91 | $6,496.10 | $-74,042.07 |
| 1006 | $2,594,681.15 | $0.00 | $578.86 | $6,376.57 | $-69,012.39 |
| 1007 | $2,535,401.58 | $0.00 | $964.42 | $4,996.72 | $-70,017.08 |
| 1008 | $2,559,223.97 | $0.00 | $1,088.07 | $7,646.35 | $-68,850.36 |
| 1009 | $2,509,112.02 | $0.00 | $1,159.16 | $6,371.26 | $-64,913.12 |
| 1010 | $2,552,985.66 | $0.00 | $138.73 | $6,705.45 | $-64,416.96 |
| 1011 | $2,537,184.87 | $0.00 | $655.04 | $6,969.53 | $-63,950.97 |
| 1012 | $2,515,949.50 | $0.00 | $416.71 | $5,637.05 | $-68,747.44 |
| 1013 | $2,552,125.28 | $0.00 | $379.65 | $7,563.27 | $-75,376.71 |
| 1014 | $2,576,411.12 | $0.00 | $953.39 | $4,871.76 | $-63,241.27 |
| 1015 | $2,534,926.55 | $0.00 | $1,167.11 | $7,762.18 | $-68,456.05 |
| 1016 | $2,539,590.26 | $0.00 | $128.85 | $4,711.88 | $-59,291.12 |
| 1017 | $2,566,250.66 | $0.00 | $1,058.82 | $5,647.93 | $-74,073.01 |
| 1018 | $2,509,299.44 | $0.00 | $941.96 | $5,763.64 | $-65,239.91 |
| 1019 | $2,547,839.22 | $0.00 | $828.95 | $5,514.37 | $-68,972.95 |
| 1020 | $2,552,851.66 | $0.00 | $613.92 | $7,779.20 | $-67,010.80 |
| 1021 | $2,576,603.59 | $0.00 | $95.13 | $7,072.13 | $-63,673.67 |
| 1022 | $2,541,342.21 | $0.00 | $1,062.28 | $8,161.03 | $-72,326.68 |
| 1023 | $2,571,257.75 | $0.00 | $600.67 | $4,098.16 | $-65,467.47 |
| 1024 | $2,534,108.67 | $0.00 | $1,332.36 | $5,862.79 | $-69,420.98 |
| 1025 | $2,568,510.79 | $0.00 | $1,290.90 | $8,310.84 | $-67,573.63 |
| 1026 | $2,562,535.67 | $0.00 | $578.32 | $6,142.04 | $-69,178.32 |
| 1027 | $2,550,935.58 | $0.00 | $1,451.24 | $7,916.10 | $-63,775.11 |
| 1028 | $2,523,128.53 | $0.00 | $637.16 | $6,036.57 | $-71,355.38 |
| 1029 | $2,589,178.54 | $0.00 | $714.03 | $6,117.72 | $-64,890.72 |
| 1030 | $2,590,618.31 | $0.00 | $1,116.45 | $5,451.36 | $-65,797.62 |

## Run-level event impact on the baseline (D29)

Same seed and policy, holiday world minus no-event world. Window rows cover the event's own days; `all_events` is the whole-run adjusted profit difference, since stock carries over after an event.

| Event | Metric | Mean | Min | Max |
| --- | --- | --- | --- | --- |
| all_events | adjusted_profit | $-9,944.74 | $-14,996.40 | $-340.90 |
| new_years_day_2028 | window_lost_sales | $-1,519.63 | $-7,182.00 | $0.00 |
| new_years_day_2028 | window_purchases | $-1,878.49 | $-2,757.33 | $0.00 |
| new_years_day_2028 | window_revenue | $-13,097.37 | $-15,994.00 | $-6,841.00 |
| new_years_day_2028 | window_stockouts | -3.6 | -14.0 | 0.0 |
| new_years_day_2028 | window_waste | $25.34 | $0.00 | $110.92 |
| new_years_eve_2027 | window_lost_sales | $-1,732.70 | $-7,968.00 | $931.00 |
| new_years_eve_2027 | window_purchases | $-7,292.97 | $-11,830.48 | $-2,537.05 |
| new_years_eve_2027 | window_revenue | $-14,216.57 | $-17,030.00 | $-8,062.00 |
| new_years_eve_2027 | window_stockouts | -1.5 | -10.0 | 5.0 |
| new_years_eve_2027 | window_waste | $5.13 | $0.00 | $70.00 |
| valentines_day_2027 | window_lost_sales | $1,141.57 | $0.00 | $8,538.00 |
| valentines_day_2027 | window_purchases | $0.00 | $0.00 | $0.00 |
| valentines_day_2027 | window_revenue | $13,478.27 | $7,519.00 | $16,001.00 |
| valentines_day_2027 | window_stockouts | 1.6 | 0.0 | 8.0 |
| valentines_day_2027 | window_waste | $1.63 | $0.00 | $28.00 |
