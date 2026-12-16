use std::path::Path;

use anyhow::{Context, Result};
use clap::ValueEnum;

#[derive(Clone, Copy, Debug, Default, ValueEnum)]
pub enum ConfigTemplate {
    #[default]
    Minimal,
    Full,
}

/// Select the product that will solve the common-input spot.
#[derive(Clone, Copy, Debug, Default, ValueEnum)]
pub enum ConfigProduct {
    #[default]
    P2,
    P1,
}

const P2_MINIMAL: &str = r#"# Six players, 100 BB each.
schema = "solvers.nlh/v1"

[table]
players = 6
stack = 100

# Keep the three-player postflop tree small.
[tree]
script = 'flop, turn, river when flop_players == 3 { replace bet [50%] remove raise }'

# Flop values by number of remaining players.
[solver.values]
two_way = "joint"         # Learn together with the preflop strategy.
three_way = "solve"       # solve in the final pass, or use checkdown.
four_plus = "checkdown"   # Use the value with no further bets.

# Settings for the three-player solve.
[solver.values.solve]
flops = 128               # Shared flop boards.
training_deals = 2000000  # Training deals per leaf.
value_deals = 4000        # Value samples per hand class and seat.
refresh_every = 100       # Refresh at iteration 1 and every multiple of this.
refresh_until = 1000      # Last iteration at which a refresh is allowed.
seed = 0                  # Random seed for the postflop solve.
"#;

const P1_MINIMAL: &str = r#"# A small heads-up river spot; the line derives the pot and remaining stacks.
schema = "solvers.nlh/v1"

[table]
players = 2
stack = 10
ante = 1

[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "2c 7d 9h Js Qs"

[ranges]
BTN = "AA,KK"
BB = "AA,KK"

# Keep this tutorial tree and its solve small.
[tree]
script = '''river { replace bet [50%] replace raise [50%] }
river when aggressions >= 2 { remove raise }
'''

[solver.stop]
# check_every defaults to "auto": adaptive with target, otherwise every 25 iterations.
max_iterations = 100
"#;

fn normalized(product: ConfigProduct, raw: &str) -> Result<String> {
    normalize(product, raw, false)
}

fn normalize(product: ConfigProduct, raw: &str, display: bool) -> Result<String> {
    fn write(
        document: &spot::Document,
        sections: &impl spot::ProductSections,
        display: bool,
    ) -> Result<String, spot::SpotError> {
        if display {
            document.normalize_display(sections)
        } else {
            document.normalize(sections)
        }
    }
    let document = spot::Document::parse(raw, Path::new("template.toml"))?;
    Ok(match product {
        ConfigProduct::P1 => write(&document, &hu_postflop::input::P1Sections, display)?,
        #[cfg(feature = "p2")]
        ConfigProduct::P2 => write(&document, &mw_preflop::input::P2Sections, display)?,
        #[cfg(not(feature = "p2"))]
        ConfigProduct::P2 => return Err(crate::product_support::input_error()),
    })
}

fn render(product: ConfigProduct, template: ConfigTemplate) -> Result<String> {
    let minimal = match product {
        ConfigProduct::P1 => P1_MINIMAL,
        ConfigProduct::P2 => P2_MINIMAL,
    };
    if matches!(template, ConfigTemplate::Minimal) {
        normalized(product, minimal).context("validating built-in solvers.nlh/v1 template")?;
        return Ok(minimal.into());
    }
    // Render the normalized document itself so new default keys cannot drift
    // from the full template. Amounts use the table's display form (BB numbers
    // here) instead of the effective config's exact chips, because people edit
    // this file. Optional values without defaults stay omitted.
    let effective =
        normalize(product, minimal, true).context("validating built-in solvers.nlh/v1 template")?;
    let mut rendered = String::new();
    let mut section = "";
    for line in effective.lines() {
        if line.starts_with('[') && line.ends_with(']') {
            section = &line[1..line.len() - 1];
            let description = match section {
                "table" => "Table size, chip denomination, stacks and forced contributions.",
                "economics" => "Cash or tournament utility.",
                "spot" => "Action line and board select the starting spot.",
                "ranges" => "Starting ranges keyed by fixed table position.",
                "tree" => "Betting menus and source-order script rules.",
                "solver" => "Product solver settings.",
                "solver.algorithm" => "Regret-discount schedule.",
                "solver.discount" => "Periodic regret-discount cadence.",
                "solver.pruning" => "Regret-based sampling pruning.",
                "solver.abstraction" => "Postflop hand abstraction.",
                "solver.abstraction.buckets" => "Postflop bucket counts by street.",
                "solver.leaves" => "Trunk postflop leaf card abstraction and sampling.",
                "solver.values" => "Flop values by number of remaining players.",
                "solver.values.solve" => "Settings for the three-player solve.",
                "solver.parallel" => "Chance-node parallelism thresholds.",
                "solver.stop" => "Stopping limits and evaluation cadence.",
                "run" => "Resource limits and checkpoint cadence.",
                "output" => "Solution artifact representation.",
                _ => "Effective section values.",
            };
            rendered.push_str("# ");
            rendered.push_str(description);
            rendered.push('\n');
        }
        if line.starts_with("bb_chips =") {
            rendered.push_str(
                "# Chips per BB; BB amounts and computed sizes round using chip_rounding: down | nearest | up.\n# Amounts accept BB numbers or strings (2.5, \"2.5bb\"), or exact chips (\"2500c\").\n# Tree sizes use BB without a suffix; use N% for a pot fraction.\n",
            );
        }
        if line.starts_with("cfr_precision =") {
            rendered.push_str("# CFR arithmetic: f32 (default) | f64 (legacy bit-identical); evaluation stays f64.\n");
        }
        if line.starts_with("bunching =") {
            rendered.push_str("# Model the cards that folded seats hold; default true.\n");
        }
        if line.starts_with("check_every =") {
            rendered.push_str(match product {
                ConfigProduct::P1 => "# auto: adaptive every 3-50 iterations with target, otherwise every 25; an integer fixes the interval.\n",
                ConfigProduct::P2 => "# auto: every 100 iterations; an integer fixes the interval.\n",
            });
        }
        if line.starts_with("storage =") {
            rendered.push_str(
                "# auto (default: f32 if it fits, otherwise i16-f32avg), f32, i16 (smallest), i16-f32avg.\n",
            );
        }
        if line.starts_with("final_checkpoint =") {
            rendered.push_str(
                "# P1: save the final resumable state; false keeps only periodic checkpoints.\n",
            );
        }
        if line.starts_with("pow4_reset =") {
            rendered.push_str(
                "# Reset DCFR averages at iterations 4, 16, 64, ...; default false for auto/f32/i16-f32avg.\n\
# With storage = i16, omitting pow4_reset defaults to true; explicit values take priority.\n",
            );
        }
        let value_key = if matches!(section, "solver.values" | "solver.values.solve") {
            line.split_once('=').map(|(key, _)| key.trim())
        } else {
            None
        };
        if let Some(key) = value_key
            && let Some(comment) = P2_MINIMAL.lines().find_map(|line| {
                let (name, rest) = line.split_once('=')?;
                (key == name.trim()).then_some(rest.split_once('#')?.1)
            })
        {
            rendered.push('#');
            rendered.push_str(comment);
            rendered.push('\n');
        }
        rendered.push_str(line);
        rendered.push('\n');
    }
    if matches!(product, ConfigProduct::P1) {
        rendered.push_str(
            "\n# Optional opponent profile (action labels are shown by solvers tree).\n\
# [profile]\n\
# freeze_upstream = { solution = \"runs/base/solution.sol\" }\n\
# [[profile.lock]]\n\
# node = \"x\"\n\
# hands = \"KK\"\n\
# strategy = { check = 0.5, \"bet 2\" = 0.5 }\n\
# confidence = 1.0\n\
# [[profile.lock]]\n\
# node = \"x\"\n\
# combos = { AhAd = { check = 1.0 } }\n\
# [[profile.incentive]]\n\
# node = \"root\"\n\
# category = \"overpair\"\n\
# action = \"check\"\n\
# pot = 0.03\n\
# [[profile.frequency]]\n\
# node = \"root\"\n\
# action = \"check\"\n\
# target = 0.5\n",
        );
    }
    Ok(rendered)
}

pub fn run(product: ConfigProduct, template: ConfigTemplate, out: Option<&Path>) -> Result<()> {
    let rendered = render(product, template)?;
    if let Some(path) = out {
        std::fs::write(path, &rendered)
            .with_context(|| format!("writing config template {}", path.display()))?;
    } else {
        print!("{rendered}");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const PRODUCTS: &[ConfigProduct] = &[
        ConfigProduct::P1,
        #[cfg(feature = "p2")]
        ConfigProduct::P2,
    ];

    #[test]
    fn all_templates_validate_and_normalize_idempotently() {
        for product in PRODUCTS.iter().copied() {
            for template in [ConfigTemplate::Minimal, ConfigTemplate::Full] {
                let raw = render(product, template).unwrap();
                let effective = normalized(product, &raw).unwrap();
                assert_eq!(normalized(product, &effective).unwrap(), effective);
                let document = spot::Document::parse(&raw, Path::new("template.toml")).unwrap();
                assert!(document.warnings.is_empty(), "{:?}", document.warnings);
                match product {
                    ConfigProduct::P1 => {
                        let settings = hu_postflop::input::Settings::parse(
                            &document.spot,
                            &document.solver,
                            &document.output,
                        )
                        .unwrap();
                        for coefficient in ["alpha = 1.25", "beta = 0.5", "gamma = 4.0"] {
                            assert!(effective.contains(coefficient));
                            if matches!(template, ConfigTemplate::Full) {
                                assert!(raw.contains(coefficient));
                            }
                        }
                        assert!(effective.contains("pow4_reset = false"));
                        assert!(effective.contains("final_checkpoint = true"));
                        assert!(effective.contains("check_every = \"auto\""));
                        assert_eq!(
                            settings.solver.stop.check_every,
                            hu_postflop::input::CheckEvery::Auto
                        );
                        if matches!(template, ConfigTemplate::Full) {
                            assert!(raw.contains("pow4_reset = false"));
                            assert!(raw.contains("omitting pow4_reset defaults to true"));
                            assert!(raw.contains("false keeps only periodic checkpoints"));
                            assert!(raw.contains("check_every = \"auto\""));
                            assert!(raw.contains("adaptive every 3-50 iterations with target"));
                        }
                        assert_eq!(
                            settings.solver.algorithm,
                            hu_postflop::input::Algorithm::default()
                        );
                        hu_postflop::input::lower(&document.spot, &settings).unwrap();
                    }
                    #[cfg(feature = "p2")]
                    ConfigProduct::P2 => {
                        assert!(!raw.contains("final_checkpoint"));
                        assert!(!effective.contains("final_checkpoint"));
                        let settings = mw_preflop::input::Settings::parse(
                            &document.spot,
                            &document.solver,
                            &document.output,
                        )
                        .unwrap();
                        mw_preflop::input::lower(&document.spot, &settings).unwrap();
                    }
                    #[cfg(not(feature = "p2"))]
                    ConfigProduct::P2 => unreachable!("P2 templates are excluded from this build"),
                }
            }
        }
    }

    #[test]
    fn full_templates_preserve_the_minimal_spot() {
        for product in PRODUCTS.iter().copied() {
            let minimal = render(product, ConfigTemplate::Minimal).unwrap();
            let full = render(product, ConfigTemplate::Full).unwrap();
            assert_eq!(
                normalized(product, &full).unwrap(),
                normalized(product, &minimal).unwrap()
            );
        }
    }

    fn leaves(value: &toml::Value, path: &str, out: &mut Vec<(String, toml::Value)>) {
        match value {
            toml::Value::Table(table) => {
                for (key, value) in table {
                    leaves(value, &format!("{path}.{key}"), out);
                }
            }
            value => out.push((path.to_owned(), value.clone())),
        }
    }

    #[test]
    fn full_templates_list_every_effective_key() {
        for product in PRODUCTS.iter().copied() {
            let raw = render(product, ConfigTemplate::Full).unwrap();
            let mut full = Vec::new();
            leaves(&toml::from_str(&raw).unwrap(), "", &mut full);
            let mut effective = Vec::new();
            let text = normalized(product, &raw).unwrap();
            leaves(&toml::from_str(&text).unwrap(), "", &mut effective);
            let full: std::collections::BTreeSet<_> = full.into_iter().map(|(k, _)| k).collect();
            let effective: std::collections::BTreeSet<_> =
                effective.into_iter().map(|(k, _)| k).collect();
            assert_eq!(full, effective);
            for (i, line) in raw.lines().enumerate() {
                if line.starts_with('[') && line.ends_with(']') {
                    assert!(raw.lines().nth(i - 1).unwrap().starts_with("# "));
                }
            }
        }
    }

    #[test]
    fn full_templates_spell_default_table_amounts_in_bb() {
        for product in PRODUCTS.iter().copied() {
            let raw = render(product, ConfigTemplate::Full).unwrap();
            let full: toml::Value = toml::from_str(&raw).unwrap();
            let table = &full["table"];
            assert_eq!(table["bb_chips"].as_integer(), Some(1000));
            assert_eq!(table["sb"].as_float(), Some(0.5));
            for key in ["stack", "ante", "bb_ante"] {
                assert!(table[key].is_integer(), "{key}: {}", table[key]);
            }
            // Amount keys live in [table] and [economics]; cards such as "2c"
            // elsewhere are not amounts.
            let mut values = Vec::new();
            leaves(table, ".table", &mut values);
            leaves(&full["economics"], ".economics", &mut values);
            for (key, value) in values {
                let text = value.to_string();
                assert!(
                    !text
                        .split(|c: char| !c.is_ascii_alphanumeric())
                        .any(|word| {
                            word.len() > 1
                                && word.ends_with('c')
                                && word[..word.len() - 1].bytes().all(|b| b.is_ascii_digit())
                        }),
                    "{key} = {text}"
                );
            }
        }
    }

    #[test]
    fn minimal_p1_template_solves() {
        let document = spot::Document::parse(P1_MINIMAL, Path::new("template.toml")).unwrap();
        let settings =
            hu_postflop::input::Settings::parse(&document.spot, &document.solver, &document.output)
                .unwrap();
        let config = hu_postflop::input::lower(&document.spot, &settings).unwrap();
        let payoff = hu_postflop::input::NlhPayoff::new(&document.spot).unwrap();
        let game = hu_postflop::try_build_postflop_game(&config, payoff.pipeline()).unwrap();
        let mut solver = hu_engine::Solver::<_, hu_engine::F32Storage>::new(
            game.game,
            hu_postflop::run::schedule(&settings.solver.algorithm),
            Some(100),
        );
        solver.set_cfr_precision(settings.solver.cfr_precision);
        solver.run(100);
        assert_eq!(solver.iteration(), 100);
        assert!(
            solver
                .exploitability()
                .0
                .iter()
                .all(|value| value.is_finite())
        );
    }

    #[test]
    fn the_cli_reference_covers_every_command() {
        let reference = include_str!("../../../docs/cli-reference.jp.md");
        let expected = [
            // solvers subcommands
            "config new",
            "validate",
            "solvers line <CONFIG>",
            "solvers tree <CONFIG>",
            "solve",
            "resume",
            "status",
            "watch",
            "runs ls",
            "inspect",
            "browse",
            "report",
            "export",
            "compare",
            "evaluate",
            "derive",
            "relock",
            // global and generated help
            "--help",
            "--version",
            "-h",
            "-V",
            "--cache-dir",
            "SOLVERS_CACHE_DIR",
            "NO_COLOR",
            "SOLVERSD_TOKEN",
            // per-command flags
            "--product",
            "--template",
            "--out",
            "--format",
            "--moves",
            "--show-effective",
            "--write-effective",
            "--resources",
            "--threads",
            "--memory",
            "--max-time",
            "--max-sweeps",
            "--stop-target",
            "--evaluation-samples",
            "--evaluation-cadence",
            "--checkpoint-interval",
            "--from",
            "--poll-secs",
            "--iterations",
            "--target-nash-conv",
            "--sol",
            "--river-iterations",
            "--river-target",
            "--node",
            "--color",
            "auto",
            "always",
            "never",
            "--rest-of-street",
            "--view",
            "--actor",
            "--samples",
            "--seed",
            "--br-traversals",
            "--boards",
            "--boards-file",
            "--output",
            "--cross-game",
            "--line",
            "--board",
            "--base",
            // v1 validation fields and template values
            "p1",
            "p2",
            "minimal",
            "full",
            "ruleHitStatus",
            "not-checked",
            "complete",
            "incomplete",
            "warnings",
            "effectiveConfig",
            "memoryLimitBytes",
            "storage",
            "withinLimit",
            "configSchema",
            "gameKind",
            // inspect REPL
            "show",
            "`go <action\\|index>`",
            "up",
            "root",
            "grid",
            "range",
            "eq",
            "combos",
            "ev",
            "help",
            "quit",
            // exit codes and signals
            "`0`",
            "`1`",
            "`2`",
            "`3`",
            "`75`",
            "`130`",
            "SIGINT",
            // daemon
            "solversd",
            "--runs",
            "--bind",
            "--tls-cert",
            "--tls-key",
            "--solver",
            "--max-concurrent",
            "--token",
            "/v1/validate",
            "/v1/line",
            "/v1/runs",
            "/v1/runs/{id}/events",
            "/v1/runs/{id}/artifacts",
            "/v1/runs/{id}/solution/{view}",
            "mean_strategy_l1",
            "max_ev_delta",
            "/v1/runs/{id}/cancel",
            "/v1/runs/{id}/resume",
        ];
        for token in expected {
            assert!(
                reference.contains(token),
                "the CLI reference is missing {token}"
            );
        }
    }

    #[test]
    fn common_input_reference_covers_every_effective_key_and_literal() {
        let reference = include_str!("../../../docs/nlh-input-v1.jp.md");
        for token in [
            "schema",
            "meta",
            "name",
            "description",
            "derived_from",
            "run_id",
            "solution_hash",
            "line",
            "board",
            "table",
            "players",
            "stack",
            "stacks",
            "sb",
            "ante",
            "bb_ante",
            "straddles",
            "bb_chips",
            "chip_rounding",
            "economics",
            "cash",
            "tournament",
            "rake",
            "rate",
            "cap",
            "when",
            "allocation",
            "rounding",
            "rounding_unit",
            "payouts",
            "outside_field",
            "seed",
            "spot",
            "ranges",
            "random",
            "tree",
            "script",
            "source",
            "params",
            "preflop",
            "flop",
            "turn",
            "river",
            "solver",
            "iso_merging",
            "storage",
            "cfr_precision",
            "algorithm",
            "schedule",
            "alpha",
            "beta",
            "gamma",
            "pow4_reset",
            "gamma0",
            "vanilla",
            "cfr-plus",
            "dcfr",
            "linear-cfr",
            "hs-dcfr",
            "f32",
            "i16",
            "i16-f32avg",
            "parallel",
            "chance_depth",
            "min_children",
            "kind",
            "trunk",
            "leaves",
            "levels",
            "low_spr_levels",
            "prior",
            "reach",
            "flop_groups",
            "hand",
            "opponent_levels",
            "boards",
            "eval_boards",
            "leaf_groups",
            "first_pass_iterations",
            "values",
            "two_way",
            "three_way",
            "four_plus",
            "joint",
            "solve",
            "checkdown",
            "flops",
            "training_deals",
            "value_deals",
            "refresh_every",
            "refresh_until",
            "range-vector",
            "single-hand",
            "opponent_exploration",
            "batch_sweeps",
            "abstraction",
            "ehs2-percentile",
            "buckets",
            "discount",
            "periodic",
            "none",
            "every_sweeps",
            "until_sweeps",
            "pruning",
            "regret-based",
            "stop",
            "target",
            "default",
            "off",
            "max_iterations",
            "check_every",
            "max_sweeps",
            "check_every_sweeps",
            "confirmations",
            "evaluation_samples",
            "deviator_traversals",
            "run",
            "threads",
            "memory",
            "auto",
            "max_time",
            "checkpoint_interval",
            "final_checkpoint",
            "output",
            "probability_encoding",
            "u16",
            "solution_streets",
            "profile",
            "lock",
            "incentive",
            "frequency",
            "freeze_upstream",
            "solution",
            "sha256",
            "node",
            "hands",
            "category",
            "strategy",
            "combos",
            "confidence",
            "action",
            "pot",
            "bb",
            "full",
            "no-rivers",
            "param",
            "define",
            "when",
            "if",
            "else",
            "add",
            "remove",
            "replace",
            "force",
            "jam",
            "merge",
            "within",
            "checkdown",
            "bet",
            "raise",
            "fold",
            "check",
            "call",
        ] {
            assert!(
                reference.contains(token),
                "common input reference is missing {token}"
            );
        }
        fn check(value: &toml::Value, reference: &str) {
            match value {
                toml::Value::Table(table) => {
                    for (key, value) in table {
                        assert!(
                            reference.contains(key),
                            "common input reference is missing key {key}"
                        );
                        if !matches!(
                            key.as_str(),
                            "script" | "line" | "board" | "BTN" | "BB" | "SB" | "UTG" | "HJ" | "CO"
                        ) {
                            check(value, reference);
                        }
                    }
                }
                toml::Value::String(literal)
                    if literal.strip_suffix('c').is_some_and(|digits| {
                        !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit())
                    }) =>
                {
                    assert!(
                        reference.contains("\"Nc\""),
                        "common input reference is missing chip amount syntax"
                    );
                }
                toml::Value::String(literal) => {
                    assert!(
                        reference.contains(literal),
                        "common input reference is missing literal {literal}"
                    );
                }
                _ => {}
            }
        }
        for product in PRODUCTS.iter().copied() {
            let raw = render(product, ConfigTemplate::Full).unwrap();
            check(&toml::from_str::<toml::Value>(&raw).unwrap(), reference);
        }
    }
}
