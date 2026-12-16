#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for Stage C: several P1 input bundles solved
# one after another on one Spot instance. It is experiments/p2-abstraction-2026-11/bench/aws/job_p1.sh with a
# self-shutdown, one output folder per bundle and per-bundle jobs and threads.
#
# Uploaded extras: p1_run.py, stage-c-options.env and one p1-input-NAME.tgz per bundle (the layout job_p1.sh
# describes: tasks.tsv, profile.json, configs/, the flop files). Start the launcher with RESUME=1: the flops
# whose result was downloaded before a reclaim are skipped (same fingerprint), so a reclaim loses the solves in
# flight only.
#
# stage-c-options.env (shell assignments):
#   MAX_MINUTES=N   (this instance shuts itself down, and so terminates, N minutes after the job starts)
#   BUNDLES="NAME:JOBS:THREADS[:BEFORE] ..."
#                   (solved in this order with p1_run.py --jobs JOBS --threads THREADS. BEFORE, when given and
#                    not 0: the bundle is started only if fewer than BEFORE minutes have passed since the first
#                    job start of this run, relaunches included; otherwise it is skipped and noted.)
#
# Outputs: results/out-NAME/TASK/FLOP.json with the per-flop logs, results/runner-NAME.log, results/progress.txt.
# A bundle with failed flops does not stop the later bundles; the job then ends with JOB_FAILED instead of ALL_DONE.
set -Eeuo pipefail
R=$HOME/results
mkdir -p "$R" "$HOME/src" "$HOME/p1-work"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
archive() { tar -czf "$HOME/final.tgz.tmp" -C "$HOME" results && mv "$HOME/final.tgz.tmp" "$HOME/final.tgz"; }
fail() {
  local rc=$? line=$1
  trap - ERR
  set +e
  printf '%s JOB_FAILED exit=%s line=%s\n' "$(stamp)" "$rc" "$line" > "$R/JOB_FAILED"
  archive
  cat "$R/JOB_FAILED" >> "$R/progress.txt"
  exit "$rc"
}
trap 'fail "$LINENO"' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  # A failed or finished run's terminal markers would end this launch at its first download.
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
rm -f "$R/JOB_FAILED" "$R/ALL_DONE"
[[ ! -f $HOME/stage-c-options.env ]] || source "$HOME/stage-c-options.env"
note "JOB_START stage-c"
[[ -s $R/first-start ]] || date +%s > "$R/first-start"
if [[ -n ${MAX_MINUTES:-} ]]; then
  sudo shutdown -h "+$MAX_MINUTES" > /dev/null 2>&1 || true
  note "shutdown scheduled in $MAX_MINUTES minutes"
fi
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config python3 >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p cli --bin solvers --no-default-features > "$R/build.log" 2>&1
solver=$HOME/src/target/release/solvers
rustc --version >> "$R/build.log"
sha256sum "$solver" > "$R/binaries.sha256"
lscpu > "$R/perf-machine.txt"
free -h >> "$R/perf-machine.txt"
note "built"
export P1_WORK_DIR=$HOME/p1-work
failed=0
for bundle in ${BUNDLES:-}; do
  IFS=: read -r name jobs threads before <<< "$bundle"
  minutes=$(( ($(date +%s) - $(cat "$R/first-start")) / 60 ))
  if [[ -n ${before:-} && $before != 0 && $minutes -ge $before ]]; then
    note "bundle $name skipped: $minutes minutes since the first start, limit $before"
    continue
  fi
  input=$HOME/p1-input-$name
  rm -rf "$input"
  mkdir -p "$input"
  tar -xzf "$HOME/p1-input-$name.tgz" -C "$input"
  note "bundle $name start jobs=$jobs threads=$threads"
  if python3 "$HOME/p1_run.py" "$input" "$R/out-$name" --solvers "$solver" --threads "$threads" --jobs "$jobs" \
      >> "$R/runner-$name.log" 2>&1; then
    note "bundle $name done"
  else
    failed=1
    note "bundle $name ended with failures"
  fi
done
if (( failed )); then false; fi
printf '%s ALL_DONE\n' "$(stamp)" > "$R/ALL_DONE"
archive
note "ALL_DONE"
