#!/usr/bin/env bash
# aws_run.sh uploads p1_tasks inputs and matrix_run.py as flat files in $HOME.
set -Eeuo pipefail
R=$HOME/results
mkdir -p "$R" "$HOME/src" "$HOME/tables"
fail() { rc=$?; trap - ERR; echo "$(date -u +%FT%TZ) JOB_FAILED exit=$rc line=$1" >> "$R/progress.txt"; exit "$rc"; }
trap 'fail $LINENO' ERR
if [[ -f $HOME/resume.tgz ]]; then
  tar -xzf "$HOME/resume.tgz" -C "$HOME"
  # A failed or finished run's terminal markers would end this launch at its first download.
  sed -i -E 's/(^|[[:space:]])(ALL_DONE|JOB_FAILED)([[:space:]]|$)/\1previous-\2\3/g' "$R/progress.txt" 2>/dev/null || true
fi
echo "$(date -u +%FT%TZ) JOB_START" >> "$R/progress.txt"
sudo apt-get update -qq > "$R/setup.log" 2>&1
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential pkg-config time python3 >> "$R/setup.log" 2>&1
if [[ ! -f $HOME/.cargo/env ]]; then curl -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain 1.97.0 --profile minimal >> "$R/setup.log" 2>&1; fi
source "$HOME/.cargo/env"
tar -xf "$HOME/src.tar" -C "$HOME/src"
cd "$HOME/src"
cargo build --release -p mw-preflop --example trunk_solve --example l1_leaf_diag > "$R/build.log" 2>&1
SOLVER=$HOME/src/target/release/examples/trunk_solve
DIAG=$HOME/src/target/release/examples/l1_leaf_diag
sha256sum "$SOLVER" "$DIAG" > "$R/binaries.sha256"
{ lscpu; free -h; } > "$R/perf-machine.txt"
rustc --version >> "$R/build.log"
"$SOLVER" --config "$HOME/eval-tree.toml" --leaf-model l1 --ehs2-cache "$HOME/v2-f32-t32-r32.postcard" --l1-relative "8x2:$HOME/v2-f128-t128-r128.postcard" --iterations 1 --eval-every 0 --tables-dir "$HOME/tables" > "$R/tables.log" 2>&1
python3 "$HOME/matrix_run.py" --input "$HOME" --results "$R" --spec "$HOME/matrix-variants.json" --solver "$SOLVER" --diag "$DIAG" --tables "$HOME/tables"
tar -czf "$HOME/final.tgz" -C "$HOME" results
echo "$(date -u +%FT%TZ) ALL_DONE" >> "$R/progress.txt"
