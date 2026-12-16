#!/usr/bin/env bash
# aws_run.sh extras: one or more flat *.toml trees, optionally
# v2-f128-t128-r128.postcard. Without the table, generate it as in
# experiments/p2-method-2026-10/relative-reach/gcp/job.sh (also the source of
# solver sampling, state and snapshot options); see b4s-8h/gcp/job_8h.sh.
# L0 tables are built automatically under ~/tables. ITERS, THREADS, BOARDS
# override 2000, 32, 32 if the job environment supplies them.
set -Eeuo pipefail
R=$HOME/results
# RESUME=1 relaunches upload the last download as ~/resume.tgz (a results/ tree): restore it so finished
# passes are skipped (aws_run.sh creates ~/results/job.log before the job starts, as in job_p1.sh).
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  # A failed or finished run's terminal markers would end this launch at its first download.
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
mkdir -p "$R" "$HOME/src" "$HOME/ehs2" "$HOME/tables"
fail() { local rc=$?; trap - ERR; echo "$(date -u +%FT%TZ) JOB_FAILED exit=$rc line=${1:-?}" >> "$R/progress.txt"; exit "$rc"; }
trap 'fail $LINENO' ERR
printf '%s JOB_START\n' "$(date -u +%FT%TZ)" >> "$R/progress.txt"
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config time >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve > "$R/build.log" 2>&1
solver=$HOME/src/target/release/examples/trunk_solve
rustc --version >> "$R/build.log"
sha256sum "$solver" >> "$R/build.log"
ehs2=$HOME/ehs2/v2-f128-t128-r128.postcard
if [[ ! -s $ehs2 && -s $HOME/v2-f128-t128-r128.postcard ]]; then cp "$HOME/v2-f128-t128-r128.postcard" "$ehs2"; fi
if [[ ! -s $ehs2 ]]; then
  sed -E '/^\[solver\.abstraction\.buckets\]/,/^\[/ s/^(flop|turn|river) = 32$/\1 = 128/' examples/bench/hu_20bb_postflop.toml > "$HOME/src/b6-128.toml"
  "$solver" --config "$HOME/src/b6-128.toml" --leaf-model l1 --ehs2-cache "$ehs2" --tables-dir "$HOME/tables" --iterations 1 --eval-every 0 > "$R/tables128.log" 2>&1
fi
sha256sum "$ehs2" > "$R/tables.sha256"
shopt -s nullglob
trees=("$HOME"/*.toml)
(( ${#trees[@]} > 0 )) || { echo 'No uploaded *.toml trees' >&2; false; }
# Without S3, keep multi-GB states out of the five-minute local download.
# With S3, put only solver states in results so interrupted passes can resume.
for tree in "${trees[@]}"; do
  name=${tree##*/}; name=${name%.toml}; out=$R/$name; work=$HOME/work/$name
  mkdir -p "$out" "$work"
  state_dir=$work
  [[ -z ${CKPT_S3:-} ]] || state_dir=$out
  for pass in A B; do
    groups=none; [[ $pass == A ]] || groups="own:49:$out/A.profile.json"
    mkdir -p "$work/$pass.snap"
    # Finished passes are skipped; S3-enabled incomplete passes resume from their state.
    if [[ -s $out/$pass.done && -s $out/$pass.profile.json ]]; then continue; fi
    echo "$(date -u +%FT%TZ) START $name $pass" >> "$R/progress.txt"
    /usr/bin/time -v -o "$out/$pass.time" "$solver" --config "$tree" --leaf-model l1 \
      --ehs2-cache "$ehs2" --l1-cards "recommended:$ehs2" --l1-leaf-flop-groups "$groups" \
      --tables-dir "$HOME/tables" --l1-boards "${BOARDS:-32}" --l1-seed 0 --seed 0 --t3-seed 0 \
      --k4-samples 2048 --t3-samples 4096 --solver-k4-samples 256 --solver-k4-min-samples 16 \
      --l1-eval-boards 1024 --iterations "${ITERS:-2000}" --eval-every 1000 --print-every 100 --threads "${THREADS:-32}" \
      --state "$state_dir/$pass.state" --state-every 300 --snapshot-dir "$work/$pass.snap" \
      --output "$work/$pass.json" --output-profile "$work/$pass.profile.json" > "$out/$pass.log" 2>&1
    mkdir -p "$out/$pass.snap"
    for snap in "$work/$pass.snap"/*.profile.json; do cp "$snap" "$out/$pass.snap/"; done
    cp "$work/$pass.json" "$out/$pass.json"
    cp "$work/$pass.profile.json" "$out/$pass.profile.json"
    echo done > "$out/$pass.done"
    echo "$(date -u +%FT%TZ) END $name $pass" >> "$R/progress.txt"
  done
done
# Multi-GB solver states (results/ only with CKPT_S3) stay out of the downloaded archive.
tar -czf "$HOME/final.tgz" --exclude='*.state' --exclude='*.state.tmp' -C "$HOME" results
echo "$(date -u +%FT%TZ) ALL_DONE" >> "$R/progress.txt"
