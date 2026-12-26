# Performance workloads

These `solvers.nlh/v1` game definitions are used for benchmarking and regression tests. They are valid inputs for the released Preflop solver; no research settings are required. They are not tutorials or fixed solve budgets. Run `solvers validate FILE --resources` before solving, then adjust the memory, time, and iteration limits as needed. A cold trunk table or EHS² cache can require substantial memory and time. To reproduce a research run that used nondefault abstraction or sampling settings, use its recorded settings in a research build.

The table, ranges and menus are canonical baselines used by [the public-tree identity tests](../../crates/mw-preflop/tests/nlh_tree_identity.rs). Review changes to those definitions deliberately and update the corresponding structural pins and validation evidence together.

`hu_pushfold_5bb.toml`, `hu_pushfold_10bb.toml` and `hu_pushfold_20bb.toml` are benchmark B1 of [the Preflop method redesign plan](../../docs/plans/p2-method-redesign.jp.md): heads-up push/fold games checked against an independent exact implementation. The identity tests do not pin them.

`3max_2bb.toml` and `6max_2bb.toml` are short-stack tree baselines. `6max_position_selector.toml` is a larger 20-BB tree with menus selected by the last preflop aggressor.

The GTO Wizard-derived B4 reference workloads are local-only and are not distributed; see `packaging/gtow-local-only.json`.

`hu_20bb_postflop.toml` and `6max_20bb.toml` are benchmarks B6 and B7 of the same plan, for the L1 leaf model (abstracted heads-up postflop at preflop leaves where two players see the flop). B6 is a small heads-up 20-BB tree with limps, opens and all-ins and one postflop bet (half pot or all in) per street. B7 is `6max_20bb_checkdown.toml` (B3) with the checkdown rule removed, so its postflop menus apply. The identity tests do not pin them.
