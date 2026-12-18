# One-seat private-hand checkpoint hull under actual rake

[Wave 7 protocol, item 1](../continuous-hull-20261122/protocol.md) · [Wave 6 checkpoints and hand screen](../raked-cross-time-20261122/README.md) · [measurements and exact certificates](results-windows.json) · [independent artifact audit](audit-windows.json)

**Rejected in all four one-seat cases.** Each exact lower bound exceeds half the latest/latest sum of gains. The nearest case (330, IP mixes) is still above 65.04% of latest; it cannot attain the required 50%. The protocol's same-wall ordinary DCFR comparison was not triggered. This says nothing about mixing both seats' private hands simultaneously, different checkpoints, larger trees, or speed acceptance.

All bounds and thresholds below are **sum of the two unrestricted unilateral gains**, in BB (not half-NashConv). Bounds in the table are rounded outward; the ledger retains exact fractions and the actual signed stock scores.

| Rake cap (chips) | Seat free to mix | Checked lower | Feasible upper | Half latest | Native OOP / IP gains (BB) |
|---:|:---|---:|---:|---:|---:|
| 330 | OOP | 0.000094552589332 | 0.000094552589568 | 0.000052313244653 | 0.000056553818 / 0.000038016282 |
| 330 | IP | 0.000068055735563 | 0.000068055736169 | 0.000052313244653 | 0.000013934144 / 0.000054236387 |
| 1,500 | OOP | 0.000066276929833 | 0.000066276929845 | 0.000049231599800 | 0.000041589310 / 0.000024595562 |
| 1,500 | IP | 0.000091816894107 | 0.000091816894801 | 0.000049231599800 | 0.000033590643 / 0.000058246700 |

Largest certified interval width: `6.94e-13 BB`. Smallest certified margin above the gate: `1.57e-5 BB`. Each paid trial freshly exported the full stock game, independently checked its integer rake settlement and both utility matrices, and reacquired both identical DCFR checkpoints (160/1,870 iterations for cap 330; 180/990 for cap 1,500). Supports were 21 OOP / 24 IP hands, 27 public nodes, full original trees, blockers and actual variable-total utilities. Complete candidate policies were written, read back, and installed into a fresh unlocked stock F32 arena at iteration zero. Both original utility EVs, unrestricted BRs and signed gains were compared on the saved profile and on the stock readback. Largest stock vs readback difference over these endpoints and gains: `7.24e-8 BB`.

The retained-artifact audit reproduced all four certificates and decoded policies without HiGHS. An independent direct-tree audit agreed with the exact lower, upper and latest to within `3.57e-16 BB` and verified both seats' native readback metrics.

## LP and certificates

Let the mixed seat be `h`, the fixed seat `o`, `x` the vector of per-hand early fractions, and `y` the latest policy of `o`. Every own sequence of a given hand uses the same `x` in `[0,1]`: its realization is `x·early + (1−x)·latest`. Fixed `y` makes `BR_h(y)` constant; the expected total utility is affine in `x`. Thus the objective is `BR_h(y) + BR_o(x) − (EV_h(x,y) + EV_o(x,y))`. Additive payoff offsets cancel. `BR_o(x)` is represented by a free value per public node and opposing hand: a terminal's affine counterfactual value is a lower constraint, a mixed-seat node sums child values (own reach is already in terminal values), and a fixed-seat node has a lower constraint for every legal action. Minimize the chance-weighted root values minus affine total EV. Geometry (variables / rows / nonzeros) is `669 / 840 / 9,760` for OOP mixes and `591 / 735 / 9,577` for IP mixes, same at both caps.

The HiGHS fit proposes a box point and a response; status and objective are **not** certificates. Check the numerical Bellman flow and sign, then negate SciPy's `≤` RHS sensitivities to obtain action masses. Normalize nonnegative action masses at every opposing original infoset; if exactly zero, use latest there. With exact rational normalization this is a feasible behavioral response, equivalently a distribution over pure response planes. Evaluate its exact affine objective and minimize that plane by choosing the lower early/latest contribution independently for each hand. This remains a global lower bound regardless of the numerical fit's quality. Use exact binary input weights, exact normalization of checkpoint columns, compatible root chance mass, and raw integer chip utilities. For the upper, clip the proposed fractions to the box, recompute genuinely unrestricted BRs via the full original tree, and decode by dividing each child own mass by its parent (use latest at zero own reach). Exact own flow is checked before and after decoding. Independent tree evaluation and native replay check both decoded policies, not the epigraph or the fixed dual witness.

## Paid Windows wall and working sets

One fresh Python process per mixed-seat row, all serial on logical CPU 4, with one BLAS/HiGHS/Rayon worker and a 1 GiB Windows Job Object committed-memory cap. One sample per row. Export/acquire includes native launches, disk receipts and authentication of the freshly acquired trajectory. Paid wall starts before the worker launches and ends after exit and receipt read; it includes numeric imports, frozen input authentication, fresh export/DCFR, construction, certificate arithmetic, disk delivery and stock replay. It excludes producing the prior archived executable; the separate retained-artifact audits are not answer delivery. Peak working sets are separate OS lifetime counters, **not** simultaneous process-tree peaks.

| Cap / mix seat | Fresh export + acquisition (ms) | Checked payoff geometry / LP build+fit (ms) | Exact certificate + decode / native delivery (ms) | Paid wall (ms) | Python / max native peak (MiB) |
|:---|---:|---:|---:|---:|---:|
| 330 / OOP | 77.34 | 205.74 / 117.68 | 87.99 / 37.49 | 1,487.01 | 80.70 / 7.52 |
| 330 / IP | 69.92 | 186.48 / 98.44 | 79.35 / 34.42 | 1,317.73 | 80.88 / 7.52 |
| 1,500 / OOP | 59.27 | 184.20 / 101.34 | 81.26 / 35.32 | 1,297.01 | 80.81 / 7.52 |
| 1,500 / IP | 65.16 | 187.21 / 99.73 | 74.95 / 35.22 | 1,436.21 | 80.86 / 7.52 |

## Local reproduction

Use the authenticated Windows archive, stock export/config and binary from the [river rake campaign](../river-rake-certificate-20261122/README.md#reproduce), and the [Wave 6 captures](../raked-cross-time-20261122/README.md) in `runs/p1-wave6-raked-mixtures`. A new Wave 6 capture may differ in raw clocks but must match the frozen policy/metric/iteration identities. Measured with Python 3.13.7, NumPy 2.3.2, SciPy 1.18.0 and psutil. Run from the repository root; use a nonexistent Wave 7 directory. Do not proceed if `runs/p1-continuation/stop` exists.

```sh
b=experiments/p1-improve-2026-11/hand-hull-lp-20261122
capture=runs/p1-wave6-raked-mixtures
s=runs/p1-wave7-lp-repro
python -B "$b/measure.py" "$capture" "$s" "$s/results.json"
python -B "$b/measure.py" "$capture" "$s" "$s/results.json" --recheck
python -B "$b/audit.py" "$capture" "$s" "$s/results.json" "$s/audit.json"
```

Measured scratch is retained locally at `runs/p1-wave7-lp/{near-cap,strong}/{0,1}/`; each row includes the complete delivered `candidate.json`, full stock readback, fresh acquisition and export, stderr and worker receipts. The Git-backed measurement ledger records byte hashes for the local artifacts and retains hand fractions, response masses and exact bounds. `--recheck` reconstructs the rational certificate and complete candidate from those saved witnesses without solving. `audit.py` independently reconstructs the feasible response using direct f64 tree recursion and checks the lower/upper, fixed seat, content hashes and full native metrics on the retained candidate and replay. No optimal-policy uniqueness or cross-version basis/hash stability is assumed.
