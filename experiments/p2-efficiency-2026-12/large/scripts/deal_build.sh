#!/usr/bin/env bash
# Reuse the historical checkpoint reader, exact public-state maps and settlement.
# No writes to either the product or the matched study.
set -eu
S=experiments/p2-efficiency-2026-12/large/scripts
W=${DEAL_WORK:-runs/large/study232/physical-live}
BASE=runs/large/study232/rfi-matched/engine
mkdir -p "$W"
if ! test -d "$W/engine"; then cp -R "$BASE" "$W/engine"; fi
L=crates/mw-preflop/src/trunk/l1
src="$BASE/$L"
dst="$W/engine/$L"
cp "$S/deal_likelihood.rs" "$S/delta_cash.rs" "$S/delta_routes.rs" "$dst/"
{
  sed '/^fn rfi(/,$d' "$src/rfi_matched.rs"
  sed -n '/^type Combos = /,/^\/\/\/ What the deals of one board/{ /^\/\/\/ What the deals of one board/!p; }' "$src/real.rs"
  sed -n '/^pub(crate) fn run/,/let avg = average_profile/{ /let roots = rfi/d; /let opens = roots/d; p; }' "$src/rfi_matched.rs"
  echo 'replay(tree,model,source,options,count,input,seeds,avg,&mut storage,&layout.leaf_slots,start) }'
  cat "$S/deal_replay.rs"
} > "$dst/rfi_matched.rs"
RUSTFLAGS='-C target-cpu=native' CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_TARGET_DIR="$W/build" cargo build --offline -j 3 --release --manifest-path "$W/engine/Cargo.toml" -p mw-preflop --example rfi_matched
