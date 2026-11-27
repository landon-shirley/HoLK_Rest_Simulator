# Benchmark v1 A/A test (D10)

- Benchmark: v1 (tag benchmark-v1, commit c33d980ce4420e81f6c46ef63297965965719513); simulator/ and config/ match the tag
- Seeds: Benchmark30_v1, 9001-9030 (30 seeds); benchmark_version recorded on every run: ['v1']
- Code version: 795569100bbbd16b0b4c1bc359a5216a537cc0c6
- Runtime: 24.8 min with 4 worker(s)
- Baseline adjusted profit per seed: mean $2,562,914.49, sd $24,115.55

## A/A: baseline vs. baseline (D10, D39)

- Result: **PASS**
- Every paired difference exactly zero: True
- Mean difference $0.00; 95% CI [$0.00, $0.00]; spans zero: True

## Detectability: baseline at 32% vs. 30% safety buffer (D39, D58)

- Mean paired difference (variant - baseline): $816.53
- Spread of paired differences (sd): $465.46
- D6 threshold, 0.5% of mean baseline revenue: $18,689.96
- Smallest improvement detectable with 30 seeds (two-sided 95%, 80% power): $246.40
- 30 seeds can detect a 0.5% improvement at this spread: **YES**

## Per-seed paired differences

| Seed | Baseline profit | A/A difference | 32% buffer difference |
| --- | --- | --- | --- |
| 9001 | $2,549,820.51 | $0.00 | $644.81 |
| 9002 | $2,609,708.01 | $0.00 | $749.99 |
| 9003 | $2,553,977.01 | $0.00 | $87.61 |
| 9004 | $2,544,308.59 | $0.00 | $467.21 |
| 9005 | $2,586,907.01 | $0.00 | $932.13 |
| 9006 | $2,538,113.05 | $0.00 | $1,311.77 |
| 9007 | $2,590,206.75 | $0.00 | $915.93 |
| 9008 | $2,570,095.94 | $0.00 | $1,089.23 |
| 9009 | $2,600,574.41 | $0.00 | $1,380.05 |
| 9010 | $2,568,267.43 | $0.00 | $362.36 |
| 9011 | $2,551,423.20 | $0.00 | $599.78 |
| 9012 | $2,555,666.27 | $0.00 | $46.54 |
| 9013 | $2,522,099.41 | $0.00 | $1,083.85 |
| 9014 | $2,531,163.15 | $0.00 | $481.35 |
| 9015 | $2,564,759.44 | $0.00 | $430.64 |
| 9016 | $2,585,108.90 | $0.00 | $1,342.63 |
| 9017 | $2,561,589.66 | $0.00 | $267.24 |
| 9018 | $2,573,202.52 | $0.00 | $722.26 |
| 9019 | $2,592,131.11 | $0.00 | $685.17 |
| 9020 | $2,522,682.96 | $0.00 | $980.62 |
| 9021 | $2,578,417.63 | $0.00 | $38.72 |
| 9022 | $2,540,620.97 | $0.00 | $794.79 |
| 9023 | $2,596,503.34 | $0.00 | $836.37 |
| 9024 | $2,563,522.40 | $0.00 | $1,068.63 |
| 9025 | $2,582,479.87 | $0.00 | $1,071.87 |
| 9026 | $2,547,956.28 | $0.00 | $880.54 |
| 9027 | $2,518,669.91 | $0.00 | $2,133.74 |
| 9028 | $2,551,540.18 | $0.00 | $1,404.63 |
| 9029 | $2,560,914.88 | $0.00 | $452.94 |
| 9030 | $2,575,003.92 | $0.00 | $1,232.60 |
