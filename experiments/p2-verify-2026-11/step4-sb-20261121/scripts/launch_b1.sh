#!/usr/bin/env bash
# Start one Spot run of job_b1.sh through aws_run.sh (Step 4: B1, B2 or SA, whichever stage the spec folder is for).
# Local use only. The launcher stays in the foreground until the job is done or the deadline passes; it deletes the
# instance and its launch template on every exit (aws_run.sh). Spot only, us-east-2, one instance.
#
# usage (Git Bash): bash launch_b1.sh NAME HOURS "TYPES" SPEC_DIR OUT_ROOT [MAX_MINUTES]
#   NAME         run name (letters, digits, - and _; also the instance's Name tag); output goes to OUT_ROOT/NAME
#   HOURS        the launcher's deadline in hours (a positive integer): the instance is deleted when it passes,
#                relaunches after a reclaim included
#   TYPES        instance types, e.g. "c7a.8xlarge"
#   SPEC_DIR     one stage folder written by make_b1_specs.py (stage.json, split.env, steps.tsv, refs.tsv,
#                K1/ K3/ K6/ matrix-variants.json)
#   OUT_ROOT     folder for outputs (e.g. E:\solvers-data\p2-verify\step4\b1\cloud as /e/solvers-data/...)
#   MAX_MINUTES  the instance shuts itself down this many minutes after the first start of the job
#                (default: HOURS x 60 - 10, never more than HOURS x 60)
# environment:
#   INPUTS   folder with p1-K1/input, p1-K3/input, p1-K6/input (default /e/solvers-data/hind/runs/abs2)
#   ZONES    optional availability zones, e.g. "us-east-2c"
#   WT       the worktree whose crates are built on the instance (default: the worktree holding this script)
#   CHECK_ONLY=1   prepare the upload folder and stop before any AWS call
# RESUME=1 is always set: after a reclaim the results downloaded so far go up again and finished steps are skipped
# (stores are not downloaded, so the references a pending step needs are trained again by matrix_run).
# The spec folder's refs.tsv lists the reference stores (a source file on this PC per row) that are uploaded.
set -euo pipefail
[[ $# -ge 5 ]] || { sed -n '2,26p' "$0"; exit 2; }
name=$1; hours=$2; types=$3; spec=$4; root=$5; maxmin=${6:-}
[[ $name =~ ^[a-zA-Z0-9_-]+$ && $hours =~ ^[1-9][0-9]*$ ]] || { echo 'bad NAME or HOURS' >&2; exit 2; }
if [[ -z $maxmin ]]; then maxmin=$(( hours * 60 - 10 )); fi
[[ $maxmin =~ ^[1-9][0-9]*$ ]] && (( maxmin <= hours * 60 )) || { echo 'MAX_MINUTES must be a positive integer not above HOURS x 60' >&2; exit 2; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
wt=${WT:-$(cd "$here/../../../.." && pwd)}
inputs=${INPUTS:-/e/solvers-data/hind/runs/abs2}
[[ -f $spec/split.env && -f $spec/stage.json ]] || { echo "no stage folder: $spec" >&2; exit 2; }
# shellcheck disable=SC1091
source "$spec/split.env"
[[ ${LAUNCHABLE:-0} == 1 ]] || { echo "stage $STAGE is not launchable (check-only stage, or reference stores missing)" >&2; exit 2; }
[[ -d $wt/experiments/p2-abstraction-2026-11/bench/aws && -f $wt/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh ]] || { echo "worktree not found: $wt" >&2; exit 2; }
out=$root/$name
up=$out/upload
[[ ! -e $up ]] || { echo "$up exists: choose a new NAME. To continue an earlier run, pack its downloaded results (tar -czf SPEC_DIR/resume.tgz -C OLD_RUN/aws results) and start under a new NAME" >&2; exit 2; }
mkdir -p "$up" "$out/tmp"

extras=()
first=
for c in $CONDS; do
  in=$inputs/p1-$c/input
  [[ -f $in/eval-tree.toml && -f $in/profile.json && -f $spec/$c/matrix-variants.json ]] || { echo "missing input or spec for $c" >&2; exit 2; }
  files=(eval-tree.toml profile.json bands.txt)
  for f in "$in"/lines-*.txt "$in"/flops-*.txt; do files+=("$(basename "$f")"); done
  tar -czf "$up/b1-input-$c.tgz" -C "$in" "${files[@]}"
  cp "$spec/$c/matrix-variants.json" "$up/matrix-variants-$c.json"
  extras+=("$up/b1-input-$c.tgz" "$up/matrix-variants-$c.json")
  if [[ -z $first ]]; then first=$in; else
    for t in v2-f32-t32-r32.postcard v2-f128-t128-r128.postcard; do
      cmp -s "$first/$t" "$in/$t" || { echo "$t differs between conditions: the job assumes one shared table" >&2; exit 2; }
    done
  fi
done
cp "$first/v2-f32-t32-r32.postcard" "$first/v2-f128-t128-r128.postcard" "$up/"
extras+=("$up/v2-f32-t32-r32.postcard" "$up/v2-f128-t128-r128.postcard")

# Reference stores trained earlier (refs.tsv: flat cond band index variant source).
if [[ -s $spec/refs.tsv ]] && (( $(wc -l < "$spec/refs.tsv") > 1 )); then
  printf 'flat\tcond\tband\tindex\tvariant\n' > "$up/b1-refs.tsv"
  while IFS=$'\t' read -r flat cond band index variant source; do
    [[ $flat != flat ]] || continue
    [[ $source != MISSING && -f $source ]] || { echo "reference store not found: $cond $band $index $variant ($source)" >&2; exit 2; }
    cp "$source" "$up/$flat"
    printf '%s\t%s\t%s\t%s\t%s\n' "$flat" "$cond" "$band" "$index" "$variant" >> "$up/b1-refs.tsv"
    extras+=("$up/$flat")
  done < "$spec/refs.tsv"
  extras+=("$up/b1-refs.tsv")
fi
{ cat "$spec/split.env"; echo "MAX_MINUTES=$maxmin"; } > "$up/b1-options.env"
extras+=("$up/b1-options.env")
cp "$wt/experiments/p2-abstraction-2026-11/bench/aws/matrix_run.py" "$here/matrix_keep.py" "$up/"
extras+=("$up/matrix_run.py" "$up/matrix_keep.py")
if [[ -s $spec/resume.tgz ]]; then cp "$spec/resume.tgz" "$up/resume.tgz"; extras+=("$up/resume.tgz"); fi
cp "$spec/stage.json" "$spec/steps.tsv" "$out/"
echo "upload folder ready: $(ls "$up" | wc -l) files, $(du -sh "$up" | cut -f1); stage $STAGE, split $SPLIT, MAX_MINUTES=$maxmin, deadline ${hours} h"
[[ ${CHECK_ONLY:-0} != 1 ]] || { echo 'CHECK_ONLY: stopping before any AWS call'; exit 0; }

cd "$wt"
TMPDIR=$out/tmp ZONES="${ZONES:-}" AWS_PROFILE=solvers-spot RESUME=1 REGIONS=us-east-2 INSTANCE_TYPES="$types" \
  bash experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh "$name" "$hours" "$out/aws" \
  "$here/job_b1.sh" "${extras[@]}" > "$out/launcher.stdout" 2>&1 && rc=0 || rc=$?
# The S0 reference stores trained on the instance travel in final.tgz (keep/): unpack them next to the results.
if [[ -s $out/aws/final.tgz ]]; then
  mkdir -p "$out/final"
  tar --force-local -xzf "$out/aws/final.tgz" -C "$out/final" keep > "$out/unpack.log" 2>&1 || echo "unpacking keep/ failed (see unpack.log)" >&2
fi
exit "$rc"
