# River rake: certify the game, not the proxy

**The boundary is constant total on the actual game, not the presence of rake.** The 5%/0.299 BB all-terminal capped game has `K = 5.701 BB`; one primal/dual solve recovered both seats despite the stock engine's `zero_sum = false`. Four varying-total games rejected that LP entry point. Optimizing the zero-sum difference proxy gave residuals indistinguishable from zero, but the same frozen policies had original-game half NashConv of **0.04166%, 0.76039%, 0.56605%, and 1.03276% of gross pot**. Near-cap met 0.1% but not 0.001%; the other three missed 0.1%. This is not a general-sum equilibrium solver or a proposed default change.

## Method

1. Fix the inputs and controls in [protocol.md](protocol.md). The Rust bridge builds the unmerged stock river game once per fresh process. For every terminal it feeds an opponent basis vector into the stock evaluator for **each seat**; it exports both signed raw-chip matrices, including compatible zero payoffs and verified zeroes on blocked pairs. The f32 basis results must have unique whole-chip preimages. The export preserves the actual stock f32 weights promoted to f64, compact combo order, compatible deal mass, actual subgame EV offsets, and **gross** starting pot. No rake model is used to fill in the other seat's utility.
2. Python independently checks compatibility, seven-card ranks via all five-card subsets, and both utilities against integer cash settlement on every compatible cell: the terminal parent gives fold/call/check and contributions; uncalled chips are refunded; then the fixture's rake condition, floor/cap and OOP odd-chip rule apply. At each terminal it adds the actual offsets and enumerates the distinct totals across compatible pairs. A singleton certifies `K`; any larger set is a hard error in `require_constant` and the constant LP entry point. The capped case included 27 odd-pot tie cells; the asymmetric ranges had 16 colliding pairs and 3 compatible ties.
3. For constant total, pass actual P0 utility to the existing sparse sequence-form assembly. One HiGHS primal solve gives P0 realization; negated inequality RHS marginals give P1. Sign, flow, feasibility, KKT, objective, and decoded realization are checked. Only then is `[K − BR_IP, BR_OOP]` a valid OOP value interval (each endpoint uses the corresponding actual game utility). Do not substitute the gross pot for `K`.
4. For varying total, solve the expressly different **`difference_proxy`**, `(u0−u1)/2, (u1−u0)/2`. Integer differences with doubled chip divisor preserve half-chip payoffs in the LP. Never use a complement or an OOP equilibrium interval for the original game here. Save the decoded behavior with the stock compatibility hash. Independently traverse the original public tree twice per seat in f64 (policy EV and best response), using its own leaf matrix, opponent reach, and one maximum per own-hand infoset, never one per private pair. A fresh native solver restores the saved profile into f32 average-strategy storage at **iteration zero** and runs its full native EV and BR separately for both seats. Score the native-read policy again in f64 and check the differences and probability drift. DCFR runs on the same original game; save/replay both stop policies by the identical route.

### What the finite bound means

Write `S = u0 + u1` and `q = (u0 − u1)/2`. Each player has its signed proxy plus `S/2`. If `δᵢ` is the proxy BR gain against the player's frozen opponent, **every** unilateral deviation in the original game has gain bounded by

$$
\Delta u_i \le \delta_i + \frac{S_{\max} - \mathbb E_\pi S}{2}
         \le \delta_i + \frac{S_{\max} - S_{\min}}{2}.
$$

The range is over checked terminals **and compatible pairs**, before averaging over weights or strategies. The JSON records both bounds in BB (and the range bound as a per-seat percentage of gross pot) and checks the tighter one against the actual BRs. This is a finite regret bound, not equality, Nash convergence, or a claim that the residual of the proxy is adequate. Offsets are constants, so they affect reported EV and `K`, not the gains or span.

## Measured controls

Windows run, archived stock `4d15a79a628056db579bec0f926b005070a9b4da`; [results](results-windows.json). Gains are `BRᵢ − EVᵢ` in BB from the independent f64 traversal, not complementary values. The bound column is the additional per-seat BB term beyond the proxy residual. The final column is stock DCFR iterations to the 0.1% / 0.001% gross-pot stops; all endpoints were also checked at zero iterations on their saved policies.

| Case | Actual `S` min–max, BB | OOP / IP original gain, BB | Half NashConv, % gross pot | Half-range, BB | DCFR iterations |
|---|---:|---:|---:|---:|---:|
| Prior flush | 5.000–5.000 | <1e−15 / 0 | <1e−12 | 0 | 80 / 1,650 |
| Saturated cap | 5.701–5.701 | <1e−15 / <1e−15 | <1e−12 | 0 | 160 / 2,150 |
| Near cap | 5.670–5.700 | 0.002953 / 0.002046 | 0.04166 | 0.015 | 160 / 1,870 |
| Strong rake | 4.500–5.700 | 0.049118 / 0.042129 | 0.76039 | 0.600 | 180 / 990 |
| Showdown-only cap | 5.701–6.000 | 0.035836 / 0.032090 | 0.56605 | 0.1495 | 190 / 1,380 |
| Thin call | 5.400–5.700 | 0.099145 / 0.024786 | 1.03276 | 0.150 | 20 / 40 |

The saturated game's OOP equilibrium value was `3.254929345 BB`; `gross pot − BR_IP` would overstate its lower bound by exactly `0.299 BB`. With the same board and cap but rake charged only at showdown, showdowns withheld 299 chips and folds withheld zero: a saturated showdown does not certify the tree. With ordinary flop-dealt rake, the wider strong case and the constructed half-pot all-in case each miss 0.1%; the thin-call proxy residual was exactly zero in the traversal and still left positive original gains for **both** seats. That fixture models a very narrow weighted value/air distribution, not typical player frequencies. The uniform strong control gave **51.41198%** half NashConv, rejected by f64 and stock. Actual DCFR policies on these six games met the tight target under the work cap; this is not a convergence guarantee in general-sum games.

An additional Windows replay guard loaded the strong-rake candidate against the near-cap config (same board, range support and tree). The native bridge refused it with `saved policy game identity mismatch`.

## Reproduce

Linux, from the repository root, with Python 3.12+, NumPy, SciPy/HiGHS, Cargo/Rust and a native linker. No cloud compute. Default path builds from a fresh `git archive` of the pinned stock revision in the ignored scratch directory, not from current product files. The driver uses one pinned logical CPU, one numeric worker in Rayon/BLAS/HiGHS, 1 GiB per-process address space on Linux (one 1 GiB Job Object on Windows), 30 s per LP, 120 s per case subprocess, and the protocol's hard node/cell/iteration caps. The tested support reaches at most 27 nodes and 19,550 scalar cells counting both seats and blockers.

```sh
base=experiments/p1-improve-2026-11/river-rake-certificate-20261122
python3 -B "$base/run.py" \
  --scratch runs/p1-river-rake-certificate-reproduce \
  --results runs/p1-river-rake-certificate-reproduce/results.json
```

Use nonexistent output paths; optional `--cpu N` selects a specific allowed CPU. The Windows evidence linked to the earlier clean archive by adding `--cargo-log runs/p1-round2-orbits/cargo-stock.jsonl --archive runs/p1-round2-orbits/source.tar`. The compact JSON records inputs, archived source/tree/lockfile and binary hashes; per-game exports, both matrices and policies have content hashes. Scratch retains the full exports and exact saved policies. `input_lf_sha256` identifies the current experiment and reused helpers without depending on checkout line endings.

Cold includes a fresh Python worker, numeric imports, fresh stock export and a solve/validate/replay. Warm retains only the export and initialized libraries; a new LP is assembled and solved and the stock replay is fresh again. DCFR and its endpoint replays are separate. The Windows cold worker-to-candidate observation was 664–805 ms and warm LP+validation+replay 23–41 ms (one pair per control, no OS cache flush). These are phase observations, not a speedup estimate. Native scoring used f32 storage and stock vector math; maximum candidate EV/BR/gain comparison error against f64 on the readback policy was `7.3e−8 BB`. The checks use `5e−6 BB` native/f64 agreement and `2e−8 BB` independent saddle tolerance, not an exact-arithmetic LP or a verdict based on single-precision noise.

**Scope:** fixed unlocked heads-up cash rivers beginning with no outstanding wager, positive weighted support, no public chance, no iso merging. The independent cash oracle covers the prespecified floor-to-one-chip rake variants only. Nothing here extends the constant-total test to a full multi-street game, arbitrary utility or live product workloads; ICM, other rake conditions/rounding, and large trees were not tested.

## Independent Linux run

[Linux/AMD results](results-linux.json) used a separate build of `4d15a79a` on `c6a.8xlarge`. The Windows and Linux LF-normalized input hashes, both seats' raw terminal-utility hashes and all six sets of integer terminal totals matched. **Every candidate original-game f64 EV, BR and gain matched across platforms.** On each platform these were also checked against a fresh iteration-zero native replay. All six native DCFR baselines reached the 0.001% gross-pot target within the cap.

The one-LP capped certificate is useful as a high-precision oracle; it did **not** establish a cost advantage at those targets. In the capped case Linux measured 330 ms from fresh worker to certificate, or 20.9 ms for warm LP + checks + native replay. The DCFR training and native checks at the tight target took 14.2 ms (excludes process startup, game setup and independent replay). These are different cost boundaries, not an end-to-end speed ratio. The variable-total proxy is rejected as a substitute for DCFR: a zero proxy residual does not certify even 0.1% on the original game.
