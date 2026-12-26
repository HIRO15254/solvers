# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Release tags use `v` followed by the workspace version, for example `v0.1.0`.

## Compatibility from 1.0

The input schema, `solvers.nlh/v1`, is the compatibility unit. Within 1.x,
no `solvers.nlh/v1` key is removed or renamed, and an accepted key keeps its
meaning. New keys may be added. A default value may change in a minor
release; this changelog names the change. A run's saved effective config
(`run.toml`) spells out every default it used.
Binary artifact formats (`.sol` and `.mwsol` solutions and their checkpoints)
may change in a minor release, never in a patch release. A version rejects
the formats it does not support and asks you to re-solve from a current
`solvers.nlh/v1` config.
Version 1.0.0 reads P1 `.sol` formats 7–9 and resumes P1 checkpoint formats
5, 6 and 8. A profile checkpoint whose compatibility hash differs under the
current normalization must be re-solved.
Preflop reads only `.mwsol` v10 and resumes only `.mwckpt` v11; Preflop
solutions and checkpoints from any earlier build must be re-solved.

### Before 1.0

The input schema, `solvers.nlh/v1`, is the compatibility unit. A 0.x minor
release may remove `solvers.nlh/v1` keys: a removed key fails with the
unknown-key error `NLH002`, and this changelog gives its migration. Binary
artifact formats (`.sol` and `.mwsol` solutions and their checkpoints) may change in any 0.x minor
release; compatibility with older artifacts is not guaranteed. Unsupported
older formats are rejected with guidance to re-solve from a current
`solvers.nlh/v1` config.
Version 0.1.0 accepts only P1 `.sol` format 4 and checkpoint format 5.
Version 0.2.0 reads P1 `.sol` formats 7–9 and resumes checkpoint formats 5, 6
and 8 written by 0.2.0. It rejects every `.sol` written by 0.1.0 and cannot
resume checkpoints written by 0.1.0, whose compatibility hash differs; re-solve
those runs from a current config. Version 0.2.1 reads and resumes the same
formats as 0.2.0.
The human-readable `--version` includes a Git revision (`unknown` when unavailable);
run manifests keep `cliVersion` as the plain workspace semantic version.

## [Unreleased]

- One build now includes both heads-up Postflop and 2–9 player Preflop,
  including the GUI. The CLI no longer has a `p2` feature switch.
- Saved Preflop strategies distinguish unknown reach from zero. The new
  solution index records action-value presence; older solutions and
  checkpoints require a new solve. Postflop checkpoints with an obsolete
  profile hash must also be re-solved.
- Run listings and status use `progress` for the latest iteration; cache
  notices go to stderr. A damaged run no longer hides other runs.
- A mismatch between the solutions selected for comparison returns exit 2
  for either solver. Corrupt artifacts return 3; file I/O failures return 1.
- Odd chips are split once per pot, even when folded contributions create
  multiple layers with the same eligible winners.
- Preflop `[solver] bunching` also accepts `"ordered"` for cash games where
  every seat starts with the full range. It removes the remaining hands and the
  board from the deck before counting the folded seats' cards, and needs much
  more time and memory. `true` stays the default; checkpoints cannot switch
  between the two.
- Preflop training needs smaller update buffers and does less repeated work per
  board.

### Removed

- Removed P2's External-Sampling MCCFR solver. `solver.kind = "range-vector"`
  and `"single-hand"` fail with `NLH003` at `solver.kind` (exit 2). Omit the key
  or set it to `"trunk"`, then re-solve.
  - Omit `[solver]` keys `seed`, `opponent_exploration`, and `batch_sweeps`,
    and the `[solver.abstraction]`, `[solver.discount]`, and `[solver.pruning]`
    tables. Under `[solver.stop]`, omit `max_sweeps`, `check_every_sweeps`,
    `confirmations`, `evaluation_samples`, and `deviator_traversals`. These
    keys fail at their own paths with `NLH002: …: unknown key` (exit 2).
    Use `max_iterations` for the iteration limit and `check_every` for the
    evaluation interval; sweep counts do not carry over.
  - Omit `[solver.stop] target` or give it a string with a unit, such as
    `"0.05bb"` for chip EV or `"0.01%prizes"` for ICM. A bare TOML number fails
    with `NLH002` (`wrong TOML type`); `"default"` and unitless strings fail
    with `NLH003` (`expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes`). Both exit 2.
  - `resume` rejects `--max-sweeps`, `--evaluation-samples`, and
    `--evaluation-cadence`; `inspect` and `evaluate` reject `--samples` and
    `--br-traversals` as unexpected arguments (exit 2). Use `resume
    --max-iterations` for the final-pass iteration ceiling and put any
    evaluation cadence in `solver.stop.check_every` for a new solve. `resume
    --stop-target` requires a unit. For re-evaluation use a current run
    directory or checkpoint with `--eval-boards` and `--seed` as needed.
  - Only `.mwsol` v10 and `.mwckpt` v11 can be read. Earlier versions fail with
    exit 3 and `is no longer supported; re-solve from the current configuration`.
    Migrate the config and solve again rather than resuming. `status`,
    `watch`, and `runs ls` can still read old run records.
  - The trunk ICM example `examples/mw-preflop/tournament_icm_trunk.toml` is now
    [tournament_icm.toml](examples/mw-preflop/tournament_icm.toml).
  - P2 refuses a tree whose path from the root exceeds 512 nodes with `NLH003`
    at `tree` (exit 2), as P1 does. Such a tree (for example minimum raises
    repeated hundreds of times) used to end the process with a stack
    overflow. Cap the raises in the script.

### Added

- Preflop `validate`, `solve`, and `resume` warn on stderr when a starting
  range gives the combos of one hand class different weights, for example
  `warning: range BTN: suit-asymmetric AKs (0..1), using class mean`. The
  class mean is used. JSON `validate` lists the warning under `warnings`.
- Release archives smoke-test a Preflop solve with an empty table cache and
  start the GUI on every target.
- `LICENSE-POLICY.md` records the provenance and licenses of the bundled
  flop groups, GUI assets, and examples.
- P1 records the stop reason in `run.json` as `status` and in its `done:` line
  as `status=`, matching the manifest's `completion`.
- P2 accepts `N%pot` for cash stop targets. Both products accept `Nprizes`
  for absolute tournament stop targets.
- `solvers export <solution> summary` reports `utility_unit` (`BB` or
  `prizes`) for both products; it is the last CSV column. P2
  `inspect --view summary` has the same key.
- `solvers validate --format json` reports `icm` for both products: `null` for
  cash, otherwise `fieldPlayers`, `paidPlaces`, `mode` (`exact` or
  `quadrature`) and `quadratureNodes`.
- P2 per-seat evaluation output (`evaluate`, `inspect --view ev`, `run.json`)
  carries the `position` name next to the `seat` index. Re-evaluation output
  from a run directory or checkpoint also carries `unit`. P2 `run.json`
  records `kind`, `gameKind` and `configSchema`, as P1 does.
- P2's `trunk` method uses L0 Preflop DCFR and L1 Postflop leaves. The
  Preflop-only `.mwsol` stores final metrics; the phase-aware `.mwckpt`
  stores the full state and resume configuration. Re-evaluation uses a run
  directory or checkpoint; a bare solution reports stored metrics. Own leaf
  groups use a first-pass profile and a fresh second pass.
- P2 trunk adds `[solver.leaves]`, optional unit-bearing stop targets, and the
  `resume --max-iterations` override. See the input and CLI references for
  defaults, resource requirements, and evaluation semantics.
- Trunk resource validation reports the calibrated estimate even above the
  configured limit; solve and resume still refuse admission. Canceled runs
  omit stale final evaluations, and phase and iteration counts are explicit.
- P2 stores the acting seat's value of each action, per Preflop decision node
  and starting-hand class, in `.mwsol` v10. `export <solution> ev` returns `ev`
  and the new `action_ev` column for the acting seat, `inspect` strategy cells
  and `inspect --view ev` at any node carry both, and `browse` shows them with
  `ev`, `ev <action>` and `combos`. A value is the seat's expected utility when
  it takes the action and every seat then follows the stored average strategy;
  it is not a best-response value. `[output] action_ev = false` skips the
  computation and the storage; at the same iteration, strategies and
  evaluation metrics are the same either way, while the effective config and
  its hash differ. `validate --resources` counts the values in `treeBytes`.


- P1 `profile.freeze_upstream.line = true` (`solvers relock --freeze-upstream
  --line`) re-solves the line below a lock that gives every hand one action,
  on the assumption that the whole range arriving at the locked node takes
  that action. Only the subtree below the action is iterated, also when the
  locked node is the root. The run stops when the line's own exploitability
  meets the target, with `%pot` measured against the pot at the line node.
  The result is labelled as conditional in the solve output, in `run.json`
  (`profile.conditional`, `profile.lines`), in `export <sol> summary`
  (`conditional_lines`) and in `inspect --sol`. The key is off by default and
  is written to the effective config only when set, so existing configs, their
  hashes and their results are unchanged. Such a run cannot be resumed, and
  the daemon and Web GUI do not offer the option.
- P2 builds add `solvers browse`, an interactive stdin/stdout viewer for a
  saved P2 `.mwsol` (Preflop only) or an experimental `p2-class-profile`
  version 1 JSON, detected by content. It shows class strategies, the seat's
  own reach, combo-weighted frequencies and the stored root evaluation, with
  `--node` (the selectors of `export --node`), `--config` (class-profile JSON
  only) and `--color auto|always|never`.

### Changed

- Preflop `export`, `inspect`, and `browse` mark classes outside the starting
  range instead of reporting them as visited like learned classes.
- Preflop `export ev` streams its rows. On an 835 MB solution,
  `--node all` peaked at 1.5 GiB instead of 7.4 GiB.
- The bundled `3max_smoke.toml` uses the default thread count. The first
  Preflop solve on a machine builds about 130 MB of tables in the cache; this
  takes minutes, and the CLI reports each table only when it is finished.
- Preflop documentation separates parser defaults from template choices:
  an omitted `tree.script` stays empty, and the CLI templates add the
  half-pot, no-raise rule for three-player flops. The examples match the
  documented behavior.
- Preflop Results now loads a node in one request. Preflop `export decision`
  bundles its tree, actions, strategy, EV, and range views as JSON.
- Preflop `export` with several `--node` values reads only those nodes and
  their ancestors instead of the whole solution, and whole-solution reads
  (`--node all`, `compare`, `browse`) decode faster. Output is unchanged.
- Preflop three-way flop leaf solves look up hand buckets, information sets
  and terminal payoffs by index instead of by hash, draw opponent hands with a
  bounded search, and build the hand-bucket tables with less sorting. A
  refresh of 380 leaves takes about 40% less time. With `threads = 1`, the
  first refresh of a one-leaf run took 12.4 s before and 5.1 s after. Results
  are unchanged.
- The GUI Runs page polls the run list every 15 seconds while no run is queued
  or running (every 2 seconds otherwise), and refreshes on window focus.
- Tournament configs with `economics.rake` still fail, now with `NLH002`
  instead of `NLH003`. Cash configs with `economics.payouts` or
  `economics.outside_field` already use `NLH002`.
- P1 `compare` now refuses previously accepted pairs with different effective
  `[economics]`, such as different payouts or rake. Use `--cross-game` for the
  old behavior. Cash and tournament solutions still cannot be compared.
- P1 `resume` accepts `--max-iterations`, `--stop-target`, and edits to
  `solver.stop.max_iterations` and `solver.stop.target` in `run.toml`, with
  three exceptions:
  - `hs-dcfr` uses the planned iteration limit for discounting, so the limit cannot change.
  - Frequency targets update training at evaluations the limit can move, so the limit cannot change.
  - `freeze_upstream` uses the stop target to choose the solve scope, so the target cannot change.
- `inspect` fails with an input error (exit 2) when a flag is written that the
  given input does not use, instead of ignoring it: `--iterations` and
  `--target-nash-conv` apply to a P1 config, `--river-iterations` and
  `--river-target` to a P1 `--sol` artifact, `--node`, `--view`, `--actor`,
  `--eval-boards` and `--seed` to a P2 artifact. P2 `export` rejects the
  P1-only `--rest-of-street`, `--resolve-rivers`, `--river-iterations`,
  `--river-target` and `lock` the same way, and `evaluate` on a
  `.mwsol` rejects `--eval-boards` and `--seed` with exit 2. Omitted flags
  keep their defaults; P1 `export` is unchanged.
- P2 names a starting-hand class `class`: the `combo` column of P2
  `export strategy` / `range` / `ev` and the `hand` key of P2 `inspect` grids
  are now `class`. P1 keeps `combo`, where a row is one specific combo.
- P2 compares its stop target with `NashConv / seats`. Two-seat runs use
  the same divisor as before; P1 is unchanged.
- P2 evaluates before it stops on the first interrupt, as P1 does: it saves
  the checkpoint, runs the final evaluation, then writes the checkpoint,
  `run.json` (`evaluation`) and, in the final pass, the solution with
  `action_ev`. A second interrupt during that evaluation exits at once and
  leaves the checkpoint saved before it. When several stop reasons hold, P2
  reports `target-reached`, `max-iterations`, `cancelled`, `time-limit` in
  that order (a reached target or iteration limit beats a cancel, as in P1).
  P2 `run.json` now ends with a newline.
- P2 now lifts a size below the minimum to all-in when the stack cannot reach
  the minimum, as P1 always did. Such configs build a different tree; their
  earlier P2 checkpoints and solutions cannot be resumed or compared. P1 is unchanged.
- Both products apply tree-script rules through one shared implementation
  (`nlh::script::apply_rules`) and read `[solver.stop]` through one shared
  type and target resolver. P1 trees and results are unchanged.

- P2 `resume <run directory>` reads `run.toml`. `[run]`, `[meta]`,
  `solver.stop.max_iterations` and `solver.stop.target` may be edited there
  and take effect; command-line flags still override them. Any other
  difference from the config stored in the checkpoint is refused with exit 3,
  naming the key. Previously `run.toml` was ignored and overwritten.
  `resume --out` now copies the source `progress.jsonl`.
- P2 checks `[solver.stop]` by P1's rules. `check_every` given as another
  string or type fails with `NLH002`, and zero or a negative integer with
  `NLH003`. `target` must be a plain decimal with a unit: `"1e-2bb"` and
  `"+0.05bb"` are no longer accepted, and the diagnostic reads
  `expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes or Nprizes`.
  P2 warns `no stop target: runs until max_iterations or max_time` when
  `target` is omitted.
- P2 `validate --resources` JSON uses P1's names: `nodes` (was `treeNodes`),
  `memoryEstimateBytes` (was `requiredBytes`) and `memoryLimitBytes` (was
  `limitBytes`). The human output prints the economics line in P1's form and
  one resource per line. The memory refusal reads
  `resource limit: P2 memory estimate … bytes exceeds memory limit … bytes`.
- P2 `export … range` rows carry `history` (the first CSV column).
  `export … tree --node all` returns action nodes only, in tree order; name a
  terminal node to export it.
- P2 `compare` JSON keys are snake_case: `shared_infosets`, `only_left`,
  `only_right`, `mean_strategy_l1`, `max_strategy_l1`, `iteration_delta` (was
  `sweepDelta`), `left_stop_status` and `right_stop_status`. The always-empty
  `realCardSamples` and `seats` are gone.
- The P2 `done:` line labels seats by position (`ev_BTN`, `gain_BTN`) instead
  of `ev_p0`.
- P2 messages and help no longer use the internal word "trunk"; for example
  `NLH003: --eval-boards requires --view ev`.

- Preflop solver: `[solver.values]` selects how flop values are computed, and
  `[solver.values.solve]` configures the three-player solve. Three-player
  flops default to solving and refreshing values during the final pass;
  `three_way = "checkdown"` uses checkdown values instead. P2 `.mwckpt` v11
  saves value tables for resume and re-evaluation. P2 `.mwsol` v10 records the
  providers; comparisons reject different provider combinations.
- P2 checks its input and artifacts more strictly. `validate` rejects an odd
  `solver.leaves.eval_boards`, and a `solver.leaves.opponent_levels` with
  fewer than three streets unless `low_spr_levels = "none"` (`NLH003`); both
  used to fail later, inside the solve. `none` in `opponent_levels` is valid
  only on its own. A key of the other product (`solver.cfr_precision` in P2
  input; `solver.bunching`, `solver.leaves`, `solver.values` and
  `output.action_ev` in P1 input) gets the hint naming that product.
  `inspect` refuses `--seed`, like `--eval-boards`, anywhere but the root of
  `--view ev` (exit 2). `evaluate <RUN>` re-evaluates from the checkpoint
  without reading the run's `solution.mwsol`. Reading and writing `.mwsol`
  reject stored action values that disagree with their metadata flag or lack
  a final evaluation, two rows for one decision and class, an acting seat
  outside the table, `u16` rows that do not sum to the full denominator, and
  stop statuses the solver no longer writes.
- P2 resolves the tree-script sizes `e` and `Ne` against the stack the
  opponents can match (the `%effective` base: the actor's street all-in or the
  largest street total a non-folded opponent can reach, whichever is smaller)
  instead of the actor's own stack. A size that reaches that amount is the
  actor's all-in, so a river `e` and `a` are one action. P1, whose tree already
  uses the effective stack, is unchanged; P2 trees change only where the actor
  covers every opponent left. Solutions and checkpoints of scripts that use
  `e` or `Ne` there were built with the old sizes; re-solve them.

- P2 trunk models card bunching from folded seats by default, for chip EV and
  for ICM (`[solver] bunching`: default `true`). From each fold it estimates
  the cards the folding seat holds, then adjusts the reach and ranges of the
  later seats, deals the hands left in three-or-more-way pots without shared
  cards, and shifts the board ranks of two-player preflop showdowns. With ICM
  the prize value of a folded seat takes the same factors in its weight.
  Postflop leaf boards are unchanged. It reads a T3 table of disjoint hands
  and a table of T2 by board rank, both built into the cache on first use, and
  counts them in the memory estimate. Chip EV iterations take longer: about 2%
  on a 100bb six-player cash tree, about 90% on a 20bb tree without Postflop.
  Set `bunching = false` to solve without this model.
- Reduce allocation churn during trunk postflop training with a bounded pool of
  chunk update buffers. In a shared-machine 8-thread K5 probe, sampled peak
  private memory rose 3.8% while page faults fell 21.6% and kernel CPU 31.4%.
- The P2 trunk memory estimate counts the training buffers its workers hold
  at once: two per eight boards plus two strategy rows, sized like the
  `threads` largest leaves. It replaces a flat per-slot term, grows with
  `threads` and `boards`, and is reported as `trainingBufferSlots` by
  `validate --resources`. Calibrated on 32-thread Linux and 4-16-thread
  Windows solves, it no longer refuses a 16-thread 100bb six-player trunk on
  a 32 GB machine.

- P2 accepts only `solver.kind = "trunk"` and uses it by default. `resume`
  accepts `--max-iterations` and a unit-bearing `--stop-target`.
- Speed up tournament ICM preflop solves by sharing heads-up terminal outcome
  calculations across folded seats without conditioning on their cards.
- Heads-up postflop `report` ranks only the hands present in either root
  range when computing OOP showdown equity. It still evaluates every legal
  runout. This changes report generation, not CFR iterations, stopping
  criteria, CSV columns, or the two-seat `range_equity` API.
- An unprofiled heads-up postflop `report` records only the builder's root
  action labels. It no longer retains descendant display metadata or builds
  a viewer index. Profiled reports still build the index for their selectors;
  the betting rules, solve and CSV output are unchanged.
- P2 solution exports use shared P1 field names and BB units, with node
  selectors available through the CLI and daemon. Seat and actor names are
  table positions (such as `BTN`, `SB`, `BB`). The 169 class weights are
  average per-combo weights in 0..1, not combo totals; individual combo weights
  cannot be recovered, and node reach does not account for other seats' actions
  or card removal. Action frequencies use acting-seat class reach weights and
  remain unknown when reach is unknown.
- P2 `export` and `inspect` show actions as P1 does (`fold`, `check`, `call`,
  `bet X`, `raise to X` with the street raise-to amount in display notation)
  and histories in P1's token grammar (`r2.5c`; the root is empty). Node
  selectors accept P1's forms (tokens, `/` label paths, indices, BB, `Nbb`,
  `Nc`) plus the 32-hex history key; a bad selector exits 2. `.mwsol` files
  keep their stored labels. Tree `children` and inspect children follow the
  action order, and streets are named (`preflop`).
- P2 tree `stored` means at least one strategy block exists at that history,
  not that every class was visited. Summary uses common names including
  `iterations`, `nodes`, and `stored_nodes`. `effective_stack` is null, and
  `wall_secs` reports saved elapsed time when available. Values a solution
  does not hold (other seats and classes without values in `export ev`, or a
  solution saved with `[output] action_ev = false`) are null in JSON or empty
  cells in CSV, not zero.
- P2 rejects rest-of-street expansion; decision and lock exports and river
  re-solving remain P1-only.
- P2 run and progress metadata use the shared iteration and elapsed-time
  field names while retaining P2-specific metrics.
- P2 game fingerprint scheme v3 identifies chip-based game configuration.
- P2 `validate` reports that unused tree rules are not checked, with or
  without `--resources`. Resource estimates cover the trunk solve.

### Fixed

- When a short all-in bet under one big blind is completed to a full bet,
  players who already called it may raise again.
- Rake conditions on `players_saw_flop` count every player who reached the
  flop, even if some later fold.
- Preflop tree scripts now reject board-variable names as parameter or alias
  names and as unquoted comparison values, regardless of comments.
- A BB size that follows a `param` standing for the verb or the action kind
  (`param kind = raise`, `replace kind [2.5]`) is now rounded with the same
  warning, and shown as chips in `tree.rules`, like a size after a literal
  keyword. The tree it builds is unchanged.
- Preflop `evaluate` and `inspect` on a run now use `[run] threads` instead of
  every available core.
- The GUI Setup page shows a Preflop `solver.values.two_way` or
  `solver.values.four_plus` error on the Solver step instead of sending it to
  the TOML step.
- P2 no longer aborts a solve when a periodic checkpoint cannot be saved, for
  example while another program holds the file. It retries for about 10
  seconds, warns, keeps the previous checkpoint and saves again at the next
  interval. If the final save fails, the solution and `run.json` are still
  written and the run ends as failed, naming the checkpoint path.
- P2 `validate` without `--resources` builds the preflop tree. A script that
  leaves a seat without actions fails there with
  `NLH003: tree: tree rules leave an empty action menu on Preflop for <position>`
  (exit 2) instead of passing validation and failing later with exit 1.
- P2 artifact commands exit 2 for user mistakes that used to exit 1: `export`
  of `decision` or `lock` from a `.mwsol`, an unknown `--actor`, incompatible
  `compare` inputs, and `evaluate` of a solution without a stored evaluation.

- `solvers inspect` reads P2 trunk solutions that store final metrics: the
  default `node` view and the `summary` view no longer fail with
  `data did not match any variant of untagged enum InspectData`. Their seats
  report `profile_ev` and `gain` as `export summary` does.
- P2 trunk's L1 leaves bucket flop and turn hands among the combos that share
  no card with the cards dealt so far. Before, a pass bucketed among the
  combos live on its whole five-card board, so cards not yet dealt changed a
  hand's flop and turn bucket. Trunk checkpoints written before this change
  have another identity and are refused on resume; re-solve from the config.
- P2 with tournament prizes, `bunching = false`, `three_way = "solve"` and
  four or more seats: at a flop reached by three players, a folded seat's
  prize value is now weighted by the reach of the three seats still in the
  hand. It was added without that weight, in learning, in evaluation and in
  the stored action values. The default `bunching = true` was not affected.
  Earlier solutions and checkpoints of such configs were computed with the
  old weight. Their checkpoints still resume, so re-solve from the config
  rather than resuming.

## [0.2.1] - 2026-11-03

This patch release reads `.sol` files and resumes checkpoints and run
directories written by 0.2.0; compatibility hashes are unchanged, including
for configs with `[profile]`. A config whose bet size or rake fell exactly on a
decimal rounding boundary now gets the exactly rounded chip amount (see
Changed). If that changes the tree's shape, resuming its 0.2.0 checkpoint fails
with a storage mismatch; re-solve that spot. Configs, scripts, selectors and
`.sol` files beyond the new input limits (see Changed), such as a betting line
longer than 511 decisions, are rejected.

### Security

- The daemon caps JSON request bodies at 64 MiB (HTTP 413) and concurrent
  request handlers at 64 (HTTP 503), and applies its TLS exposure check to the
  addresses it actually binds.
- A request declaring a huge body could abort the daemon: its HTTP server,
  tiny_http 0.12.0, allocated the whole declared `Content-Length` when
  discarding an unread body. The daemon now builds a vendored, patched
  tiny_http (`third_party/tiny_http`) that never drains an abandoned body,
  closes a connection after any request that carried a body, and times out a
  connection after 60 seconds without data.

### Changed

- Size coefficients and rake rates are read as the shortest decimal that
  round-trips the written number and multiplied and rounded in integer
  arithmetic. Results differ from 0.2.0 only where its binary floating-point
  product fell on the wrong side of a rounding boundary: for example, `35%` of
  a 5,250-chip pot is now 1,838 chips under `nearest`, and a `0.07` rake on a
  5,500-chip pot is 385 chips under `up`. A BB amount whose chip conversion
  overflows is an input error.
- Tree-script conditions reject a bare condition-variable name on the
  right-hand side of a comparison or inside an `in` list with `NLH003`; quote
  it to compare text. `high_card` and `low_card` accept bare `2`–`9` as rank
  text.
- New input limits, each reported as an input error (`NLH003`) instead of
  exhausting the stack or memory: a heads-up postflop tree path has at most 512
  nodes; tree-script blocks nest at most 64 deep (also after `param`
  substitution, and a `param` value may not be `{` or `}`), an `if` chain has
  at most 64 conditional arms, a condition expression is at most 64 deep, and
  declaration and block expansion produce at most 1,000,000 tokens; a
  node-selector history has at most 4,096 bytes and 16 ambiguous `r...c`
  raises.
- Lock probability sums are checked once, with the solver's f32 arithmetic
  and its 1e-6 tolerance, by `validate`, the daemon's validation and `relock`;
  the GUI applies the same bounds. Sums within those bounds that the 0.2.0
  parser rejected are accepted.
- Effective configs write `[profile]` settings in the documented order, and
  the daemon's validation response for a run frozen to a base keeps the
  effective config's order.
- `compare` refuses solutions with different utility units, per-seat hand
  lists, trees or chance branches even with `--cross-game`, which now relaxes
  only the board, pot, effective stack and action labels and sizes. Comparison
  JSON reports how many unreachable hands it excluded, and a delta that is
  undefined for every hand is `null`.
- GTO Wizard-derived reference workloads and notes are no longer distributed
  with the source.

### Fixed

- `freeze_upstream` rejects a base whose suit-symmetry mapping is
  incompatible with the profiled tree instead of silently copying wrong
  strategies.
- A range whose compatible mass falls below numeric precision is an input
  error instead of a panic, and reported showdown equity keeps tiny compatible
  weights.
- Regret matching no longer produces non-finite strategies, and i16 storage no
  longer writes a zero quantization scale, for extremely small nonzero values.
- Tournament ICM no longer overflows with very large prizes; ordinary prize
  structures give bit-identical results.
- Tree-script diagnostics after `param` declarations name the right line and
  problem, and `define` conditions may continue over several lines while
  incomplete.
- Heads-up postflop runs record the actual completion reason, and a reached
  target or iteration limit wins over a simultaneous cancellation. A run whose
  event log cannot be opened is marked failed rather than left running, and
  appends stop after the first failed write.
- A failed periodic checkpoint save no longer stops the solve; if the final
  checkpoint cannot be saved, the `.sol` is still written before the error is
  reported. Checkpoint replacement retries for about 10 seconds (for example
  while Windows holds the file open), and oversized checkpoint metadata is
  rejected before the first iteration.
- River re-solves report incompatible reaching ranges and malformed action
  amounts as errors instead of panicking.
- `compare` and EV export omit hands that cannot reach the node, and the
  `inspect` REPL's `eq` refuses merged `[dealN]` branches that recorded no
  card, with guidance, instead of computing equity for the wrong board.
- Loading a malformed `.sol` fails cleanly on excessive tree depth, invalid
  action labels or oversized compressed data, and reading an index needs less
  memory.
- The daemon advances queued jobs without client requests, keeps queued
  solves and resumes across restarts, counts solver processes that survived a
  restart against the concurrency limit, records solver start failures as
  `failed`, and removes a run directory it reserved when writing its config or
  manifest fails.
- The daemon no longer leaves a connection unanswered when several arrive at
  once. Its HTTP server could queue a new connection for a worker thread that
  an earlier queued connection had already claimed, so the request waited
  until a busy connection finished; the vendored tiny_http now starts a thread
  instead.
- GUI Results shows the selected seat's range and EV for the seat not acting
  at the node, and the Runs page offers Results only for finished runs with a
  solution.
- GUI Setup shows wager bounds in BB inputs correctly, and range parsing
  rounds weights and treats whitespace as the solver does.
- GUI Tree preview ignores stale card deals, shows a deal error beside its
  branch, and resets walked streets when the document or chip scale changes.

## [0.2.0] - 2026-10-30

### Removed

- **Breaking:** removed `tree.allin_threshold` and `[tree.max_aggressive_actions]`
  from `solvers.nlh/v1`. Both now produce unknown-key `NLH002` errors, including
  when loading artifacts or checkpoints whose embedded configs contain them.
  Express aggression caps and all-in switching as ordered tree-script rules.
- **Breaking:** removed `tree.preflop_reraise_jam_above_stack`. It now produces
  unknown-key `NLH002`, is omitted from normalized/effective configs, and prevents
  loading `.sol`, `.mwsol`, or checkpoints whose embedded configs contain it.
  Migrate to `preflop when aggressions >= 1 { jam raise > 33.333%stack }` after
  the other preflop rules. Unlike the old exact ratio, the threshold uses the
  actor's maximum reachable street amount (hand-start stack minus antes), is
  rounded to whole chips (`table.chip_rounding`), and applies at its source
  position.
- **Breaking:** removed `tree.include_allin`. It now produces unknown-key
  `NLH002`, is omitted from normalized/effective configs, and prevents loading
  `.sol`, `.mwsol`, or checkpoints whose embedded configs contain it. Migrate
  `include_allin = true` by starting the script with
  `preflop, flop, turn, river { add bet [a] add raise [a] }` (listing only the
  streets the spot plays), which builds the same tree. The GUI Tree step's
  "Add all-in at every node" checkbox is gone.

### Added

- P1 `solvers relock` re-solves an existing run or `.sol` with profile
  fragments (`--add`, repeatable, including stdin) or a quick
  `--node` / `--hands` or `--category` / `--strategy` lock with optional
  `--confidence`. `--replace` replaces matching kinds and node strings,
  `--clear-profile` removes the source profile, and `--freeze-upstream`
  fixes ancestors to the source solution; by default the whole tree is free
  to re-solve. Use `--print-config` to inspect the merged config or `--out`
  to create a normal solve run.

- Heads-up postflop solver: opponent profile `[profile]` in `solvers.nlh/v1`
  (P2 rejects it). `[[profile.lock]]` fixes strategies per combo, hand range or
  hand-category expression, fully, partially or softly (`confidence`);
  `[[profile.incentive]]` adds an EV bonus to an action (fraction of pot or BB,
  excluded from reported EVs; runs become general-sum); `[[profile.frequency]]`
  targets an action frequency per runout; `freeze_upstream` fixes ancestor
  nodes to a base solution's average strategy. Node selectors accept `?`/`[?]`
  runout wildcards. New `export <sol> lock --node` view emits editable lock
  TOML from a solution. Profile-bearing `.sol` files use version 8, and
  `no-rivers` solutions with River constraints version 9 (below);
  frequency-target checkpoints use version 6 and frozen-subtree checkpoints
  version 8. Runs without a profile keep the other formats (`.sol` version 7,
  checkpoint version 5). The GUI shows and edits profiles.
- GUI Results "Lock & re-solve" queues incentives and frequency targets as well
  as locks before re-solving. GUI Setup can freeze upstream to a saved run the
  daemon manages: the client sends the run's ID (`freezeBaseRunId` on validate
  and create-run requests), never a host path, and the new run records
  `relockedFrom`. Results names a frozen run's base run and solution hash,
  never its host path.
- `freeze_upstream` accepts suit-asymmetric profile selectors (a specific card,
  suit or combo) against a base solved with suit-isomorphism merging; the base's
  strategies are mapped into the profiled tree's hand order. A base grouped more
  finely than the profiled tree, so that no unique representative exists, is
  still rejected.
- `no-rivers` solutions keep their River profile: the `.sol` stores River locks,
  incentives, the final frequency-target λ and frozen strategies, and the lazy
  River re-solve (viewer, `inspect --sol`, `export --resolve-rivers`) applies
  them without the base `.sol`. Frequency targets are held at the original run's
  final λ during the re-solve.
- Tree-script `jam ACTION OP SIZE` effect for `bet` / `raise` with `>=` / `>`.
  It replaces qualifying existing candidates with all-in, using only the size
  literal's street-target conversion for the threshold (no minimum-raise bump
  or stack cap). It runs in source order and never adds all-in on its own.
- Tree-script `merge ACTION within DIFF` effect for `bet` / `raise`. Walking
  the current candidates from the largest target down, it removes each one
  within DIFF of the last kept candidate, so the larger size survives and
  near-all-in sizes merge into all-in. DIFF reads a pot percentage, `bb`,
  `%stack`, or `%effective` literal as an amount; `merge` and `within` are
  reserved words.
- GUI Tree-step inputs for script `param` declarations, persisted as
  `[tree.params]` overrides. The size table writes its three-aggression
  per-street cap as script rules rather than structural configuration.
- GUI script and TOML editors built on CodeMirror 6: syntax highlighting
  (the TOML editor highlights the `tree.script` string as script), line
  numbers, bracket matching and auto-closing, `{ }` folding, search and
  replace, multiple cursors, context-aware completion and snippets, hover
  docs for variables, keywords, size literals and the script's own
  `param` / `define` declarations, and the daemon's validation error (or a
  TOML syntax error) marked on its line.
- `solvers tree --rest-of-street` (and `restOfStreet` on `POST /v1/tree`):
  each selected node is followed by the action nodes after it on its street,
  in preorder, stopping at chance and terminal nodes.
- GUI Tree preview redesigned as a per-street outline: every decision on the
  street with each action's BB amount, pot percentage (raises also as a
  multiple of the bet faced) and all-in, opened and closed by click or arrow
  keys; actions that close the street deal the next card, and the streets
  walked stay above. One request per street replaces one request per node.
- `solvers export --resolve-rivers` (with `--river-iterations`, default 500,
  and `--river-target`) and `resolve=rivers` on the daemon's P1 solution
  views: `actions` / `strategy` / `ev` at River nodes a `no-rivers` run did
  not store are answered by re-solving their River subgame from the stored
  reach, the same re-solve `inspect --sol` uses. Values share the stored
  subgame-start basis but are recomputed, not the original solve's.
- P1 export view `decision` (CLI `export SOL decision`, daemon
  `/solution/decision`): the `actions`, `strategy` and `ev` rows of the
  selected nodes as one JSON object from one load, so a `--resolve-rivers`
  re-solve runs once for all three. JSON only; P2 artifacts refuse it.
- `solvers export --rest-of-street` (and `restOfStreet=true` on the daemon's
  P1 solution views): each selected node is followed by the action nodes
  after it on its street, as in `solvers tree --rest-of-street`. At an
  unstored River entry, one `decision` export re-solves the River once for
  every action node below it.
- GUI Results re-solves the River nodes of a `no-rivers` run on the spot and
  shows their strategy and EV, marked as recomputed; it previously only
  pointed to `solvers inspect --sol`. One re-solve answers every action node
  of that River, so moving within it re-solves nothing; picking a River card
  again (even the same one) discards the re-solved River. Each action node
  now loads with one `decision` request instead of separate `actions` /
  `strategy` / `ev` requests.
- Chip denomination: `table.bb_chips` sets chips per BB (1–1,000,000,
  default 1000); `table.chip_rounding` selects `down`, `nearest` (ties up,
  the default), or `up`. Amount values are BB numbers or strings (`"N"`,
  `"Nbb"`), or exact whole-chip strings (`"Nc"`). BB values are rounded to
  chips, including line, selector and script amounts and the default 0.5 BB
  small blind. Validation warns when rounding changes a value, identifying
  its location, written BB value, resulting chips and mode. Legality is
  checked after rounding. For example, with `bb_chips = 3`, the default
  small blind is 2 chips under `nearest`; use `sb = "1c"` for exactly one.
  Lines, selectors and action labels accept BB or chip spellings. Human
  output uses the shortest bare BB decimal when the denomination has only
  factors 2 and 5, and `Nc` otherwise.

### Changed

- **Breaking:** amount keys lose their unit suffix and take the unit in the
  value: `stack_bb` becomes `stack`, `[table.stacks_bb]` becomes
  `[table.stacks]`, and likewise `sb`, `ante`, `bb_ante`, `straddles`,
  `outside_field`, rake `cap` and `rounding_unit`. A number is BB; `"Nc"` is
  exact chips. Old keys fail with `NLH002` naming the new key.
- **Breaking:** bare tree-script sizes now mean BB; pot percentages require
  `%`. An unmigrated `bet [50]` means 50 BB, not 50% pot. This also applies
  to script parameters, `[tree.params]` overrides, jam thresholds and merge
  differences.
- **Breaking:** effective configs, including `run.toml` and the configs
  embedded in solutions and checkpoints, write amount keys and line amounts as
  exact `Nc` chips; the script is kept as written. Re-reading an effective
  config gives the same config and repeats no rounding warning for keys or
  the line. `config new --template full` lists the same keys but writes
  amounts and line amounts in the table's display form (BB numbers such as
  `stack = 10` and `sb = 0.5` with the default `bb_chips = 1000`, exact `Nc`
  chips on tables whose chips have no terminating BB decimal); its commented
  heads-up postflop profile example now uses the template tree's labels.

  Migration: drop `_bb` from amount keys (values stay BB numbers); add `%` to
  every pot percentage in scripts, parameters and overrides (`bet [33, 75]`
  becomes `bet [33%, 75%]`, `cb = 33` becomes `cb = "33%"`).

- **Breaking:** heads-up postflop node histories and action labels give
  bet/raise amounts as the actor's raise-to amount on that street, as
  `spot.line` does, instead of the actor's total contribution since the spot
  started. After a 2 BB turn bet and call, a 2 BB river bet was `r2c[Th]r4`
  and `bet 4`; it is now `r2c[Th]r2` and `bet 2`. An old string can name a
  different node instead of failing, so rewrite `--node` selectors, profile
  `node` selectors and lock strategy keys written for 0.1.0 from the output of
  `solvers tree`.
- **Breaking:** heads-up postflop `.sol` files are format 7 (8 with a profile,
  9 for `no-rivers` with River constraints). Formats 1–6 are rejected; re-solve
  from a current config. The ordinary checkpoint format remains 5; profiles
  can also use formats 6 or 8 as described above. Checkpoints written before
  this release cannot be resumed because the effective config, and with it
  the compatibility hash, now records `bb_chips` and `chip_rounding`.
- Showdown ties split the pot into whole chips, and an odd chip goes to OOP.
  With rake or odd dead money, tied payoffs can differ by one chip from the
  previous half-chip split.
- Preflop solver (not in the downloads): `.mwsol` format 5 records `bb_chips`,
  action amounts as `amount_chips` and states as `pot_chips` /
  `remaining_stacks_chips`; formats 2–4 still load as `bb_chips = 1000`. The
  actions CSV has `amount_chips` and `bb_chips` columns, and inspect JSON uses
  `bbChips`, `potChips` and `remainingStacksChips`.
- Heads-up postflop solver speed and memory. Iterations with `i16` storage
  are about 17–23% faster. Evaluation computes EV and best response for both
  seats in one pass, about 10–16% faster without a `[profile]` and 10–13%
  faster with locks or incentives, and its values are unchanged bit for bit;
  with a profile, evaluation now adds about 20–40 MiB to peak memory instead
  of 110–260 MiB. Runs with a `[profile]` batch the subtrees that no lock or
  incentive reaches, so they reached the stop target about 13–15% sooner in
  the measured lock cases; their `f32` results differ slightly from before.
  Identical terminal payoff tables are shared and, on Linux, the memory used
  to build the tree is returned to the system before solving: memory after
  the build is about 60–70% lower and peak memory about 4–28% lower in the
  measured flop trees.
- The heads-up postflop solver's memory estimate (shown before solving, in
  `validate --resources`, and used by the `[run] memory` check and
  `storage = "auto"`) now counts what a run holds besides storage: the
  compiled tree, terminal evaluator and viewer index, `[profile]` slots,
  each thread's engine scratch and the checkpoint's multi-threaded
  compressor. The previous estimate was up to 5 GiB below the measured peak;
  the new one was about 1–16% above it for the measured flop trees of
  3–15 GiB and grows with the thread count. A `memory` limit that admitted a
  run before may now reject it or make `storage = "auto"` choose
  `i16-f32avg`; fewer `threads` lower the estimate.
  `validate --format json --resources` adds `checkpointWorkspaceBytes`,
  `residentBytes`, `gameBytes`, `profileBytes`, `threads` and
  `threadWorkspaceBytes`.
- On Linux, the heads-up postflop solver asks the kernel for transparent huge
  pages for its large regret and strategy arrays (64 MiB or more). With the
  default `madvise` system setting, iterations were about 1.5–7% faster in the
  measured flop trees; results and peak memory are unchanged. Systems with
  transparent huge pages disabled behave as before.
- Heads-up postflop runs with `freeze_upstream` (including `relock
  --freeze-upstream` and the GUI's "Freeze upstream to this solution") now
  iterate only the subtrees under the profile targets and keep the base
  solution's strategies everywhere else, because those parts are the same game
  as in the base solve. The stop target, progress and results are still the
  whole-tree values. On a flop SRP tree the solve to 0.1% pot took 0.66× the
  time for a flop lock, 0.17–0.18× for a turn lock and about 0.001× for a single
  deep node. The solver state and checkpoint hold only the subtrees, so
  whole-process time was 0.64–0.95× and peak memory 0.44–0.94× of the first
  subtree version in the measured cases (turn lock 0.66×, deep node 0.44×).
  Frequency targets are now updated inside the subtrees instead of forcing the
  whole tree. Results of frozen runs differ from before. Runs fall back to the
  whole tree for a root or no target, a base without stored strategies outside
  the subtrees (`no-rivers`), or a base whose remaining error alone reaches the
  stop target; `run.json` reports `profile.solve_scope` and `fallback_reason`.
- The memory estimate of `freeze_upstream` runs counts the subtree storage when
  the base's metadata and a dry run over the resolved selectors prove the
  subtree solve, and the whole tree otherwise; it was 1.07–1.37× the measured
  peak in the measured cases (an earlier estimate reported 9384 MiB for a run
  that peaked at 5797 MiB). Profiled `no-rivers` runs also count the
  River-constraint stream's workspace.
- Specifying both `tree.script` and `tree.source` now fails with `NLH002`
  (previously `NLH003`), as the input specification requires.
- Tree scripts now reject a street shorthand `when` without a condition and
  type-check `define` declarations even when they are unused. Invalid `param`
  declarations (self or forward references, values that are not a single token)
  are rejected even when `[tree.params]` overrides them.
- The daemon rejects submitted configurations that use `tree.source`, because
  submitted configurations must be self-contained.
- `inspect` without a config or `--sol`, and invalid `report` board-source
  arguments, exit with status 2 like other input errors.

### Fixed

- `solversd`: canceling a queued run now records it as `canceled` in the run
  directory before it leaves the queue, so a daemon restart no longer
  resubmits it. A run canceled before it started has no checkpoint and is not
  resumable; submit a new run instead.
- The P1-only distribution's `--help` lists only the commands and options that
  build supports (no `derive`, `evaluate`, `--cache-dir` or preflop-only
  flags), uses user-facing solver names, and `resume --help` describes
  heads-up `.ckpt` checkpoints. Its `--version` suffix is now
  `heads-up postflop only` (was `P1 only`).
- Numeric negative zero is accepted wherever a zero amount is allowed.
- A tree-script comment ending in `within` no longer breaks the next line.
- Malformed Unicode in a range returns a parse error instead of panicking.
- Type errors name the expected value instead of internal type names.
- Illegal line actions show amounts and moves in line notation and give the
  correct all-in call guidance; a board without a line explains that Preflop
  must be closed first.
- ICM with all-zero payouts no longer panics on large fields.
- Opening a `.sol` no longer reserves the full metadata and directory size
  limits in memory.
- Malformed `.sol` files (overflowing offsets or lengths, implausible chunk
  counts or dimensions, transitions that change the hand count, deals after the
  river) are rejected with an error instead of panicking or over-allocating.
- `report` rule warnings cover the whole requested board set even when solving
  is canceled early, and completion diagnostics report cancellation correctly.
- An explicit `[run] threads` no longer depends on detecting the processor count.
- `watch --poll-secs` rejects invalid intervals instead of panicking.
- `resume` refuses an unreadable or malformed manifest without replacing its
  config, and output-directory adoption fails if the directory cannot be read.
- Interrupted-run detection handles out-of-range Unix process IDs.
- `inspect` navigation (`go`, `grid`) accepts BB and chip action labels like
  `tree` and `export --node`, and `combos` excludes hands the player cannot
  hold at the node.
- The `sol: wrote` line reports sizes in binary units (KiB/MiB).
- Concurrent daemon submissions no longer exceed job slots or overwrite run
  directories, and waiting jobs start as soon as a slot is free.
- A repeated cancel no longer interrupts a running solve twice, which could
  lose its final checkpoint and `.sol`.
- Polling a finished run no longer misses its final events, and run summaries
  report a safe event offset for partially written logs.
- GUI startup links work with tokens containing URL-special characters.
- GUI setup: stale line-preset, tree-preview and validation responses no
  longer overwrite newer input; picked line moves reset when the table or
  document changes; range and stack errors show on their setup steps;
  file-open errors stay separate from validation; Windows-formatted TOML keeps
  multiline scripts readable.
- GUI ranges parse spaced intervals, f32-style weights and `random` like the
  solver; payouts keep their entered precision; effective-stack all-ins are
  labeled correctly with unequal stacks.
- GUI results and tree preview: Back works after opening Results without a
  run, CSV export failures are shown, malformed URLs no longer crash, the
  preview spinner stops when validation fails, re-dealing a card no longer
  shows stale branches, and keyboard focus returns to the tree after its
  focused item disappears.

## [0.1.0] - 2026-10-16

### Added

- P1 No-Limit Hold'em heads-up postflop solving from flop, turn, or river
  street starts, with ranges and a configurable betting tree supplied through
  `solvers.nlh/v1`. The solver uses exact combo-vector CFR without card
  abstraction and evaluates best responses in the specified finite game.
- Cash chipEV with optional rake and tournament ICM utility. Zero-sum games
  report exploitability; general-sum games report seat-specific best-response
  gains and NashConv without a zero-sum convergence guarantee.
- The `solvers` CLI for input creation and validation, solving and checkpoint
  resume, run monitoring, solution inspection, strategy/EV/range/equity export,
  solution comparison, and multi-board reports.
- The `solversd` job daemon with an HTTP API, bearer-token authentication,
  TLS support, and durable run-directory state.
- A Web GUI served by the daemon: P1 input setup, run progress and convergence,
  and node-by-node postflop result browsing.
- Version output with the workspace version and source Git revision; P1-only
  CLI builds identify themselves with `P1 only`.

### Distribution

- P1-only archives for Windows, Linux, and macOS containing `solvers`,
  `solversd`, and the built Web GUI. P2 Multiway Preflop and `derive` are
  excluded from these builds; P2 remains in the source repository as a
  provisional product whose method and quality guarantees are not yet decided.
- MIT OR Apache-2.0 licensing, bundled license notices, and SHA-256 checksums.
- Version 0.1.0 binaries are unsigned; Windows SmartScreen or macOS Gatekeeper
  may require the documented manual steps before execution. No installer is
  provided.
