#!/usr/bin/env bash
# Evaluation-only variant of sparse_build.sh's engine: FLOOR_BOARDS overrides the
# number of held-out boards after the archived state's identity is validated.
# Everything is written under E:/Solvers/floor. No product changes.
set -eu
s=experiments/p2-efficiency-2026-12/large/scripts
base=runs/large/study232/sparse-refresh/engine
w=E:/Solvers/floor
test -s "$s/floor.patch"
mkdir -p "$w/runs" "$w/bin"
if ! test -d "$w/engine"; then cp -R "$base" "$w/engine"; fi
for f in rank_run.rs trunk/l1/solve.rs; do
  cp "$base/crates/mw-preflop/src/$f" "$w/engine/crates/mw-preflop/src/$f"
done
patch -d "$w/engine/crates/mw-preflop/src" -p1 < "$s/floor.patch"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$w/build" cargo build --offline -j 3 --release --manifest-path "$w/engine/Cargo.toml" -p mw-preflop --features research --example rank_live
cp "$w/build/release/examples/rank_live.exe" "$w/bin/"
