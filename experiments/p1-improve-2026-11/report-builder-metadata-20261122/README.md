# Report builder display metadata (2026-11-22)

The unprofiled report builds only root action metadata using the existing no-node-info recorder. Rule evaluation and settlement still use the same full betting state and compiled tree; root labels come from the actual builder menu. Profiled reports and indexed live queries remain on the full recorder. Resource preflight is unchanged. No output contract is intended to change.

## Local proof

`cargo test -p hu-postflop --test input report_ -j 2` passed two tests, including indexed-live comparisons of labels, iteration count, NashConv and EV for conditional menus, raked settlement and an actual root lock. A Windows release CLI comparison against stock `62e0cbb4c7252a7f2daf7571f3b75bdfbf1d39b8` matched all non-time CSV fields and stderr for a short turn report and the profile control; stock SHA-256 `595ac3a5239fd9142e3f269455d97bffcde6a30e72f352d44df94468a26c3dd4`, candidate `eeef509c371dcbfd9db79a4a0ac89746a41330f37f31a6d7280a11cb2462e5ec`. This is not Linux performance acceptance.

## Linux paired driver

Build baseline `62e0cbb4c7252a7f2daf7571f3b75bdfbf1d39b8` and the candidate separately in pristine, distinct Cargo target directories on the same boot. Run:

```sh
python3 experiments/p1-improve-2026-11/report-builder-metadata-20261122/acceptance.py BASE_SOLVERS CANDIDATE_SOLVERS NEW_RESULTS.json --source-revision 62e0cbb4c7252a7f2daf7571f3b75bdfbf1d39b8
```

The driver reuses the preceding acceptance driver's hash helper: warmup plus three alternating pairs at 16 and 32 threads, elapsed time measured with `time.perf_counter()` around each complete GNU `time` and solver process, and peak RSS from GNU `time -f %M`. It matches all non-wall CSV fields and stderr and rejects identical binary hashes. It covers converged 4-bet flop, three-iteration wide SRP startup, converged normal turn, independent three-iteration 3-bet flop, and a profile-lock control. Hashes and per-trial results are recorded. Short cases measure startup, not convergence; tiny elapsed or RSS differences do not establish a product improvement. This driver is not an isolated acceptance result until run on the acceptance machine.

## Isolated acceptance result

[Raw trials, complete non-time rows, stderr and hashes](aws-results.json). On one 32-vCPU AMD EPYC `c6a.8xlarge`, baseline `62e0cbb4` and candidate `1f331fce` were built independently with Rust 1.97.0, the same dependency lockfile and the same release flags. Each cell is the median of three **within-pair** candidate/baseline ratios after one warm-up pair. The 10 conditions had identical non-time outputs and warnings; this is not a change to CFR convergence.

| Single-board report | Stop (iterations) | Wall 16 / 32 threads | Peak RSS 16 / 32 threads |
|---|---:|---:|---:|
| 4-bet flop, 0.1% pot target | 106 | 0.957 / 0.958 | 0.952 / 0.948 |
| Wide single-raised flop, startup | 3 | 0.819 / 0.810 | 0.998 / 0.999 |
| Normal turn, 0.1% pot target | 376 | 1.010 / 1.001 | 0.984 / 0.971 |
| Independent 3-bet flop, startup | 3 | 0.661 / 0.663 | 0.996 / 0.988 |
| Locked river, original indexed path | 3 | 1.013 / 1.083 | 0.970 / 1.024 |

At 32 threads the converged 4-bet report's median wall fell from 2.108 to 2.012 s; the normal turn stayed at 0.678–0.679 s. The two larger startup gains are **not** time-to-accuracy results. The indexed profile control remained a 5–8 ms process in these samples; it is not evidence of a speed benefit for profiles. Median RSS ratios need not equal the ratio of independent medians. Keep the product optimization on the unprofiled branch only.
