#!/usr/bin/env bash
# Solve a small table with the product binary, export its averages, compute the same values with the
# experimental tool node_ev_cards on the same evaluation boards, and compare the two.
#
# usage: run_tool.sh SOLVERS_EXE EXAMPLES_DIR CACHE_DIR WORK_DIR NAME CORRECTIONS BOARDS LEAF_GROUPS
#   EXAMPLES_DIR  directory holding the release examples trunk_export and node_ev_cards
#   CACHE_DIR     the solver's cache root (holds ehs2/ and p2-trunk/)
#   NAME          a config of this directory without .toml (h2, p3, p3b)
#   CORRECTIONS   true|false: the three model flags of the tool; must equal the config's [solver] bunching
#   BOARDS        evaluation boards for both sides (replaces eval_boards of the config when it has one)
#   LEAF_GROUPS   own for a table with Postflop decisions, none for a table without
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
EXE=$1; EX=$2; CACHE=$3; WORK=$4; NAME=$5; B=$6; BOARDS=$7; GROUPS_MODE=$8
RUN=$NAME-b$BOARDS
mkdir -p "$WORK"
sed "s/^eval_boards = .*$/eval_boards = $BOARDS/" "$HERE/$NAME.toml" > "$WORK/$RUN.toml"
rm -rf "$WORK/$RUN"
"$EXE" solve "$WORK/$RUN.toml" --out "$WORK/$RUN" > "$WORK/$RUN.solve.log" 2>&1 || { echo "solve failed"; exit 1; }
"$EX/trunk_export" --run "$WORK/$RUN" --cache-dir "$CACHE" --postflop "$WORK/$RUN.bin" \
  --profile "$WORK/$RUN.profile.json" > "$WORK/$RUN.export.log" 2>&1 || { echo "export failed"; exit 1; }
groups=none
[ "$GROUPS_MODE" = own ] && groups="own:$WORK/$RUN/pass1.profile.json"
for seed in 0 1; do
  "$EX/node_ev_cards" --config "$WORK/$RUN/run.toml" \
    --ehs2-cache "$CACHE/ehs2/v2-f128-t128-r128.postcard" \
    --l1-cards "recommended:$CACHE/ehs2/v2-f128-t128-r128.postcard" \
    --l1-leaf-flop-groups "$groups" \
    --profile "$WORK/$RUN.profile.json" --postflop "$WORK/$RUN.bin" --output "$WORK/$RUN.tool.s$seed.json" \
    --boards "$BOARDS" --seed $seed --tables-dir "$CACHE/p2-trunk" \
    --fold-cards "$B" --disjoint-hands "$B" --board-cards "$B" --threads 4 \
    > "$WORK/$RUN.tool.s$seed.log" 2>&1 || { echo "tool failed (seed $seed)"; exit 1; }
done
echo "== product against the tool on the same boards (seed 0)"
python "$HERE/compare_tool.py" "$EXE" "$WORK/$RUN" "$WORK/$RUN.tool.s0.json"
echo "== product against the tool on other boards (seed 1)"
python "$HERE/compare_tool.py" "$EXE" "$WORK/$RUN" "$WORK/$RUN.tool.s1.json" | sed -n 4,5p
echo "== the tool on two sets of boards (seed 0 against seed 1)"
python "$HERE/tool_vs_tool.py" "$WORK/$RUN.tool.s0.json" "$WORK/$RUN.tool.s1.json"
echo "== ratio of the tool's value differences to the product's"
python "$HERE/tool_factor.py" "$EXE" "$WORK/$RUN" "$WORK/$RUN.tool.s0.json"
