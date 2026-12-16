# Enlarging the admissible strategies invalidates the previous exclusion

**Unresolved for all four seat/cap cases.** A feasible opponent response certifying a good lower bound on a two-checkpoint hull need not be strong against an arbitrary strategy for the free seat. Here its exact lower plane becomes negative on the enlarged domain. The nonnegative bound on the sum of original gains is consequently only zero. This neither disproves the previously checked exclusion *on the hull* nor rules out a useful strategy elsewhere.

| Cap (chips) | Free seat | Single response lower plane, BB | Both unrestricted gains at the plane minimizer (OOP / IP, BB) | Previous feasible upper, BB | Half-latest target, BB |
|---:|---|---:|---:|---:|---:|
| 330 | OOP | −0.243762 | 0.000489 / 5.740577 | 0.000094553 | 0.000052313 |
| 330 | IP | −0.098774 | 4.072756 / 0.005799 | 0.000068056 | 0.000052313 |
| 1,500 | OOP | −4.127208 | 0.146662 / 5.257983 | 0.000066277 | 0.000049232 |
| 1,500 | IP | −0.066939 | 3.125005 / 0.064206 | 0.000091817 | 0.000049232 |

[Predeclared screen](protocol.md) · [executable](screen.py) · [six original metrics, identities, wall and peak by case](results-windows.json). Used the original integer chip matrices under actual rake and binary-rational normalized inputs. The free seat's choice sees its own hand, not the opponent's hidden hand. Independently rescored the minimizing profile from the written file; it is a minimizer of a **single witness plane**, not a solution of the minimax problem. Paid process launch through policy write, decode, both unrestricted BRs and exit: 1.006–1.026 s, peak working set 71.7–71.9 MiB (one observation per case). The donor and witness are supplied. No training, stock roundtrip or same-wall acceptance claim.

Next discriminating test: one unrestricted realization-flow LP per free seat/cap. Opponent fixed at latest. Minimize `BR_free(fixed) + BR_fixed(candidate) − EV_sum(candidate,fixed)` over nonnegative flows with exact own public-history conservation. From dual opposing action masses form a feasible response and compute the exact unrestricted lower via the recursion used here; use an independently rescored feasible decoded policy for the upper. Exclude only when lower exceeds half latest. If upper qualifies, replay both original stock BRs and compare from fresh input, charging acquisition, solve, optimization and complete output against ordinary DCFR at the same original quality on the same machine. If bounds straddle target, retain uncertainty. No acceptance launch on an uncertified or unpaid result.

Run from the root with Python 3.13, NumPy, SciPy and psutil on Windows, using the retained Git inputs and a fresh directory:

```sh
p=experiments/p1-improve-2026-11/unrestricted-seat-20261122
python -B "$p/screen.py" runs/new-unrestricted runs/new-unrestricted/result.json
```
