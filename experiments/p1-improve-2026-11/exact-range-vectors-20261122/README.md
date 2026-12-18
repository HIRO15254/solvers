# Exact seat values for a Cartesian batch of private ranges

Unlike an eligibility certificate, this returns both players' actual EV, unrestricted BR and deviation gain for every requested game of a fixed policy. At a fixed cap and fixed opponent range, the response at each private hand does not depend on that hand's own positive root weight. Cache the unnormalized per-hand EV/BR pair **for that seat, cap and opponent range** and perform the final contractions and compatible-deal normalization for each query. Do not cache across a changed opponent reach, card support, settlement, hand policy or action tree. The two different original payoff tensors, including odd-chip ties, are used, not a zero-sum transformation.

[Fixed conditions](protocol.md) · [driver](trial.py) · [raw pairs](results-windows.json). Source: the [authenticated cap-330 donor and target settlement audit](../joint-domain-20261122/README.md). Workloads contain caps 329 and 378 and the original two independently varied private combos at their frozen 17 weights.

| User requests | Seat tree evaluations, direct → reuse | Median wall through readback and process exit | Median peak working set | Median paired time ratio | Local decision |
|---|---:|---:|---:|---:|---|
| 34 (same weight index on both seats) | 68 → 68 | 335.57 → 319.62 ms | 35.78 → 35.78 MiB | 0.970 | Missed 0.90 time gate |
| 578 (all pairs per cap) | 1,156 → 68 | 548.14 → 353.81 ms | 36.50 → 36.02 MiB | 0.647 | Passed time and peak gates |

Both arms authenticated and loaded the donor, reconstructed the cap-specific payouts, evaluated the full weighted geometry, then wrote and read back the same answer bundle (8,489 / 82,846 bytes by workload). Within each pair the answer files were byte-identical; all six values at every point agreed with the separate full-tree evaluator using the stock native original-game payouts to at most 4.45e−16 BB. One warmup and three alternating pairs, one thread, CPU 4. This is a local Python implementation for an existing policy; it does not solve any new range, benchmark product code, or establish benefit on unrelated requests.

Reproduce on Windows after running the joint-domain stock audit to a new `runs/new-joint` directory, from repository root:

```sh
python -B experiments/p1-improve-2026-11/exact-range-vectors-20261122/trial.py runs/new-joint runs/new-vector-batch runs/new-vector-batch/result.json
```
