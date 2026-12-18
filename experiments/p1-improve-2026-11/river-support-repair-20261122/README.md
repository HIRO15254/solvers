# Original-game river support repair — local gate 1

The 330-chip near-cap game certified after **one IP sequence drop**. The strong-rake control and unseen 915-chip cap certified from their initial supports, without repair. All three witnesses passed a separate replay run; this is certificate finding on one fixed river family, not a faster solver or an acceptance benchmark.

## What changed the near-cap result

The [frozen rule](protocol.md) starts at the fixed native tight-endpoint seed with conditional threshold `0.005`. The initial near-cap support was one of the [19 previously attempted masks](../river-rake-support-20261122/results-windows.json). The exact split LPs returned feasible for the OOP responder and infeasible for IP. IP phase I had a single eligible row at `5.145711481e-5 BB` signed slack. It dropped sequence 246, BTN `8c6d` **fold** versus the 7,500-chip river bet (stock public node 3); call and raise were still allowed, so the edit removed only that sequence. OOP/IP allowed sequence counts changed from `136 / 148` to `136 / 147`; the resulting joint mask was absent from all 19 previous guesses. Both exact split LPs then passed, with all **274 OOP / 313 IP** original dual-inequality rows retained. The terminal payoff and full BR checks did not prune fold or any other deviation.

| Game (rake cap) | Actual terminal totals, chips | Exact masks checked / applied repairs | Certified OOP / IP EV, BB | Stock iteration-zero OOP / IP BR gains, BB |
|---|---|---:|---:|---:|
| Near cap (330) | 5,670; 5,700 | 2 / 1 | 3.249715809 / 2.440871045 | −9.79e−9 / 1.56e−8 |
| Strong (1,500, positive control) | 4,500; 4,950; 5,400; 5,700 | 1 / 0 | 3.170170254 / 2.365611827 | 6.91e−8 / −3.30e−9 |
| Holdout (915) | 5,085; 5,400; 5,700 | 1 / 0 | 3.185768435 / 2.379849851 | 4.95e−8 / 4.32e−8 |

Maximum absolute independent f64 seat gain: `4.45e-16 BB`. Largest full-flow/duality/complementarity residual across raw and decoded plans: `5.00e-16` (payoffs in BB); largest matrix/dual vs independent traversal EV or BR discrepancy: `8.89e-16 BB`. Maximum stock error across each seat's EV, BR and gain against saved and stock-readback f64: `6.92e-8 BB`; largest restored probability drift: `2.98e-8`. Small negative stock gains are f32 arithmetic differences, within the preregistered tolerance. Independent terminal cash settlement covered both integer payoff matrices, including compatibility, ties and both seats' own objectives.

Negative evidence: the synthetic pure lower-left difference-proxy saddle passed proxy checks but its original Nash gains were `[2, 0]`; the original OOP/IP split statuses were infeasible/feasible. The full mixed support independently passed. Repair from the wrong pure support made seven edits and rejected the eighth proposed edit as a duplicate of an already checked joint support. Its first edit was an add. The separate strict-dominance control certified after two drops, with full BR gains `[0, 0]`. Thus the repair can stop short even on a tiny game with a known equilibrium. Only near-cap exercised repair on the poker panel; strong was a deliberately known positive control, and the 915-chip case shares the same board, ranges and menu. There is no claim about broader holdouts, path-following completeness or iteration-cap coverage.

## Observed native DCFR and cost

Fresh DCFR used the same audited games and native full BR, checked every ten iterations. Both targets hit for every game. Tight endpoints for near-cap and strong had the same policy hashes as the frozen seeds. Holdout tight training was charged once as both the control and the seed.

| Game | Loose stop: iteration / actual half NashConv (% pot) | Tight stop: iteration / actual half NashConv (% pot) | Tight stock OOP / IP gains (BB) | Native process through both stops (ms) |
|---|---:|---:|---:|---:|
| Near cap | 160 / 0.08704155 | 1,870 / 0.000871930 | 5.58e−5 / 4.88e−5 | 46.7 |
| Strong | 180 / 0.09493062 | 990 / 0.000820643 | 4.14e−5 / 5.71e−5 | 23.0 |
| Holdout | 170 / 0.09784557 | 2,280 / 0.000945175 | 7.11e−5 / 4.23e−5 | 31.5 |

| Game | Seed obtain in this worker (ms) | Audit to certificate (ms) | Repair + certificate subset (ms) | Fresh worker to certificate (ms) | Peak working set Python / score child / DCFR child (MiB) |
|---|---:|---:|---:|---:|---:|
| Near cap | 0.98 | 159.2 | 127.5 | 923.1 | 77.79 / 6.97 / 7.10 |
| Strong | 0.93 | 85.0 | 54.9 | 780.0 | 77.46 / 6.95 / 7.08 |
| Holdout | 41.91 | 181.6 | 59.0 | 831.7 | 77.80 / 6.96 / 7.09 |

The two borrowed seeds previously took 29.28/23.31 ms of native process wall respectively, before separate policy replay; current seed read/authentication does not replace that cost. The holdout included a fresh 26.97 ms native export and 41.91 ms seed acquisition (includes its 31.48 ms DCFR child and independent endpoint checks). Fresh worker wall includes imports and provenance validation; audit-to-certificate includes setup and the fresh holdout export/seed, but not the separate DCFR comparison on the reused cases. Repair subset includes exact and optional phase-I LPs, f64 verification, writing the policy and native iteration-zero replay. Native working-set peaks came from the Windows final per-process high-water counters; Python peak covers the case process up through the certificate, not a sum or simultaneous parent/child RSS. One run per case under single-CPU and 1 GiB job caps; these times are not a same-quality speed comparison. The native comparison delivered a less accurate policy sooner on all three games.

## Reproduce and inspect

Use Windows, Python 3.13 with NumPy 2.3.2 and SciPy 1.18.0 for this capture; the [predecessor manifest](../river-rake-certificate-20261122/results-windows.json) locates the authenticated native executable and the two frozen input sets. No Rust build. Use fresh output paths, then replay without any LP solve:

```sh
E=experiments/p1-improve-2026-11/river-support-repair-20261122
R=runs/p1-wave4-support/reproduction
python -B "$E/repair_trial.py" --scratch "$R" --results "$R-results.json" --certificates "$R-certificates.json"
python -B "$E/repair_trial.py" --scratch "$R" --results "$R-results.json" --certificates "$R-certificates.json" --verify-only
```

[Results](results-windows.json) retain all visited masks, exact/phase-I statuses, signed violations, pivots, solver timings, native stop values, source hashes and residuals. [Certificates](certificates-windows.json) retain the support IDs, primal realizations, dual potentials and behavioral rows with game and policy hashes. The measured scratch tree is `runs/p1-wave4-support/windows/`: each case holds `case.json`, `certificate-policy.json` and raw `dcfr`/`score` stdout and stderr; `mid-cap-915/` also holds `stock.toml`, `stock-export.json`, `seed.json` and raw `export` output. Scratch is local only, reproducible, and not the tracked record. The separate `--verify-only` run validated all three certificates and wrote `replay-proof/{results.json,*-policy.json,*.stdout.json,*.stderr}` there. The proof `results.json` SHA-256 is `77923161e1148072825b7cebc5c6d50040ad7ee08453f1e3f8a8261d116ba2ee`.
