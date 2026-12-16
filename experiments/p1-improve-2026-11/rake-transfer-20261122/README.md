# A saved river certificate after a rake change

**Do not reuse the old equilibrium certificate.** Changing only how many chips the house takes can invalidate a profile and even its allowed support. The [prespecified panel](protocol.md) changed no action, card, hand weight, blocker, or initial pot. It authenticated the existing games and donor rows; the differently shaped thin-call control was rejected. For each off-diagonal trial the driver explicitly constructed a new target-bound input and checked a fresh native iteration-zero replay against an independent traversal. This is not permission to disable native compatibility checks.

| First certified donor → target | Near-cap, 330 | Capped, 299 | Strong, 1500 | Showdown only, 299 |
|---|---:|---:|---:|---:|
| Capped, 299 | **0.028434** | — | 0.524340 | 1.066804 |
| Strong, 1500 | 0.873461 | 0.913485 | — | 1.884007 |
| Showdown only, 299 | 0.427070 | 0.395877 | 1.027472 | — |

Values are measured original-game half NashConv, percent of the 6 BB gross pot. Only the bold cell clears 0.1%; none clears 0.001%. OOP and IP gains in the bold cell were respectively 0.002037764 and 0.001374332 BB. All nine saved-policy seat EVs, BRs and gains matched the native result within 7.00e−8 BB. When permitted to **change the probabilities** on the original donor support, all nine target support pairs were infeasible. Each support was new to that target's prior panel, and all 18 split feasibility LPs were executed. Four pairs had a feasible OOP response-side program but an infeasible IP program. One seat alone would not suffice.

[Results, identities, both full BRs, per-LP status and timings](results-windows.json). Windows local, single logical CPU. The diagnostic reused [certificates earned previously](../river-rake-support-20261122/README.md#cost-boundaries). Setup for the complete panel, including numeric imports and independent export audits, was 1.023 s; through the ninth answer 1.552 s from first Python timestamp, excluding interpreter entry and final JSON serialization. Within the initialized panel each target score plus native replay took 30.4–38.4 ms. Parent peak working set 83.84 MiB, excluding native children; the whole process family was limited to 1 GiB committed, **not** a measured 1 GiB footprint. No speed acceptance or equivalent-target DCFR timing claim. No product changes, training, cloud runs, or commercial references.

Reproducible from the authenticated Windows scratch of the [stock exporter](../river-rake-certificate-20261122/README.md#reproduce) and the tracked donor certificates:

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python -B \
  experiments/p1-improve-2026-11/rake-transfer-20261122/measure.py \
  runs/p1-river-rake-certificate-win runs/new-transfer runs/new-transfer.json
```

The one successful loose transfer motivates a narrower question: for this fixed donor, can original-game gains be bounded for an entire interval of cap settings, rather than assuming the nearest saved policy suffices?

## An interval certificate for the one promising donor

The [separately prespecified follow-on](interval-protocol.md) held the 299-chip donor fixed. **Every integer cap from 300 through 400 chips** on this board and tree is below **0.1% gross pot** in original-game half NashConv for this policy. The largest sufficient bound was **0.092213%**, including a 2e−8 BB per-seat numerical margin. No cap in that interval was certified at 0.001% by this bound; that does not prove failure at every interior cap.

Why four endpoint BR evaluations suffice: all matched-pot uncapped rake amounts in the target tree were 300, 600, 1050 or 1900 chips. There is no interior breakpoint in `min(cap, uncapped_rake)`. On each **parity** of integer caps, even an odd-chip split pays each hand an affine amount. With policy and opponent frozen, the value of every particular unilateral deviation minus policy EV is affine in cap. Its maximum over all original deviations is therefore bounded above by the linear interpolation of that seat's endpoint gains. This is not interpolation of equilibrium strategies or an assertion that the maximizing action cannot change.

| Original cap | OOP BR gain (BB) | IP BR gain (BB) | Half NashConv (% gross pot) |
|---:|---:|---:|---:|
| 300 / 400, even endpoints | 0.00010008 / 0.00658020 | 0.00006042 / 0.00448527 | 0.0013375 / 0.0922123 |
| 301 / 399, odd endpoints | 0.00016061 / 0.00651531 | 0.00009574 / 0.00442480 | 0.0021363 / 0.0911676 |
| 317 / 378, independent interior checks | 0.00119417 / 0.00515258 | 0.00080117 / 0.00349061 | 0.0166278 / 0.0720266 |

Both interior stock exports matched integer interpolation in **every terminal utility cell of both seats**, and both full BR gains stayed inside their bounds. Six fresh stock exports and six iteration-zero replays, each checked against independent settlement and f64 traversal. From before launching the Python worker through exit and reading its complete evidence: **0.794 s**; worker peak working set **42.57 MiB**, excluding native children. Donor acquisition was historical, not free; see [previous acquisition measurements](../river-rake-support-20261122/README.md#cost-boundaries). The profile and the proof do not transfer across a change of board, ranges, menu, rake trigger or unexamined settlement breakpoint.

The tabulated guarantees use the f64 behavior supplied to stock. Its six independently extracted **f32 readback** profiles also had one common row hash (`a3f5c9087fab4637f11c16633bccec45d2cc98784213fc231e318c5bf3ef6de3`). Applying the same endpoint argument to those fixed readback rows gives the same rounded worst bound, 0.092213%: their maximum endpoint sum of gains was `0.006580204867 + 0.004485268086` BB at cap 400, before adding the margin. Do not conflate a native f32 BR calculation with an independent f64 BR on f32 probabilities.

[All 101 bounds and six native checks](interval-windows.json). Reproduce with `python -B interval.py FROZEN_STOCK_DIR NEW_SCRATCH NEW_RESULT_JSON` using absolute paths to the frozen input and new outputs. A useful next test is not more caps inside this interval: cross a real withholding breakpoint on a distinct weighted board, splitting the proof at actual thresholds, and charge a fresh donor solve before comparing to multiple independent answers.
