# Fixed-support certificates for actual raked river games

A bounded certificate-finding trial for the **original** game, not a zero-sum reformulation. See the [preregistered support schedule and acceptance checks](protocol.md). The [previous trial](../river-rake-certificate-20261122/README.md) found an exactly solved difference proxy whose original half NashConv reached 1.03276% of gross pot. Here the proxy is only a source of support guesses, alongside two saved native DCFR averages.

## Method

For OOP/IP realization plans $x,y$ with $Ex=e,Fy=f$, the **two** objectives are $x^TAy$ and $x^TBy$ plus the respective constant stock EV offsets. Both sparse matrices use the same OOP sequence rows and IP sequence columns. For each terminal, multiply its own integer chip utilities by $(w_0w_1)/(\mathrm{stock\ compatible\ mass}\cdot\mathrm{chips/BB})$ on compatible pairs; blocked pairs contribute zero. There is no further public chance in these river-start games. The reused assembler places each payoff at the last own sequences of both hands. The reused `Original` evaluator verifies the terminal utilities against separate integer cash settlement, then computes each seat's f64 EV and full BR by independent public tree traversal.

With $y$ fixed, the OOP best-response LP has dual $\min e^T u$ s.t. $E^T u\ge Ay$, with free $u$; IP has the symmetric dual using $B^Tx$. If $x$ is zero outside $S$, making $E^T u-Ay$ vanish everywhere in $S$ gives $x^T(E^T u-Ay)=0$. This is the zero primal-dual gap for OOP, and the analogous condition certifies IP. On fixed allowed sets $S,T$, the remaining constraints therefore split into two feasibility LPs over $(y,u)$ and $(x,v)$; all original inequalities remain present, including those for disallowed deviations. Allowed weights may be zero. Conversely a Nash equilibrium satisfies the tests when guessed sets are its precise positive supports; overly broad or narrow guesses may be infeasible. A failed guess establishes nothing about whether the game has an equilibrium. Off-path zero-own-reach columns use uniform behavior without dividing by zero, and the decoded realization is checked again before replay.

Primary reference: Bernhard von Stengel, Antoon van den Elzen, and Dolf Talman, [*Computing Normal Form Perfect Equilibria for Extensive Two-Person Games*](https://doi.org/10.1111/1468-0262.00300), *Econometrica* (2002). Their sequence-form equilibrium path algorithm is **not** this fixed-support trial; this work does not trace a path, prove convergence, or claim a refinement beyond Nash.

## Reproduce on the local Windows capture

Python 3.12+ with NumPy and SciPy/HiGHS. Use the previous Windows `--scratch` location, `runs/p1-river-rake-certificate-win`, referenced by the [frozen preceding manifest](../river-rake-certificate-20261122/results-windows.json), or give a relocated copy via `--frozen`; `--bridge` optionally relocates the *same* prebuilt native executable. The manifest and bridge hashes are pinned. Each source TOML, exported game/payoffs, and seed policy must match the frozen evidence. No Rust build, new export, cloud, or retraining is performed. Window affinity uses the prior one-CPU control; `--cpu N` chooses an allowed logical CPU explicitly.

```sh
E=experiments/p1-improve-2026-11/river-rake-support-20261122
R=runs/p1-rake-support-20261122
mkdir -p "$R"
python -B "$E/trial.py" --scratch "$R/reproduction" \
  --results "$R/results.json" --certificates "$R/certificates.json"
```

All three output paths must be new. The results file records both LP outcomes, every mask and seed/threshold alias, residuals and native readback scores for certificates, prior acquisition costs, and current incremental phase measurements. The certificates file retains the first passing allowed support, both primal plans and dual potentials, decoded policy and native compatibility hash per game. Other accepted game-hash-bound policies are in the ignored run directories under names recorded in the results. Do not count the shared DCFR run to the tight endpoint twice; its training/check counters are cumulative. Previously measured seed acquisition and current support trial costs are distinct observations, not an original-workload speed comparison.

## Observed Windows results

[All 95 attempted supports](results-windows.json) and [five replayable first certificates](certificates-windows.json). All 190 LP calls returned feasibility or infeasibility; none timed out or yielded a feasible witness that subsequently failed a check. `Proxy*` below is the frozen constant-game saddle, previously verified also to solve its difference proxy. The threshold is a fraction of *conditional action probability*, not a DCFR stop target.

| Game | Certified / infeasible supports | First passing candidate (ordinal, seed, threshold) | Original OOP / IP EV of first certificate (BB) |
|---|---:|---|---:|
| Prior flush | 5 / 12 | 1, Proxy*, `0` | 2.189621952 / 2.810378048 |
| Saturated cap | 2 / 16 | 1, Proxy*, `0` | 3.254929345 / 2.446070655 |
| Near cap | 0 / 19 | None | — |
| Strong rake | 3 / 17 | 17, DCFR 0.001%, `.005` | 3.170170254 / 2.365611827 |
| Showdown-only cap | 2 / 13 | 1, proxy, `0` | 3.313206900 / 2.481798544 |
| Thin call | 1 / 5 | 6, DCFR 0.1%, `.005` | 0 / 5.700000000 |

On showdown-only rake, the saved proxy **policy** had 0.56605% original half NashConv, but its support at threshold zero admitted a different, original-game equilibrium. On thin call, no proxy-derived support passed; both DCFR endpoints generated the one passing support. Near cap exhausted all guesses, including both native seeds; **no equilibrium certificate was obtained**, not evidence of nonexistence.

Across the 13 accepted candidates, maximum absolute independent f64 BR gain was `8.89e-16 BB`; the largest native/f64 EV, BR or gain difference (saved and stock readback comparisons) was `1.28e-7 BB`. The native replays did not advance past iteration zero. Both full originals were checked, including allowed sequences that ended up with zero weight (e.g. 47 OOP and 49 IP on the first strong-rake witness). The synthetic game's full support returned uniform/uniform; the pure lower-left proxy saddle had zero proxy gains but original gains `[2, 0]`, and its OOP/IP feasibility statuses were `infeasible / feasible`. Dropping the unsupported OOP deviation would incorrectly admit that profile.

### Cost boundaries

Windows, pinned logical CPU 15, all numeric thread counts 1. Milliseconds. Proxy/control acquisition spans the **previous** cold worker startup, stock export, one seed LP and validation/replay. DCFR inner numbers are cumulative training plus native checks to each target in the **same previous process**; `full` adds process/game/arena overhead to the tight endpoint. Current costs reuse the frozen inputs and include checking the export, assembling both matrices, generating/deduplicating the entire schedule, and all attempted LPs and successful replays (or stopping the timing counter at the first certificate while still running the full schedule).

| Game | Historical proxy/control cold | Historical DCFR inner 0.1% / 0.001% (full tight process) | Incremental first certificate / full panel (all LP calls) |
|---|---:|---:|---:|
| Prior flush | 804.5 | 0.77 / 12.59 (29.00) | 90.7 / 606.8 (397.0) |
| Saturated cap | 704.7 | 1.23 / 14.06 (31.17) | 81.8 / 505.1 (380.5) |
| Near cap | 701.6 | 1.22 / 12.79 (29.28) | — / 460.9 (391.3) |
| Strong rake | 686.5 | 1.35 / 6.64 (23.31) | 427.8 / 553.9 (397.1) |
| Showdown-only cap | 697.8 | 1.62 / 9.40 (25.52) | 80.1 / 457.3 (336.2) |
| Thin call | 663.9 | 0.11 / 0.15 (15.49) | 66.2 / 66.4 (27.1) |

The strong-rake hit followed 16 failed support attempts and depended on the tight endpoint (990 iterations); the thin-call hit followed five failed attempts and used the loose endpoint (20 iterations). Acquisition is not assumed free, and the cumulative cold and warm boundaries are not matched to any independently trained solver to the same certificate tolerance. No speedup or broader raked-game result is established. Scratch exports and the existing native executable are Windows-only local inputs authenticated by the [preceding manifest](../river-rake-certificate-20261122/results-windows.json); results, witness vectors, behavioral policies and content hashes are retained here.
