#!/usr/bin/env bash
# Local-only: start one Spot run of the B0 bundles through aws_run.sh (it launches a billable instance; the
# instance is deleted when the job ends, when the deadline passes, or MAX_MINUTES after the job started).
# usage (Git Bash): bash launch_b0.sh NAME HOURS "TYPES" OPTIONS.env STAGE_DIR OUT_ROOT
#   NAME       run name (letters, digits, - and _; also the instance's Name tag)
#   HOURS      the launcher's deadline in hours: the instance is deleted when it passes (relaunches after a
#              reclaim included)
#   TYPES      instance types, e.g. "c7a.8xlarge"
#   OPTIONS    options file of job_stage_c.sh (the B0 b0.env): MAX_MINUTES=N and BUNDLES="NAME:JOBS:THREADS[:BEFORE] ..."
#   STAGE_DIR  folder with one folder per bundle (tasks.tsv, profile.json, configs/, flops-*.txt), made by stage_b0.py
#   OUT_ROOT   local output root; this run writes OUT_ROOT/NAME/ (upload/, aws/ with results/, launcher.stdout)
# Environment: ZONES (optional), AWS_PROFILE (default solvers-spot), REGIONS is fixed to us-east-2, RESUME=1 always
# (flops downloaded before a reclaim are skipped on the new instance), DRY_RUN=1 (stage the uploads and print what
# would run; no aws call, no network), WT (worktree root; default: derived from this script's location).
# The job script is the unchanged job_stage_c.sh of the n4 step (bundle names are free-form there). Only what the
# solves need goes up: the source, tasks.tsv, the profile, the configs and the flop lists. No bucket is used or named
# here; whatever aws_run.sh needs comes from its own environment handling.
set -euo pipefail
(( $# == 6 )) || { sed -n '2,20p' "$0" >&2; exit 2; }
name=$1; hours=$2; types=$3; options=$4; stage=$5; root=$6
[[ $name =~ ^[A-Za-z0-9_-]+$ ]] || { echo "bad NAME" >&2; exit 2; }
[[ $hours =~ ^[0-9]+$ ]] || { echo "HOURS must be a whole number" >&2; exit 2; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
wt=${WT:-$(cd "$here/../../../.." && pwd)}
[[ -f $wt/experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh ]] || { echo "worktree not found: $wt" >&2; exit 2; }
job=experiments/p2-verify-2026-11/n4-size-bracket-20261119/scripts/job_stage_c.sh
runner=experiments/p2-abstraction-2026-11/bench/aws/p1_run.py
[[ -f $wt/$job && -f $wt/$runner ]] || { echo "job script or runner missing in $wt" >&2; exit 2; }
# the bundles of this run are the ones the options file names
bundles=$(bash -c 'source "$1"; echo "${BUNDLES:-}"' _ "$options")
maxmin=$(bash -c 'source "$1"; echo "${MAX_MINUTES:-}"' _ "$options")
[[ -n $bundles && -n $maxmin ]] || { echo "options file needs BUNDLES and MAX_MINUTES" >&2; exit 2; }
root=$(mkdir -p "$root" && cd "$root" && pwd)
out=$root/$name
[[ ! -e $out/aws/results ]] || { echo "$out/aws/results exists: use a new NAME (or remove it) so that old results are not mixed in" >&2; exit 2; }
mkdir -p "$out/upload"
cp "$options" "$out/upload/stage-c-options.env"
extras=()
for item in $bundles; do
  b=${item%%:*}
  [[ -d $stage/$b ]] || { echo "bundle folder missing: $stage/$b" >&2; exit 2; }
  (cd "$stage/$b" && tar -czf "$out/upload/p1-input-$b.tgz" tasks.tsv profile.json configs flops-*.txt)
  extras+=("$out/upload/p1-input-$b.tgz")
done
if [[ -s $stage/resume.tgz ]]; then cp "$stage/resume.tgz" "$out/upload/resume.tgz"; extras+=("$out/upload/resume.tgz"); fi
mkdir -p "$root/tmp"
echo "bundles: $bundles; MAX_MINUTES=$maxmin; deadline ${hours} h; types: $types; uploads in $out/upload"
cd "$wt"
cmd=(env TMPDIR="$root/tmp" ZONES="${ZONES:-}" AWS_PROFILE="${AWS_PROFILE:-solvers-spot}" RESUME=1 REGIONS=us-east-2 INSTANCE_TYPES="$types"
  bash experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh "$name" "$hours" "$out/aws" "$job" "${extras[@]}" "$runner" "$out/upload/stage-c-options.env")
if [[ ${DRY_RUN:-0} == 1 ]]; then
  echo "DRY_RUN: would run in $wt:"; printf '  %q' "${cmd[@]}"; echo
  exit 0
fi
"${cmd[@]}" > "$out/launcher.stdout" 2>&1
