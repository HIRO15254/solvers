use hu_postflop::game::{ChipEv, NoRake, PayoffPipeline};
use hu_postflop::input::{Algorithm, P1Sections, Settings, SolutionStreets, StorageChoice, lower};
use hu_postflop::{
    PostflopConfig, PostflopGame, StreetTree, TreeBuildError, build_postflop_game,
    try_build_postflop_game, try_memory_usage,
};
use nlh::script::{Script, Vars};
use nlh::{Chips, Player, Street};
use spot::stop::CheckEvery;
use spot::{Code, Document, TreeVar};
use std::path::Path;

fn text(table: &str, line: &str, board: &str, script: &str) -> String {
    format!(
        "schema = 'solvers.nlh/v1'\n[table]\nplayers = 6\nstack = 100\n{table}\n[spot]\nline = '{line}'\nboard = '{board}'\n[ranges]\nBTN = 'AA'\nBB = 'KK'\n[tree]\nscript = '''{script}'''\n"
    )
}
fn standard(script: &str) -> String {
    text("", "BTN r2.5, BB c", "Ks 7h 2d", script)
}
fn parse(text: &str) -> Document {
    Document::parse(text, Path::new("input.toml")).unwrap()
}
fn parse_saved(text: &str) -> Document {
    Document::parse_saved(text, Path::new("run.toml")).unwrap()
}
fn config(text: &str) -> PostflopConfig {
    let doc = parse(text);
    let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    lower(&doc.spot, &settings).unwrap()
}
fn pipeline() -> PayoffPipeline<'static> {
    PayoffPipeline {
        rake: &NoRake,
        utility: &ChipEv,
    }
}
fn game(config: &PostflopConfig) -> PostflopGame {
    try_build_postflop_game(config, pipeline()).unwrap()
}
fn actions(game: &PostflopGame, history: &str) -> Vec<String> {
    let node = game.node_by_history(history).unwrap();
    // Compare action amounts using the builder's history-token spelling.
    game.node_info[game.game.tree.tags[node as usize] as usize]
        .actions
        .iter()
        .map(|label| match label.as_str() {
            "fold" => "f".into(),
            "check" => "x".into(),
            "call" => "c".into(),
            other => format!(
                "r{}",
                other
                    .strip_prefix("bet ")
                    .or_else(|| other.strip_prefix("raise to "))
                    .unwrap()
            ),
        })
        .collect()
}

#[test]
fn non_decimal_chip_scale_survives_parsing_tree_and_payoff() {
    use hu_postflop::game::{TerminalDescriptor, TerminalKind};
    use nlh::PerPlayer;

    let raw = text(
        "bb_chips = 3\nsb = '1c'",
        "BTN r6c, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river { add bet [10c] }",
    );
    let doc = parse(&raw);
    let c = lower(
        &doc.spot,
        &Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap(),
    )
    .unwrap();
    assert_eq!(c.pot, Chips(13));
    assert_eq!(c.min_bet, Chips(3));
    assert_eq!(actions(&game(&c), ""), ["x", "r10"]);
    let rows = hu_postflop::views::preview_tree(&raw, Path::new("input.toml"), &[], false).unwrap();
    assert_eq!(rows[0].pot.as_ref().unwrap().as_f64().unwrap(), 13.0 / 3.0);
    let shares = PerPlayer::new(c.starting_share(Player::P0), c.starting_share(Player::P1));
    let terminal = TerminalDescriptor {
        kind: TerminalKind::Fold { folder: Player::P1 },
        street: Street::River,
        pot: c.pot,
        contrib: shares,
        stacks_before: shares.map(|s| c.effective_stack + s),
    };
    let payoff = hu_postflop::input::NlhPayoff::new(&doc.spot).unwrap();
    let ev = payoff.pipeline().bake(&terminal).win_p0;
    assert!((ev[Player::P0] + payoff.ev_offset()[Player::P0] - 13.0 / 3.0).abs() < 1e-10);
}

#[test]
fn mixed_line_spellings_produce_identical_effective_hashes() {
    let make = |line| {
        text(
            "bb_chips = 3\nsb = '1c'",
            line,
            "Ks 7h 2d Ac",
            "turn { checkdown }",
        )
    };
    let a = hu_postflop::prepare::prepare(
        &make("BTN r2, BB c / BB b3c, BTN c"),
        Path::new("input.toml"),
    )
    .unwrap();
    let b = hu_postflop::prepare::prepare(
        &make("BTN r6c, BB c / BB b1, BTN c"),
        Path::new("input.toml"),
    )
    .unwrap();
    assert_eq!(a.effective, b.effective);
    assert_eq!(
        runfiles::config_hash(a.effective.as_bytes()),
        runfiles::config_hash(b.effective.as_bytes())
    );
    assert!(a.effective.contains("BTN r6c, BB c / BB b3c, BTN c"));
}

#[test]
fn sections_defaults_order_and_idempotence() {
    let doc = parse(&standard(""));
    let s = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    assert!(s.solver.iso_merging);
    assert_eq!(s.solver.storage, StorageChoice::Auto);
    assert_eq!(s.solver.cfr_precision, hu_postflop::CfrPrecision::F32);
    assert_eq!(s.output.solution_streets, SolutionStreets::Full);
    assert_eq!(s.solver.stop.max_iterations, 1_000_000);
    assert_eq!(s.solver.stop.check_every, CheckEvery::Auto);
    assert_eq!(s.solver.stop.target, None);
    assert_eq!(s.solver.parallel.chance_depth, 2);
    assert_eq!(s.solver.parallel.min_children, 12);
    assert_eq!(
        s.solver.algorithm,
        Algorithm::Dcfr {
            alpha: 1.25,
            beta: 0.5,
            gamma: 4.0,
            pow4_reset: false
        }
    );
    let effective = doc.normalize(&P1Sections).unwrap();
    assert!(effective.contains("check_every = \"auto\""));
    assert_eq!(effective, parse(&effective).normalize(&P1Sections).unwrap());
    for removed in [
        "iso_merging",
        "cfr_precision",
        "[solver.algorithm]",
        "[solver.parallel]",
    ] {
        assert!(!effective.contains(removed), "{effective}");
    }
    let keys = [
        "storage =",
        "[solver.stop]",
        "max_iterations =",
        "check_every =",
        "[output]",
        "solution_streets =",
    ];
    let offsets: Vec<_> = keys
        .iter()
        .map(|k| {
            effective
                .find(k)
                .unwrap_or_else(|| panic!("missing {k}: {effective}"))
        })
        .collect();
    assert!(offsets.windows(2).all(|w| w[0] < w[1]), "{effective}");
}

#[test]
fn evaluation_cadence_literals_normalize_idempotently() {
    for (literal, expected) in [
        ("\"auto\"", CheckEvery::Auto),
        ("1", CheckEvery::Fixed(1)),
        ("25", CheckEvery::Fixed(25)),
        ("9223372036854775807", CheckEvery::Fixed(i64::MAX as u64)),
    ] {
        let doc = parse(&format!(
            "{}\n[solver.stop]\ncheck_every = {literal}\n",
            standard("")
        ));
        let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
        assert_eq!(settings.solver.stop.check_every, expected);
        let effective = doc.normalize(&P1Sections).unwrap();
        assert!(effective.contains(&format!("check_every = {literal}")));
        assert_eq!(effective, parse(&effective).normalize(&P1Sections).unwrap());
        let decoded: hu_postflop::input::Solver =
            effective.parse::<toml::Table>().unwrap()["solver"]
                .clone()
                .try_into()
                .unwrap();
        assert_eq!(decoded.stop.check_every, expected);
    }
}

#[test]
fn evaluation_cadence_rejects_invalid_literals_with_contract_error_codes() {
    for (literal, code) in [
        ("\"AUTO\"", Code::NLH002),
        ("\"25\"", Code::NLH002),
        ("\"fixed\"", Code::NLH002),
        ("1.0", Code::NLH002),
        ("true", Code::NLH002),
        ("[]", Code::NLH002),
        ("{}", Code::NLH002),
        ("0", Code::NLH003),
        ("-1", Code::NLH003),
    ] {
        let doc = parse(&format!(
            "{}\n[solver.stop]\ncheck_every = {literal}\n",
            standard("")
        ));
        let error = doc.normalize(&P1Sections).unwrap_err();
        assert_eq!(error.code, code, "{literal}: {error}");
        assert_eq!(error.key.as_deref(), Some("solver.stop.check_every"));
    }
}

#[test]
fn cfr_precision_contract_and_legacy_checkpoint() {
    use hu_postflop::{CfrPrecision, checkpoint, prepare};
    let base = text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d 3c 8d",
        "river { replace bet [50%] }",
    );
    for (section, precision) in [
        ("", CfrPrecision::F32),
        ("[solver]\ncfr_precision='f32'", CfrPrecision::F32),
        ("[solver]\ncfr_precision='f64'", CfrPrecision::F64),
    ] {
        let raw = format!("{base}\n{section}");
        let p = prepare::prepare_saved(&raw, Path::new("run.toml")).unwrap();
        assert_eq!(p.settings.solver.cfr_precision, precision);
        assert_eq!(
            p.effective.contains("cfr_precision = \"f64\""),
            precision == CfrPrecision::F64
        );
        assert!(!p.effective.contains("cfr_precision = \"f32\""));
        let f32 = p
            .effective
            .replace("cfr_precision = \"f64\"", "cfr_precision = \"f32\"");
        assert_eq!(
            prepare::compatibility_hash(&p.effective).unwrap(),
            prepare::compatibility_hash(&f32).unwrap()
        );
    }
    for (value, code) in [
        ("'exact'", Code::NLH003),
        ("32", Code::NLH002),
        ("true", Code::NLH002),
        ("[]", Code::NLH002),
    ] {
        let doc = parse_saved(&format!("{base}\n[solver]\ncfr_precision={value}"));
        let error = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap_err();
        assert_eq!(error.code, code);
        assert_eq!(error.key.as_deref(), Some("solver.cfr_precision"));
    }
    // Older checkpoints predate the precision key but spell out the other defaults.
    let p = prepare::prepare(&base, Path::new("input.toml")).unwrap();
    let legacy = fully_spelled_out(&p.effective).replace("cfr_precision = \"f32\"\n", "");
    let mut identity: toml_edit::DocumentMut = legacy.parse().unwrap();
    identity.remove("run");
    identity.remove("meta");
    let built = try_build_postflop_game(&p.config, p.payoff.pipeline()).unwrap();
    let mut old = hu_engine::Solver::<_, hu_engine::F32Storage>::new(
        built.game,
        Box::<hu_engine::Dcfr>::default(),
        Some(20),
    );
    old.run(12);
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("checkpoint.ckpt");
    checkpoint::write_storage_with_config(
        &path,
        runfiles::config_hash(identity.to_string().as_bytes()),
        12,
        old.storage(),
        &legacy,
        0.0,
        1,
    )
    .unwrap();
    let checkpoint = checkpoint::CheckpointReader::open(&path).unwrap();
    let prepared =
        prepare::prepare_saved(checkpoint.config_toml.as_deref().unwrap(), &path).unwrap();
    let restored = prepare::restore_embedded(checkpoint, &prepared.effective).unwrap();
    assert_eq!(restored.state.iteration, 12);
    assert_eq!(prepared.settings.solver.cfr_precision, CfrPrecision::F32);
    let built = try_build_postflop_game(&prepared.config, prepared.payoff.pipeline()).unwrap();
    let game = built.game;
    let mut solver = hu_engine::Solver::<_, hu_engine::F32Storage>::new(
        game,
        Box::<hu_engine::Dcfr>::default(),
        Some(20),
    );
    solver.set_cfr_precision(prepared.settings.solver.cfr_precision);
    solver
        .restore_stream(12, |s| restored.state.read_storage(s))
        .unwrap();
    solver.run(8);
    assert_eq!(solver.iteration(), 20);
}

#[test]
fn dcfr_reset_defaults_and_explicit_values_survive_all_input_paths() {
    for (section, reset) in [
        ("", false),
        ("[solver]\nstorage = 'auto'", false),
        ("[solver]\nstorage = 'i16'", true),
        ("[solver]\nstorage = 'f32'", false),
        ("[solver]\nstorage = 'i16-f32avg'", false),
        (
            "[solver]\nstorage = 'i16'\n[solver.algorithm]\nschedule = 'dcfr'",
            true,
        ),
        (
            "[solver]\nstorage = 'i16'\n[solver.algorithm]\nalpha = 1.5",
            true,
        ),
        (
            "[solver]\nstorage = 'i16-f32avg'\n[solver.algorithm]\nschedule = 'dcfr'",
            false,
        ),
        (
            "[solver]\nstorage = 'i16'\n[solver.algorithm]\npow4_reset = false",
            false,
        ),
        (
            "[solver]\nstorage = 'f32'\n[solver.algorithm]\npow4_reset = true",
            true,
        ),
        ("[solver.algorithm]\nschedule = 'dcfr'", false),
        ("[solver.algorithm]\npow4_reset = true", true),
        (
            "[solver.algorithm]\nschedule = 'dcfr'\npow4_reset = false",
            false,
        ),
    ] {
        let doc = parse_saved(&format!("{}\n{section}", standard("")));
        let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
        let expected = Algorithm::Dcfr {
            alpha: if section.contains("alpha = 1.5") {
                1.5
            } else {
                1.25
            },
            beta: 0.5,
            gamma: 4.0,
            pow4_reset: reset,
        };
        assert_eq!(settings.solver.algorithm, expected);
        let effective = doc.normalize(&P1Sections).unwrap();
        let default_reset = settings.solver.storage == StorageChoice::I16;
        assert_eq!(
            effective.contains(&format!("pow4_reset = {reset}")),
            reset != default_reset || section.contains("alpha = 1.5")
        );
        let restored = parse_saved(&effective);
        assert_eq!(effective, restored.normalize(&P1Sections).unwrap());
        assert_eq!(
            Settings::parse(&restored.spot, &restored.solver, &restored.output)
                .unwrap()
                .solver
                .algorithm,
            expected
        );
        let schedule = hu_postflop::run::schedule(&settings.solver.algorithm);
        for t in [4, 16, 64] {
            assert_eq!(schedule.at(t, Some(64)).reset_avg, reset);
        }
    }
    for (raw, reset) in [
        ("schedule = 'dcfr'", false),
        ("schedule = 'dcfr'\npow4_reset = true", true),
        ("schedule = 'dcfr'\npow4_reset = false", false),
    ] {
        let algorithm: Algorithm = toml::from_str(raw).unwrap();
        assert_eq!(
            algorithm,
            Algorithm::Dcfr {
                alpha: 1.25,
                beta: 0.5,
                gamma: 4.0,
                pow4_reset: reset,
            }
        );
    }
}

#[test]
fn saved_non_default_schedules_roundtrip_without_dcfr_defaults() {
    for (schedule, expected) in [
        ("vanilla", Algorithm::Vanilla),
        ("cfr-plus", Algorithm::CfrPlus),
        ("linear-cfr", Algorithm::LinearCfr),
        ("hs-dcfr", Algorithm::HsDcfr { gamma0: 30.0 }),
    ] {
        let doc = parse_saved(&format!(
            "{}\n[solver]\nstorage = 'i16'\n[solver.algorithm]\nschedule = '{schedule}'",
            standard("")
        ));
        let effective = doc.normalize(&P1Sections).unwrap();
        assert!(!effective.contains("pow4_reset"));
        let restored = parse_saved(&effective);
        assert_eq!(effective, restored.normalize(&P1Sections).unwrap());
        assert_eq!(
            Settings::parse(&restored.spot, &restored.solver, &restored.output)
                .unwrap()
                .solver
                .algorithm,
            expected
        );
    }
}

#[test]
fn dcfr_coefficients_defaults_and_explicit_values_survive_all_input_paths() {
    assert_eq!(
        Algorithm::default(),
        Algorithm::Dcfr {
            alpha: 1.25,
            beta: 0.5,
            gamma: 4.0,
            pow4_reset: false,
        }
    );
    for (params, alpha, beta, gamma) in [
        ("", 1.25, 0.5, 4.0),
        ("alpha = 1.5\nbeta = 0.0\ngamma = 3.0", 1.5, 0.0, 3.0),
        ("alpha = 1.5", 1.5, 0.5, 4.0),
        ("beta = 0.0", 1.25, 0.0, 4.0),
        ("gamma = 3.0", 1.25, 0.5, 3.0),
    ] {
        let raw = format!("schedule = 'dcfr'\n{params}");
        let expected = Algorithm::Dcfr {
            alpha,
            beta,
            gamma,
            pow4_reset: false,
        };
        let algorithm: Algorithm = toml::from_str(&raw).unwrap();
        assert_eq!(algorithm, expected);
        let doc = parse_saved(&format!("{}\n[solver.algorithm]\n{raw}", standard("")));
        let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
        assert_eq!(settings.solver.algorithm, expected);
        let effective = doc.normalize(&P1Sections).unwrap();
        let restored = parse_saved(&effective);
        assert_eq!(effective, restored.normalize(&P1Sections).unwrap());
        assert_eq!(
            Settings::parse(&restored.spot, &restored.solver, &restored.output)
                .unwrap()
                .solver
                .algorithm,
            expected
        );
        let schedule = hu_postflop::run::schedule(&expected);
        let engine = hu_engine::Dcfr {
            alpha,
            beta,
            gamma,
            pow4_reset: false,
        };
        for t in [1, 4, 16, 64] {
            let actual = schedule.at(t, Some(64));
            let expected = hu_engine::DiscountSchedule::at(&engine, t, Some(64));
            assert_eq!(
                (
                    actual.pos,
                    actual.neg,
                    actual.avg,
                    actual.floor_neg,
                    actual.reset_avg
                ),
                (
                    expected.pos,
                    expected.neg,
                    expected.avg,
                    expected.floor_neg,
                    expected.reset_avg
                )
            );
        }
    }
}

#[test]
fn strict_sections_codes_and_other_product_diagnostics() {
    for (extra, code, other) in [
        ("[solver]\nunknown = 1", Code::NLH002, false),
        ("[solver]\nbunching = false", Code::NLH002, true),
        ("[output]\nprobability_encoding = 'u16'", Code::NLH002, true),
        (
            "[solver.algorithm]\nschedule = 'dcfr'\nunknown = 1",
            Code::NLH002,
            false,
        ),
        ("[solver.parallel]\nunknown = 1", Code::NLH002, false),
        ("[solver]\nstorage = 'u16'", Code::NLH003, false),
        ("[solver]\niso_merging = 'true'", Code::NLH002, false),
        (
            "[solver.algorithm]\nschedule = 'external-sampling-mccfr'",
            Code::NLH003,
            false,
        ),
        ("[solver.algorithm]\nalpha = inf", Code::NLH003, false),
        ("[solver.stop]\nmax_iterations = 0", Code::NLH003, false),
        ("[solver.stop]\ncheck_every = -1", Code::NLH003, false),
        ("[solver.stop]\ntarget = '0.01%prizes'", Code::NLH003, false),
        ("[solver.stop]\ntarget = 'nanbb'", Code::NLH003, false),
        ("[solver.parallel]\nchance_depth = -1", Code::NLH003, false),
        ("[solver.parallel]\nmin_children = 0", Code::NLH003, false),
        ("[output]\nsolution_streets = 'river'", Code::NLH003, false),
    ] {
        let doc = parse_saved(&format!("{}\n{extra}", standard("")));
        let err = doc.normalize(&P1Sections).unwrap_err();
        assert_eq!(err.code, code, "{extra}: {err}");
        if other {
            assert!(
                err.message
                    .contains("this spot is solved by the heads-up Postflop solver"),
                "{err}"
            );
        }
    }
    for schedule in ["vanilla", "cfr-plus", "dcfr", "linear-cfr", "hs-dcfr"] {
        let doc = parse_saved(&format!(
            "{}\n[solver]\nstorage = 'i16'\n[solver.algorithm]\nschedule = '{schedule}'\n[solver.parallel]\nchance_depth = 0\n[output]\nsolution_streets = 'no-rivers'",
            standard("")
        ));
        let effective = doc.normalize(&P1Sections).unwrap();
        assert_eq!(
            effective,
            parse_saved(&effective).normalize(&P1Sections).unwrap()
        );
        if schedule == "hs-dcfr" {
            assert!(effective.contains("gamma0 = 30.0"));
        }
    }
}

#[test]
fn all_storage_literals_normalize_and_preserve_backend() {
    for (name, backend) in [
        ("auto", StorageChoice::Auto),
        ("f32", StorageChoice::F32),
        ("i16", StorageChoice::I16),
        ("i16-f32avg", StorageChoice::I16F32Avg),
    ] {
        let doc = parse(&format!("{}\n[solver]\nstorage = '{name}'", standard("")));
        let effective = doc.normalize(&P1Sections).unwrap();
        let normalized = parse(&effective);
        assert_eq!(effective, normalized.normalize(&P1Sections).unwrap());
        assert_eq!(
            Settings::parse(&normalized.spot, &normalized.solver, &normalized.output)
                .unwrap()
                .solver
                .storage,
            backend
        );
    }
}

#[test]
fn mixed_live_queries_and_report_match_direct_solver() {
    use hu_postflop::{artifact::StrategyProvider, prepare, queries, report, run};
    use std::sync::atomic::AtomicBool;
    let raw = text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d 3c 8d",
        "river { replace bet [50%] replace raise [a] }",
    ) + "\n[solver]\nstorage='i16-f32avg'\n[solver.stop]\nmax_iterations=8\ncheck_every=4\n[run]\nthreads=2\n";
    let path = Path::new("mixed.toml");
    let prepared = prepare::prepare(&raw, path).unwrap();
    let cancel = AtomicBool::new(false);
    let game = try_build_postflop_game(&prepared.config, prepared.payoff.pipeline()).unwrap();
    let mut direct = hu_engine::Solver::<_, hu_engine::MixedStorage>::new(
        game.game,
        run::schedule(&prepared.settings.solver.algorithm),
        Some(8),
    );
    direct.set_cfr_precision(prepared.settings.solver.cfr_precision);
    direct.run(8);
    let expected = direct.average_strategy_at(0);
    let labels = queries::with_live(&prepared, None, None, &cancel, |live| {
        assert_eq!(live.summary.iterations, 8);
        assert_eq!(live.view().tree.storage_len, direct.game().tree.storage_len);
        assert_eq!(queries::LiveProvider(live).average_strategy(0)?, expected);
        Ok(live
            .view()
            .actions(0)
            .into_iter()
            .map(str::to_owned)
            .collect::<Vec<_>>())
    })
    .unwrap();
    let rows =
        report::compute(&raw, path, &["Ks 7h 2d 3c 8d".into()], &cancel, &mut |_| {}).unwrap();
    assert_eq!(rows[0].iterations, 8);
    assert_eq!(rows[0].labels, labels);
    let expl = direct.exploitability();
    assert_eq!(
        rows[0].nash_conv.to_bits(),
        (expl[Player::P0] + expl[Player::P1]).to_bits()
    );
}

#[test]
fn report_root_labels_match_live_builder_menus() {
    use hu_postflop::{prepare, queries, report};
    use std::sync::atomic::AtomicBool;
    for (menu, extra) in [
        ("river { replace bet [75%, 33%, a] remove raise }", ""),
        (
            "river when unopened { force bet [1bb] } river when aggressions == 1 { replace raise [2x] }",
            "",
        ),
        (
            "river { replace bet [33%, 75%] replace raise [2x] } river when aggressions >= 2 { remove raise }",
            "\n[economics.rake]\nrate=0.05\ncap=2\n",
        ),
        (
            "river { replace bet [50%] remove raise }",
            "\n[[profile.lock]]\nnode='root'\nhands='KK'\nstrategy={ check=1.0 }\n",
        ),
    ] {
        let raw = text(
            "",
            "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
            "Ks 7h 2d 3c 8d",
            menu,
        ) + "\n[solver.stop]\nmax_iterations=2\ncheck_every=2\n[run]\nthreads=1\n"
            + extra;
        let path = Path::new("menus.toml");
        let prepared = prepare::prepare(&raw, path).unwrap();
        let cancel = AtomicBool::new(false);
        let (expected, iterations, nash_conv, ev) =
            queries::with_live(&prepared, None, None, &cancel, |live| {
                Ok((
                    live.view()
                        .actions(0)
                        .into_iter()
                        .map(str::to_owned)
                        .collect::<Vec<_>>(),
                    live.summary.iterations,
                    live.summary.nash_conv,
                    [live.summary.ev[Player::P0], live.summary.ev[Player::P1]],
                ))
            })
            .unwrap();
        let rows =
            report::compute(&raw, path, &["Ks 7h 2d 3c 8d".into()], &cancel, &mut |_| {}).unwrap();
        assert_eq!(rows[0].labels, expected, "{menu}");
        assert_eq!(rows[0].iterations, iterations, "{menu}");
        assert_eq!(rows[0].nash_conv, nash_conv, "{menu}");
        assert_eq!(rows[0].ev, ev, "{menu}");
    }
}

#[test]
fn spec_p1_example_lowering_and_sizes() {
    let spec = include_str!("../../../docs/nlh-input-v1.jp.md").replace("\r\n", "\n");
    let example = spec
        .split("### P1:")
        .nth(1)
        .unwrap()
        .split("```toml\n")
        .nth(1)
        .unwrap()
        .split("```")
        .next()
        .unwrap();
    let doc = parse(example);
    let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    let c = lower(&doc.spot, &settings).unwrap();
    assert_eq!(c.pot, Chips(5500));
    assert_eq!(c.effective_stack, Chips(97_500));
    assert_eq!(c.min_bet, Chips(1000));
    assert_eq!(c.preflop_aggressor, Some(Player::P1));
    let r = &c.streets.flop.nlh_rules;
    assert_eq!(r.players[Player::P0].position, "BB");
    assert_eq!(r.players[Player::P1].position, "BTN");
    assert_eq!(
        c.ranges[Player::P0].weights(),
        doc.spot.ranges[doc.spot.context.oop.as_ref().unwrap().seat]
            .range
            .weights()
    );
    // A river with the same starting pot tests resolution without a large flop allocation.
    let g = game(&config(&text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river { replace bet [33%, 75%] replace raise [3x] } river when aggressions >= 3 { remove raise }",
    )));
    assert_eq!(actions(&g, ""), ["x", "r1815", "r4125"]);
    assert_eq!(actions(&g, "r1815"), ["f", "c", "r5445"]);
}

#[test]
fn turn_start_previous_aggressor_and_earlier_rules_skipped() {
    let c = config(&text(
        "",
        "BTN r2.5, BB c / BB b1.8, BTN c",
        "Ks 7h 2d Ac",
        "preflop { force raise [a] } flop { force bet [a] } turn when cbet { add bet [1bb] }",
    ));
    assert_eq!(c.pot, Chips(9100));
    assert_eq!(c.effective_stack, Chips(95_700));
    assert_eq!(c.preflop_aggressor, Some(Player::P0));
    assert!(c.streets.flop.nlh_rules.rules.is_empty());
    let g = game(&c);
    assert_eq!(actions(&g, ""), ["x", "r1000"]);
    let estimate = try_memory_usage(&c).unwrap();
    assert!(estimate.rule_hits.flop.is_empty());
    assert_eq!(estimate.rule_hits.turn, [true]);
    let checked = config(&text(
        "",
        "BTN r2.5, BB c / BB x, BTN x",
        "Ks 7h 2d Ac",
        "turn when cbet || donk { add bet [1bb] }",
    ));
    assert_eq!(checked.preflop_aggressor, None);
    assert_eq!(try_memory_usage(&checked).unwrap().rule_hits.turn, [false]);
}

#[test]
fn effective_stack_allin_and_size_resolution() {
    let base = text(
        "[table.stacks]\nBB = 20",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river { add bet [60%stack, 60%effective, a, 0.001bb, 1.234bb] }",
    );
    let c = config(&base);
    assert_eq!(c.effective_stack, Chips(17_500));
    assert_eq!(
        actions(&game(&c), ""),
        ["x", "r1000", "r1234", "r10500", "r17500"]
    );
    let huge = config(&text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river { add bet [1bb] add raise [1000000000000%] }",
    ));
    let g = game(&huge);
    assert_eq!(actions(&g, "r1000"), ["f", "c", "r97500"]);
    // The next raiser already has a street wager; adding a saturated size
    // must still clamp to the effective stack, rather than overflowing.
    let huge = config(&text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river { add bet [1bb] } river when aggressions == 1 { add raise [2x] } river when aggressions == 2 { add raise [1000000000000%] }",
    ));
    assert_eq!(actions(&game(&huge), "r1000r2000"), ["f", "c", "r97500"]);
}

#[test]
fn antes_bb_ante_and_straddles_are_in_the_starting_pot() {
    for (table, line, pot, stack) in [
        ("ante = 0.1", "BTN r2.5, BB c", 6100, 97400),
        ("bb_ante = 1", "BTN r2.5, BB c", 6500, 96500),
        ("straddles = [2, 4]", "BTN r10, HJ c", 23500, 90000),
    ] {
        let raw = text(table, line, "Ks 7h 2d", "").replace(
            "BB = 'KK'",
            if line.contains("HJ c") {
                "HJ = 'KK'"
            } else {
                "BB = 'KK'"
            },
        );
        let c = config(&raw);
        assert_eq!(c.pot, Chips(pot));
        assert_eq!(c.effective_stack, Chips(stack));
        assert_eq!(c.min_bet, Chips(1000));
    }
}

#[test]
fn each_tree_variable_is_evaluated_at_p1_nodes() {
    let conditions = [
        "aggressions == 0",
        "raises == 0",
        "unopened",
        "players == 2",
        "flop_players == 2",
        "position == \"BB\"",
        "!in_position",
        "spr > 17 && spr < 18",
        "pot == 5.5",
        "to_call == 0",
        "facing_pct == 0",
        "!cbet",
        "donk",
        "limpers == 0",
        "flats == 1",
        "!squeeze",
        "open_cold_calls == 0",
        "preflop_participant",
        "!in_position_to_last_aggressor",
        "last_preflop_aggressor_position == \"BTN\"",
        "board_cards == 3",
        "board_suits == 3",
        "board_ranks == 3",
        "straight_ranks == 1",
        "!paired",
        "!monotone",
        "!two_tone",
        "rainbow",
        "!flush_possible",
        "!straight_possible",
        "high_card == \"K\"",
        "low_card == \"2\"",
    ];
    assert_eq!(conditions.len(), TreeVar::ALL.len());
    for (&var, condition) in TreeVar::ALL.iter().zip(conditions) {
        assert!(condition.contains(var.name()));
        let script = format!("flop when {condition} {{ remove call }}");
        let estimate = try_memory_usage(&config(&standard(&script))).unwrap();
        assert_eq!(estimate.rule_hits.flop, [true], "{var:?}: {condition}");
    }
}

#[test]
fn spr_uses_both_remaining_stacks_and_amount_variables_use_bb() {
    let c = config(&text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river when unopened { add bet [2bb] } river when aggressions == 1 && position == \"BTN\" && spr < 12.74 && spr > 12.73 && pot == 7.5 && to_call == 2 && facing_pct > 26.66 && facing_pct < 26.67 { force call [] }",
    ));
    let g = game(&c);
    assert_eq!(actions(&g, "r2000"), ["c"]);
    let mut zero_pot = config(&standard("flop when spr > 1000000000 { remove call }"));
    zero_pot.pot = Chips::ZERO;
    assert_eq!(try_memory_usage(&zero_pot).unwrap().rule_hits.flop, [true]);
}

#[test]
fn jam_replaces_wagers_at_the_threshold_in_source_order() {
    // Both players have 17.5 BB behind on the river, so `80%stack` is 14 BB.
    let river = |script: &str, history: &str| {
        actions(
            &game(&config(&text(
                "[table.stacks]\nBB = 20",
                "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
                "Ks 7h 2d Ac 9s",
                script,
            ))),
            history,
        )
    };
    assert_eq!(
        river("river { add bet [3.5bb, 14bb] jam bet >= 80%stack }", ""),
        ["x", "r3500", "r17500"]
    );
    assert_eq!(
        river("river { add bet [3.5bb, 14bb] jam bet > 80%stack }", ""),
        ["x", "r3500", "r14000"]
    );
    assert_eq!(
        river("river { jam bet >= 80%stack add bet [15bb] }", ""),
        ["x", "r15000"]
    );
    assert_eq!(
        river(
            "river when unopened { add bet [3.5bb] } river when aggressions == 1 { add raise [3x, 15bb] jam raise >= 80%stack jam bet >= 1bb }",
            "r3500"
        ),
        ["f", "c", "r10500", "r17500"]
    );
}

#[test]
fn merge_keeps_the_larger_wager_against_the_last_kept_one() {
    // Both players have 17.5 BB behind on the river and the pot is at least
    // 5 BB, so a `10` (pot) width is at least 0.5 BB but below 1 BB.
    let river = |script: &str, history: &str| {
        actions(
            &game(&config(&text(
                "[table.stacks]\nBB = 20",
                "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
                "Ks 7h 2d Ac 9s",
                script,
            ))),
            history,
        )
    };
    // 2.4 is within 0.5 of the kept 2.8 (dropped); 2 is compared with 2.8,
    // not with the dropped 2.4, so it stays.
    assert_eq!(
        river(
            "river { add bet [2bb, 2.4bb, 2.8bb, 3.5bb] merge bet within 0.5bb }",
            ""
        ),
        ["x", "r2000", "r2800", "r3500"]
    );
    assert_eq!(
        river(
            "river { add bet [2bb, 2.5bb, 3.5bb] merge bet within 10% }",
            ""
        ),
        ["x", "r2500", "r3500"]
    );
    // All-in is the largest candidate, so a near-all-in size merges into it.
    assert_eq!(
        river("river { add bet [16bb, a] merge bet within 10%stack }", ""),
        ["x", "r17500"]
    );
    // Source order: a later rule's candidates are not merged.
    assert_eq!(
        river(
            "river { add bet [16bb] merge bet within 10%stack add bet [a] }",
            ""
        ),
        ["x", "r16000", "r17500"]
    );
    // A raise merge leaves bet nodes alone and thins raise nodes; the width
    // is inclusive (11 - 10.5 = 0.5).
    assert_eq!(
        river(
            "river when unopened { add bet [3.5bb] merge raise within 5bb } river when aggressions == 1 { add raise [3x, 11bb] merge raise within 0.5bb }",
            ""
        ),
        ["x", "r3500"]
    );
    assert_eq!(
        river(
            "river when unopened { add bet [3.5bb] } river when aggressions == 1 { add raise [3x, 11bb] merge raise within 0.5bb }",
            "r3500"
        ),
        ["f", "c", "r11000"]
    );
}

#[test]
fn line_history_constants_and_limped_previous_aggressor() {
    let limped = config(&text(
        "",
        "BTN c, BB x",
        "Ks 7h 2d",
        "flop when limpers == 1 && flats == 0 && last_preflop_aggressor_position == \"\" && !cbet && !donk { remove call }",
    ));
    assert_eq!(limped.preflop_aggressor, None);
    assert_eq!(try_memory_usage(&limped).unwrap().rule_hits.flop, [true]);
    let cold_call = config(&text(
        "",
        "BTN r2.5, SB c, BB r10, BTN c",
        "Ks 7h 2d",
        "flop when flats >= 1 && open_cold_calls == 1 && preflop_participant && last_preflop_aggressor_position == \"BB\" { remove call }",
    ));
    assert_eq!(try_memory_usage(&cold_call).unwrap().rule_hits.flop, [true]);
}

#[test]
fn fold_check_call_rules_source_order_and_no_script() {
    let river = |script| {
        config(&text(
            "",
            "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
            "Ks 7h 2d Ac 9s",
            script,
        ))
    };
    assert_eq!(try_memory_usage(&river("")).unwrap().nodes, 3);
    let g = game(&river(
        "river when unopened { replace bet [1bb] remove check add check [] replace check [] force bet [1bb] } river when !unopened { remove fold replace call [] add fold [] force call [] }",
    ));
    assert_eq!(actions(&g, ""), ["r1000"]);
    assert_eq!(actions(&g, "r1000"), ["c"]);
    let g = game(&river(
        "river { add bet [1bb] remove bet replace check [] force check [] }",
    ));
    assert_eq!(actions(&g, ""), ["x"]);
    for script in [
        "river { remove check }",
        "river { force raise [1bb] }",
        "river { add bet [1bb] } river when !unopened { force check [] }",
        "river { force bet [1bb] remove bet }",
    ] {
        let c = river(script);
        assert!(
            matches!(try_memory_usage(&c), Err(TreeBuildError::EmptyMenu { .. })),
            "{script}"
        );
        assert!(try_build_postflop_game(&c, pipeline()).is_err());
    }
    // An intermediate empty menu is legal when a later rule restores candidates.
    assert_eq!(
        actions(
            &game(&river("river { force raise [1bb] add check [] }")),
            ""
        ),
        ["x"]
    );
}

#[test]
fn checkdown_facing_bet_is_a_solvable_fold_node_and_later_rules_edit_it() {
    use hu_engine::{Dcfr, F32Storage, Solver};
    let raw = text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d Ac 9s",
        "river { add bet [1bb] } river when !unopened { checkdown }",
    );
    let g = game(&config(&raw));
    assert_eq!(actions(&g, "r1000"), ["f"]);
    let mut solver = Solver::<_, F32Storage>::new(g.game, Box::<Dcfr>::default(), Some(32));
    solver.run(32);
    let ev = solver.expected_value(Player::P0);
    assert!(ev.is_finite() && ev.abs() <= 5500.0, "{ev}");

    let g = game(&config(&raw.replace("checkdown", "checkdown add call []")));
    assert_eq!(actions(&g, "r1000"), ["f", "c"]);
    let g = game(&config(&raw.replace(
        "river { add bet [1bb] } river when !unopened { checkdown }",
        "river { checkdown add bet [1bb] }",
    )));
    assert_eq!(actions(&g, ""), ["x", "r1000"]);
}

#[test]
fn p1_payoff_uses_the_common_rake_rounding_unit() {
    use hu_postflop::game::{TerminalDescriptor, TerminalKind};
    use hu_postflop::input::NlhPayoff;
    use nlh::PerPlayer;
    let raw = standard("") + "[economics.rake]\nrate = 0.1\n";
    let terminal = TerminalDescriptor {
        kind: TerminalKind::Showdown,
        street: Street::River,
        pot: Chips(5500),
        contrib: PerPlayer::new(Chips(2750), Chips(2750)),
        stacks_before: PerPlayer::new(Chips(100000), Chips(100000)),
    };
    let fine = NlhPayoff::new(&parse(&raw).spot)
        .unwrap()
        .pipeline()
        .bake(&terminal);
    let coarse = NlhPayoff::new(&parse(&(raw + "rounding_unit = 0.5\n")).spot)
        .unwrap()
        .pipeline()
        .bake(&terminal);
    assert!((coarse.win_p0[Player::P0] - fine.win_p0[Player::P0] - 0.05).abs() < 1e-12);
    assert_eq!(fine.win_p0[Player::P1], coarse.win_p0[Player::P1]);
}

#[test]
fn lowered_and_hand_built_common_rule_trees_are_identical() {
    let c = config(&text(
        "",
        "BTN r2.5, BB c / BB x, BTN b1.8, BB c",
        "Ks 7h 2d Ac",
        "turn, river { replace bet [33%, 75%, 2bb] replace raise [3x] } turn, river when aggressions >= 3 { remove raise }",
    ));
    let script = Script::compile(
        "turn, river { replace bet [33%, 75%, 2bb] replace raise [3x] }",
        &Default::default(),
        &spot::NLH_V1,
    )
    .unwrap();
    let fixture = PostflopConfig {
        streets: hu_postflop::PerStreet {
            flop: StreetTree::default(),
            turn: hu_postflop::test_support::from_script(Street::Turn, &script.rules, 3),
            river: hu_postflop::test_support::from_script(Street::River, &script.rules, 3),
        },
        ..c.clone()
    };
    let new = game(&c);
    let old = build_postflop_game(&fixture, pipeline());
    assert_eq!(new.game.tree.nodes.len(), old.game.tree.nodes.len());
    assert_eq!(new.node_info.len(), old.node_info.len());
    for (a, b) in new.node_info.iter().zip(&old.node_info) {
        assert_eq!(a.history, b.history);
        assert_eq!(a.actions, b.actions);
        assert_eq!(a.contrib, b.contrib);
    }
    assert_eq!(
        try_memory_usage(&c).unwrap().nodes,
        try_memory_usage(&fixture).unwrap().nodes
    );
}

#[test]
fn lowering_rejects_overflow_and_wrong_product() {
    let doc = parse(&standard(""));
    let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    let mut s = doc.spot;
    s.context.effective_stack = Some(nlh::MwChips(u32::MAX as u64));
    assert_eq!(lower(&s, &settings).err().unwrap().code, Code::NLH003);
    s.product = spot::Product::MultiwayPreflop;
    assert_eq!(lower(&s, &settings).err().unwrap().code, Code::NLH005);
    assert!(Settings::parse(&s, &doc.solver, &doc.output).is_err());
}

#[test]
fn historical_explicit_storage_normalization_and_compatibility_are_preserved() {
    use hu_postflop::{checkpoint, prepare};
    let raw = format!(
        "{}\n[solver]\nstorage = 'f32'\n[solver.stop]\nmax_iterations = 4\n[run]\nthreads = 1\nmemory = '1GiB'",
        text(
            "",
            "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
            "Ks 7h 2d 3c 9s",
            ""
        )
    );
    let normalized = parse(&raw).normalize(&P1Sections).unwrap();
    let historical = fully_spelled_out(&normalized);
    assert_eq!(
        parse_saved(&historical).solver["storage"].as_str(),
        Some("f32")
    );
    let prepared = prepare::prepare_saved(&historical, Path::new("run.toml")).unwrap();
    assert_eq!(prepared.effective, normalized);
    assert!(!prepared.storage_auto);
    let hash = prepare::compatibility_hash(&historical).unwrap();
    let game = game(&prepared.config);
    let solver = hu_engine::Solver::<_, hu_engine::F32Storage>::new(
        game.game,
        Box::<hu_engine::Dcfr>::default(),
        Some(4),
    );
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("checkpoint.ckpt");
    checkpoint::write_storage_with_config(&path, hash, 0, solver.storage(), &historical, 0.0, 1)
        .unwrap();
    let checkpoint = checkpoint::CheckpointReader::open(&path).unwrap();
    let restored = prepare::restore_embedded(checkpoint, &prepared.effective).unwrap();
    assert_eq!(restored.state.config_hash, hash);
}

#[test]
fn legacy_profile_order_requires_a_new_solve() {
    use hu_postflop::{checkpoint, prepare};
    let raw = format!(
        "{}\n[[profile.lock]]\nnode = ''\nstrategy = {{ check = 1.0 }}\n",
        text(
            "",
            "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
            "Ks 7h 2d 3c 9s",
            ""
        )
    );
    let prepared = prepare::prepare(&raw, Path::new("run.toml")).unwrap();
    let historical = fully_spelled_out(&prepared.effective);
    let mut document: toml_edit::DocumentMut = historical.parse().unwrap();
    let value: toml::Value = toml::from_str(&historical).unwrap();
    let mut wrapper = toml::Table::new();
    wrapper.insert("profile".into(), value["profile"].clone());
    document.remove("profile");
    let legacy = format!("{}\n{}", document, toml::to_string(&wrapper).unwrap());
    assert_ne!(legacy, historical);

    let mut legacy_hash_document: toml_edit::DocumentMut = legacy.parse().unwrap();
    legacy_hash_document.remove("run");
    legacy_hash_document.remove("meta");
    if let Some(solver) = legacy_hash_document
        .get_mut("solver")
        .and_then(toml_edit::Item::as_table_mut)
    {
        solver.remove("cfr_precision");
    }
    let old_hash = runfiles::config_hash(legacy_hash_document.to_string().as_bytes());
    assert_ne!(
        prepare::compatibility_hash(&prepared.effective).unwrap(),
        old_hash
    );

    let built = game(&prepared.config);
    let solver = hu_engine::Solver::<_, hu_engine::F32Storage>::new(
        built.game,
        Box::<hu_engine::Dcfr>::default(),
        Some(4),
    );
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().join("checkpoint.ckpt");
    checkpoint::write_storage_with_config(&path, old_hash, 0, solver.storage(), &legacy, 0.0, 1)
        .unwrap();
    let checkpoint = checkpoint::CheckpointReader::open(&path).unwrap();
    let prepared =
        prepare::prepare_saved(checkpoint.config_toml.as_deref().unwrap(), &path).unwrap();
    let error = prepare::restore_embedded(checkpoint, &prepared.effective)
        .err()
        .unwrap();
    assert!(error.to_string().contains("re-solve"), "{error}");
}

// The spelling emitted before fixed settings were omitted, for f32 storage.
fn fully_spelled_out(short: &str) -> String {
    short
        .replace(
            "[solver]\nstorage = \"f32\"\n",
            "[solver]\niso_merging = true\nstorage = \"f32\"\ncfr_precision = \"f32\"\n\n\
             [solver.algorithm]\nschedule = \"dcfr\"\nalpha = 1.25\nbeta = 0.5\ngamma = 4.0\npow4_reset = false\n",
        )
        .replace(
            "[output]\n",
            "[solver.parallel]\nchance_depth = 2\nmin_children = 12\n\n[output]\n",
        )
}

#[test]
fn unprofiled_compatibility_hash_preserves_original_bytes() {
    let raw = text(
        "",
        "BTN r2.5, BB c / BB x, BTN x / BB x, BTN x",
        "Ks 7h 2d 3c 9s",
        "",
    );
    let raw = format!("{raw}\n[solver]\nstorage = 'f32'");
    let prepared = hu_postflop::prepare::prepare(&raw, Path::new("run.toml")).unwrap();
    let historical = fully_spelled_out(&prepared.effective);
    assert_ne!(historical, prepared.effective);
    assert_eq!(
        parse_saved(&historical).normalize(&P1Sections).unwrap(),
        prepared.effective
    );
    let mut document: toml_edit::DocumentMut = historical.parse().unwrap();
    document.remove("run");
    document.remove("meta");
    if let Some(solver) = document
        .get_mut("solver")
        .and_then(toml_edit::Item::as_table_mut)
    {
        solver.remove("cfr_precision");
    }
    assert_eq!(
        hu_postflop::prepare::compatibility_hash(&prepared.effective).unwrap(),
        runfiles::config_hash(document.to_string().as_bytes())
    );
    assert_eq!(
        hu_postflop::prepare::compatibility_hash(&historical).unwrap(),
        hu_postflop::prepare::compatibility_hash(&prepared.effective).unwrap()
    );
}
