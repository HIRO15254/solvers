# Exact cap curve for a supplied policy

**Local gate passed on one original river.** This was a new request for all six actual per-seat values, not the previous question whether a threshold was met. The board, two weighted ranges, chip units, complete supplied cap-330 repaired policy and action tree stayed fixed. Only the cap changed. Both arms returned the full strategy plus OOP/IP EVs, unrestricted BRs, signed gains in BB and a 0.05% pot flag at every integer cap 300–400. Of 101 requests, 84 met the policy threshold.

| Windows, 101 requests | Evaluate all | Reuse matching responses |
|---|---:|---:|
| Distinct caps evaluated | 101 | 33 |
| Median wall to answer, including process exit | 369.98 ms | 325.29 ms |
| Maximum measured process peak | 35.57 MiB | 35.62 MiB |

Three alternating pairs after one warmup, no cold-cache or acceptance-machine claim. Median paired wall ratio 0.874, max peak ratio 1.001. Start before Python process creation; stop after source authentication, original settlement preparation, all evaluations and splits, serializing the same logical answers, closing, reading, structured comparison and process exit. Frozen donor generation and external reference audit are not paid in either arm. [Protocol](protocol.md) · [driver](spans.py) · [all timings, spans and independent full-tree scores](results-windows.json).

At fixed parity away from a withholding kink, every legal history's terminal utilities are affine in the cap. A feasible pure response optimal at both endpoints beats every alternative at both endpoints; these differences are affine, so it remains optimal everywhere in between. Both seats must match per action node and per actual hand; equal endpoint BR *values* alone do not suffice. If a tie selects different actions, the conservative rule splits. A direct native or analytic expectation for another cap is not being passed off as an equilibrium solve. There were 13 nontrivial matching spans and 68 interpolated caps. Against fresh f64 full responses on all 101 authenticated stock-export games, all decisions agreed; the largest error in the six values was 1.34e−15 BB. Interpolation here is exact in real arithmetic, not necessarily bit-identical to f64 re-evaluation.

Reproduce on Windows with the [donor and cap-by-cap stock exports](../joint-domain-20261122/README.md), Python/NumPy/psutil and a fresh scratch directory:

```sh
p=experiments/p1-improve-2026-11/cap-response-spans-20261122
python -B "$p/spans.py" runs/p1-wave6-joint runs/new-spans runs/new-spans/result.json
```

**Holdout before implementation:** [double-paired river](../paired-cap-cost-20261122/README.md), supplied authenticated cap-750 donor, real 75% bet-call withholding breakpoint. Return both seats' exact six values over caps 700–800, split at 750 and by parity, no BR-guided choice of fixture. Include a single cap as a separate control, fixed wall ≤0.90 and peak ≤1.10 gates, same full answer readback, target-specific stock audits. If no interior response changes, report that rather than claiming measured fallback savings. Neither a paid rebuild of the donor nor a fresh solve may be silently substituted for a supplied-policy request.
