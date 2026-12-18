# Report root-only index experiment (2026-11-22)

Unprofiled report queries now retain the root action labels from the actual compiled game's builder metadata, using the same display conversion as the viewer index. They do not assemble `GameIndex`. Profiled reports still take the existing indexed path because selector resolution and frozen-subtree operation require it. Both paths use the same builder, resource checks, solver loop, evaluations and cancellation; the builder still generates full node metadata. Live viewer queries retain their index. No CLI or artifact contract changed.

`GameIndex::from_game` visits every node and allocates edges, pots, deal cards, parents, streets, label tokens and copies of the hand support and root ranges. Avoiding it does not avoid game compilation or the builder's temporary node metadata. The measured memory metric is peak RSS of the entire process, not bytes allocated solely by the index.

## Local comparison

Clean `4d15a79a628056db579bec0f926b005070a9b4da` was exported with `git archive` to `runs/p1-round2-report/baseline` and built separately with `cargo build --release -p cli -j 2`. Candidate was built in the shared tree with the same command; subsequently only result type aliases were changed. Baseline binary SHA-256 `9c826d1651fcca2548a8c91c1cfb66fe04e3fb5d42d690ec7f414d971fe9f427`; candidate `934dea508ffe55af25c4e6388d1502f6eecf39ebf9d97005462ceef0069eb542`; Cargo.lock `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`.

On the shared Windows machine, the prior report-equity driver ran four alternating pairs of three-board reports, comparing all non-`wall_s` CSV cells. Candidate/base ratio of medians: narrow flop 0.964, turn 1.025, river 0.951; these short noisy measurements do not establish a gain. Results: `runs/p1-round2-report/narrow-pairs.json` (scratch, not durable). One additional pair each matched all non-time CSV cells and stderr: dense flop 2.555/2.390 s, dense turn 0.164/0.155 s, normal target flop 11.797/11.880 s (baseline/candidate). These are single-process wall times, not acceptance results. A three-board turn report with builder menu `[75%, 33%, a]` produced identical non-time CSV by inspection; the output had canonical sorted chip-based labels `check`, `bet 1.815`, `bet 4.125`, `bet 27.5`.

`cargo test -p hu-postflop --test input report_ --release -j 2` passed two tests: direct-solver/report consistency and report versus indexed-live action labels for ordered/all-in and singleton menus. Tests do not establish equivalence for every tree or profile. Profiled reports retain their original path.

## Acceptance driver

On Linux, run `python3 experiments/p1-improve-2026-11/report-root-only-20261122/acceptance.py BASE CANDIDATE NEW_OUTPUT` with two same-machine release builds. It runs a warmup and five alternating pairs per case at 16 and 32 threads, enforces equality of every non-time CSV field and warnings, asserts the target cases actually reach 0.1% pot, records binary and config hashes, process timings and `/usr/bin/time` peak RSS, and fails on any process error, timeout, identical binary hashes or semantic difference. The default per-process timeout is 600 seconds. Cases include narrow and dense flop/turn, the normal target turn and the public target 4-bet flop. Dense flop is a small bet/checkdown tree with wide ranges, **not** a deep tournament or a 64 GiB workload.

## Same-boot acceptance

[12 cells, individual trials, rows and warnings](aws-results.json). Release P1-only `solvers`, separate pristine target directories on the same `c6a.8xlarge`, AMD EPYC 7R13. Base `4d15a79a628056db579bec0f926b005070a9b4da`, binary `66b806fb7ae8ce9ede2853f969814b57ef1af85376a555279f82981fcc126c3f`; candidate source in `f84d65a5950ce2c85d450f7d6e7078c663ee182b`, binary `c7d3024049f404851619043c753463167cb7b14ea3e9a5f989ac1163808a51f8`. All 12 configurations produced identical non-time CSV data and warnings; target cases reached their requested quality. Ratios are medians of five individual candidate/base ratios, not ratios of marginal medians.

| Three-board report | Elapsed ratio, 16 / 32 threads | Peak RSS ratio, 16 / 32 threads |
|---|---:|---:|
| Narrow flop, short | 0.984 / 1.010 | 1.003 / 0.986 |
| Narrow turn, short | 0.946 / 0.991 | 0.972 / 0.992 |
| Dense flop, short | 0.989 / 0.998 | 1.002 / 1.004 |
| Dense turn, short | 0.998 / 0.981 | 1.002 / 0.994 |
| 4-bet flop to 0.1% pot | **0.991 / 0.981** | **0.956 / 0.904** |
| Turn to 0.1% pot | 1.005 / 1.003 | 1.007 / 0.985 |

For the last flop case at 32 threads, the marginal medians were **6.683 → 6.555 s**, **255.97 → 223.53 MiB**; all five time and RSS ratios favored the candidate. No reproducible gain on the converged turn. The [A/A control](aws-aa-control.json) is deliberately **not** an A/B result: an initial shared Cargo target directory yielded identical executables. A/A cell-median time ratios ranged from 0.967 to 1.051, underscoring why isolated small timing ratios do not establish wins. The primary reason for adoption is avoiding the unnecessary index when the report needs only root labels, with a measured reduction in peak memory on the public 4-bet flop. No general training speed or memory claim.

### Wider single-board holdouts

[All pairs and CSV rows](aws-scale.json). The same compiled binaries, same boot, `Ks 7h 2d`, one warmup plus three alternating pairs per condition. `python3 experiments/p1-improve-2026-11/report-root-only-20261122/scaling.py BASE CANDIDATE NEW_JSON --source-revision 4d15a79a628056db579bec0f926b005070a9b4da`. These are different public trees; source/config hashes are in the JSON. Wall clock and RSS came from GNU `time` on the whole report process.

| Single-board report | Threads | Elapsed, base → candidate (s) | Median paired elapsed | Median paired RSS |
|---|---:|---:|---:|---:|
| 3-bet pot to 0.1% pot | 16 | 42.82 → 42.59 | 0.995 | 0.987 |
| 3-bet pot to 0.1% pot | 32 | 37.24 → 37.02 | 0.994 | 0.990 |
| Wider single-raised pot, 3 iterations | 16 | 1.58 → 1.49 | 0.943 | 0.998 |
| Wider single-raised pot, 3 iterations | 32 | 1.53 → 1.42 | 0.928 | 1.001 |

The 3-bet pot took 367 iterations in both builds (`NashConv = 0.0443807 BB` as printed for the 22.5 BB starting pot). Its 32-thread peak RSS marginal medians were 2,468 → 2,444 MiB. The single-raised pot is deliberately a **setup-cost** test: at three iterations its NashConv was still 35.2062 BB. It is evidence of 5.7–7.2% faster short reports, **not** of that much time saved to convergence. Its peak RSS was essentially unchanged, including a 0.12% paired increase at 32 threads. All four conditions had identical non-time CSV fields and warnings.
