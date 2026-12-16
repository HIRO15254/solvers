# Exact suit orbits across independently requested postflop boards

Experiment only. Baseline `4d15a79a628056db579bec0f926b005070a9b4da`.

## What is preserved

Fix one validated P1 TOML game template and resolve both seats' entire 1,326-combo weighted ranges with the stock `nlh::Range` parser. The validated `spot` IR already has board blockers applied, so the planner reparses its retained `SeatRange.text` with the same parser. A suit permutation is admitted only if every original weight (including zero) matches its permuted weight, bit for bit, in **both** full ranges. No epsilon, class-only comparison, or pre-blocking shortcut. The intersection is a subgroup of S4. In particular, an asymmetric weight does not disappear just because the seed board blocks it.

Apply a single permutation to public cards and both players' hole cards. It bijects compatible ordered private pairs, legal future cards, and public histories; it preserves rank, showdown/ties, cash settlement, bet sizes, and the admitted betting conditions. For a singleton start at the beginning of a street, the first three cards are the simultaneous flop (as in stock `nlh::iso::Board`); they are sorted only in the orbit key. Turn and river occupy distinct literal positions. A representative is the **first actual input board** in its class, using that board's literal spelling and order. The member's forward permutation maps to the representative, modulo flop order, and the inverse maps back. Every board is checked for valid distinct cards, the same root street, and at least one compatible private pair.

This is distinct from the existing [exact within-board chance isomorphism](../../../crates/hu-postflop/src/postflop.rs) (`chance_groups`, called during stock tree building): that code finds next-deal orbits under the stabilizer of the current board with its compatible ranges, whereas this experiment avoids launching independent root solves in the first place. The underlying stock suit helpers, [`nlh::iso`](../../../crates/nlh/src/iso.rs), are shared. Both workload arms leave stock within-board ISO at the same setting.

## Boundary

Supports one self-contained `solvers.nlh/v1` cash configuration (`spot.board` is a singleton), one street/depth, the stock closed line and baked ranges, inline tree script, only `donk`/`spr` variables in operative tree conditions, explicit f32 storage/f32 CFR, fixed check cadence and iteration ceiling, explicit thread count. Unknown keys such as external combo constraints or dead cards fail stock parsing. Profiles (including freezes), derived range provenance, table/board lists in the config, external tree files, non-cash utility, target stopping and time limits are not admitted. The planner has no interface for extra known dead cards or out-of-band board-specific range constraints; **do not strip them from an input to use this planner**. Folded seats contribute dead money, not known cards. No assumptions about unidentified cards or abstractions.

`representative` in the plan indexes `representatives`; its `input_index` indexes `original`. Rows are zero-based. `forward[s]` and `inverse[s]` use `cdhs` indices. A duplicate line is another requested job; multiplicity is the number of input rows, not the size of the full mathematical orbit for a partial list. It is never a probability or cross-orbit deal weight. Nonuniform ranges make flop traffic depend on compatible weighted private pair mass. No board-level averages are computed. The output plan is experiment-specific JSON, **not** product `report` CSV or a solution artifact for a different board. Neither wall time, iterations, nor a `.sol` for a representative can be copied onto a dropped member as independently measured evidence.

## Reproduction

From the repository root, Python 3.11+ and a native Rust toolchain. Timing uses Windows CPython PSAPI or Linux GNU `/usr/bin/time`. Workload runs are sequential and all stock solves use the same explicit thread count and fixed iteration budget. Archive the stock baseline so concurrent changes in the worktree do not affect the build:

```sh
E=experiments/p1-improve-2026-11/board-orbits-20261122
S=runs/p1-round2-orbits
R=4d15a79a628056db579bec0f926b005070a9b4da
mkdir -p "$S/source"
git archive --format=tar --output="$S/source.tar" "$R"
tar -xf "$S/source.tar" -C "$S/source"
python -B "$E/build.py" --source "$S/source" --scratch "$S/build" --river-replay
P="$S/build/orbit-plan"
B="$S/source/target/release/solvers"
Q="$S/build/river-bridge"
# On Windows append .exe to P, B, and Q.
"$P" plan "$E/symmetric.toml" "$E/sample.txt" > "$S/sample-plan.json"
python -B "$E/verify.py" --planner "$P" --solver "$B" \
  --public-config "$S/source/examples/hu-postflop/flop_4bp.toml" \
  --scratch "$S/new-check" --out "$S/validation.json"
python -B "$E/replay_river.py" --planner "$P" --bridge "$Q" \
  --scratch "$S/new-replay" --out "$S/river-replay.json"
python -B "$E/workload.py" --planner "$P" --solver "$B" --config "$E/symmetric.toml" \
  --boards "$E/sample.txt" --scratch "$S/new-timing" --out "$S/workload.json" --rounds 3
```

`build.py` runs stock `cargo build --locked --release -p cli -j 2`. It clears target and Rust flag overrides and links the experiment helper against the resulting libraries with the stock thin-LTO mode. `--cargo-log` can reuse a successful Cargo JSON log from that exact stock build, e.g. for building just the tools again. `--river-replay` links the previous experiment's [unchanged bridge](../river-sequence-lp-20261122/river_lp_bridge.rs), not another solver. `orbit-plan plan CONFIG FILE|all-flops [NEW_CONFIG_DIR]` optionally writes a representative solve config per orbit. `raw` writes every input row separately. Materialized configs differ only in `spot.board`; run directories and log metrics are never fabricated.

The benchmark alternates raw/plan order and uses dedicated new artifact directories. The timed boundary begins before loading/validating and materializing each arm's solve configs, and ends after the last stock `solve` returns with its real `.sol` on disk. It includes CLI startup, tree build, CFR, final BR, artifact save, and process RAM collection. Separate counters give planning/materialization vs solve loop; run file/iteration validation and evidence serialization are outside the timer. Windows memory is max child process peak working set observed before exit (5 ms query cadence); Linux measures each child's max RSS via GNU `time`. Max child memory is not a sum over sequential jobs or whole-machine RAM. Do not compare these RAM estimators across OSes or interpret a short end-to-end sample as a production throughput acceptance.

## Verification evidence

- The full census uses stock [`flop_4bp.toml`](../../../examples/hu-postflop/flop_4bp.toml), with only stopping/storage/thread controls replaced and the indicated explicit weighted overrides. All 22,100 unordered flops were planner inputs under each group, **not** full stock CLI solves. The verifier checks exactly the expected subgroup, all witnesses in both directions, closure, pairwise disjoint complete orbits, full multiplicity per representative, and independent Burnside enumeration by card-cycle lengths.
- Independent fixed-iteration flop controls use real stock `solve` and `export summary/actions/strategy`. EV and unilateral BR gain come from the final stock evaluation; BR utility is EV plus gain. Root action frequencies and concrete action-by-hand vectors are compared after mapping the hole cards. Positive controls are near-equivalence checks with recorded f32 drift, never an assertion that CFR histories or average policies are identical. Wrong-merge controls compare genuine distinct-board runs. The ordered partial list also checks repeated rows and a turn/river swap that must not merge.
- The separate river replay exports each literal river game's stock node ordering, weighted combo maps, and terminal payoff matrices. It verifies a bijection of all action nodes and terminal cells; it transfers one trained representative policy to every member decision node, including unreached nodes, with exact inverse round-trip before injection. It scores both boards with stock root EV and BR and zero further CFR iterations, without locks. This only certifies the shown full fixed-river transfer; it is not evidence of lossless multi-street `.sol` remapping.

### Results

| Group test | Representative flops out of 22,100 | Multiplicity → number of representatives |
|---|---:|---|
| S4, no explicit suit weights | 1,755 | 4 → 299; 12 → 1,170; 24 → 286 |
| S3, spades fixed by BTN `AsKs:0.4` | 5,252 | 1 → 299; 3 → 2,639; 6 → 2,314 |
| S2, hearts also fixed by BB `AhQh:0.25` | 12,519 | 1 → 2,938; 2 → 9,581 |
| Identity, diamonds also fixed by BTN `AdKd:0.3` | 22,100 | 1 → 22,100 |

[Census and independent CLI controls](validation-windows.json): Across five valid pairs, max absolute root EV/BR, gain, or NashConv drift was `1.23e-7` BB; max root action-frequency drift was `8.63e-7`; 8 of 370 action-by-combo probabilities differed after mapping, max `1.53e-5`. Negative controls showed up to `0.915` BB for a different-rank board and `0.0154`/`0.0206` BB for wrongly merging a same-rank board across asymmetric orbits. Ordered partial list: 4 rows, 2 orbits (multiplicities 3 and 1); swapping turn and river was not merged. Ten fail-closed regressions passed.

[Fixed river replay](river-replay-windows.json): A non-involutory 3-cycle in the asymmetric S3 range group mapped 6 action nodes and 1,944 terminal payoff cells. The representative policy was trained for 48 iterations. After injection with **0** additional iterations on either board, all 210 installed action-by-combo probabilities, both stock EVs, and both stock BR utilities matched exactly at reported precision. This does not claim bit-equivariant CFR or policy transfer on other boards.

[Paired Windows workload](workload-windows.json): Each round measured 16 raw vs 4 representative stock solves, 12 iterations per actual solve. Raw total wall: `2.494 / 3.255 / 3.134` s; representative total wall: `0.776 / 0.720 / 0.764` s; median paired ratio **4.10×** (range `3.21–4.52×`). Representative preparation took `18–21` ms. Peak observed child working set was `24.63` MiB raw vs `24.58` MiB representative across rounds, so the benefit here is fewer solves, not lower peak memory per solve. No timing from an omitted row was measured or imputed.

### Stock build used for local evidence

Windows 11 `10.0.26300`, Intel Family 6 Model 165 Stepping 5 (16 logical CPUs), 32 GiB RAM, one solve thread. Rust `1.97.0 (2d8144b78 2026-07-07)`, `x86_64-pc-windows-msvc`, LLVM `22.1.6`; Cargo `1.97.0 (c980f4866 2026-06-30)`. Stock CLI prints `solvers 0.2.1 (4d15a79a)`. SHA-256: baseline archive `e58cba2e2f19895c33739f3fd333dbba5d75f340e575aa4e2499edac437ed7b3`, `Cargo.lock` `e229ebcdea29e472a52237e876e3e728862d3a20a3da55aa01b8b7cde3bac3d8`, build flags `.cargo/config.toml` `144d563007668a15d8bacbadd5b026b3ce346a0e57fa7e73ea8235346090cd21`. Executable, fixture and mapped-profile hashes are in the evidence JSON. Raw run artifacts live in ignored scratch and are reproducible from the tracked configs and commands, not required for the retained evidence.
