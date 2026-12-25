#!/usr/bin/env bash
# Forks of the archived 1,000-iteration states. Needs switch_build.sh's engine.
# No product changes. Set SPARSE_TARGET to put the Cargo cache on another disk.
set -eu
s=experiments/p2-efficiency-2026-12/large/scripts
base=runs/large/study232/late-switch/engine
w=runs/large/study232/sparse-refresh
target=${SPARSE_TARGET:-$w/build}
# The sources below are overwritten: never start without the patch.
test -s "$s/sparse.patch"
mkdir -p "$w/forks" "$w/bin"
if ! test -d "$w/engine"; then cp -R "$base" "$w/engine"; fi
for f in rank_run.rs trunk/l1/{rank,solve}.rs; do
  cp "$base/crates/mw-preflop/src/$f" "$w/engine/crates/mw-preflop/src/$f"
done
patch -d "$w/engine/crates/mw-preflop/src" -p1 < "$s/sparse.patch"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$target" cargo build --offline -j 3 --release --manifest-path "$w/engine/Cargo.toml" -p mw-preflop --features research --example rank_live
cp "$target/release/examples/rank_live.exe" "$w/bin/"
