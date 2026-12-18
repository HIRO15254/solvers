# Phase 1b: frozen relative reach, AWS Spot

Do not launch until the estimate is approved. The tree, fixed profile, and group inputs are local-only; never commit them or the upload list. Launch from the main checkout only after it is fast-forwarded to the agreed source including the reach and performance changes. `aws_run.sh` archives the source in its own checkout. The separately uploaded `phase1b-before-src.tar` is `git archive cf57559a` (Cargo.toml, Cargo.lock, crates, examples, .cargo, third_party).

## Matrix

The six lines are SRP 1 and 4, 3bet 9 and 13, 4bet 6 and 15. Seeds are 1; four threads per run. The exact lines, per-line group arguments, 16x4 opponent-relative levels, 2.5:2 low-SPR rule, fixed profile, and per-band 16/32/64 flop lists with 2048 boards and four rivers follow `runs/abs2/phase1b-s0.sh` and `runs/sc-x/run-r16.sh`.

| output name | reach | boards × iterations | lines |
|---|---|---:|---:|
| own-olhv2 | current (new binary; retained P2L1AVG2 reference) | 32 × 2000 | 6 |
| own-sbe-b32, own-sbe-b128, own-sbe-i8k | entry | 32 × 2000, 128 × 2000, 32 × 8000 | 6 each |
| own-sbn-b32, own-sbn-b128, own-sbn-i8k | reference, per-line own-olhv2 | same three | 6 each |
| own-sbn-no-spr | reference, no low-SPR rule (16x4 everywhere) | 32 × 2000 | 6 |
| own-olhv2-i8k | current | 32 × 8000 | SRP 1, 3bet 9, 4bet 15 |

Total 51 train+diagnose steps. All six references finish before any reference-mode step; all 32×2000 steps finish before the 4× steps. Fixed-mode diagnostics use the fixed profile as entry profile. Each step publishes its evaluation-layout diagnostic directly to `results/out` as soon as it finishes, so the next 300-second download can supply partial results. Each process writes train and diag logs and GNU time `-v` files; binary SHA-256 hashes are in `results/binaries.sha256`. The six reference averages are retained. Eight steps run concurrently with four threads each. Local line-13 fixed-profile peaks were approximately 2.9 GiB private at 32 boards and 3.24 GiB at 128 boards; reference-mode memory is not yet measured. Each process is capped at 6 GiB virtual address space, giving at most 48 GiB aggregate process address space plus OS/cache. Virtual address space is not RSS or private bytes; allocator reservations can hit this cap despite lower measured private memory. Failure is explicit. Check actual peak RSS in the `.time` files.

Before all Phase 1b steps, the instance runs I7 scaling in isolation: six full 6max_20bb five-iteration solves (8/16/32 threads, one before/after pair each). There is no line-13 scaling block. `perf/` holds logs, time -v, JSONs and markers; after has `MW_PREFLOP_L1_TIMINGS=1`. The before source is cf57559a, after is the launch checkout. Both builds are release builds. Logs include the solve-phase lines; time files give wall, CPU and maximum RSS.

## Local command-flow smoke

On SRP 1, the `--step` path in this job ran current, entry and reference in that order with 4 training boards, 20 iterations, two threads and the first four SRP diagnostic flops (the other diagnostic settings were unchanged). The existing `E:/solvers-wt/l1-reach` release examples were used; no build was needed. Current train/diagnose took 16/15 s, entry 16/16 s, reference 16/18 s; all exited zero. The reference step consumed the current step's retained average and both fixed diagnostics used the fixed entry profile. Logs and timing files are local-only under `runs/abs2/phase1b-smoke/srp/own-{olhv2,sbe-b32,sbn-b32}/`. Windows had no GNU `/usr/bin/time`, so the smoke used `TIME_CMD=runs/abs2/phase1b-time.sh`, a local wall-clock adapter; cloud uses GNU time and records CPU and RSS. These tiny timings do not estimate full-run memory or wall time.


## Estimate, not a benchmark

Earlier busy-desktop training observations: 32×8000 4bet 6 = 3418 s, 128×2000 3bet 13 = 7840 s, 32×8000 3bet 13 = 8833 s, on roughly 1.7–4.8 busy cores. Assume a run with four dedicated cores is at least as fast; this is an assumption, not a cloud measurement, and the 32 vCPUs include SMT siblings. Approximate a 32×2000 job as one-quarter of a 32×8000 job: 0.24–0.61 h; a 32×8000 job 0.95–2.45 h; and 128×2000 about 2.18 h. For 24, 15 and 12 jobs respectively this is roughly 46–78 single-job wall-hours. At eight-way concurrency the ideal is **5.75–9.75 instance-hours**; allow for reference/32×2000 barriers, FIFO scheduling, diagnosis and uneven packing: approximately **6–12 instance-hours** for the matrix.

I7 now has only six full solves: approximately **0.2–0.4 h**, plus **0.3–0.6 h** for provisioning, two builds and staging. Combined planning range **6.5–13 instance-hours** is **$1.50–$2.99 at $0.23/h** or **$3.90–$7.80 at $0.60/h**, excluding EBS, transfers and lost work on reclaim. This is not a guarantee of the $2 phase cap; at $0.60/h even the low estimate exceeds it. A 24-hour launcher deadline provides contingency, not a cost cap. Price-capacity-optimized placement considers both price and capacity; it does not guarantee the cheapest eligible type. Check actual launch price and obtain approval before starting.

## Launch (executed 2026-11-06)

Approved as C7 (cap $3). Launched in Git Bash from the main checkout with the launcher of the clean `E:/solvers-wt/base` checkout at `36c706d3` (= `abs2/base`, now also `goal/efficiency-2026-10-08`), so `src.tar` is that commit. `runs/abs2/phase1b-upload-files.txt` is the local-only newline-delimited list of staged files, including the two EHS² caches and before-source tar. AWS calls use the non-root IAM profile `solvers-spot`. `c6a.8xlarge` and `c6i.8xlarge` scored 3 in all three candidate regions; the tie goes to the cheapest region (sa-east-1, about $0.21/h at launch). The 13-hour deadline caps the instance cost near $3.

```bash
mapfile -t files < runs/abs2/phase1b-upload-files.txt
AWS_PROFILE=solvers-spot INSTANCE_TYPES='c6a.8xlarge c6i.8xlarge' RESUME=1 \
  bash E:/solvers-wt/base/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh \
  phase1b 13 runs/abs2/phase1b-aws experiments/p2-abstraction-2026-11/bench/aws/phase1b/job.sh "${files[@]}"
```

Relaunch (2026-11-06 12:21Z): `c6a`/`c6i` were reclaimed every 30–90 minutes, so 4x steps (25–145 minutes each) could not finish. After 22 steps had completed, the first runner was stopped and the job was relaunched on Zen4 `c7a.8xlarge`/`m7a.8xlarge` (32 physical cores per instance) in us-east-2, resuming from the downloaded results (`runs/abs2/phase1b-resume2/resume.tgz`, passed as an upload) with `lines-4x.txt` ordering the 4x stage `4bet 6`, `4bet 15`, `3bet 13`, `3bet 9`, `srp 4`, `srp 1` (low-SPR lines first). The relaunch also adds `olhv2-no-spr` (S0 without the SPR rule) on the two 4-bet lines: `sbn-no-spr` there failed with `L1 average leaf … layout mismatch` because its S0 reference had the SPR rule's leaf layout. Elsewhere no leaf is below SPR 2.5, so the layouts coincide and `sbn-no-spr` keeps the S0 reference.

```bash
AWS_PROFILE=solvers-spot RESUME=1 REGIONS='us-east-2' INSTANCE_TYPES='m7a.8xlarge c7a.8xlarge' \
  bash E:/solvers-wt/base/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh \
  phase1b 6 runs/abs2/phase1b-aws2 experiments/p2-abstraction-2026-11/bench/aws/phase1b/job.sh "${files[@]}" \
  runs/abs2/phase1b-input/lines-4x.txt runs/abs2/phase1b-resume2/resume.tgz
```

The runner downloads `results/` every 300 s and relaunches after a reclaim with the last download. Completed matrix steps have checksum markers covering diagnostics and any reference average; incomplete or inconsistent steps are rerun. In-progress work since the last successful download is lost. I7 completion markers skip completed individual measurements. Build and table setup repeat after a reclaim. References and diagnostics are stored directly in `results/out`, so they participate in downloads; watch storage/network overhead. `ALL_DONE` is written only after `final.tgz` exists; `JOB_FAILED` is terminal. A launcher deadline can expire without a final archive; inspect `vm.log` and `results/progress.txt`.

## Download and evaluate

The relaunched runner downloads `runs/abs2/phase1b-aws2/final.tgz` on success. It contains `results/out/<band>/own-<name>/diag<index>.txt` and `results/perf/`; extract to a scratch directory. To install diagnoses in the existing evaluator layout without overwriting other variants:
Before completion, the last downloaded `runs/abs2/phase1b-aws2/results/out/` has the same layout and can be copied instead. A variant missing a selected line is omitted for the whole band, so restrict `--lines` to the available diagnoses when evaluating a partial download.


```bash
mkdir -p runs/abs2/phase1b-downloaded
tar -xzf runs/abs2/phase1b-aws2/final.tgz -C runs/abs2/phase1b-downloaded
cp -R runs/abs2/phase1b-downloaded/results/out/. .cache/p2-trunk/gtow-fixed/leaf-own/l1/own/
python experiments/p2-method-2026-10/gtow-fixed/results/abs-level/eval_level.py \
  own-olhv2 own-sbe-b32 own-sbe-b128 own-sbe-i8k own-sbn-b32 own-sbn-b128 own-sbn-i8k own-sbn-no-spr own-olhv2-i8k \
  --base own-olh --lines srp:1,4 --lines 3bet:9,13 --lines 4bet:6,15
```

The evaluator requires its existing local P1, multi-size P1 and reach inputs. `own-olhv2-i8k` only has the three failed S0 lines; evaluate it separately with `--lines srp:1 --lines 3bet:9 --lines 4bet:15` because a variant missing a selected line is omitted for the whole band. `own-olhv2-no-spr` exists only on the two 4-bet lines; evaluate it with `--lines 4bet:6,15`. The other names cover all six lines. Existing `own-olh` remains the requested baseline; `own-olhv2` shows new-binary S0 separately.
