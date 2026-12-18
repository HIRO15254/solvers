# River sequence form: one HiGHS solve and exact private-hand twins

A localized SOL-32 experiment, not a product change or a solver speed acceptance test. Fixed singleton river board, pot-preserving zero-rake chip EV, no nodelock and no CFR. Each case holds the complete stock public tree, action ordering and both weighted supports constant across the three modes. See [the frozen protocol](protocol.md), the wider [medium fixture](medium.toml) and the filtered [asymmetric fixture](asymmetric.toml); the other two boards are [the prior controls](../river-sequence-lp-20261122/README.md).

## What is exact (and what is floating point)

For OOP `x` and IP `y`, let `Ex=e, Fy=f, x,y≥0`; `A` is the OOP raw payoff after multiplying by compatible chance mass and converting to BB. SciPy minimizes `-fᵀv` with `-Aᵀx+Fᵀv≤0`, `Ex=e` and free `v`. Its **RHS sensitivity** for the `≤` rows is `λ≤0`; use `y=-λ`, not `λ`. Stationarity for free `v` gives `Fy=f`. With equality RHS sensitivities `μ`, take `u=-μ`: the reduced cost on `x` is `Eᵀu-Ay≥0`. Thus `fᵀv=eᵀu=xᵀAy` at a saddle point. The single solve records signed residuals, complementary products and reduced cost agreement; the two-solve mode builds the old two independent primal programs. CSR matrices, solve backend, options, decode and BR are otherwise the same. See [the implementation](experiment.py).

For each seat, an exact class has an identical compatibility mask and identical signed *unweighted* integer payoff at **every** terminal against **every original** opponent hand. The archived bridge basis-probes both utility seats and checks both blocked utilities are zero and that the compatible sum is the same integer at every cell. So storing `u0` and the mask identifies `u1` too, including split payoffs. These exact byte-tuple keys neither compare rank nor condition on which hands are reached by the chosen strategy.

For class pair `(C,D)`, compatibility and utility are constant on its full Cartesian product, by equality in the original rows followed by equality in the original columns. Chance mass is therefore exactly represented algebraically by the product of class weight sums divided by the *original* compatible normalizer. With no class-dependent legal actions or public transitions, a weighted average of the original hand-specific realization plans within a class is flow-feasible. For arbitrary original strategies, bilinearity and the constant class-pair utilities give the same value at their class averages. Conversely any quotient realization profile lifts by cloning to every member, including unused columns. This proves preservation against *all* original-support unilateral deviations in the mathematical game. No hand is added or replaced by an off-support representative. All weight sums, LP and BR are still computed in floating point, not interval or rational certificates.

For every solve, the decoded policy is checked by the prior independent f64 sequence-tree BR on the **uncompressed original game** (separate construction in the quotient if any class merges). Into a fresh, unlocked stock `F32Storage`, the archived experiment bridge inserts that behavioral policy in action-major order and calls `evaluate()` with iteration `0`. The read-back stock policy is also checked by the original-support f64 BR. Half NashConv is `100 × (P0 upper − P0 lower)/(2 × pot)` in % of pot; displayed P0 lower is `pot − BR_IP`, upper is `BR_OOP`; each unilateral gain is against the profile EV, not against an independently chosen equilibrium value. Negative f32 gains are reported raw.

## Results

All four trees had **27 public nodes: 10 action nodes and 17 terminals**. The `50%/125%` action trees matched exactly across paired, medium and asymmetric. Flush retains its prior `40%/100%` menu. LP geometry is on the actually solved support; full-game verification and replay always use the original support.

| Case | Original → exact classes (OOP/IP) | Original pair counts: blocked / OOP win / tie / IP win | Terminal cells: original → quotient | CSR payoff `A` nnz: original → quotient |
|---|---:|---:|---:|---:|
| Flush | 23/25 → 22/25 | 58 / 260 / 7 / 250 | 9,775 → 9,350 | 8,726 → 8,301 |
| Paired | 25/27 → 23/27 | 75 / 237 / 44 / 319 | 11,475 → 10,557 | 9,804 → 8,980 |
| Medium | 118/129 → 118/129 | 1,706 / 6,102 / 522 / 6,892 | 258,774 → 258,774 | 225,074 → 225,074 |
| Asymmetric | 21/24 → 13/16 | 16 / 263 / 3 / 222 | 8,568 → 3,536 | 8,269 → 3,271 |

The dense medium ranges produced **zero twins**; the quotient returned the original arrays after checking signatures. Flush's `2s2c` and `3s3h` merged despite different ranks: their comparison and collision vectors agree against the exact IP support. In the filtered asymmetric endgame the predicted `KsQ*` group and five IP non-singleton groups appeared; `KdJc` remained separate from `KdJd/Jh/Js`. Asymmetric reduced first-LP constraint CSR storage from `110,656` to `46,648 bytes`, without reducing the original-support verifier. Full class members/weights, signed/zero chip counts, sequence shapes, both flow geometries, simplex iterations, and zero-own-reach columns are in [the raw results](evidence/results.json).

| Case | Warm wall in ms: two / one / quotient | Cold wall in ms: two / one / quotient | Warm HiGHS calls total in ms: two / one / quotient | Warm quotient construction in ms |
|---|---:|---:|---:|---:|
| Flush | 64.2 / 51.1 / 43.8 | 900 / 889 / 911 | 36.2 / 21.6 / 16.5 | 0.87 |
| Paired | 87.8 / 50.8 / 43.9 | 1,022 / 935 / 970 | 48.8 / 19.2 / 16.7 | 1.16 |
| Medium | 4,324 / 1,023 / 969 | 5,736 / 1,852 / 1,876 | 4,258 / 962 / 894 | 14.02 |
| Asymmetric | 65.7 / 39.0 / 39.2 | 918 / 895 / 861 | 40.1 / 14.4 / 11.2 | 0.68 |

**Use the single solve for this oracle.** Warm wall was lower than two solves on all boards; the widest case showed **4.23×** warm and **3.10×** cold speedups. Medium needs 4,682 simplex iterations for the first LP versus 10,388 for the omitted second LP, so the reduction is not inherently a factor of two. **Do not assume a quotient speedup.** The dense case's `one` and `quotient` solved identical LPs with identical policies; the lower warm median for `quotient` there is timing variation, not compression. On the purposely mergeable fixture the quotient removed 60.4% of payoff nonzeros and reduced solver time, but warm end-to-end moved from `39.0` to `39.2 ms`. On the controls the quotient reduced warm medians relative to one LP, but did not reduce either cold median. The asymmetric cold difference of `34 ms` is small relative to a `~0.8–1.3 s` observed spread. Cold numeric-import medians across the cells were `626–758 ms`, and warm stock replay child wall medians were `17.8–27.1 ms`. Results are local shared-host timings, not acceptance evidence or a comparison with production DCFR.

Fresh stock f32 endpoints and signed unilateral gains, in mode order `two / one / quotient`. Gains are shown in units of `1e−8 BB`; the unrounded values, both seats' EV/BR, and f64 endpoints/gains before injection and after stock readback are in `cases.*.*.raw_first` of the raw JSON.

| Case | Stock P0 lower–upper (BB) | Stock `(OOP, IP)` gain |
|---|---|---|
| Flush | `2.189621991–2.189622025 / 2.189621991–2.189621964 / 2.189621997–2.189621975` | `(9.13, −5.71) / (4.40, −7.13) / (5.55, −7.78)` |
| Paired | `2.320181484–2.320181564 / 2.320181484–2.320181552 / 2.320181504–2.320181556` | `(6.26, 1.82) / (3.26, 3.58) / (4.47, 0.72)` |
| Medium | `2.698739315–2.698739393 / 2.698739315–2.698739395 / 2.698739315–2.698739395` | `(4.20, 3.62) / (3.82, 4.12) / (3.82, 4.12)` |
| Asymmetric | `3.420497272–3.420497354 / 3.420497272–3.420497307 / 3.420497244–3.420497338` | `(4.87, 3.32) / (2.86, 0.65) / (8.41, 0.98)` |

All 12 game/mode profiles passed both full-original-support f64 checks and iteration-zero f32 stock replay. The decoded f64 `half NashConv` max was `4.07e−14 %pot`; after f32 readback and re-normalization it was `1.56e−7 %pot`. Raw stock results ranged from `−2.73e−7` to `+7.83e−7 %pot`; the inverted flush endpoints are f32 rounding, not an equilibrium guarantee. The largest absolute difference between stock EV/BR endpoints and f64 on the same readback policy was `7.64e−8 BB`. Each recovered `y[0]` was 1 to within `1.34e−15`, its minimum realization was zero, and the greatest RHS inequality marginal was signed zero. Maximum primal equality or realization-flow error was `3.62e−13`; worst primal RHS-minus-LHS was `−1.49e−15 BB`, worst recovered dual slack was `−6.13e−16 BB`. The largest absolute primal/dual objective gap was `1.17e−15 BB`, largest complementary product `4.24e−16 BB`, maximum reduced-cost mismatch `6.13e−16 BB`. The maximum relative compatible-mass error was `2.22e−16` and pre-/post-decode lifted plan error `3.62e−13`.

**Controls:** the single-primal arrays match the prior formulation; forgetting to negate marginals failed sign/flow; actual `KsQc/KsTc` matched blockers but not payoffs; `KdJc/KdJh` with synthetic zero utility on the real mask matched payoffs but not blockers. Both false twins stayed separate. Python rejected a synthetic over-cap support before materializing signatures; stock rejected a real oversized input (`9,309,200` cells) and nonzero rake. A freshly stock-replayed uniform policy on asymmetric failed the equilibrium check with **55.39% pot** f64 half NashConv, and both independent and stock traversals measured it.

**Windows evidence:** [manifest](evidence/manifest.json), SHA-256 after CRLF→LF `a1dd35d213d333b6379747d2d8c2eee03342aa9b6386cbfb8a520f80d6c0241f`. The manifest records benchmark argv, archived bridge and lock/config hashes, LF-canonical driver/config/protocol digests, and [all 72 measured trials](evidence/results.json) (95,461 bytes, 3 repeats × 4 cases × 3 modes × 2 boundaries, no RNG seed). Clean archive build on Windows 11 x64, i7-10700KF, logical CPU 15, RAM 34,275,098,624 bytes, Python 3.13.7 / NumPy 2.3.2 / SciPy 1.18.0. Warm Python worker peaked at `149.4 MiB`, largest cold Python worker at `131.7 MiB`. The [CRLF replay](evidence/replay-crlf.json), LF SHA-256 `aa3e2596aecb3c3e226249d22e5abaa039a4124c3f782a3ab5da18d54522e158`, used CRLF copies of the tracked inputs and evidence; all 12 regenerated injection and stock readback hashes matched at iteration zero.

## Independent Linux acceptance

The [same 72-trial protocol](aws/results.json) ran on one pinned logical CPU (31) on the campaign's `c6a.8xlarge` Spot. Native release bridge built on this host from the same baseline, `RLIMIT_AS` 1 GiB per process, BLAS/HiGHS/Rayon 1 thread, Python 3.12.3 / NumPy 2.3.2 / SciPy 1.18.0. [Linux manifest](aws/manifest.json) LF SHA-256 `2342dbec8a33b92f2f4962d289bd1feba81b59c6b0367481e2a0fab281f3876b`.

| Case | Warm ms: two / one / quotient | Cold ms: two / one / quotient |
|---|---:|---:|
| Flush | 38.6 / 21.6 / 23.9 | 427 / 410 / 411 |
| Paired | 48.6 / 24.8 / 25.7 | 438 / 411 / 412 |
| Medium | **3,125 / 880 / 896** | **3,562 / 1,335 / 1,339** |
| Asymmetric | 34.9 / 19.6 / 16.9 | 422 / 406 / 402 |

The medium oracle was **3.55× faster warm, 2.67× cold**, keeping the entire original support. Removing true private twins also helped the deliberately asymmetric case on Linux but not the other three warm cases. After decoding, the worst of 12 original-support f64 half NashConv checks was `4.07e−14 %pot`; max after stock f32 readback/re-normalization was `1.56e−7 %pot`. All four game geometry summaries and the recorded f64 EV/endpoints agreed across Windows and Linux. A separate [fresh Windows replay of the Linux manifest](aws/replay-windows.json) passed all 12 original-game checks at zero further CFR iterations and reproduced all 12 policy digest pairs; equilibrium uniqueness is not assumed. Timings do not include network or compilation, and are not a full-flop speed claim.

## Reproduction (Linux or Windows)

Run from the repository root. Requires Git, Rust stable, and Python 3.12+ with NumPy/SciPy (`highs-ds`). The experiment imports the prior Python sequence form, BR and subprocess helpers and compiles the *same* Rust bridge from the clean baseline archive, not from mutable product source. No new Rust example or build output is added to the workspace. Pick a CPU in the process allowed set (`--cpu`); without that flag it uses the highest allowed logical CPU. Keep other time-sensitive work off that core when comparing same-boot timing. Default three passes give one sample at each mode position; six passes also reverse adjacency. No caches dropped, affinity is one logical CPU, all trials serial.

```sh
b=experiments/p1-improve-2026-11/river-lp-dual-20261122
s=runs/p1-round2-lp/reproduction
python -B "$b/run.py" build "$s/build"
bin="$s/build/source/target/release/examples/p1_river_sequence_lp_1122"
[ -f "$bin" ] || bin="$bin.exe"
python -B "$b/run.py" bench "$bin" "$s/measurements" "$s/evidence" --repeats 3
python -B "$b/run.py" replay "$bin" "$s/replay" "$b/evidence/manifest.json"
```

`build`, `bench`, and `replay` each require their own nonexistent output subdirectory. `replay` verifies LF-canonical source and results hashes (so checkout CRLF conversion is accepted), regenerates all 12 original-support policies, freshly injects each, and verifies the f64 equilibrium endpoints against the saved run. On the observed binary and SciPy version, it also requires exact policy digests. Another platform may legitimately obtain a different optimal basis/policy; cross-platform replay requires the same game geometry and equilibrium endpoints, not exact floating-point hash equality. The raw exported game, temporary injection profiles and Rust binary are reproducible and are not required tracked artifacts.

Warm medians include matrix setup, quotient construction (when used), solving, original-support f64 validation and a *fresh stock replay process*, but the numeric imports and common stock basis export are outside warm timing and recorded separately. Cold elapsed starts before invoking the interpreter and includes import, fresh stock export/setup, all warm work, and worker result transport. Neither boundary includes the archive build. See [the protocol](protocol.md) for limits; the OS memory cap bounds the processes but is not a measured working set. Python peak working set excludes the Rust child; matrix byte counts are CSR storage only.
