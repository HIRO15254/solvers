# One free seat against the latest DCFR opponent

**Two of four cases meet half of the latest original-game gain sum and pass unlocked stock replay.** Free IP at 330 chips and free OOP at 1,500 chips qualify. At 330 chips free OOP is excluded; at 1,500 chips free IP is excluded. Each result fixes the other seat at its own latest DCFR policy. This does not exclude any domain in which both seats may change.

All quantities in the table are the **sum of both unrestricted unilateral gains**, in BB. Lower and upper endpoints round outward to `1e-15 BB`; the middle column is half of the exact latest sum, rounded to nearest for display. Each decision uses the retained fractions, not the decimal display or HiGHS objective.

| Rake cap | Free seat | Lower (BB) | Half latest (BB) | Decoded upper (BB) | Decision |
|---:|---|---:|---:|---:|---:|
| 330 chips | OOP | 0.000062882685768 | 0.000052313244653 | 0.000062882777463 | Excluded |
| 330 chips | IP | 0.000041708233943 | 0.000052313244653 | 0.000041708245793 | Qualifies |
| 1,500 chips | OOP | 0.000042985623663 | 0.000049231599800 | 0.000042985623771 | Qualifies |
| 1,500 chips | IP | 0.000054514862940 | 0.000049231599800 | 0.000054517389870 | Excluded |

The exact exclusion margins are approximately `1.057e-5` and `5.283e-6 BB`. The qualifying decoded policies clear the gate by `1.060e-5` and `6.246e-6 BB`. All intervals have positive width (from `1.066e-13` to `2.527e-9 BB`); this is not a claim of exact LP optimality. The [checkpoint hull](../hand-hull-lp-20261122/README.md) excluded all four within mixtures of two policies. The [previous full-domain screen](../unrestricted-seat-20261122/README.md) reused those hull witnesses; all four planes became negative. The new inequalities come from new feasible responses fitted to the unrestricted domains, not from extending any of those old exclusions.

## Construction and certificates

The run used the archived [stock exports and captures](../continuous-hull-20261122/inputs/) with 21 OOP hands, 24 IP hands and 27 public nodes, no public chance. The fixed seat was taken verbatim from iteration 1,870 (330 chips) or 990 (1,500 chips). `Original` independently checks both original terminal chip tables against blocker masks, card ranks, contributions, capped 5% rake, refunds and odd-chip settlement. Across compatible leaves the combined payouts after adding the fixed offsets were 5,670–5,700 and 4,500–5,700 chips respectively; neither case used a constant-total or a difference proxy. The exact evaluator uses independently computed compatible root mass, promoted stock weights as binary rationals, integer payoff tables, and the chip-to-BB scale.

For a free realization plan $x$, fixed policy $f$, and freely optimizing opponent response $z$, write the objective (constant seat offsets cancel) as

$$
G(x)=\operatorname{BR}_{\mathrm{free}}(f)
+\max_z U_{\mathrm{opp}}(x,z)
-U_{\mathrm{free}}(x,f)-U_{\mathrm{opp}}(x,f).
$$

- **LP.** One nonnegative $x$ per free-seat hand and own action sequence. At every free-seat infoset, child masses sum to the most recent own-action mass (one when there is no own predecessor). Opponent actions do not multiply, partition or otherwise change this sequence. This is the full feasible realization domain by perfect recall: dividing every positive parent's child masses by its parent recovers behavior, with arbitrary legal behavior at zero own reach. The opponent epigraph has one unrestricted value per public node and own hand. At leaves it dominates the linear contraction of that seat's own utility with $x$ and the free-seat input weights. At the opponent's own action nodes it dominates **each** legal child; at a free-seat action node it dominates their **sum**, since free reach is already carried in the leaf coefficients. The objective contracts the root epigraph with opposing weights and subtracts the exact game's fixed-policy EV-sum coefficients (assembled numerically). The constant free-seat BR is added only on scoring. One HiGHS dual-simplex solve per case; no separation iterations, strategy masks or probability pruning.
- **Lower.** Read the nonnegative parts of the opposing action multipliers as sibling weights, normalize each nonzero column in rational arithmetic, and use that hand's latest behavior for a zero column. This gives a legal opponent response $z_0$ regardless of solver feasibility or the size of clipped masses; every hand sees only its own information. Substitute $U_{\mathrm{opp}}(x,z_0)$ for the maximum in $G$. Minimize this new affine plane over **all** free-seat flows by exact bottom-up arithmetic: sum at opponent nodes, take a minimum per free-seat hand at free-seat nodes. Evaluate the recovered pure minimizing plan separately with forward leaf reaches and require exact equality. The resulting number (or zero if higher) is a lower bound. At the decoded candidate, the same plane is checked to lie between its attained minimum and the two-BR gain sum.
- **Upper.** Convert the nonnegative primal sibling masses to exact local probabilities, propagate a unit own parent with exact conservation, then write complete stock-compatible behavior. At zero sibling mass, fall back to the free seat's latest behavior. The opposite-seat raw rows are copied unchanged. Read the file back, exactly normalize its binary-float columns and reconstruct exact feasible flows again. Independently compute both original policy EVs and unrestricted BRs on those flows, then subtract the EV from each BR (without clipping the reported gains). This exact decoded sum is the upper bound. The largest pre-write to readback realization change was `2.34e-17`; the separate f64 original-game tree evaluator agreed on EV, BR and gain within `4.99e-16 BB`. Both rational bounds and their comparisons are reproducible from the candidate/witness, not contingent on floating-point residual tolerances.

## Original stock replay

The two qualifiers were injected into the authenticated archived stock binary at **iteration zero**, with no profile lock or CFR. Each replay checked compatibility identity and raw-cell count, retained full f32 readback, and independently rescored its readback policy in exact arithmetic. Both the native signed sums and the exact readback sums stay below the exact half-latest targets. The fixed seat is exact in the LP candidate; a stock f32 readback is a separate profile and is not used as the exact optimum upper bound.

| Qualifier | Exact decoded OOP / IP signed gains (BB) | Stock OOP / IP signed gains (BB) | Exact f32-readback gain sum (BB) |
|---|---|---|---:|
| 330 / IP | 0.000009436746566 / 0.000032271499227 | 0.000009435792529 / 0.000032281112573 | 0.000041716344542 |
| 1,500 / OOP | 0.000039240671509 / 0.000003744952261 | 0.000039217058151 / 0.000003749067120 | 0.000043005712882 |

The [result ledger](evidence/results-windows.json) retains both EVs, BRs and signed gains for latest/latest, the pre-write proposal, the decoded policy, and (if qualified) native and exact stock readbacks, with exact fractions wherever earned. Maximum stock probability drift was `2.981e-8`; the largest native-versus-exact readback EV/BR/gain difference was `3.855e-8 BB`.

## Measured cost

One serial observation per row on Windows, pinned to logical CPU 4, single-thread numerical libraries and stock. Wall covers fresh Python process launch, archived-input verification, LP assembly and solve, writes and readback, full exact and f64 checks, stock replay when qualified, Python exit and receipt read. The stock game and donor were **supplied**, not acquired during these clocks. Subprocess peaks are separate OS lifetime working-set high-water counters, not summed process-tree peaks. Full four-case serial wall through copying the artifacts was `4.708 s`.

| Case | Realization / epigraph variables | Conservation / Bellman rows | LP solve (ms) | Full answer (s) | Python peak (bytes) | Stock replay wall (ms) / peak (bytes) |
|---|---:|---:|---:|---:|---:|---:|
| 330 / OOP | 273 / 648 | 105 / 840 | 22.52 | 1.119 | 82,780,160 | — |
| 330 / IP | 312 / 567 | 120 / 735 | 23.87 | 1.222 | 83,296,256 | 21.65 / 7,327,744 |
| 1,500 / OOP | 273 / 648 | 105 / 840 | 20.87 | 1.197 | 84,262,912 | 17.37 / 7,315,456 |
| 1,500 / IP | 312 / 567 | 120 / 735 | 22.33 | 1.073 | 82,841,600 | — |

No speed acceptance follows from these supplied-donor clocks. The [fresh-input comparison](../free-flow-cost-20261122/README.md) charges export, acquisition, fit, stock replay and complete answer readback against ordinary DCFR at the qualifying policies' stock quality.

## Reproduce and verify

[Protocol](protocol.md) · [Driver](flow.py) · [ledger with hashes and all metrics](evidence/results-windows.json) · retained candidate and witness files: [330/OOP](evidence/near-cap-0/), [330/IP](evidence/near-cap-1/), [1,500/OOP](evidence/strong-0/), [1,500/IP](evidence/strong-1/).

From the repository root, with Python 3.13, NumPy, SciPy/HiGHS and psutil on Windows. The measured driver uses the same authenticated [stock bridge and configuration archive](../river-rake-certificate-20261122/README.md#reproduce) for conditional replay. Both output directories must be new. The stop sentinel was absent when launched and is checked before the driver and child launches, before the solver and replay, and while paying for the children.

```sh
b=experiments/p1-improve-2026-11
p=$b/free-flow-20261122
python -B "$p/flow.py" bench runs/NEW-WAVE9 runs/NEW-WAVE9-evidence
python -B "$p/flow.py" verify near-cap 1 "$b/continuous-hull-20261122/inputs/near-cap" "$p/evidence/near-cap-1"
```

`verify` uses no LP and no native binary; it reconstructs both exact endpoints and, where present, independently evaluates the retained stock replay. Repeat with `near-cap 0`, `strong 0` and `strong 1` and matching directories. For a fresh fit with separately acquired inputs, `python -B "$p/flow.py" fit CASE SEAT INPUT_DIR NEW_OUTPUT_DIR` expects `stock-export.json` containing only the game and `acquire.stdout.json` containing the full native CFR response. It authenticates fitted inputs against the frozen trajectory and writes `NEW_OUTPUT_DIR/candidate.json` and `witness.json` with the complete certified reply on stdout. Replay can be measured separately by running archived stock `score CONFIG NEW_OUTPUT_DIR/candidate.json`.
