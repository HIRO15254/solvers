#!/usr/bin/env bash
# Remote job of experiments/p2-method-2026-10/b4s-8h/aws/aws_run.sh for the finer hand-grouping retraining
# (hand-split-20261208), moved from the PC to the cloud by the user's decision (2026-12-08). cloud_hands.sh launches it.
#
# Uploaded extras (flat in $HOME): hands-inputs.tar (in/p2-K-TREE input folders without the EHS2 tables,
# in/spec-K-TREE[-STAGE].json from make_specs.py with 8 threads on the e tree, in/queues, and for the stage hands
# in/pc/p2-K1-r50 = the steps finished on the PC without their Postflop snapshots), v2-f128-t128-r128.postcard (the
# EHS2 table, linked under both names every input uses), t2-v1.bin, t3-v1-n4096-seed0.bin and matrix_run.py (the
# recorded runner, unchanged).
#
# in/queues has one line per queue, "QUARTERS RUN...": the queues run side by side, each with QUARTERS quarters of the
# processors (8 threads per retraining), and each runs its RUNs (K:TREE for spec-K-TREE.json, K:TREE:STAGE for
# spec-K-TREE-STAGE.json, results in p2-K-TREE either way) one after the other. Stage hands: "2 K1:e100" and
# "2 K1:r50 K6:r50 K6:e100"; stage boards: "3 K1:r50:boards" and "1 K6:r50:boards". matrix_run.py skips the steps
# whose done marker matches the inputs, so the PC's steps and those of an earlier launch (RESUME=1) are not redone.
# Outputs: results/runs/p2-K-TREE (matrix_run.py results without the Postflop snapshots, synced every 120 s),
# results/matrix-K-TREE[-STAGE].log, results/progress.txt.
set -Eeuo pipefail
R=$HOME/results
W=$HOME/work
I=$HOME/in
mkdir -p "$R/runs" "$W" "$HOME/src"
note() { echo "$(date -u +%FT%TZ) $*" >> "$R/progress.txt"; }
fail() { local rc=$?; trap - ERR; note "JOB_FAILED exit=$rc line=${1:-?}"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
note "JOB_START hands"
sudo apt-get -o DPkg::Lock::Timeout=900 update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=900 install -y -qq build-essential pkg-config time \
  python3 rsync >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then
  curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1
fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag > "$R/build.log" 2>&1
SOLVER=$HOME/src/target/release/examples/trunk_solve
DIAG=$HOME/src/target/release/examples/l1_leaf_diag
{ rustc --version; sha256sum "$SOLVER" "$DIAG"; } >> "$R/build.log"
{ lscpu; free -g; } > "$R/machine.txt" 2>&1
tar -xf "$HOME/hands-inputs.tar" -C "$HOME"
mkdir -p "$I/tables"
for table in t2-v1.bin t3-v1-n4096-seed0.bin; do ln -f "$HOME/$table" "$I/tables/$table"; done
for input in "$I"/p2-*/; do
  for name in v2-f128-t128-r128.postcard v2-f32-t32-r32.postcard; do ln -f "$HOME/v2-f128-t128-r128.postcard" "$input$name"; done
done
[[ ! -d $I/pc ]] || cp -rn "$I/pc/." "$W/"
cp -rn "$R/runs/." "$W/"
( while :; do rsync -a --exclude 'postflop.bin*' --exclude '*.tmp' "$W/" "$R/runs/" || true; sleep 120; done ) &
syncer=$!
trap 'kill $syncer 2>/dev/null || true' EXIT
run() {
  local cpus=$1 K=${2%%:*} rest=${2#*:} tree stage
  tree=${rest%%:*}
  stage=${rest#"$tree"}
  stage=${stage/:/-}
  note "START $2 cpus=$cpus"
  python3 "$HOME/matrix_run.py" --input "$I/p2-$K-$tree" --results "$W/p2-$K-$tree" --spec "$I/spec-$K-$tree$stage.json" \
    --solver "$SOLVER" --diag "$DIAG" --tables "$I/tables" --cpus "$cpus" > "$R/matrix-$K-$tree$stage.log" 2>&1
  note "END $2"
}
queues=()
while read -r quarters runs; do
  [[ -n $quarters ]] || continue
  ( for item in $runs; do run $(( $(nproc) * quarters / 4 )) "$item"; done ) &
  queues+=($!)
done < "$I/queues"
for queue in "${queues[@]}"; do wait "$queue"; done
rsync -a --exclude 'postflop.bin*' --exclude '*.tmp' "$W/" "$R/runs/"
tar -czf "$HOME/final.tgz" -C "$HOME" results
note ALL_DONE
