#!/usr/bin/env bash
# aws_run.sh extras: p1-input.tgz (tasks.tsv, profile.json, configs/, flops),
# p1_run.py and optionally p1-options.env (P1_JOBS=...; P1_THREADS=...).
# RESUME=1 on aws_run.sh restores downloaded, fingerprint-validated flop results.
# Stage only solver-generated profiles and non-GTO-Wizard-derived inputs:
#   tar -czf p1-input.tgz -C INPUT_DIR .
#   RESUME=1 bash experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh \
#     NAME HOURS LOCAL_OUT experiments/p2-abstraction-2026-11/bench/aws/job_p1.sh \
#     p1-input.tgz experiments/p2-abstraction-2026-11/bench/aws/p1_run.py p1-options.env
# Omit p1-options.env to run one solve at a time with nproc threads. Outputs:
# results/out/NAME/FLOP.json and per-flop logs/failure markers; final.tgz
# contains results. Individual completed flops resume when fingerprints match.
set -Eeuo pipefail
R=$HOME/results
mkdir -p "$R" "$HOME/src" "$HOME/p1-input" "$HOME/p1-work"
archive() { tar -czf "$HOME/final.tgz.tmp" -C "$HOME" results && mv "$HOME/final.tgz.tmp" "$HOME/final.tgz"; }
fail() {
  local rc=$? line=$1
  trap - ERR
  set +e
  printf '%s JOB_FAILED exit=%s line=%s\n' "$(date -u +%FT%TZ)" "$rc" "$line" > "$R/JOB_FAILED"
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
printf '%s JOB_START\n' "$(date -u +%FT%TZ)" >> "$R/progress.txt"
if [[ -f $HOME/p1-options.env ]]; then source "$HOME/p1-options.env"; fi
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config python3 >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
tar -xzf "$HOME/p1-input.tgz" -C "$HOME/p1-input"
cd "$HOME/src"
cargo build --release -p cli --bin solvers --no-default-features > "$R/build.log" 2>&1
solver=$HOME/src/target/release/solvers
rustc --version >> "$R/build.log"
sha256sum "$solver" > "$R/binaries.sha256"
lscpu > "$R/perf-machine.txt"
free -h >> "$R/perf-machine.txt"
export P1_WORK_DIR=$HOME/p1-work
python3 "$HOME/p1_run.py" "$HOME/p1-input" "$R/out" --solvers "$solver" \
  --threads "${P1_THREADS:-$(nproc)}" --jobs "${P1_JOBS:-1}" 2>&1 | tee -a "$R/runner.log"
printf '%s ALL_DONE\n' "$(date -u +%FT%TZ)" > "$R/ALL_DONE"
archive
printf '%s ALL_DONE\n' "$(date -u +%FT%TZ)" >> "$R/progress.txt"
