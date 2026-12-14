# Benchmark results

Generated 2026-12-13T17:33:18.706821+00:00. 75 runs completed, 0 failed.

Mean ± sample standard deviation over seeds. PR-AUC is the primary metric.

## NF-UNSW-NB15-v2

Best by PR-AUC: **2 hops, node** (+0.0295 vs 1 hop; within-noise).

| Configuration | Runs | PR-AUC | Macro F1 | Δ PR-AUC vs 1 hop | Epochs | Train time | Peak GPU (MB) |
|---|---|---|---|---|---|---|---|
| 1 hop (GraphIDS) | 3/3 | 0.8217 ± 0.0449 | 0.9234 ± 0.0377 | - | 56 ± 7 | 22m 24s | 941 ± 0 |
| 2 hops, edge | 3/3 | 0.8037 ± 0.0554 | 0.9332 ± 0.0181 | -0.0180 (within-noise) | 26 ± 8 | 10m 52s | 941 ± 0 |
| 2 hops, node | 3/3 | 0.8512 ± 0.0158 | 0.9435 ± 0.0163 | +0.0295 (within-noise) | 27 ± 6 | 11m 16s | 940 ± 0 |
| 3 hops, edge | 3/3 | 0.8103 ± 0.0360 | 0.9361 ± 0.0177 | -0.0115 (within-noise) | 66 ± 33 | 26m 29s | 941 ± 0 |
| 3 hops, node | 3/3 | 0.8037 ± 0.0638 | 0.9154 ± 0.0328 | -0.0180 (within-noise) | 49 ± 32 | 19m 37s | 940 ± 0 |

## NF-UNSW-NB15-v3

Best by PR-AUC: **2 hops, edge** (+0.0030 vs 1 hop; better).

| Configuration | Runs | PR-AUC | Macro F1 | Δ PR-AUC vs 1 hop | Epochs | Train time | Peak GPU (MB) |
|---|---|---|---|---|---|---|---|
| 1 hop (GraphIDS) | 3/3 | 0.9969 ± 0.0024 | 0.9997 ± 0.0002 | - | 46 ± 35 | 24m 21s | 534 ± 0 |
| 2 hops, edge | 3/3 | 0.9999 ± 0.0002 | 0.9963 ± 0.0061 | +0.0030 (better) | 54 ± 15 | 28m 20s | 534 ± 0 |
| 2 hops, node | 3/3 | 0.9520 ± 0.0525 | 0.9414 ± 0.0251 | -0.0449 (within-noise) | 44 ± 20 | 23m 05s | 534 ± 0 |
| 3 hops, edge | 3/3 | 0.9821 ± 0.0293 | 0.9758 ± 0.0255 | -0.0148 (within-noise) | 40 ± 11 | 20m 39s | 534 ± 0 |
| 3 hops, node | 3/3 | 0.9831 ± 0.0279 | 0.9595 ± 0.0621 | -0.0138 (within-noise) | 27 ± 10 | 14m 45s | 534 ± 0 |

## NF-CSE-CIC-IDS2018-v2

Best by PR-AUC: **2 hops, node** (+0.0316 vs 1 hop; better).

| Configuration | Runs | PR-AUC | Macro F1 | Δ PR-AUC vs 1 hop | Epochs | Train time | Peak GPU (MB) |
|---|---|---|---|---|---|---|---|
| 1 hop (GraphIDS) | 3/3 | 0.9315 ± 0.0061 | 0.9449 ± 0.0013 | - | 32 ± 10 | 42m 39s | 1120 ± 0 |
| 2 hops, edge | 3/3 | 0.9302 ± 0.0176 | 0.9370 ± 0.0096 | -0.0014 (within-noise) | 41 ± 23 | 54m 30s | 1162 ± 0 |
| 2 hops, node | 3/3 | 0.9631 ± 0.0042 | 0.9571 ± 0.0093 | +0.0316 (better) | 44 ± 7 | 59m 20s | 1163 ± 0 |
| 3 hops, edge | 3/3 | 0.9189 ± 0.0141 | 0.8932 ± 0.0557 | -0.0126 (within-noise) | 34 ± 18 | 44m 49s | 1203 ± 0 |
| 3 hops, node | 3/3 | 0.9570 ± 0.0115 | 0.9101 ± 0.0554 | +0.0254 (better) | 26 ± 5 | 35m 17s | 1204 ± 0 |

## NF-CSE-CIC-IDS2018-v3

Best by PR-AUC: **3 hops, edge** (+0.0835 vs 1 hop; within-noise).

| Configuration | Runs | PR-AUC | Macro F1 | Δ PR-AUC vs 1 hop | Epochs | Train time | Peak GPU (MB) |
|---|---|---|---|---|---|---|---|
| 1 hop (GraphIDS) | 3/3 | 0.7980 ± 0.1352 | 0.8906 ± 0.0951 | - | 68 ± 35 | 1h 42m | 809 ± 0 |
| 2 hops, edge | 3/3 | 0.8382 ± 0.0602 | 0.8165 ± 0.1794 | +0.0403 (within-noise) | 43 ± 12 | 1h 06m | 857 ± 1 |
| 2 hops, node | 3/3 | 0.8770 ± 0.0754 | 0.7807 ± 0.0191 | +0.0791 (within-noise) | 47 ± 20 | 1h 11m | 857 ± 1 |
| 3 hops, edge | 3/3 | 0.8815 ± 0.0443 | 0.9458 ± 0.0007 | +0.0835 (within-noise) | 50 ± 25 | 1h 17m | 899 ± 0 |
| 3 hops, node | 3/3 | 0.7936 ± 0.1013 | 0.8063 ± 0.1004 | -0.0043 (within-noise) | 36 ± 17 | 57m 00s | 900 ± 0 |

## FORTIGATE-INJECTED-v3

Best by PR-AUC: **2 hops, edge** (+0.0002 vs 1 hop; within-noise).

| Configuration | Runs | PR-AUC | Macro F1 | Δ PR-AUC vs 1 hop | Epochs | Train time | Peak GPU (MB) |
|---|---|---|---|---|---|---|---|
| 1 hop (GraphIDS) | 3/3 | 0.1099 ± 0.0099 | 0.5434 ± 0.0211 | - | 97 ± 5 | 2m 56s | 50 ± 0 |
| 2 hops, edge | 3/3 | 0.1102 ± 0.0452 | 0.5522 ± 0.0292 | +0.0002 (within-noise) | 74 ± 44 | 2m 15s | 53 ± 0 |
| 2 hops, node | 3/3 | 0.0846 ± 0.0214 | 0.5582 ± 0.0243 | -0.0253 (within-noise) | 68 ± 40 | 2m 09s | 53 ± 0 |
| 3 hops, edge | 3/3 | 0.0804 ± 0.0458 | 0.5123 ± 0.0174 | -0.0295 (within-noise) | 51 ± 26 | 1m 37s | 54 ± 0 |
| 3 hops, node | 3/3 | 0.1025 ± 0.0501 | 0.5482 ± 0.0544 | -0.0074 (within-noise) | 37 ± 24 | 1m 11s | 55 ± 0 |

