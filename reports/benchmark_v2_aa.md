# Benchmark v2 A/A test (D10)

- Benchmark: v2 (tag benchmark-v2, commit af26a04a833181fa55502c555882c864185d4628); simulator/ and config/ match the tag
- Seeds: Benchmark30_v2, 9031-9060 (30 seeds); benchmark_version recorded on every run: ['v2']
- Code version: af26a04a833181fa55502c555882c864185d4628
- Runtime: 214.4 min with 4 worker(s)
- Baseline adjusted profit per seed: mean $2,135,668.67, sd $11,609.56

## A/A: baseline vs. baseline (D10, D39)

- Result: **PASS**
- Every paired difference exactly zero: True
- Mean difference $0.00; 95% CI [$0.00, $0.00]; spans zero: True

## Detectability: baseline at 32% vs. 30% safety buffer (D39, D58)

- Mean paired difference (variant - baseline): $122.69
- Spread of paired differences (sd): $325.61
- D6 threshold, 0.5% of mean baseline revenue: $15,810.46
- Smallest improvement detectable with 30 seeds (two-sided 95%, 80% power): $172.37
- 30 seeds can detect a 0.5% improvement at this spread: **YES**

## Per-seed paired differences

| Seed | Baseline profit | A/A difference | 32% buffer difference |
| --- | --- | --- | --- |
| 9031 | $2,145,817.49 | $0.00 | $-163.44 |
| 9032 | $2,126,738.70 | $0.00 | $45.02 |
| 9033 | $2,136,999.69 | $0.00 | $595.95 |
| 9034 | $2,117,932.48 | $0.00 | $-375.09 |
| 9035 | $2,134,342.21 | $0.00 | $464.41 |
| 9036 | $2,144,443.43 | $0.00 | $813.59 |
| 9037 | $2,124,552.58 | $0.00 | $70.71 |
| 9038 | $2,148,480.91 | $0.00 | $366.76 |
| 9039 | $2,139,116.36 | $0.00 | $353.24 |
| 9040 | $2,144,261.66 | $0.00 | $-199.04 |
| 9041 | $2,131,068.34 | $0.00 | $-133.62 |
| 9042 | $2,143,123.15 | $0.00 | $203.96 |
| 9043 | $2,136,229.04 | $0.00 | $1,165.17 |
| 9044 | $2,150,401.09 | $0.00 | $231.41 |
| 9045 | $2,131,149.20 | $0.00 | $70.31 |
| 9046 | $2,137,351.33 | $0.00 | $18.55 |
| 9047 | $2,118,909.38 | $0.00 | $250.93 |
| 9048 | $2,140,271.69 | $0.00 | $-7.56 |
| 9049 | $2,148,769.21 | $0.00 | $83.54 |
| 9050 | $2,105,707.53 | $0.00 | $-42.75 |
| 9051 | $2,147,728.45 | $0.00 | $-120.77 |
| 9052 | $2,158,238.95 | $0.00 | $208.80 |
| 9053 | $2,118,804.12 | $0.00 | $213.95 |
| 9054 | $2,130,112.63 | $0.00 | $109.72 |
| 9055 | $2,122,970.44 | $0.00 | $121.40 |
| 9056 | $2,130,200.96 | $0.00 | $-99.06 |
| 9057 | $2,140,593.35 | $0.00 | $-323.53 |
| 9058 | $2,144,239.75 | $0.00 | $-134.84 |
| 9059 | $2,137,952.13 | $0.00 | $-13.10 |
| 9060 | $2,133,553.71 | $0.00 | $-93.93 |
