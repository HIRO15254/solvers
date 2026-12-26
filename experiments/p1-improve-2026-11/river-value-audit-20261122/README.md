# Auditing two extreme conditional river values

Localized SOL-32 investigation of the exact hand/node keys selected by the [earlier output experiment](../river-output-cost-20261122/extremes-windows.json). Source `4d15a79a628056db579bec0f926b005070a9b4da`; no product changes. Flop: `Ks 7h 2d`, `xx[8h]xx[4d]`, OOP `AdKh`. Turn: `Ks 7h 2d 3c`, `xx[3h]`, IP `Kd3d`. Both are cash with 5% rake, 4 BB cap and integer chip rounding; no constant-sum assumption.

## Same-policy audit

1. Run the **unchanged** CLI to its stock `0.1%pot` target. Save a final raw checkpoint and `.sol` together from the same frozen F32 solver state. Independently run with `solution_streets = "no-rivers"` and verify both seat EVs, BR gains, iteration and NashConv agree exactly. Restore the full checkpoint without another CFR iteration, independently recompute both stock root BR values/EVs, and check against full artifact metadata. Keep the two export bases separate: root measures at the original boundary are not a claim about the combined trunk and independently re-solved river.
2. Select the identical stock node by history; read the original uncompressed f32 average and the saved/reloaded policy in stock action-major/compact-hand order along the ancestor path and at every river decision. Multiply the original, unrounded policy components and starting weights in f64, using the actual stock chance masks. Directly exclude opponent cards colliding with hero or board. In parallel capture the stock live `visit_expected_values` reaches and raw CFV (stock f64 terminal kernel, f32 tree and API), and reconstitute its pre-packing conditional value and node quantization scale.
3. Independently enumerate every compatible hero–opponent pair and every terminal in the chosen complete river subtree. Recover each stock baked payoff on the unambiguous integer chip grid via unit-reach queries. This preserves the actual fold payoffs, rake, all-in settlements, ties/splits and stock reporting offset; rank comparison is used only to report descriptive matchup mass. At the opponent's nodes multiply each private hand's reach by its own probability and sum child values. At the hero's nodes mix stock policies for EV or maximize over legal actions given the whole opponent range for conditional BR (never maximize separately per opponent hand). Also sum terminal path probabilities and their EV contributions as a cross-check.
4. Report four frozen evaluations: original/reloaded upstream reaches crossed with original/reloaded river strategies. Against the genuine `no-rivers` artifact, the stock lazy resolver builds a new game from the reloaded trunk reaches. Compare its per-hand return and subtree strategies at 100, 500, 2,000 and 8,000 iterations to independent enumeration of *those new strategies* under the same reloaded reaches. Verify the CLI's exact full/500/2,000 selector rows agree with the original Windows observation; no large artifact needs to be retained for reproducibility.

Conditional value is `raw CFV / compatible opponent reach + spot-start offset`; e.g. the logged raw CFV is in **BB times unnormalized reach**, not BB. The selected hand's own reach gates display and enters joint weight, not its payoff denominator. BR minus EV is a fixed-opponent, selected-hand, selected-river continuation gain, not a difference between two separately solved EVs. `root_weight_for_this_hero_at_selected_entry` uses rooted compatible-deal normalizer and the stock chance branch weights; in a merged branch it would correspond to the engine representative with its multiplicity. Whole-game quality uses the two independently computed unilateral gains in this raked game, not constant-sum endpoints.

## Verdict

The large differences come from **different continuation policies**, not a wrong denominator or broken value encoding. The real original profile played poorly at these low-joint-reach hand/node pairs. Stock stopped at a root-weighted threshold; it did not certify every conditional hand. Do not describe a missing-river re-solve as recovering the saved policy or inheriting its original root bound. Label its values as a new river solve at the stated budget; keep the full artifact if the original policies or values are required.

| Selected hand | Original conditional EV (f64, BB) | Stock before save (BB) | Stored, read by CLI (BB) | Reloaded strategy on its own reaches (f64, BB) | Conditional BR against original opponent (f64, BB) |
|---|---:|---:|---:|---:|---:|
| Flop OOP `AdKh` | −50.377627717 | −50.377624512 | −50.377625 | −50.421934116 | 0.271104412 |
| Turn IP `Kd3d` | 10.719340452 | 10.719339371 | 10.719252 | 10.719240434 | 13.006706898 |

Stock's pre-save minus independent original EV differed by `+3.21e−6 / −1.08e−6 BB` (flop/turn). Both stored reads matched the predicted packed value exactly. The flop value was the peak absolute entry of its node block and had zero value-encoding error; the step was `0.00153745 BB`. The turn value encoding shifted the pre-save value by `−0.000087738 BB` at a step of `0.000470411 BB`. These are separate from the change when playing the reloaded strategy. For the flop, quantizing only the river strategy changed the EV by `−0.000292 BB`; quantizing only the trunk reaches changed it by `−0.044015 BB` (three compatible opponent combos rounded out); both together shifted it by `−0.044306 BB`. On the turn the total same-profile shift was `−0.000100018 BB`, almost entirely from river strategy rounding.

| Case | Unrounded own weight | Compatible opponent mass, original → reloaded | Unrounded opponent total | Original compatible mass, hero win / tie / loss | Original selected hand/line root weight |
|---|---:|---:|---:|---:|---:|
| Flop | 0.0136618921 | 0.00614081939 → 0.00613575745 | 0.0379848074 | 0.000155424 / 0.0000543528 / 0.005931043 | `4.047e−11` |
| Turn | 0.0000130169046 | 426.874712467 → 426.875271618 | 457.432962775 | 423.905645251 / 0 / 2.969067216 | `6.938e−10` |

Opponent compatibility is about 16.17% of reaching opponent mass on the flop and 93.32% on the turn. The original flop numerator `−0.4567395782 BB·weight` divided by `0.00614081939`, plus the `24 BB` start offset, gives `−50.377627717 BB`. The turn numerator is `3508.628592317 BB·weight` with offset `2.5 BB`. Own mass is not the denominator. Both hand/line weights include actual chance weights and the root normalization. Changing **only** the hero's continuation from its original strategy to a BR against the unchanged opponent gains `50.648732 BB` locally on the flop and `2.287366 BB` on the turn. With the rest of the tree held fixed, their contributions are only `2.050e−9` and `1.587e−9 BB` respectively at root.

- **`AdKh`:** at 106 iterations it checked `79.84%`, bet `16.005 BB` `19.99%`, and jammed the rest. After checking and facing a `76 BB` shove it called `77.72%` despite a `−70.488 BB` conditional call value against the realized opponent, versus `0 BB` folding. After the small bet and an opposing shove it called `97.32%` with `−73.521 BB` call EV versus `−16.005 BB` folding. Those two paths alone contributed `−35.802 BB` to its local profile EV. The fixed-opponent BR checks and folds to either bet; its `+0.271 BB` comes from the occasional check-through. By 500 re-solve iterations the hero checks and folds to both bets to f32 precision; the new opponent almost never checks through for this matchup.
- **`Kd3d`:** at 376 iterations, after OOP checked, IP jammed `74.66%` (`8.410 BB` if it jams) rather than always betting `4.125 BB` (`13.747 BB` following a best response thereafter). It had only `5.75e−8` of the reaching IP weight before packing (quantization of the ancestor policy raises the exported weight to `1.5259022e−5`). On the independently resolved policies it nearly always bets small there, but the opponent keeps changing through the budget sweep. The original BR value `13.006707 BB` is against the **original** opponent and is not an upper bound on values against later opponent profiles.

| Re-solve iterations | Flop independent same-policy EV (BB) | Flop local NashConv (BB) | Turn independent same-policy EV (BB) | Turn local NashConv (BB) |
|---:|---:|---:|---:|---:|
| 100 | −0.000183968 | `1.13e−6` | 17.054116 | 0.112962 |
| 500 | `−5.65e−7` | `1.48e−7` | 13.783044 | 0.013659 |
| 2,000 | `6.83e−7` | `−5.50e−9` | 12.721788 | 0.001059 |
| 8,000 | `−7.05e−7` | `−4.53e−9` | 12.584603 | 0.000113 |

The independent and stock resolver same-policy EVs differed at most `1.35e−6 BB`. Flop resolve is already near zero at 500; the small signed differences and negative local stock NashConv at later budgets are floating-point noise. The turn hand's EV still moved by `0.1372 BB` from 2,000 to 8,000 even as the local range-weighted NashConv fell, so do not treat either finite-budget hand figure as a converged value.

| Start | Iterations | Root original EV (OOP / IP, BB) | Root original BR gain (OOP / IP, BB) | NashConv (BB) | Half NashConv (%pot) |
|---|---:|---:|---:|---:|---:|
| Flop | 106 | 4.977917310 / 40.559210026 | 0.046584370 / 0.046683770 | 0.093268140 | 0.096153 |
| Turn | 376 | 1.830511206 / 3.191204842 | 0.005489772 / 0.005408631 | 0.010898403 | 0.099076 |

Both output-mode runs and the frozen full checkpoint reproduced these values. This is a two-node audit, not a guarantee about the rest of the artifact or a whole-tree evaluation of the reloaded/stitched profile. [Raw results](results.json) include leaves, action distributions, exact stock CLI rows and expected values; [manifest](manifest.json) SHA-256 (LF) `373aa0ae0dc3d73bf4eea6c29b69023af90dc253f74e6910155e2735048307ec`.

## Reproduction

Run from the repository root with Git, Rust stable and Python 3.12+:

```sh
b=experiments/p1-improve-2026-11/river-value-audit-20261122
s=runs/p1-round2-value-audit/reproduction
python -B "$b/run.py" build "$s/build"
t="$s/build/source/target/release"
cli="$t/solvers"; probe="$t/examples/p1_river_value_audit"
[ -f "$cli" ] || cli="$cli.exe"
[ -f "$probe" ] || probe="$probe.exe"
python -B "$b/run.py" generate "$cli" "$s/artifacts"
mkdir -p "$s/evidence"
python -B "$b/run.py" audit "$cli" "$probe" "$s/artifacts" "$s/evidence/results.json"
```

The runner takes fixture bytes from `git show` and canonicalizes Python/Rust source hashes for LF/CRLF. `build` provides a clean-archive reproduction path; local measurement reuses frozen archive libraries and the CLI whose SHA-256 exactly matches the original Windows experiment. Probe uses two Rayon threads, stock preflight 2 GiB, a 128-node selected-subtree cap and 100,000 pair-terminal cells. It never changes a policy or a stored value. No network/cloud, product edits or workspace suites.

Actual local commands (Git Bash; dependency libraries from the previous clean archive build of the same source). Direct linking the archived rlibs without `-C lto=thin` failed; the command shown below is the successful second link. No new workspace build was run.

```sh
b=experiments/p1-improve-2026-11/river-value-audit-20261122
s=runs/p1-round2-value-audit
deps=runs/p1-round2-lp/source/target/release/deps
args=()
for crate in anyhow hu_engine hu_postflop nlh rayon serde_json; do
    found=("$deps"/lib"$crate"-*.rlib)
    [ "${#found[@]}" -eq 1 ] || exit 1
    args+=(--extern "$crate=${found[0]}")
done
rustc --edition=2024 -C opt-level=3 -C lto=thin -C codegen-units=1 \
    -C target-cpu=native -L "dependency=$deps" "${args[@]}" \
    --crate-name p1_river_value_audit "$b/probe.rs" -o "$s/p1_river_value_audit.exe"
python -B "$b/run.py" generate target/release/solvers.exe "$s/artifacts"
python -B "$b/run.py" audit target/release/solvers.exe "$s/p1_river_value_audit.exe" "$s/artifacts" "$b/results.json"
```

The commands use fresh output paths. Windows CLI SHA-256 `934dea508ffe55af25c4e6388d1502f6eecf39ebf9d97005462ceef0069eb542` matches the prior extreme-case file; both full/500/2,000 EV triples are exact matches. Linux was not run.

Executable provenance: the Windows CLI is the report-only candidate documented in `experiments/p1-improve-2026-11/report-root-only-20261122/README.md` at tag `archive/pre-1.0-cleanup`, not the pristine archive binary. Its `solve`/`export` logic was unchanged. The probe linked against the pristine baseline libraries; on the two selected histories its independent outcomes also agree with the Linux baseline's reported maxima. These checks do not depend on identical executable bytes across platforms.
