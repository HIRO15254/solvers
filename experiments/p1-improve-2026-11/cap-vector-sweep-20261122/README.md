# Faster inner BR versus faster complete answers

**Changing only the inner evaluator missed the local time gate. Changing the cold consumer and using standalone authenticated inputs passed it.** These are two different comparisons on the same `Kh 8d 8s 4c 2h` river, unchanged 21/24 weighted hands and complete repaired cap-330 donor. Neither experiment trained a strategy. Each original seat uses its own utility and every legal action for BR. Both arms write, close, read and check both seats' full policy, EVs, BRs, signed gains and `NashConv/2 ≤ 0.05%` of the 6 BB pot. All 101 caps were checked against the cap-specific stock integer exports with an independent full-tree scorer; 84 meet the policy threshold.

| Fresh Windows process, median wall through answer/exit | Comparator → candidate | Paired wall ratio | Peak ratio | Decision |
|---|---:|---:|---:|---|
| Full archive authentication, 101 caps: response spans → terminal vectors | 339.30 → 317.77 ms | 0.937 | 1.004 | miss |
| Same, cap 330 only | 317.62 → 307.54 ms | 0.960 | 1.002 | miss |
| Standalone Git inputs, 101 caps: NumPy → standard library | 205.30 → 141.25 ms | 0.679 | 0.638 | pass |
| Same, cap 359 only | 202.22 → 92.33 ms | 0.461 | 0.647 | pass |

One warmup then three alternating pairs per request, logical CPU 4. Wall gate ≤0.90, ratio of maximum measured process high-water working sets ≤1.10. Times are arm medians; ratios are medians of paired ratios. No cache flush. Producer costs excluded equally from each comparison; no cross-row attribution, native product speedup, larger-tree crossover or AWS claim.

1. [Protocol](protocol.md), [implementation](sweep.py), [101 independent scores, timings, high waters and input identities](results-windows.json). At fixed parity/parity-specific affine settlement intervals, contract the endpoint chip matrices with reached opponent hands; interpolate those **terminal** values, not optimal responses. Take a full maximum at each own decision for each cap. Settlement evaluations fell from 33 to 4 and median evaluation from 27.32 to 2.85 ms; startup and preparation dominate the actual answer. Worst vector score difference 8.89e−16 BB. Peak 35.89 → 36.05 MiB for 101.
2. [Follow-on protocol](portable-protocol.md), [portable reader](portable.py), [all observations](portable-windows.json). Both children verify the same canonical game, certificate and donor hashes, normalize policy columns, derive matched pots from actual histories, and classify each legal deal by the original integer award. Aggregate opposing reached mass by own win/tie/loss; apply the actual withheld amount and OOP odd chip, then independently choose each hand's BR. NumPy operates on all caps as arrays; standard Python traverses the scalar plan per cap, with no numerical library import. Measured 101-cap backend-import-plus-scoring medians 99.26 → 44.53 ms, singleton 101.02 → 0.49 ms. Warm interpreter or pre-imported NumPy is not this workload. Maximum peaks 31.11 → 19.85 MiB (101), 30.37 → 19.64 MiB (one). All flags agreed; largest six-value discrepancy across both arms 1.34e−15 BB. Finite-precision evidence, not exact-real arithmetic; [source and proof boundaries](../parametric-payoff-sources-20261122/README.md).

Reproduce from repository root on Windows, Python 3.13, NumPy, psutil. First command needs the [previous authenticated producer archive and 101 stock exports](../joint-domain-20261122/README.md); portable children need only the Git game and certificate, and the comparative launcher uses the Git-backed first study as the independent reference. Choose fresh scratch and output names:

```sh
p=experiments/p1-improve-2026-11/cap-vector-sweep-20261122
python -B "$p/sweep.py" runs/p1-wave6-joint runs/new-sweep runs/new-sweep/result.json
python -B "$p/portable.py" runs/new-portable runs/new-portable/result.json
```
