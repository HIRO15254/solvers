//! V1 public-tree regressions. History-node counts retain the values proven
//! equal to the former implementations by the M5/M6 exhaustive comparisons.
use mw_preflop::betting::BettingMenu;
use mw_preflop::config::BettingConfig;
use mw_preflop::input::{P2Sections, Settings, lower};
use nlh::betting::BettingState;
use std::collections::HashMap;
use std::path::Path;

fn lowered(doc: &spot::Document) -> mw_preflop::input::Lowered {
    let settings = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap();
    lower(&doc.spot, &settings).unwrap()
}

/// Hash integer public states and their ordered action menus; no private-card
/// sampling or floating-point solver output is included. These legacy fixtures
/// do not use the `flop_players` selector, so omit it from their state digest.
fn walk(
    state: BettingState,
    saw_preflop_call: bool,
    betting: &BettingConfig,
    cache: &mut HashMap<Vec<u8>, (u64, [u8; 32])>,
) -> (u64, [u8; 32]) {
    // Encode the original fixture's public facts independent of BettingState's
    // storage layout. The old flag tracks calls even across later raises.
    let key = postcard::to_stdvec(&(
        (
            &state.seats,
            state.button,
            state.small_blind_seat,
            state.big_blind_seat,
            state.big_blind,
            state.street,
            state.street_active_players,
            state.to_act,
            state.bet_to_match,
            state.last_full_raise,
            state.full_wager_established,
            state.pending,
            state.aggressive_actions,
            state.flop_dealt,
            state.phase,
        ),
        (
            saw_preflop_call,
            state.preflop_limpers,
            state.preflop_flats,
            state.last_preflop_aggressor,
            state.last_street_aggressor,
            state.previous_street_aggressor,
            state.preflop_participants,
            state.preflop_open_cold_calls,
        ),
    ))
    .unwrap();
    if let Some(identity) = cache.get(&key) {
        return *identity;
    }
    let actions = state.legal_actions(betting).unwrap();
    let mut hash = blake3::Hasher::new();
    hash.update(&key);
    hash.update(&postcard::to_stdvec(&actions).unwrap());
    let mut count = 1;
    for action in &actions {
        let mut next = state.clone();
        next.apply_from_actions(action.clone(), &actions, betting)
            .unwrap();
        let (nodes, suffix) = walk(
            next,
            saw_preflop_call
                || (state.street == nlh::Street::Preflop
                    && matches!(action, nlh::betting::Action::Call { .. })),
            betting,
            cache,
        );
        count += nodes;
        hash.update(&suffix);
    }
    let identity = (count, *hash.finalize().as_bytes());
    if !actions.is_empty() {
        cache.insert(key, identity);
    }
    identity
}

fn identity(doc: &spot::Document) -> (u64, String) {
    let game = lowered(doc).game;
    let root = BettingState::new(&game.setup, &game.betting).unwrap();
    let (nodes, hash) = walk(root, false, &game.betting, &mut HashMap::new());
    (nodes, blake3::Hash::from(hash).to_hex().to_string())
}

fn assert_normalizes_idempotently(
    doc: &spot::Document,
    parse: fn(&str, &Path) -> Result<spot::Document, spot::SpotError>,
) {
    let effective = doc.normalize(&P2Sections).unwrap();
    assert_eq!(
        parse(&effective, Path::new("fixture.toml"))
            .unwrap()
            .normalize(&P2Sections)
            .unwrap(),
        effective
    );
}

fn check(raw: &str, expected_nodes: u64, expected_hash: &str) {
    let doc = spot::Document::parse(raw, Path::new("fixture.toml")).unwrap();
    assert_normalizes_idempotently(&doc, spot::Document::parse);
    let (nodes, hash) = identity(&doc);
    assert_eq!(nodes, expected_nodes);
    println!("nodes={nodes} hash={hash}");
    assert_eq!(hash, expected_hash);
}

macro_rules! regression {
    ($name:ident, $file:literal, $count:literal, $hash:literal) => {
        #[test]
        fn $name() {
            check(include_str!($file), $count, $hash);
        }
    };
}
regression!(
    smoke_3max,
    "fixtures/preflop_multiway_v1_3max_smoke.toml",
    160,
    "23f789ee7a21c9cecf4f957c215a2a19034f48679e7c82820247dfb1bbaefdb9"
);
regression!(
    default_6max,
    "fixtures/preflop_multiway_v1_default.toml",
    145590,
    "76253a4ad5dc896c8e2edde376c40de38ac892f13914566b87c6cb08ba53205e"
);
regression!(
    production_smoke,
    "fixtures/preflop_multiway_v1_production_smoke.toml",
    13,
    "26ce1eb0decc1cdd440009fa1b01fe584cd4781fe5b6a7addea2949e8dd5b961"
);
regression!(
    bench_3max_2bb,
    "../../../examples/bench/3max_2bb.toml",
    13,
    "26ce1eb0decc1cdd440009fa1b01fe584cd4781fe5b6a7addea2949e8dd5b961"
);
regression!(
    bench_6max_2bb,
    "../../../examples/bench/6max_2bb.toml",
    125,
    "0b29b4468b0d0ea1a2682485c0942e7f53034cbd30d9b3269b7f4be75ff84b1b"
);
regression!(
    bench_checkdown,
    "../../../examples/bench/6max_20bb_checkdown.toml",
    11597,
    "67e2aac06766d3e8515d27f78f5581a0df7116a6e165bcaf8f4d8090eda84535"
);

#[test]
#[ignore = "exhaustive multi-million-node tree; run with --release --ignored"]
fn bench_selector() {
    check(
        include_str!("../../../examples/bench/6max_position_selector.toml"),
        2474538,
        "91c7c88a8e36fb628a4167c4e64722d1ec6a5034b20ccdacd27868b91ae6007e",
    );
}

#[test]
fn full_surface_has_an_explicit_unrepresentable_first_actor_boundary() {
    let raw = include_str!("fixtures/preflop_multiway_v1_full_surface.toml");
    let doc = spot::Document::parse_saved(raw, Path::new("fixture.toml")).unwrap();
    assert_normalizes_idempotently(&doc, spot::Document::parse_saved);
    let new = lowered(&doc);
    assert_eq!(new.game.setup.preflop_first_to_act.index(), 3);
    let attempted_override = raw.replace("[table]", "[table]\npreflop_first_to_act = 4");
    assert!(
        spot::Document::parse_saved(&attempted_override, Path::new("fixture.toml"))
            .err()
            .unwrap()
            .to_string()
            .contains("NLH002")
    );
    assert_eq!(
        new.output.probability_encoding,
        mw_preflop::input::ProbabilityEncoding::F32
    );
}
