#!/usr/bin/env bash
# Measures the card-availability correction on one saved class profile (fold_cards), in both walk orders.
#
# usage: TOOL=.../fold_cards.exe TABLES=.../p2-trunk OUT=DIR run.sh NAME CONFIG PROFILE
#
# Writes OUT/NAME.json (16,777,216 physical deals, acting order) and OUT/NAME.reverse.json (reverse order; the
# physical deals are not read from it, so it samples few).
set -euo pipefail
: "${TOOL:?fold_cards binary}" "${TABLES:?tables directory}" "${OUT:?output directory}"
name=$1 config=$2 profile=$3
mkdir -p "$OUT"
"$TOOL" --config "$config" --profile "$profile" --tables-dir "$TABLES" \
  --deals "${DEALS:-16777216}" --output "$OUT/$name.json" > "$OUT/$name.log"
"$TOOL" --config "$config" --profile "$profile" --tables-dir "$TABLES" \
  --deals 65536 --order reverse --output "$OUT/$name.reverse.json" > "$OUT/$name.reverse.log"
