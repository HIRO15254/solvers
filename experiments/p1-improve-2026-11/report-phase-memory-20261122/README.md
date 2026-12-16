# Unprofiled report phase memory, Windows (2026-11-22)

## Scope and reproduction

This is a diagnostic, not an optimization or acceptance result. The source is the isolated `git archive` of `bd974be6104b3ff5a88115601c16aae71e751663`; the live crates and target were not built or modified. Both release binaries used `cargo build --release -p cli --no-default-features -j 2`, separate targets, Rust 1.97.0 MSVC, native CPU settings, and Cargo.lock SHA-256 `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`. Baseline binary SHA-256 `ba6d5ac6f80954351040fe0e4f0ce31408b2564d52e4bf89408f38e0b83fcc70`; instrumented `52b01acae8726db6eb63cb50531bc725b7963461cf5c5501ba7fed5e01ec82b5`. Instrumentation is [instrument.patch](instrument.patch), SHA-256 `4b45f84636acc5cc02cd5ac493e4c1bcce4d63484cadfac09a298c9fbab67f13`; it only samples/logs the stock report's existing boundaries and evaluation results.

Windows 11, Intel i7-10700KF, 8 cores / 16 logical processors, 32 requested Rayon threads (oversubscribed); physical memory 31.92 GiB. The bundled `flop_srp.toml` and `flop_3bp.toml` from this snapshot were used with `Ks7h2d`, target replaced by `max_iterations = 3` and `check_every = 3`, and `threads = 32`, matching the startup cases in [prior evidence](../report-builder-metadata-20261122/README.md). Generated config SHA-256: SRP `caf2829621568a5ed259222bca1395339d89e58bcc26deeada56c2a475681117`; 3-bet `bac1da1934b72808c51c309050cc7739323193715be1565f57eec156690aa7c3`. This is three iterations, not convergence. No commercial data.

To reproduce in Git Bash from the repository root, with no concurrent heavy jobs and sufficient free RAM:

```sh
mkdir -p runs/p1-wave4-memory/source
git archive bd974be6104b3ff5a88115601c16aae71e751663 | tar -xf - -C runs/p1-wave4-memory/source
cargo build --release -p cli --no-default-features -j 2 --manifest-path runs/p1-wave4-memory/source/Cargo.toml --target-dir runs/p1-wave4-memory/target-baseline
git apply --directory=runs/p1-wave4-memory/source experiments/p1-improve-2026-11/report-phase-memory-20261122/instrument.patch
cargo build --release -p cli --no-default-features -j 2 --manifest-path runs/p1-wave4-memory/source/Cargo.toml --target-dir runs/p1-wave4-memory/target-instrumented
python experiments/p1-improve-2026-11/report-phase-memory-20261122/measure.py runs/p1-wave4-memory/target-baseline/release/solvers.exe runs/p1-wave4-memory/target-instrumented/release/solvers.exe
```

Check `runs/p1-continuation/stop` before building; the driver checks it before each process and during execution, killing the child if it appears. It requires at least 9 GiB currently available before each process and aborts below 4 GiB during execution. Runs were sequential; minimum sampled system available RAM was 9,594.5 MiB for SRP baseline and 9,638.3 MiB for SRP instrumented, 11,341.3/11,214.7 MiB for 3-bet. These are sampled values, not a guarantee between samples. Full local scratch results, CSV, stderr, generated configs, binaries, snapshot and 100 ms samples are in `runs/p1-wave4-memory/` (ignored, not durable); this document retains compact observations.

## Results

Times are individual runs, not statistically comparable benchmarks. Process wall extends through CSV file delivery and process exit. MiB = 2^20 bytes. Whole-process OS peak is the last observed cumulative `PeakWorkingSetSize` in 100 ms external samples; it can miss a later peak during the last sampling gap. Instrumented boundary peak is the OS cumulative peak since process start, not a peak reset for that phase. Boundary working set is instantaneous; `private_commit` is Windows process private committed bytes, not reserved virtual address space or logical arena bytes.

[Matched CSV rows, exact phase markers and all OS samples](results-windows.json), with command paths reduced to basenames. Process wall includes waiting for exit detection at the 100 ms sampling cadence.

| Workload | baseline wall s / observed peak MiB | instrumented wall s / observed peak MiB | logical arena MiB |
|---|---:|---:|---:|
| Wide SRP | 3.747 / 4072.19 | 3.019 / 4058.38 | 3791.51 |
| Independent 3-bet | 2.458 / 2344.47 | 2.672 / 2340.81 | 2070.16 |

The following in-process exact boundary samples are in order. Time is seconds since the first boundary, excluding process startup and preflight. `peak` is cumulative, not phase-local.

| Workload / boundary | t s | current WS MiB | cumulative peak MiB | private commit MiB |
|---|---:|---:|---:|---:|
| SRP before game construction | 0.000 | 10.40 | 10.40 | 6.06 |
| SRP after game construction | 0.281 | 110.56 | 225.78 | 109.72 |
| SRP after arena allocation / prefault | 0.358 | 3902.09 | 3902.09 | 3908.66 |
| SRP after CFR, before final evaluation | 1.792 | 4024.68 | 4024.68 | 4036.03 |
| SRP after final evaluation | 2.257 | 4056.31 | 4056.31 | 4064.59 |
| SRP after report-row computation, before solver drop | 2.296 | 4058.38 | 4058.38 | 4064.59 |
| 3-bet before game construction | 0.000 | 10.30 | 10.30 | 5.89 |
| 3-bet after game construction | 0.906 | 233.66 | 531.74 | 232.44 |
| 3-bet after arena allocation / prefault | 0.943 | 2303.86 | 2303.86 | 2306.67 |
| 3-bet after CFR, before final evaluation | 1.756 | 2332.95 | 2332.95 | 2337.45 |
| 3-bet after final evaluation | 2.048 | 2340.74 | 2340.74 | 2345.71 |
| 3-bet after report-row computation, before solver drop | 2.062 | 2340.80 | 2340.80 | 2345.71 |

The boundary after game includes dropping builder metadata and `trim_builder_heap`; its cumulative peak includes transient construction. Allocation includes the storage backend's first touch; this measurement cannot split the two. The after-CFR sample includes solver setup; target was absent so the final evaluation happens after CFR. Report-row computation includes root average frequencies and equity; CSV rendering, writing, and solver teardown occur after the final marker and are included only in process wall and external sampling. None of these samples measures reserved virtual address bytes or a phase-local high-water mark; brief transients and any final sampling gap are unresolved.

All non-`wall_s` CSV cells and exact stderr bytes after removal of the `PHASE_MEMORY` lines matched the uninstrumented baseline for each case. Both emitted only `warning: no stop target: runs until max_iterations or max_time`. SRP output: iterations 3, NashConv 35.2062, EV OOP/IP -3.02910/7.67098, OOP equity 0.438425, `check`/`bet 1.815` frequencies 0.579851/0.420149. 3-bet: iterations 3, NashConv 51.3315, EV 11.4166/8.96269, equity 0.592556, `check`/`bet 4.5`/`bet 12.6`/`bet 27.45` frequencies 0.348204/0.153134/0.235905/0.262756.

The instrumentation measured the existing native `Solver::evaluate()` output, not copied prior BR evidence and not a second evaluation. On its raw game-payoff basis it returned EV0/EV1 and per-seat BR gains respectively -5.5290960760/5.1709788873 and 17.0721972425/18.1339992313 for SRP; 0.4165780854/-2.0373057618 and 37.1140502086/14.2174157064 for 3-bet. The report rebases EV to the subgame-start basis, hence these raw EVs differ from CSV. The native evaluator returns gains, not separate CSV BR columns; no such columns are asserted.

## Liveness investigation and limits

For both workloads the instantaneous working-set jump at allocation is approximately the logical arena size and the arena remains resident at the last sampled row boundary. In `hu-engine/src/storage/f32.rs`, F32 storage owns two equally sized vectors, regrets and full strategy sums; `Solver::new` allocates both and first-touches them. The report keeps the solver alive through evaluation and row computation. The separate `release_regrets` facility exists, but the unprofiled query path does not invoke it. `Storage::state` would clone both vectors, but the examined report path does not call it; no full arena duplication is demonstrated by these measurements. Investigate lifetime of regrets after the last CFR step if a later optimization is warranted, while preserving all average strategies, full-tree native BR semantics and report equivalence. This observation alone does not establish that releasing regrets is safe for all solver APIs, that Windows returns the memory immediately, or that it reduces peak RSS: the prior CFR/BR phases have already reached nearly the final peak. No production behavior was changed, and no performance acceptance is claimed.

Dropping regrets **only after the final CFR step** cannot erase the high-water mark already reached. Between `after_cfr_before_evaluation` and `after_report_row_before_solver_drop` the recorded cumulative peak grew by 33.70 MiB on SRP and 7.85 MiB on 3-bet. Even eliminating all of that later growth would trim less than 1% of the peak **up to the last marker** on either case; late release could still reduce residency. This bound does not cover unobserved work after the last marker. A substantial peak reduction needs an earlier change. Test whether any average-strategy storage is truly redundant while updates are live, rather than counting both full vectors as removable.
