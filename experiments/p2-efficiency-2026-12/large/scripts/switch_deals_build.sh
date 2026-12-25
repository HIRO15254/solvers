#!/usr/bin/env bash
set -eu
s=experiments/p2-efficiency-2026-12/large/scripts
w=runs/large/study232/late-switch
cp "$s/switch_deals.rs" "$w/engine/crates/mw-preflop/examples/"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$w/build" cargo build --offline -j 2 --release --manifest-path "$w/engine/Cargo.toml" -p mw-preflop --features research --example switch_deals
