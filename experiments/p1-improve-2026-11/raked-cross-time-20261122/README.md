# Mixing checkpoint realization plans under the actual raked utilities

**Rejected at the quality gate.** The best of all 36 independent seat-weight pairs was the unmixed latest/latest on both fixtures. These weights do not represent per-action behavioral averages: each seat mixes its complete realization plans, decoding each hand’s own sequence mass by its parent mass. The early fractions were fixed to 0, 1/256, 1/64, 1/16, 1/4 and 1. This is not a continuous optimum.

| Cap (chips) | Fresh DCFR early / late iterations | Best actual gains OOP / IP (BB) | Best half-NashConv (% pot) | Fresh CFR child / construction and selection | Wall through checked output, incl. audit and process exit |
|---|---:|---:|---:|---:|---:|
| 330 | 160 / 1,870 | 0.000055814 / 0.000048813 | 0.000871887 | 32.71 / 11.03 ms | 399.45 ms |
| 1,500 | 180 / 990 | 0.000041429 / 0.000057034 | 0.000820527 | 24.05 / 7.44 ms | 388.58 ms |

For each original payoff, EV is bilinear in the two independent realization mixtures, but the sum of EVs need not be constant. The OOP BR depends only on the IP mixture, and vice versa. Four corner EVs and six diagonal pairs of full responses (including two corners) predicted each seat's EV, BR and gain for every cross; all 72 full-tree re-evaluations agreed within 8.89e−16 BB. The selected profile was written, read back and scored at iteration zero by the unlocked stock bridge. Python peak working sets were 35.63/35.57 MiB; maximum native child peaks 7.10/7.09 MiB, separate counters **not** a sampled process-tree total. Single local trial per board, not a speed acceptance. Neither case reached the required factor of two in quality, so no same-wall tighter-target DCFR benchmark, cloud or product change for this grid.

[Protocol](protocol.md) · [driver](mixtures.py) · [metrics for every pair, acquisition and replay](results-windows.json). Requires the [authenticated river stock archive](../river-rake-certificate-20261122/README.md), one BLAS thread and new scratch/output paths. From repository root:

```sh
python -B experiments/p1-improve-2026-11/raked-cross-time-20261122/mixtures.py runs/new-raked-cross runs/new-raked-cross/result.json
```

## If each private hand can choose its own checkpoint

Changing the allowed strategy family changes the conclusion: global weights say nothing about the larger hand-conditioned hull. The [follow-on screen](hand-protocol.md) fixed one seat at latest, took its pure unrestricted response to the other seat's latest, and minimized the resulting **lower bound** over the latter seat's independent hand weights. The witness touches the exact sum of gains at latest, but after the handwise selection it no longer has to be the best response. [Driver](hand_screen.py) · [all hand coefficients, native and full-tree checks](hand-windows.json).

| Cap | Seat allowed to mix | Hands selecting early | Witness lower bound on **sum** of gains (BB) | Actual **half** NashConv (% pot) |
|---|---|---:|---:|---:|
| 330 | OOP | 9 | −0.015886 | 0.277138 |
| 330 | IP | 13 | −0.069683 | 1.928057 |
| 1,500 | OOP | 12 | −0.020034 | 1.067425 |
| 1,500 | IP | 5 | −0.055467 | 1.633201 |

All four lower bounds reduce to the trivial zero; none rules out a factor-of-two improvement. None of the four witness-minimizing profiles attains it: unrestricted opponent responses make them **worse** than latest. Stock iteration-zero replay checked both seats. Time from source authentication through both checks was 119/90 ms per fixture; Python peak 35.72/36.41 MiB excluding native children. No new donor solve and no speed acceptance.

```sh
python -B experiments/p1-improve-2026-11/raked-cross-time-20261122/hand_screen.py runs/new-raked-cross runs/new-hand-screen runs/new-hand-screen/result.json
```
