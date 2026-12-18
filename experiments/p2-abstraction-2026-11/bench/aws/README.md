# Phase 3 P1 reference jobs

Keep the tree, profile, selection, generated configurations, evaluation tree
and outputs under ignored `runs/` or `.cache/`; do not commit or publish them.
The launch command uploads the generated inputs to the user's Spot instance;
assess this against the applicable local-only policy before launching.

From the repository root, after the corresponding reference job finishes:

```bash
n=5                                  # replace with 1 through 6
base=experiments/p2-abstraction-2026-11
run=runs/abs2/p1-K$n
mkdir -p "$run/ref"
tar -xzf "runs/abs2/ref-aws/K$n/final.tgz" -C "$run/ref"
profile="$run/ref/results/K$n/B.profile.json"
python "$base/bench/select_lines.py" "$base/trees/K$n.toml" "$profile" \
  --out-dir "$run/selection" --count 36
python "$base/bench/p1_tasks.py" "$base/trees/K$n.toml" "$profile" \
  "$run/selection/selection.json" --out-dir "$run/input"
cp "$run/input/eval-tree.toml" "$run/K$n-raise.toml"
tar -czf "$run/p1-input.tgz" -C "$run/input" .
```

If the reference archive has a different top-level directory, point `profile`
to its extracted `K$n/B.profile.json`. Every P1 configuration uses the `raise`
menu (one bet size and the specified raise sizes and street aggression caps).
The evaluation tree preserves the original preflop rules and replaces postflop
rules with the identical menu; train and diagnose L1 on this tree, using the
reference profile from the original tree. Default shared per-band flop lists
are 16 limp/SRP, 32 3-bet, and 64 4/5-bet; all lines in a band use the same
list. `--flops srp=8` (and analogous band overrides) redraws a deterministic
shared list. `--max-time` defaults to `3m`; `--target` overrides the leaf
solver default of `0.3%pot` for cash.

`p1_tasks.py` also accepts `--menu same` to use the source tree's own
postflop rules. Its `eval-tree.toml` is the unchanged source tree, and the
task names still end in `-raise`: the evaluator uses that suffix to locate the
one-size truth for the evaluated L1 menu. The TSV menu field is `same`.
The other named menus of `p1_leaf.MENUS` (`b33`, `b75`, `r100`: 33% or 75% bets,
or a single 100% raise, otherwise like `raise`) work like `raise`, and their
`eval-tree.toml` ends with that menu.
`--menu gtow --local-menus PATH` uses the local-only GTO-Wizard-derived menu
module: one preflop raise selects `gtsrp`, two select `gt3bet`, and three or
more select `gt4bet`; limped lines have no task. Menu rules are embedded in
the generated configs. Keep the module, configs and outputs local-only and
review the applicable data policy before uploading them.

Repeat `--only BAND:I[,I...]` to generate tasks/configs for selected
one-based indices within each band's full line list, e.g.
`--only srp:1,2 --only 3bet:4`. The reach, profile, line, flop and band
outputs remain complete. Use a fresh output directory for each task set.

Launch one condition only after checking the inputs, data handling, budget and
estimated duration (this command launches a billable Spot instance):

```bash
printf 'P1_JOBS=8\nP1_THREADS=4\n' > "$run/p1-options.env"
AWS_PROFILE=solvers-spot RESUME=1 REGIONS='us-east-2' \
INSTANCE_TYPES='c7a.8xlarge m7a.8xlarge' \
bash experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh \
  "p1-K$n" 10 "$run/aws" "$base/bench/aws/job_p1.sh" \
  "$run/p1-input.tgz" "$base/bench/aws/p1_run.py" "$run/p1-options.env"
```

Eight concurrent four-thread solves are chosen to keep the 32 cores busy with
small one-size flop solves; the per-solve thread scaling was not measured.
`p1_run.py` admits a solve only while the sum of `solvers validate --resources`
estimates (+15% and 512 MiB each) fits 85% of MemTotal (`--memory-budget-gib`
overrides; 0 disables); a solve larger than the budget runs alone. On
2026-11-07, before this admission, the K4 and K2 jobs lost flops of their
deep lines (9-15 GB per solve) to the OOM killer when eight started together on
a 64 GiB `c7a.8xlarge`.

`c7a`/`m7a` (Zen4) give 32 physical cores per 8xlarge at about the price of
`c6a`/`c6i` (16 cores, 32 threads); on 2026-11-06 the K1 reference ran 1.5x
faster per iteration on `c7a` than on `c6i`, and `c6a`/`c6i` in us-east-2 and
sa-east-1 were reclaimed every 30-90 minutes.

Ten hours is a deadline, not a completion guarantee: setup and builds,
reclaims, actual profiles, solver convergence and machine speed matter. The job
builds only the release P1 CLI; writes atomic per-flop JSON under
`results/out/NAME/`; and makes `final.tgz`, `ALL_DONE` and progress markers.
The launcher downloads results every 300 seconds. With `RESUME=1`, a reclaimed
instance restores downloaded results; only complete JSON with a matching input
fingerprint is skipped. The binary hash is recorded per flop but does not
invalidate it: `.cargo/config.toml` builds with `target-cpu=native`, so a
replacement VM of another CPU type produces different bytes from the same source.
Unfinished or not-yet-downloaded work is
rerun. An optional uploaded `p1-options.env` may set `P1_THREADS` and
`P1_JOBS`; their product should fit available vCPUs, and memory is admitted as
above. The default is one solve using all vCPUs. `P1_THREADS` is part of each
flop's fingerprint: change only `P1_JOBS` when resuming. For a fresh launch that
continues an earlier run, upload `resume.tgz` made with
`tar -czf resume.tgz -C OLD_OUT results` (the launcher's `RESUME=1` only packs
results after a reclaim within one launcher process).

## S3 checkpoints for Spot reclaims

Set a unique prefix per compatible job and keep it across relaunches:

```bash
AWS_PROFILE=solvers-spot RESUME=1 REGIONS='us-east-2' \
INSTANCE_TYPES='c7a.8xlarge m7a.8xlarge' \
CKPT_S3=s3://$BUCKET/my-run \
INSTANCE_PROFILE=solvers-spot-ckpt CKPT_SYNC_SECONDS=300 \
bash experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh \
  "p1-K$n" 10 "$run/aws" "$base/bench/aws/job_p1.sh" \
  "$run/p1-input.tgz" "$base/bench/aws/p1_run.py" "$run/p1-options.env"
```

Without `CKPT_S3` the existing local-resume behavior remains unchanged.
`INSTANCE_PROFILE` is required for S3; `CKPT_SYNC_SECONDS` defaults to 300.
The helper restores local `resume.tgz` first, then overlays S3, and syncs
`results/` periodically and once after the job; see `results/ckpt-sync.log`.
Sync failures are logged, not fatal. Checkpoints are not transactional across
files; a reclaim can lose changes since the last successful upload. Atomic
solver state saves use a temporary file and rename, excluded during upload.
Long-running multipart uploads may fail if the file changes while uploading;
monitor the log and allow enough time for multi-GB state uploads. The reference
job puts state files in results only when S3 is enabled; local result downloads
and final archives then also include them and may take substantial time.
Matrix and P1 jobs resume their completed results as above.

`BUCKET` is the name of the private us-east-2 bucket,
`solvers-spot-ckpt-<account id>`; the name itself stays out of the repository.
The bucket blocks public
access, expires objects after 14 days and aborts incomplete multipart uploads
after one day. Instance profile/role `solvers-spot-ckpt` has bucket-only
access. User `solvers-spot` has the managed `solvers-spot-ckpt-user` policy
for the bucket and passing this role only to EC2. The setup record is
`s3-ckpt-setup.sh`; it is intended for initial administrator setup, not
re-running over existing resources. S3 storage, requests, and transfers cost
extra; Spot and EBS continue billing while syncing. Avoid sensitive or
restricted inputs and outputs unless their cloud storage is authorized.
Remove a finished run's prefix explicitly (this deletes its checkpoints):

```bash
AWS_PROFILE=solvers-spot aws s3 rm "s3://$BUCKET/my-run/" --recursive --region us-east-2
```

For local execution of the same inner runner:

```bash
python "$base/bench/aws/p1_run.py" "$run/input" "$run/out" \
  --solvers /path/to/solvers --threads 4 --jobs 1
```

For evaluation, diagnose the L1 variants on `K$n-raise.toml` using each
`input/flops-<band>.txt` and the corresponding line lists; write diagnoses as
`<root>/<band>/<variant>/diag<i>.txt`. The campaign wrapper calls the unchanged
legacy evaluator with the generated band list and actual flop pots (including
antes). Pass the condition's evaluation tree to convert P1 exports from their
flop-state baseline to the L1 hand-start baseline. Cash results are percent
of flop pot; tournament results are percent of the hero's whole-pot ICM
prize-equity swing, including folded-seat and outside-field equity.

```bash
python "$base/bench/eval_p1.py" --bands "$run/input/bands.txt" \
  --reach "$run/input/reach.json" --tree "$run/input/eval-tree.toml" own --root /path/to/diagnoses \
  --p1 "$run/aws/results/out" --multi none \
  --json "$run/eval.json" --markdown "$run/eval.md"
```

Check `cap_hit` and `summary.nash_conv` before treating outputs as converged
ground truth. `bench_metric.Data` loaded the generated two-flop SRP smoke with
both seats and all 169 classes. The wrapper is necessary because the legacy
script hard-codes its band file and assumes no BB ante in its flop-pot helper.

## Planning estimate

Local K5 probe measurements used the raise menu, normal `0.3%pot` target,
three-minute cap and four threads: one SRP flop 20.260 s, one 3-bet flop
20.264 s, one 4-bet flop 15.828 s end-to-end; none hit the cap. This is only
one sample per band on a shared machine, not 32-vCPU AWS timing.

K1–K4 use the old 36-line/1,584-flop count and the unweighted mean of those
three timings (18.784 s/flop). K5 uses its 36-line probe selection: one limp,
six SRP, 18 3-bet and 11 4-bet lines, for 1,392 flops; limp is estimated at
the SRP rate. The final B profile may change the selection. Calculations assume
one sequential solve and omit setup, reclaims and cloud/local hardware effects.
K6 is not estimated.

| condition | assumed solves | estimated instance hours |
|---|---:|---:|
| K1 | 1,584 | 8.26 |
| K2 | 1,584 | 8.26 |
| K3 | 1,584 | 8.26 |
| K4 | 1,584 | 8.26 |
| K5 | 1,392 | 6.97 |

A K5 fixed-profile, fixed-line trunk smoke with the original probe profile and
the raise evaluation tree completed two iterations. A separate generated P1
smoke solved two shared SRP flops in 41.78 s, and its outputs loaded through
the evaluator's `bench_metric.Data`. Neither is a full L1 quality evaluation.

## Fixed-line L1 matrix

`job_matrix.sh` and `matrix_run.py` use the unmodified `p1_tasks.py` output:
`bands.txt`, its `lines-<band>.txt` and `flops-<band>.txt`, `eval-tree.toml`
and `profile.json`. Indices are one-based **within each band**, exactly as in
the evaluator. The job writes `results/out/<band>/own-<variant>/diag<i>.txt`
as soon as diagnosis completes. Supply this `out` as `--root` and use variant
names such as `own-s0`, with `--base own-s0`, in the evaluation command above.

Copy `matrix-variants.example.json` to an ignored location and choose the
variants deliberately; the example is not an experimental recommendation.
Each JSON variant has a unique `name`, `threads`, optional `depends_on`,
`train_flags` and `diag_flags` arrays, and an informational `memory_gib_hint`.
Flags are separate arguments; `{INPUT}`, `{PROFILE}`, and `{REFERENCE}` expand
to the flat input directory, profile, and same-line dependency snapshot.
The shared base is the Phase 1b olhv2 card recipe with `own:49` leaf groups,
32 training boards and 2,000 iterations. Later flags override those defaults;
changes affecting card mapping must be included in both flag arrays. The
example `sbn` depends on `s0`; `sbe` uses entry reach and needs no dependency.
Do not set a reference flag without a dependency. An optional top-level
`"lines": ["srp:1", "3bet:4", ...]` runs every variant on those lines only; the
indices stay those of the full line files, so the same evaluation command applies.

At most the available vCPU count is allocated across the specified thread
counts; memory hints are **not enforced**. Choose thread counts and concurrent
memory requirements conservatively: for example, eight 12-GiB hints do not fit
on a 64-GiB machine even though eight four-thread solves fit its 32 vCPUs.
The operator must adjust thread counts or instance capacity accordingly.
Each step records GNU time files and train/diagnosis logs. Input files, options,
both binary hashes, and diagnosis hashes are fingerprinted for resume. A missing
snapshot needed by an unfinished dependent causes its prerequisite to be rerun;
snapshots are removed after all variants for that line complete. Reclaims lose
work not yet downloaded by the launcher's five-minute sync.

After preparing `$run/input` as above, and obtaining the two EHS2 tables locally,
the following is the exact launch form (billable; do not execute without
reviewing data policy, budget and selected variants):

```bash
cp "$base/bench/aws/matrix-variants.example.json" "$run/matrix-variants.json"
tables=runs/abs2/phase1b-input # or another local directory containing both tables
AWS_PROFILE=solvers-spot RESUME=1 REGIONS='us-east-2' \
INSTANCE_TYPES='c7a.8xlarge m7a.8xlarge' \
bash experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh \
  "matrix-K$n" 10 "$run/matrix-aws" "$base/bench/aws/job_matrix.sh" \
  "$base/bench/aws/matrix_run.py" "$run/matrix-variants.json" \
  "$run/input/eval-tree.toml" "$run/input/profile.json" "$run/input/bands.txt" \
  "$run"/input/lines-*.txt "$run"/input/flops-*.txt \
  "$tables/v2-f32-t32-r32.postcard" "$tables/v2-f128-t128-r128.postcard"
```

Estimate core-hours by summing each step's `train.time` and `diag.time` elapsed
seconds multiplied by its configured thread count, then divide by 3,600 and
the instance vCPU count for an ideal lower-bound instance-hour estimate.
Diagnosis may not use all those threads, so this is only a rough planning proxy;
dependency stalls, memory, setup, uneven steps and reclaims add wall time.
Multiply estimated instance hours by the current Spot hourly price and add
storage and transfer costs. Actual elapsed instance time is authoritative.

### Local K5 plumbing smoke (2026-11-06)

Using `.cache/p2-abstraction-2026-11/probe-K5/A.profile.json`, a copy of the
existing K5 probe selection was reduced to its second leaf and renumbered
`L01`; inputs were generated with:

```text
python bench/p1_tasks.py trees/K5.toml PROFILE SELECTION --out-dir runs/abs2/matrix-smoke/input --flops srp=2
python -m pytest -q experiments/p2-abstraction-2026-11/bench/tests/test_matrix_run.py
```

The first command's `bench/` and `trees/` are under this campaign; `PROFILE`
and `SELECTION` are the local probe and reduced selection described above.
The tests reported `7 passed`. The inner runner used the release examples,
one SRP line, `s0` and `sbn`, two threads, four training boards, 20 iterations,
four diagnosis boards, one river, and two shared flops. On Windows the local
invocation substituted a Python `perf_counter` wrapper for GNU time (now built
in: `matrix_run.py --time none` writes only the wall clock); this did
not exercise the cloud bootstrap or GNU time itself. The first pass took 329.11
seconds including local table population; its markers show `s0` done before
`sbn` started. An immediate second invocation reran both steps (81.17 seconds),
because the stored input fingerprint differed; a third completed in 3.337
seconds without new `STEP_START` markers. On that second pass, s0 train/diag
took 21.701/14.406 seconds and sbn train/diag 25.614/14.466 seconds. The
fingerprint change on the first pass was not isolated; the third pass is the
observed resume skip, not a claim about reclaim behavior.

The same line and two flop samples were present in the previous P1 smoke.
Its `L02-raise` output was copied locally to `L01-raise` to match the reduced
selection's renumbering. `eval_p1.py` with `--bands`, `--reach`, variants
`own-s0 own-sbn`, `--base own-s0`, `--root` pointing at matrix `results/out`,
`--p1` pointing at the renamed local P1 copy, and `--multi none` exited 0 and
wrote JSON and Markdown. This verifies loading, not quality or convergence.

## Product trunk solve and own-range diagnosis

`job_product.sh` is an `aws_run.sh` job for flat uploaded product TOML
configs. Upload the `v2-f128-t128-r128.postcard` EHS2 table; optionally upload
the `t2-v1.bin` and `t3-v1-n4096-seed0.bin` trunk tables, otherwise the
product builds them. Diagnosis uses the 128-bucket table for both the base
abstraction and recommended L1 cards; the supplied configs use 128 buckets.
For each `NAME.toml`, upload `diag-NAME.tgz` containing `bands.txt`,
`lines-*.txt`, `flops-*.txt`, and `diag-lines.txt`. The latter contains one
`band index` pair per line, with band-local one-based indices into the
semicolon-separated line files. The job builds the product CLI and export
and diagnosis examples, recording versions and binary hashes in `build.log`.

The product's configured trunk defaults govern the solve. After it completes,
the job exports its own final profile and L1 postflop average and diagnoses
the selected lines sequentially using the pass-one own flop groups. Outputs
are under `results/NAME/diag/<band>/own-prod/diag<index>.txt`; use this
directory's parent as the evaluation root and `own-prod` as the variant.
Diagnosis and solve logs, GNU time reports and progress markers are retained.
The run directory and large postflop export remain under instance-local
`~/work/NAME/`, outside the periodic results download and final archive.
With `CKPT_S3` set, the job restores that work from `work/NAME/` under the
configured prefix, periodically syncs the run during solving, and syncs the
run and export after completion. Sync failures are logged in
`results/NAME/work-sync.log`, not fatal. A relaunch resumes available
checkpoints; work after the last successful sync may be lost. S3 sync is
non-transactional, as described above. Without S3, only downloaded results
survive a reclaim, so a missing checkpoint or export requires recomputation.

The ignored `runs/abs2/launch-p4.sh` prepares a launch for these Phase 4
inputs. The following commands are **billable** and upload local-only material;
run them only after reviewing data handling, budget and deadlines:

```bash
bash runs/abs2/gate.sh bash runs/abs2/launch-p4.sh 1 13
bash runs/abs2/gate.sh bash runs/abs2/launch-p4.sh 6 9
```
