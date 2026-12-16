# Phase 4: trunk memory estimate calibration

Estimates from `solvers validate --resources` (old: 56 B/slot term; new: training buffers). GB = 1e9 bytes.

| point | platform | threads | boards | old estimate GB | new estimate GB | measured peak GB | new / measured |
|---|---|---:|---:|---:|---:|---:|---:|
| K1 ref | linux | 32 | 32 | 33.60 | 28.84 | 25.26 | 1.14 |
| K1 product | linux | 32 | 32 | 33.60 | 28.84 | 25.14 | 1.15 |
| K2 ref | linux | 32 | 32 | 25.68 | 22.83 | 20.43 | 1.12 |
| K3 ref | linux | 32 | 32 | 29.92 | 26.54 | 23.88 | 1.11 |
| K4 ref | linux | 32 | 32 | 23.31 | 20.08 | 17.40 | 1.15 |
| K5 ref | linux | 32 | 32 | 14.62 | 15.70 | 13.32 | 1.18 |
| K6 ref | linux | 32 | 32 | 17.10 | 17.11 | 14.96 | 1.14 |
| K6 product | linux | 32 | 32 | 17.10 | 17.11 | 15.55 | 1.10 |
| K5 t4 | windows | 4 | 32 | 12.74 | 6.69 | 5.02 | 1.33 |
| K5 t8 | windows | 8 | 32 | 13.01 | 8.39 | 6.37 | 1.32 |
| K5 t16 | windows | 16 | 32 | 13.54 | 11.00 | 8.38 | 1.31 |
| K6 t16 | windows | 16 | 32 | 16.02 | 11.82 | 8.72 | 1.36 |
| K1 t16 | windows | 16 | 32 | 32.52 | 18.91 | 15.09 | 1.25 |
| K5 t8 b128 | windows | 8 | 128 | 13.56 | 18.07 | 11.03 | 1.64 |
| K5 t8 b32 short | windows | 8 | 32 | 13.01 | 8.39 | 6.27 | 1.34 |

Measures: solvers resume max RSS (GNU time), after Spot reclaim; solvers solve max RSS (GNU time); solvers solve peak private commit, 15 iterations; solvers solve peak private commit, 15 iterations, memory 31GiB; solvers solve peak private commit, 4 iterations; trunk_solve max RSS (GNU time), larger pass.
