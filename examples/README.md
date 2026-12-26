# NLH examples

All inputs use `solvers.nlh/v1`. Validate first with `solvers validate FILE`; see [the input specification](../docs/nlh-input-v1.jp.md). The Preflop examples use the trunk solver; try `solvers validate examples/mw-preflop/3max_smoke.toml --resources` before the first solve. Sizes describe the example settings, not a quality guarantee.

| File | Product | What it shows | Rough solve size |
|---|---|---|---|
| [river_small.toml](hu-postflop/river_small.toml) | Postflop | Small HU river, explicit ranges and BB bet | Seconds |
| [turn_small.toml](hu-postflop/turn_small.toml) | Postflop | Turn-to-river chance expansion | Seconds |
| [flop_srp.toml](hu-postflop/flop_srp.toml) | Postflop | Specification §14 BTN vs BB cash SRP with rake; lean GTO Wizard-style tree | 4.3 GB; minutes |
| [flop_3bp.toml](hu-postflop/flop_3bp.toml) | Postflop | BB 3-bet pot, three flop sizes | 1.8 GB; about a minute |
| [flop_4bp.toml](hu-postflop/flop_4bp.toml) | Postflop | BTN 4-bet pot, low SPR | 0.4 GB; seconds |
| [tournament_icm.toml](hu-postflop/tournament_icm.toml) | Postflop | Tournament payouts and outside field | Seconds |
| [river_script.toml](hu-postflop/river_script.toml) | Postflop | External [river.tree](hu-postflop/river.tree) and tree parameters | Seconds |
| [3max_smoke.toml](mw-preflop/3max_smoke.toml) | Preflop | Small three-max all-in tree with postflop checkdown | Small tree; trunk tables required |
| [6max_100bb_cash.toml](mw-preflop/6max_100bb_cash.toml) | Preflop | Specification §14 cash tree, no limps, checkdown except three-way Flops | Large; trunk table and cache preparation required |
| [tournament_icm.toml](mw-preflop/tournament_icm.toml) | Preflop | Tournament ICM with small illustrative iteration budgets | Small tree; trunk table and cache preparation required |
| [selectors_checkdown.toml](mw-preflop/selectors_checkdown.toml) | Preflop | Actor selector and postflop checkdown | Small tree; trunk tables required |
| [straddle.toml](mw-preflop/straddle.toml) | Preflop | Live UTG straddle | Large; trunk table and cache preparation required |

[bench/](bench/README.md) contains performance workloads. Exact regression inputs belong beside their tests in `crates/*/tests/fixtures/`.
