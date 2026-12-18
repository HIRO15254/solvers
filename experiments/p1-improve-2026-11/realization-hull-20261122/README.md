# Realization hull of three DCFR checkpoints on a fixed river

Local exploratory experiment, not a production change. [Protocol](protocol.md) was fixed before measurement. The question is whether one seat at a time can improve on its best stored DCFR strategy by mixing whole realization plans, not whether the unrestricted game has a better equilibrium. The independent-vertex comparator can choose a different checkpoint for each seat; `latest` cannot. `uniform` averages three realization vectors, not their behavioral probabilities.

## Results

**Fixed-basis quality improved; there was no time-to-quality win.** The secondary basis improved by `0.001509` and `0.002413` percentage points over independent best vertices on flush and medium. The primary gains were positive but below the preregistered `0.001` pp bar. All four independent best-vertex pairs happened to be the latest/latest pair. Uniform realization mixing was worse on both fixtures at both budgets.

| River | Original hands OOP/IP | Nodes | Original terminal cells | Full payoff matrix shape / nnz |
|---|---:|---:|---:|---:|
| `Qs Jh 8h 3c 2h` (flush) | 23 / 25 | 27 | 9,775 | 300 × 326 / 8,726 |
| `Ad Tc 7s 7d 4h` (medium) | 118 / 129 | 27 | 258,774 | 1,535 × 1,678 / 225,074 |

Primary checkpoints: `50/100/150`. Secondary: `100/200/300`. Quality is full original-game NashConv/2, % of root pot. Latest, independent best seats and uniform are f64; the final column shows unlocked stock iteration-zero BR for the hull.

| River / budget | Latest | Best seats | Uniform | Hull f64 | Hull stock |
|---|---:|---:|---:|---:|---:|
| Flush / primary | 0.02350811 | 0.02350811 | 0.10106755 | **0.02300914** | 0.02300950 |
| Flush / secondary | 0.01857227 | 0.01857227 | 0.02991679 | **0.01706279** | 0.01706307 |
| Medium / primary | 0.06589297 | 0.06589297 | 0.23894423 | **0.06563081** | 0.06563068 |
| Medium / secondary | 0.01878279 | 0.01878279 | 0.05482512 | **0.01636995** | 0.01636985 |

| River / budget | OOP weights | IP weights | OOP own floor (BB) | IP own floor (BB) | P0 upper bound (BB) |
|---|---|---|---:|---:|---:|
| Flush / primary | `(0, .051926, .948074)` | `(0, .223186, .776814)` | 2.188859760 | 2.808839326 | 2.191160674 |
| Flush / secondary | `(.039066, .624547, .336387)` | `(.112742, 0, .887258)` | 2.188667413 | 2.809626308 | 2.190373692 |
| Medium / primary | `(0, 0, 1)` | `(.007256, 0, .992744)` | 2.695097137 | 3.297027165 | 2.702972835 |
| Medium / secondary | `(0, .188836, .811164)` | `(0, .258559, .741441)` | 2.697671112 | 3.300364494 | 2.699635506 |

The responder constraints numbered 326/300 (flush row/column LP) and 1,678/1,535 (medium). Maximum primal inequality violation was `7.71e-13 BB`, simplex error zero, realization round-trip error `3.34e-16`, stock-readback f64 versus native EV/BR/gain error `7.21e-8 BB`, and decoded vs. replay-readback f64 drift `2.25e-9 BB`. Clean native checks on the original captured averages agreed within `7.21e-8 BB`. Capture/export bytes and weights agreed across repetitions. The wider primary OOP optimum was a pure checkpoint; the other seven seat optima mixed at least two.

The constructed game passed: three entry reaches `(0.25, 0.75, 0.50)` and an OOP hull `(0.75, 0.25, 0)` moved the OOP guarantee from best vertex `3` to `4 BB`. The pure opponent BR to vertex 1 yields `3 BB` to OOP versus `3.5 BB` against the best of the three stored answers. The zero-own-reach `(0.1, 0.9)` row was copied unchanged. Ordinary behavior blending with the optimal weights disagreed with the target realization by `0.09375` and produced only a `3.25 BB` OOP guarantee.

### Wall time

Median of three serial paired trials per row, seconds. Export shows terminal basis calculation + full JSON write/read; geometry / realization are separate preparation costs; LP includes both programs' setup and solve. The final replay column shows its full subprocess time with stock BR alone in parentheses. Remaining measured setup, snapshot copy/transfer and policy I/O appear in the raw evidence and phase total.

| River / budget | CFR | Export basis + I/O | Geometry / realization | Two LPs | Direct f64 BR | Stock replay (BR) | Hull phase total |
|---|---:|---:|---:|---:|---:|---:|---:|
| Flush / primary | 0.000919 | 0.000644 + 0.001502 | 0.002304 / 0.001142 | 0.010032 | 0.000525 | 0.021652 (0.000049) | 0.676685 |
| Flush / secondary | 0.001926 | 0.000644 + 0.001502 | 0.002304 / 0.001201 | 0.010281 | 0.000581 | 0.022526 (0.000047) | 0.686772 |
| Medium / primary | 0.002270 | 0.011282 + 0.022668 | 0.029853 / 0.001543 | 0.031285 | 0.000970 | 0.023711 (0.000075) | 0.765517 |
| Medium / secondary | 0.004411 | 0.011282 + 0.022668 | 0.029853 / 0.001685 | 0.032816 | 0.000936 | 0.025100 (0.000089) | 0.775223 |

The phase totals charge `0.616995 s` of shared driver setup/import per budget. Even subtracting that explicitly, the median budgets were `0.05969 / 0.06978 s` on flush and `0.14852 / 0.15823 s` on medium. Stock ran all the way to its 1,500 cap inside every hull phase budget, at median `0.02364 s` (flush, `0.00112766%`) and `0.03967 s` (medium, `0.00079488%`). Both were already better than either hull on their respective fixture. These are capped stock comparisons, not estimated quality beyond the cap. Actual measured median full capture child / all-budgets analysis / full paired wall were `0.02114 / 0.26266 / 0.30792 s` (flush) and `0.04416 / 0.40657 / 0.49612 s` (medium), excluding one-time driver startup. These full paired walls include the clean trajectory and all audit replays.

| Target (% pot) | Flush first stock crossing (iteration / s) | Medium first stock crossing (iteration / s) | Hull hit(s) |
|---:|---:|---:|---|
| 0.2 | 60 / 0.01460 | 90 / 0.01695 | All |
| 0.1 | 80 / 0.01473 | 130 / 0.01760 | All |
| 0.05 | 130 / 0.01506 | 190 / 0.01857 | Flush both; medium secondary |
| 0.02 | 220 / 0.01562 | 300 / 0.02033 | Secondary only, both |
| 0.01 | 460 / 0.01712 | 430 / 0.02245 | None |
| 0.001 | Not reached | 1,330 / 0.03690 | None |

This is evidence for a quality improvement inside a small fixed basis, not for choosing hull polishing over extra CFR or for replacing the unrestricted river LP. The result does not address multiboard, rakey, locked, full-range or earlier-street games.

## Method

Each fixture and repetition uses one uninterrupted stock f32 DCFR trajectory. [The bridge tail](bridge.rs) copies the original action-major `strategy_sum` at 50, 100, 150, 200 and 300. It does not evaluate, reset or replace those sums during training. [The runner](run.py) combines the unchanged, pinned prior terminal basis exporter with this tail in scratch; it never installs an example in the worktree. A separate clean stock trajectory is the timing/threshold control, not an input to the hull.

[The hull code](hull.py) round-trips raw f32 sums from Rust and normalizes in f64. It builds each stored strategy's original own-sequence realization by multiplying along the same seat's actions; neither private chance nor opponent reach belongs in that vector. Those factors appear in the signed-chip payoff matrix. On positive own reach, decode the exact child/parent ratio, including rows where opponent reach is zero. Exactly zero own reach leaves behavior unidentified by realization; copy the highest-weight snapshot's original row (earliest on ties). Realization round-trip and the flow equations validate this distinction.

HiGHS solves two small-weight/full-response LPs. Each one sees every original opponent sequence and its flow dual, not just three answers from the other seat's snapshots. The objectives are the lower P0 payoff for the OOP hull (maximize) and the upper P0 payoff for the IP hull (minimize). A constant root pot translates the latter into IP's guaranteed own payoff. No common saddle value or unrestricted optimality is required. The independent f64 checker traverses the entire original public tree and compatible private support directly from exported terminal tables, without using the sparse sequence matrix/flows or stock EV/BR. A fresh stock solver injects each tested policy into its average arena at iteration zero, with no profile/lock or CFR, and evaluates both seats. The checker reruns on the stock f32 readback to separate conversion drift from stock evaluation error.

A phase budget charges the full shared export, tree, Python import/affinity, and geometry setup to each basis viewed separately. It includes only that basis's captured rows and the one chosen hull replay, but no unrelated candidate verification or artifact retention; the extra CFR through iteration 300 is not charged to the primary. Individual child walls, two-budget analysis wall, and total repeat wall are recorded separately. Stock threshold and equal-budget lookup use the observed clean stock cadence, including initial setup and a conservative outside-child offset (measured total process wall minus its internal duration). That offset also includes response serialization/collection; it is not a pure spawn measurement. Matched-time stock at the 1,500 cap is a bounded result, not a claim about what another longer run would do. No `.sol` writing or viewer time on either path.

## Reproduce on Linux (Astra)

From the repo root, with Git, a Rust stable release toolchain with a C compiler, and Python 3.12+ with NumPy and SciPy:

```sh
exp=experiments/p1-improve-2026-11/realization-hull-20261122
out=runs/p1-realization-hull-20261122-linux
python3 -B "$exp/run.py" build "$out"
python3 -B "$exp/run.py" bench "$out" "$out/results-linux.json"
```

`build` extracts the pinned Git revision into a new scratch directory and runs Cargo release with the locked dependencies; the default uses no Windows pilot assets. The runner pins itself and its children to the highest allowed logical CPU by default; pass `--cpu <allowed-id>` to `bench` when isolating a particular core. Use a fresh `out` for reruns. The checks and measurements are part of `bench`; startup aborts on failed control, caps, drift or uncertified candidates. An individual saved policy can be replayed without running DCFR:

```sh
"$out/source/target/release/examples/p1_realization_hull" score \
  experiments/p1-improve-2026-11/river-sequence-lp-20261122/flush.toml \
  "$out/flush-1/primary-hull.json"
```

The JSON evidence contains build/config/input hashes, raw results and phase samples; full original export, checkpoint sum JSON, stored realization matrices (`p0`/`p1` with one column per stored iteration) and injected profiles are reproducible scratch products, not distributed artifacts.

## Evidence and environment

- [Windows measurement and provenance](results-windows.json): 260,683 bytes; SHA-256 `03e1a107212db621968311d137641bda52df8bad1d293ea58958a0d603104f9f`. Contains all paired timings and traces, LP values/residuals, individual candidate EV/BR/gains and toolchain/build and source fingerprints.
- Windows 11 build 26300, Intel Core i7-10700KF, 34,275,098,624 bytes physical RAM, pinned logical CPU 15, 1 GiB Windows job cap. Python 3.13.7, NumPy 2.3.2, SciPy 1.18.0, Rust and Cargo 1.97.0. No seeds or stochastic profile selection.
- Linked the new bridge against the release artifacts in `runs/p1-round2-orbits/cargo-stock.jsonl`, after checking the pilot's stock source archive and verifying the linked source tree against it. New bridge build/provenance setup took `20.291 s`; the prior stock compilation was not retimed. Solver/runtime setup, including terminal export, is charged separately in the comparison. Local scratch products currently reside in `runs/p1-realization-hull-20261122-win/` and are not Git-backed; the ledger has game, snapshot, basis and policy hashes.
- Verification: the constructed control and both budgets on both fixtures ran three times, with all candidate profiles checked by independent f64 and unlocked stock iteration-zero BR. Linux commands are provided for Astra but were not run here. No cloud, workspace suite, production changes, or performance acceptance.
