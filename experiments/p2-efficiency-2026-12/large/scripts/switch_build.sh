#!/usr/bin/env bash
# Same historical engine as the 1,000-step beta controls. No product changes.
set -eu
s=experiments/p2-efficiency-2026-12/large/scripts
w=runs/large/study232/late-switch
base=runs/large/study232/engine
mkdir -p "$w"
if ! test -d "$w/engine"; then cp -R "$base" "$w/engine"; fi
src=$w/engine/crates/mw-preflop/src
for f in trunk_run.rs trunk/l1/{mod,solve,eval,real}.rs; do cp "$base/crates/mw-preflop/src/$f" "$src/$f"; done
patch -d "$src" -p1 < "$s/rank-live.patch"
cp "$s/rank_live.rs" "$src/../examples/"
cp "$s/rank_run.rs" "$src/"
patch -d "$src" -p1 < "$s/switch.patch"
{
  sed -e '/^fn main()/,$d' -e '/^use std::/d' "$s/jam_compact.rs"
  cat "$s/rank_hooks.rs" "$s/ordered_kernel.rs" "$s/ordered_mass.rs" "$s/residual.rs"
} > "$src/trunk/l1/rank.rs"
# A fresh stream, independent of the earlier beta study. Same deals for every fork.
sed -n '/^fn physical(/,$ { s/900001/1200001/; p; }' "$s/convergence_real.rs" >> "$src/trunk/l1/solve.rs"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$w/build" cargo build --offline -j 3 --release --manifest-path "$w/engine/Cargo.toml" -p mw-preflop --features research --example rank_live
