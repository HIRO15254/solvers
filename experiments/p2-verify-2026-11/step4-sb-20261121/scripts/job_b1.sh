#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for Step 4 (B1, B2, SA): the fixed-line L1 matrix
# of experiments/p2-abstraction-2026-11/bench/aws/matrix_run.py for up to three conditions (K1, K3, K6) side by side
# on one Spot instance. It replaces job_matrix.sh, which cannot be used unchanged here: it runs one condition,
# keeps no stores, lets the stores sit inside the downloaded results folder (the launcher would pull them every five
# minutes), has no deadline, and cannot place reference stores that were trained earlier.
#
# Uploaded extras (flat, as aws_run.sh requires):
#   matrix_run.py, matrix_keep.py   the recorded runner and its patcher (kept stores, per-variant lines, supplied references)
#   b1-options.env                  SPLIT="K1:16 K3:8 K6:8" (condition:cpus), MAX_MINUTES=N, STAGE=name
#   b1-input-COND.tgz               eval-tree.toml, profile.json, bands.txt, lines-*.txt, flops-*.txt of the condition
#   v2-f32-t32-r32.postcard, v2-f128-t128-r128.postcard   the EHS2 tables (the same for every condition)
#   matrix-variants-COND.json       the spec of the condition (from make_b1_specs.py)
#   b1-refs.tsv + ref-NNNN.bin      reference stores trained earlier: flat cond band index variant (header first)
#   resume.tgz                      added by aws_run.sh with RESUME=1: the downloaded results/ tree
#
# Layout on the instance: ~/work/COND/results holds the matrix_run results INCLUDING the stores (never downloaded);
# ~/results/COND mirrors it without postflop.bin* (rsync every 60 s) and is what the launcher downloads every five
# minutes; ~/keep/COND/BAND/own-VARIANT/trainI/postflop.bin are the S0 reference stores trained here (hard links).
# final.tgz = results/ + keep/. After a reclaim the stores are gone: matrix_run then trains the missing references
# again by itself (a finished dependency whose store is missing is rebuilt), and the uploaded references return.
#
# Self-shutdown: the instance shuts itself down MAX_MINUTES after the FIRST start of the job (the first-start time
# survives a reclaim in results/first-start). A relaunch with less than 10 minutes left ends the job at once with
# JOB_FAILED (deadline). 12 minutes before the shutdown a guard stops the matrix runs, so the failure path still
# archives results/ and keep/ (final.tgz) and writes JOB_FAILED; the stores of the steps finished by then are in it.
# After ALL_DONE or JOB_FAILED a shutdown in 30 minutes, or at the MAX_MINUTES time when that is sooner, is scheduled
# as a backstop to the launcher (the MAX_MINUTES time is never pushed back).
set -Eeuo pipefail
R=$HOME/results
W=$HOME/work
K=$HOME/keep
mkdir -p "$R" "$W" "$K" "$HOME/src"
stamp() { date -u +%FT%TZ; }
note() { echo "$(stamp) $*" >> "$R/progress.txt"; }
SPLIT=
MAX_MINUTES=
STAGE=
[[ ! -f $HOME/b1-options.env ]] || source "$HOME/b1-options.env"
CONDS=
for entry in $SPLIT; do CONDS="$CONDS ${entry%%:*}"; done
sync_results() {
  local c
  for c in $CONDS; do
    [[ -d $W/$c/results ]] || continue
    mkdir -p "$R/$c"
    rsync -a --exclude 'postflop.bin*' --exclude '*.state' --exclude '*.state.tmp' "$W/$c/results/" "$R/$c/" || true
  done
}
archive() { tar -czf "$HOME/final.tgz.tmp" -C "$HOME" results keep && mv "$HOME/final.tgz.tmp" "$HOME/final.tgz"; }
backstop() {  # shut down in 30 minutes, or at the MAX_MINUTES time when that is sooner (never later than it)
  local minutes=30 left
  if [[ -n ${MAX_MINUTES:-} && -s $R/first-start ]]; then
    left=$(( ($(cat "$R/first-start") + MAX_MINUTES * 60 - $(date +%s)) / 60 ))
    if (( left < minutes )); then minutes=$(( left > 1 ? left : 1 )); fi
  fi
  sudo shutdown -c > /dev/null 2>&1 || true
  sudo shutdown -h "+$minutes" > /dev/null 2>&1 || true
}
fail() {
  local rc=$? line=$1
  trap - ERR
  set +e
  [[ -z ${MIRROR_PID:-} ]] || kill "$MIRROR_PID" 2> /dev/null
  [[ -z ${GUARD_PID:-} ]] || kill "$GUARD_PID" 2> /dev/null
  sync_results
  archive
  printf '%s JOB_FAILED exit=%s line=%s\n' "$(stamp)" "$rc" "$line" >> "$R/progress.txt"
  backstop
  exit "$rc"
}
trap 'fail "$LINENO"' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  # A failed or finished run's terminal markers would end this launch at its first download.
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
note "JOB_START b1 stage=${STAGE:-?} split=$SPLIT"
[[ -n $SPLIT ]] || { note "JOB_FAILED no SPLIT in b1-options.env"; exit 1; }
[[ -s $R/first-start ]] || date +%s > "$R/first-start"
if [[ -n ${MAX_MINUTES:-} ]]; then
  used=$(( ($(date +%s) - $(cat "$R/first-start")) / 60 ))
  left=$(( MAX_MINUTES - used ))
  if (( left < 10 )); then
    note "JOB_FAILED deadline: MAX_MINUTES=$MAX_MINUTES, $used minutes since the first start"
    sudo shutdown -h +30 > /dev/null 2>&1 || true
    exit 1
  fi
  sudo shutdown -h "+$left" > /dev/null 2>&1 || true
  note "shutdown scheduled in $left minutes (MAX_MINUTES=$MAX_MINUTES, used $used)"
fi
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config time python3 rsync >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag > "$R/build.log" 2>&1
SOLVER=$HOME/src/target/release/examples/trunk_solve
DIAG=$HOME/src/target/release/examples/l1_leaf_diag
sha256sum "$SOLVER" "$DIAG" > "$R/binaries.sha256"
{ lscpu; free -h; } > "$R/perf-machine.txt"
rustc --version >> "$R/build.log"
note "built"
cd "$HOME"

# Per-condition inputs, spec, restored results.
for c in $CONDS; do
  mkdir -p "$W/$c/input" "$W/$c/results"
  tar -xzf "$HOME/b1-input-$c.tgz" -C "$W/$c/input"
  ln -sf "$HOME/v2-f32-t32-r32.postcard" "$HOME/v2-f128-t128-r128.postcard" "$W/$c/input/"
  cp "$HOME/matrix-variants-$c.json" "$W/$c/matrix-variants.json"
  if [[ -d $R/$c/out ]]; then rsync -a "$R/$c/" "$W/$c/results/"; fi
done
# Reference stores trained earlier: a missing upload ends the job (matrix_run would train it silently).
if [[ -s $HOME/b1-refs.tsv ]]; then
  while IFS=$'\t' read -r flat cond band index variant; do
    [[ $flat != flat ]] || continue
    if [[ ! -s $HOME/$flat ]]; then
      note "JOB_FAILED missing reference upload $flat ($cond $band $index $variant)"
      sync_results; archive; sudo shutdown -h +30 > /dev/null 2>&1 || true
      exit 1
    fi
    dest=$W/$cond/results/out/$band/own-$variant/train$index
    mkdir -p "$dest"
    ln -f "$HOME/$flat" "$dest/postflop.bin"
  done < "$HOME/b1-refs.tsv"
  note "reference stores placed: $(( $(wc -l < "$HOME/b1-refs.tsv") - 1 ))"
fi
# The trunk tables of each condition's tree.
pids=()
for c in $CONDS; do
  "$SOLVER" --config "$W/$c/input/eval-tree.toml" --leaf-model l1 --ehs2-cache "$HOME/v2-f32-t32-r32.postcard" \
    --l1-relative "8x2:$HOME/v2-f128-t128-r128.postcard" --iterations 1 --eval-every 0 --tables-dir "$HOME/tables-$c" > "$R/tables-$c.log" 2>&1 &
  pids+=("$!")
done
for pid in "${pids[@]}"; do wait "$pid"; done
note "tables ready"

( while true; do sleep 60; sync_results; done ) &
MIRROR_PID=$!
# Deadline guard: 12 minutes before the shutdown the matrix runs are stopped, so that the failure path below still
# archives the results and the kept stores (final.tgz) and writes JOB_FAILED before the instance goes away.
GUARD_PID=
if [[ -n ${MAX_MINUTES:-} ]]; then
  guard_s=$(( $(cat "$R/first-start") + MAX_MINUTES * 60 - 720 - $(date +%s) ))
  if (( guard_s > 60 )); then
    ( sleep "$guard_s"; echo "$(stamp) deadline guard: MAX_MINUTES nearly used, stopping the matrix runs" >> "$R/progress.txt"
      pkill -f matrix_keep.py; pkill -f examples/trunk_solve; pkill -f examples/l1_leaf_diag ) &
    GUARD_PID=$!
  fi
fi
pids=()
names=()
for entry in $SPLIT; do
  c=${entry%%:*}; cpus=${entry##*:}
  python3 "$HOME/matrix_keep.py" --input "$W/$c/input" --results "$W/$c/results" --spec "$W/$c/matrix-variants.json" \
    --solver "$SOLVER" --diag "$DIAG" --tables "$HOME/tables-$c" --cpus "$cpus" --keep-dir "$K/$c" >> "$R/matrix-$c.log" 2>&1 &
  pids+=("$!"); names+=("$c")
  note "matrix $c started cpus=$cpus"
done
bad=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then note "matrix ${names[$i]} done"; else note "matrix ${names[$i]} FAILED (see matrix-${names[$i]}.log)"; bad=1; fi
done
kill "$MIRROR_PID" 2> /dev/null || true
MIRROR_PID=
[[ -z $GUARD_PID ]] || kill "$GUARD_PID" 2> /dev/null || true
GUARD_PID=
sync_results
if (( bad )); then false; fi
note "kept stores: $(find "$K" -name postflop.bin | wc -l)"
archive
backstop
note "ALL_DONE"
