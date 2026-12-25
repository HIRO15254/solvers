#!/usr/bin/env bash
# From repository root. The input is study232's isolated engine, NOT a product checkout.
set -eu
scripts=experiments/p2-efficiency-2026-12/large/scripts
work=runs/large/study232/${RANK_WORK:-rank-live}
base=runs/large/study232/engine
src=$work/engine/crates/mw-preflop/src
if ! test -d "$work/engine"; then
  mkdir -p "$work"
  cp -R "$base" "$work/engine"
fi
# Rebuild the four instrumentation targets from the historical source,
# not from an earlier revision of this study's patched targets.
for f in trunk_run.rs trunk/l1/mod.rs trunk/l1/solve.rs trunk/l1/eval.rs; do
  cp "$base/crates/mw-preflop/src/$f" "$src/$f"
done
patch -d "$src" -p1 < "$scripts/rank-live.patch"
cp "$scripts/rank_run.rs" "$src/"
cp "$scripts/rank_live.rs" "$src/../examples/"
# Share the numerical kernel without the standalone binary's I/O driver.
{
  sed -e '/^fn main()/,$d' -e '/^use std::/d' "$scripts/jam_compact.rs"
  cat "$scripts/rank_hooks.rs" "$scripts/ordered_kernel.rs" "$scripts/ordered_mass.rs" "$scripts/residual.rs"
} > "$src/trunk/l1/rank.rs"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$work/build" cargo build --offline -j 3 --release --manifest-path "$work/engine/Cargo.toml" -p mw-preflop --example rank_live
