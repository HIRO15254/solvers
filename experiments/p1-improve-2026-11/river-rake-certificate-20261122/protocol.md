# Prespecified river rake controls

Fixed before collecting outcomes. This is a local numerical experiment, not a product or performance-gate change.

| Case | Stock board/menu and ranges | Rate / cap / condition | Expected total class |
|---|---|---|---|
| `prior-flush` | Prior 23×25 weighted flush control; 40%, 100%, all-in raises | No rake | Constant |
| `capped` | Prior 21×24 asymmetric paired board, collisions, 50%, 125%, all-in raises | 5% / 299 chips / flop dealt | Constant; positive rake including folds; odd net on ties |
| `near-cap` | Same asymmetric game | 5% / 330 chips / flop dealt | Varying across 30-chip band |
| `strong` | Same asymmetric game | 5% / 1,500 chips / flop dealt | Strongly varying across 1.2 BB; bets, folds, calls |
| `showdown-cap` | Same asymmetric game | 5% / 299 chips / showdown only | Varying, despite every showdown reaching cap |
| `thin-call` | Double-paired river, short stack, 2×4 weighted exact combos; only half-pot all-in and check/call/fold | 5% / 1 BB / flop dealt | Varying; constructed to expose proxy error at realistic rake |

Near-cap span is 330−300 = **30 chips**. Both range fixtures from earlier experiments and the diagnostic use 1,000 chips per BB. `thin-call`: OOP wins against IP's air and loses to its value. Air is 0.5/1.95 of IP mass. On the river facing 3 BB into 6 BB, the call threshold is 3/11.4 in actual chips, versus (3−0.3/2)/11.4 in the zero-sum proxy. This is a prespecified stress fixture, not a frequency estimate or an equilibrium prediction for any population.

- Baseline stock source `4d15a79a628056db579bec0f926b005070a9b4da`. Per original game: two basis utilities, stock compact unmerged support, integer chip recovery, separate cash-settlement check, then classification. Caps: 128 public nodes, 500,000 raw **scalar** cells (both seats and blocked cells counted), one solver thread, 512 MiB stock input budget, 30 s HiGHS, 120 s per case subprocess, 40,000 DCFR iterations, stock check every 10 iterations. Linux pins one CPU and limits address space to 1 GiB per process.
- Constant total: one sequence-form LP, take the opposing plan from its dual and cross-check. Varying total: one separate `difference_proxy` LP, validate on the undeformed game; must reject `require_constant`, even if this particular candidate happens to have small original gains. No variable-total P0 interval. Uniform policy on the asymmetric strong case must fail the 0.1% gross-pot quality target, independently and in stock. The diagnostic must show a proxy candidate above 0.1% on the original game, or the counterexample is not established.
- Replay saved policy in fresh stock `F32Storage` at iteration zero. Native full-tree EV and BR for **each seat**, checked against an independent f64 traversal on the recovered matrices and f64 scoring of the actual stock-read policy. Agreement tolerance 5e−6 BB (native f32 arithmetic); LP and independent saddle tolerance 2e−8 BB; no acceptance call at the f32 floor. DCFR stops at stock half NashConv targets 0.1% and 0.001% gross root pot or the fixed iteration cap; also score the saved endpoints in both verifiers. Targets are diagnostics, not general-sum DCFR convergence guarantees.
- Cold = fresh Python process, imports, fresh stock export, LP, f64 original-game scoring and fresh native replay; excludes build and separate DCFR. Warm = same process and resident decoded export, after cold; recompute the formulation, LP and checks, and use another fresh native replay. One cold/warm pair per case; no OS cache flush, no timing threshold or speed claim.
