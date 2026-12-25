#!/usr/bin/env bash
# Isolated, read-only relative to the archived study232 engine and product.
set -eu
s=experiments/p2-efficiency-2026-12/large/scripts
w=runs/large/study232/convergence
base=runs/large/study232/engine
mkdir -p "$w"
if ! test -d "$w/engine"; then cp -R "$base" "$w/engine"; fi
src=$w/engine/crates/mw-preflop/src
for f in trunk_run.rs trunk/l1/solve.rs trunk/l1/real.rs; do cp "$base/crates/mw-preflop/src/$f" "$src/$f"; done
cp "$s/rank_live.rs" "$src/../examples/"
cp "$s/rank_run.rs" "$src/"
patch -d "$src" -p1 < "$s/convergence.patch"
cat "$s/convergence_real.rs" >> "$src/trunk/l1/solve.rs"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$w/build" cargo build --offline -j 3 --release --features research --manifest-path "$w/engine/Cargo.toml" -p mw-preflop --example rank_live
