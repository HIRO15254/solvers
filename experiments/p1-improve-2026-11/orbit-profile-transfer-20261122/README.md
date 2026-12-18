# Literal-board frozen policy transfer across public flop orbits

Experiment only. Stock baseline `4d15a79a628056db579bec0f926b005070a9b4da`. This follows the [board planner](../board-orbits-20261122/README.md) and the [independent cloud holdout](../orbit-quality-budget-20261122/aws-results.json). The holdout independently trained its boards, so its raw root values were not a test of transferring the same policy. For example the two monotone boards at 150 iterations had 0.732% vs 0.105% pot half-NashConv; the rainbow pair also differed.

## What the verifier checks

1. `run.py train` runs the stock CLI independently on each literal board. It requires completed, fixed-budget runs and checks the exact board and iteration returned by stock `export summary`, against the requested TOML and `run.json`. Raked public `flop_4bp.toml` is otherwise unchanged: explicit f32 storage, one thread, fixed budgets and checkpoint saving. Stock in-tree ISO is **on** for both held-out pairs. f64 CFR at 150 is a trajectory control, not a claim that the entire CFR iteration uses f64; the compact arena is still f32. The small control trains with ISO off.
2. `transfer.rs` accepts identical self-contained games apart from literal boards, parses both full weighted ranges using the stock parser, and requires a suit permutation preserving every weight in both. Each root's exact blocked compact combo map and pair mass are checked separately. Stock tree builders run independently for the original and omitted literal board, retaining their own board order. Matching starts at both roots; each matched action node must have the same actor, street, contributions and action menu. Terminal nodes are compared by stock payoff basis probes in both seat orientations, with a separate compatibility and showdown rank audit on every distinct paired public-board chart.
3. At every default-ISO chance edge, reconstruct both boards' stock `deal_groups_with` and stock `orbit_perms` gauges, using the respective board-blocked ranges. Validate every distinct actual sparse transition/mask against its dealt members and validate the `k/45` or `k/44` weight. If `p` maps source to member at the parent and the source orbit representative needs gauge `q` to map to `p⁻¹(member representative)`, the next private/public map is `p∘q`. This applies recursively on the river and on all-in runouts, where viewer labels may not contain cards. Enforce complete node coverage, not positional equality of child IDs across games. Also test whether the two actual reach operators commute under the corresponding parent and child hand maps, including unsymmetrized basis inputs.
4. Read native f32 weighted strategy sums from the stock final checkpoint; inject the exact mapped action columns into fresh unlocked F32Storage with iteration **0** and no regrets imported into the target. Stock normalization computes each hand's average using its own action-order arithmetic. Separately decode every full `.sol` node via the stock reader and score again to distinguish fixed-point u16 artifact error from transport error. EV and BR are computed by separate stock full-tree walks with the f64 terminal kernel and f32 reach/value arrays; also record the stock fused production evaluator. No constraints, new training, saved values, or adaptive river re-solves are used to score the omitted board.
5. An additional verifier lifts the already trained default-ISO policy to all **physical** runouts using the source gauges (including nonrepresentative deals), then transports this explicit policy with the *single global* root suit map between two separately built unmerged evaluators. Use this to distinguish the literal-game lift from any ambiguity when lifting a separately charted member quotient. The default-ISO case is checked in step 3 independently; the unmerged evaluator in this step does not replace it. Explicit runout score and default quotient score are distinct claims.

## Results

[Machine-readable replay](results-windows.json), Windows native release, one thread. Transfer deltas below are the largest absolute difference in the two seats' EV, BR utility, or BR gain for the **same** policy on the two boards. Half-NashConv percentages are relative to the 48.5 BB root pot.

| Pair and CFR rule | Independent half-NashConv, source / member | Native default-tree transfer delta, BB | Explicit literal-tree transfer delta, BB |
|---|---:|---:|---:|
| `Jc 6c 3c` → `Jh 6h 3h`, 150 f32 | 0.731991% / 0.105060% | 1.04e-6 | 3.52e-7 |
| Same, 300 f32 | 0.083745% / 0.038205% | 6.36e-7 | 4.60e-7 |
| Same, 150 f64 CFR | 0.287437% / 0.099454% | 9.88e-7 | 1.94e-7 |
| `Ac Kd 6h` → `As Kh 6d`, 150 f32 | 0.038702% / 0.208611% | 2.18e-7 | 2.18e-7 |
| Same, 300 f32 | 0.052785% / 0.013705% | 2.46e-7 | 2.46e-7 |
| Same, 150 f64 CFR | 0.089439% / 0.125664% | 4.13e-7 | 4.13e-7 |

The independent f32 gaps reproduce the cloud results, including the underlying 150-iteration NashConv BB values exactly; the driver confirmed each artifact's literal board and iteration against the request. The transferred monotone 150 policy retains approximately **0.732%** on hearts, not the independently trained hearts policy's **0.105%**. At 150 iterations the legacy f64 CFR mode does not eliminate the independent gaps. These results isolate the discrepancy to independently produced policies, not to a mismapped stored board or a tested game-tree/payoff non-equivalence. They do not locate the first divergent CFR iteration or identify which numerical operation seeds the divergence.

- Default-tree monotone audit: 60,704 decisions, 1,326 chance nodes, 101,555 terminals, 349,349,200 terminal basis values (two seats) per budget. All 698 distinct paired branch charts commute under the selected witness. The physical expansion executes 44,109 nonidentity gauge compositions across the runout edges. Direct physical and member-quotient-derived expansions agreed on every live mapped action probability. The source-to-member witness maps the free suits in order; this is not a result for every possible gauge.
- Default-tree rainbow audit: 209,736 decisions, 2,808 chance nodes, 352,520 terminals, 609,154,560 terminal basis values per budget. All reach operators match; these distinct-rank rainbow flops leave no nonidentity stabilizer for turn/river.
- Decoded `.sol` replay transfer deltas were below `8.18e-7` BB for both public pairs. Comparing `.sol` to native checkpoint on the **same** board changes EV/BR/gain by up to `1.99e-5` BB on the public cases. That larger difference is artifact quantization/renormalization, not cross-board transport.
- A smaller weighted unmerged flop fixture covered 14,410 decisions and 7,058 terminals at 12 iterations, with fixed-policy drift below `7.09e-8` BB. A non-invariant `AsKs:0.4` override rejects the transfer before reading policy storage.

## Safe use of an omitted board

For these verified pairs, the representative's frozen, weighted-average behavioral policy can be queried on a particular **literal** member street, betting history and hole combo. Map the root to the representative with the recorded witness, follow matching action labels, and at each literal future deal track the chosen stock branch plus the composed private-combo relabeling. Read the representative policy at that mapped decision, with the mapped combo index; the action amounts do not change. The policy does not require re-training on the member. The same transfer can be independently scored for EV and best response on the member, as done here. In the fixed policy replay, a better independently trained member does not improve the transferred policy's certificate.

Do not infer bit-identical numerical outputs, policies produced by another independent CFR solve, or branch/display IDs. The native `.ckpt` weighted averages and `.sol` decoded policy are distinct; for any quality decision, score the actual representation that will be used. These cases do not certify arbitrary suit witnesses or every P1 config, nor any profile, asymmetric witness violation, omitted-river artifact, or general product `.sol` remapper. A failed witness, non-matching tree or non-commuting quotient outside the tested cases is not authorization to relabel an artifact. No product flags or APIs changed.

## Run

Use the same clean release archive and Cargo artifacts as the previous planner experiment. The JSON log must be from a successful stock baseline release build, with `.rlib` locations valid on this machine. No crate changes or new stock build required if that experiment already ran.

```sh
E=experiments/p1-improve-2026-11/orbit-profile-transfer-20261122
S=runs/p1-round2-orbit-transfer
python -B "$E/run.py" train --scratch "$S"
python -B "$E/run.py" replay --scratch "$S" --out "$S/results.json"
python -B "$E/run.py" query-check --scratch "$S" --out "$S/query.json"
```

`--cargo-log` and `--public-config` can point to another clean archived build and fixture. `--kinds mono rainbow unmerged` selects cases. Execute sequentially or use a fresh scratch path; stock training and the probe run one worker thread. This is quality/identity evidence, not a speed benchmark. Full checkpoints and solutions are reproducible scratch artifacts; the retained JSON stores hashes, literal boards, structural counts, scores, and mismatch witnesses. No renamed `.sol`, per-board wall estimates, or interchangeable independently trained policy claims.

### Query a concrete omitted-board decision

```sh
Q="$S/transfer"   # On Windows use transfer.exe.
D="$S/mono-150-f32"
"$Q" query "$D/1.toml" "$D/0/checkpoint.ckpt" root QcQd
"$Q" query "$D/1.toml" "$D/0/checkpoint.ckpt" 'xx[2s]xx[4d]' QcQd
"$Q" query-sol "$D/1.toml" "$D/0/solution.sol" 'xx[2s]xx[4d]' QcQd
```

In the timed representative-only workflow, use `query-sol` with the representative's existing **full** `solution.sol` and the omitted board's game TOML. `final_checkpoint = false` is fine: this mode needs no checkpoint or extra training, and the omitted board's stop ceiling does not have to match the source artifact's. `query` instead uses an existing stock checkpoint's native weighted averages. Both modes verify the source's embedded game and use the same literal-card mapping. Output includes representation, actual source iteration count, board/history/combo coordinates, and **zero** member training. It is an experimental lookup, not a `.sol` generator or a latency benchmark.

The output is the behavioral action distribution for that hand, not the hand's probability of reaching the node. The [query evidence](artifact-query-windows.json) independently populates the literal member tree from the frozen native or decoded packed representative policy and compares the resulting action columns. The literal river `xx[2s]xx[4d]`, `QcQd` maps to `xx[2d]xx[4h]`, `QsQh` in the source. Its gauge changes `[2,0,1,3]` at the root to `[2,3,1,0]` at that decision (`cdhs` indexing). The CLI rejects a wrong-rank `.sol`, an actual stock `no-rivers` `.sol`, invalid action history, board-blocked combo, and freeze profile.

Both representations matched their respective independently populated literal reference exactly at both decisions. The observed maximum native-vs-packed probability delta was `6.18e-6` at the root and `2.97e-6` at the river. A standalone 300-iteration full `.sol` in a directory without a checkpoint also answered the river query for the member's 150-iteration game TOML; the output correctly reported 300 source iterations and zero member training.

### Root-street packed lookup

```sh
"$Q" query-sol "$D/1.toml" "$D/0/solution.sol" x AdAh
```

Before the first new public card, a compatible root suit witness maps only the hole combo. The matched cash config and exact pre-blocking range weights prove the same actor and action menus at every root-street betting history. `query-sol` uses the stock artifact index to parse and resolve the history as an action node, verifies legal acting-seat support, and decodes just that action block through the stock reader. Stock `F32Storage` normalization includes its uniform fallback for zero sums. This applies to a flop, turn, or river **starting** street, not to a river reached from a flop artifact. Unadmitted inputs are rejected; histories with a public deal still use the full verified transport and its composed suit gauges. `query-sol-audit` builds and independently fills the literal member tree and checks the fast result when applicable.

`root_query_check.py` compares every legal action-by-combo row on the root streets of both long fixtures against the independently expanded policy: **16 decisions and 480 hand rows** on rainbow; **16 and 664** on monotone, **3,146 action probabilities** total, bit-exact. It also checks the actual root, after a check, after a bet using the stock `bb` history alias, a forced one-action river-start node, a mixed-action river-start node, and the nonrepresentative post-deal fallback. Malformed and non-action histories, the wrong actor's range, off-support or blocked cards, changed ranges/guard, profiles, incompatible boards, and `no-rivers` fail without output.

[Warm local query timings](root-query-windows.json): five consecutive paired process launches after a warm-up per arm, alternating order, including index read and JSON output. No solve or artifact-write time is included.

| Literal member command | Previous helper (`9857b07a`) | Root-street fast path |
|---|---:|---:|
| Rainbow `query-sol … x AdAh` | 1.880 s | 46.9 ms |
| Monotone `query-sol … x AdAh` | 1.095 s | 27.7 ms |
| Monotone `query-sol … 'xx[2s]xx[4d]' QcQd` | 1.098 s | 1.103 s |

The exact `x AdAh` queries cost roughly 40× less locally. No post-deal speedup: the last row still pays for whole-tree transport. These are local query costs, not an end-to-end cloud acceptance measurement.

The [separate Linux acceptance](../orbit-quality-budget-20261122/README.md) compares both executables against the same immutable solution and independently times four complete answers, from the first solver launch to the last query returning. It separates same-street lookups from the two-deal control and includes the increased peak RSS on the full-tree fallback. It is not a speedup in the CFR loop.

Reproduce using the prior training and `query-check` outputs above, plus separately linked helpers. From the repo root:

```sh
T="$S/root-street-fast"
mkdir -p "$T/previous" "$T/final"
git show "9857b07a:$E/transfer.rs" > "$T/previous/transfer.rs"
PYTHONPATH="$E" python -B -c 'import run,sys; from pathlib import Path; from types import SimpleNamespace; t=Path(sys.argv[1]).resolve(); args=SimpleNamespace(cargo_log=Path("runs/p1-round2-orbits/cargo-stock.jsonl")); stock=run.stock(args); args.scratch=t/"previous"; run.build(args,*stock,args.scratch/"transfer.rs"); args.scratch=t/"final"; run.build(args,*stock)' "$T"
python -B "$E/root_query_check.py" \
  --current "$T/final/transfer" --previous "$T/previous/transfer" \
  --solver runs/p1-round2-orbits/source/target/release/solvers \
  --training-runs "$S" --scratch "$T/check-new" --out "$T/root-query.json"
# Use the .exe suffix for the three binary paths on Windows.
```
