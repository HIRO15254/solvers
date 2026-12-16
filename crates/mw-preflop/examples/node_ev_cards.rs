//! Experiment-only: per-class action EVs at every Preflop decision of a saved class profile
//! and Postflop average. Mirrors `node_ev_all` and the card setup of
//! `trunk_solve --leaf-model l1 --l1-cards recommended:PATH`, including per-leaf cards.
//!
//! Usage: node_ev_cards --config TOML --ehs2-cache PATH --l1-cards recommended:PATH
//! --l1-leaf-flop-groups none|own[:K]:PROFILE --profile JSON --postflop BIN --output JSON
//! [--min-reach 0] [--boards 1024] [--seed 0] [--tables-dir PATH]
//! [--t3-samples 4096] [--t3-seed 0] [--k4-samples 2048] [--model-seed 0] [--threads N]
//! [--actor-best-response false] [--l1-relative-population public|board]
//!
//! `--l1-relative-population` is the one the Postflop average was trained with: `public`
//! (default) or `board`, the rule before 2026-11-28.
//!
//! With `--actor-best-response true`, each action value lets the actor play a best response at
//! its own later Preflop decisions (opponents and the Postflop average unchanged), so a class
//! the profile never brings to those decisions is valued by its best continuation.
//!
//! Output: `p2-node-ev-cards` version 1 JSON, in bb for chip EV or payout for tournaments.
//! Each node includes its path, actor, actions, baseline, reach, per-class weights `w`,
//! strategy and action EVs. `w[c]` is the probability per hand dealt of reaching the node
//! with actor class `c`. `ev[c][a]` is action value minus baseline value per actor combo;
//! the baseline is fold when available, otherwise action 0. No flop-pot bands are emitted.
//! Evaluation uses hero-conditioned classes, no opponent/opponent overlap, sampled T3/K4,
//! and the bucket source's relative reach, with no entry profile or reference.
//! `--fold-cards`, `--disjoint-hands` and `--board-cards` select the trunk model of
//! `trunk_solve` (all three true is the product's default, `[solver] bunching`).
use anyhow::{Context, Result, bail, ensure};
use mw_preflop::{
    Street,
    card_abstraction::{Ehs2Abstraction, Ehs2Params},
    trunk::{
        classes::Classes,
        l0::{self, EvaluationOptions, Model, Profile, Reach, Tree},
        l1,
        tables::{BoardRankTable, HuShowdownTable, OpponentDeal, ThreeWayTable},
    },
};
use std::fmt::Write as _;
use std::path::PathBuf;

const USAGE: &str = "node_ev_cards --config TOML --ehs2-cache PATH \
    --l1-cards recommended:STRENGTH_TABLE_128 --l1-leaf-flop-groups none|own[:K]:PROFILE \
    --profile JSON --postflop BIN --output JSON [--min-reach 0] [--boards 1024] \
    [--seed 0 (evaluation boards)] [--tables-dir PATH] [--t3-samples 4096] \
    [--t3-seed 0] [--k4-samples 2048] [--model-seed 0] [--threads N] [--l1-leaf3-transfer off|three] [--l1-leaf3-frozen FILE] \
    [--actor-best-response false] [--l1-relative-population public|board (as the store was trained)] \
    [--fold-cards false] [--disjoint-hands false] [--board-cards false]";
fn main() -> Result<()> {
    let mut leaf3_solve = false;
    let mut leaf3_frozen: Option<PathBuf> = None;
    let mut config = None;
    let mut ehs2 = None;
    let mut cards = None;
    let mut leaf_flop_groups = None;
    let mut profile_path = None;
    let mut postflop_path = None;
    let mut output = None;
    let mut min_reach = 0.0_f64;
    let mut boards = 1024_u32;
    let mut seed = 0_u64;
    let mut tables_dir = PathBuf::from(".cache/p2-trunk");
    let mut t3_samples = 4096;
    let mut t3_seed = 0;
    let mut model_options = EvaluationOptions::default();
    let mut threads = None;
    let mut actor_best_response = false;
    let mut population = l1::Population::default();
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}; {USAGE}"))?;
        match arg.as_str() {
            "--l1-leaf3-transfer" => {
                leaf3_solve = match value.as_str() {
                    "off" => false,
                    "three" => true,
                    _ => bail!("--l1-leaf3-transfer must be off or three"),
                };
            }
            "--l1-leaf3-frozen" => leaf3_frozen = Some(value.into()),
            "--config" => config = Some(PathBuf::from(value)),
            "--ehs2-cache" => ehs2 = Some(PathBuf::from(value)),
            "--l1-cards" => {
                let path = value
                    .strip_prefix("recommended:")
                    .context("--l1-cards is recommended:STRENGTH_TABLE_128")?;
                cards = Some(PathBuf::from(path));
            }
            "--l1-leaf-flop-groups" => {
                ensure!(
                    value == "none" || value.starts_with("own:"),
                    "--l1-leaf-flop-groups must be none or own[:K]:PROFILE"
                );
                leaf_flop_groups = Some(l1::LeafFlopGroups::parse(&value)?);
            }
            "--profile" => profile_path = Some(PathBuf::from(value)),
            "--postflop" => postflop_path = Some(PathBuf::from(value)),
            "--output" => output = Some(PathBuf::from(value)),
            "--min-reach" => min_reach = value.parse()?,
            "--boards" => boards = value.parse()?,
            "--seed" => seed = value.parse()?,
            "--tables-dir" => tables_dir = value.into(),
            "--t3-samples" => t3_samples = value.parse()?,
            "--t3-seed" => t3_seed = value.parse()?,
            "--k4-samples" => model_options.k4_samples = value.parse()?,
            "--model-seed" => model_options.seed = value.parse()?,
            "--fold-cards" => model_options.fold_cards = value.parse()?,
            "--disjoint-hands" => model_options.disjoint_hands = value.parse()?,
            "--board-cards" => model_options.board_cards = value.parse()?,
            "--threads" => threads = Some(value.parse::<usize>()?),
            "--actor-best-response" => actor_best_response = value.parse()?,
            "--l1-relative-population" => {
                population = match value.as_str() {
                    "public" => l1::Population::Public,
                    "board" => l1::Population::Board,
                    _ => bail!("--l1-relative-population must be public or board"),
                }
            }
            _ => bail!("unknown argument {arg}; {USAGE}"),
        }
    }
    ensure!(
        boards >= 2 && boards.is_multiple_of(2),
        "--boards must be even and >= 2"
    );
    ensure!(
        min_reach.is_finite() && min_reach >= 0.0,
        "--min-reach must be finite and nonnegative"
    );
    ensure!(threads != Some(0), "threads must be positive");
    let config = config.context("--config")?;
    let ehs2 = ehs2.context("--ehs2-cache")?;
    let cards = cards.context("--l1-cards")?;
    let leaf_flop_groups = leaf_flop_groups.context("--l1-leaf-flop-groups")?;
    let profile_path = profile_path.context("--profile")?;
    let postflop_path = postflop_path.context("--postflop")?;
    let output = output.context("--output")?;
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let mut values = l0::FlopValues::JOINT;
    if leaf3_solve {
        values.three_way = l0::FlopProvider::Solve;
    }
    let tree = Tree::build_with(&game, values)?;
    if let Some(solve) = tree.solve_values() {
        let path = leaf3_frozen
            .as_deref()
            .context("--l1-leaf3-frozen required for three")?;
        solve.read_json(&tree, path)?;
    }
    let t2 = HuShowdownTable::load_or_build(&tables_dir)?;
    let t3_deal = if model_options.disjoint_hands {
        OpponentDeal::Disjoint
    } else {
        OpponentDeal::Independent
    };
    let t3 = ThreeWayTable::load_or_build_dealt(&tables_dir, t3_samples, t3_seed, t3_deal)?;
    let ranks = model_options
        .board_cards
        .then(|| BoardRankTable::load_or_build(&tables_dir, &t2))
        .transpose()?;
    let tables = (&t2, &t3, ranks.as_ref());
    let model = Model::new(&game, &tables, model_options)?;
    let mut builder = rayon::ThreadPoolBuilder::new();
    if let Some(threads) = threads {
        builder = builder.num_threads(threads);
    }
    let pool = builder.build()?;
    let counts = &model.game().config().abstraction;
    let abstraction = Ehs2Abstraction::load_or_build(
        Ehs2Params {
            flop_buckets: u32::from(counts.flop_buckets),
            turn_buckets: u32::from(counts.turn_buckets),
            river_buckets: u32::from(counts.river_buckets),
        },
        &[Street::Flop, Street::Turn, Street::River],
        Some(&ehs2),
    );
    let strength = Ehs2Abstraction::load_or_build(
        Ehs2Params {
            flop_buckets: 128,
            turn_buckets: 128,
            river_buckets: 128,
        },
        &[Street::Flop, Street::Turn, Street::River],
        Some(&cards),
    );
    let recommended = l1::CardSpec::recommended();
    let flop_groups = recommended
        .flops
        .as_ref()
        .map(|_| l1::FlopClusters::from_spec("recommended"))
        .transpose()?
        .flatten();
    let relative_source = l1::Relative {
        strength: &strength,
        counts: [recommended.buckets[0]; 3],
        levels: recommended.levels,
        prior: recommended.prior,
        prior_fraction: 0.0,
        reach: recommended.reach,
        refinement: l1::Refinement::NONE,
        flops: flop_groups.as_ref(),
        hand: recommended.hand,
        runout: recommended.runout,
        opponent_levels: recommended.opponent_levels,
        population,
    };
    let started = std::time::Instant::now();
    let leaf_groups = pool.install(|| leaf_flop_groups.resolve(&tree, &model, &strength))?;
    if let l1::LeafFlopGroups::Own { .. } = leaf_flop_groups {
        println!(
            "L1 own flop groups: {:.3}s",
            started.elapsed().as_secs_f64()
        );
    }
    let leaf_source = if leaf_groups.is_some() || recommended.low_spr_levels.is_some() {
        let spec = l1::LeafCardSpec {
            flops: leaf_groups
                .iter()
                .flatten()
                .map(|(z, groups)| (*z, groups.as_ref()))
                .collect(),
            runout: None,
            low_spr_levels: recommended.low_spr_levels,
        };
        Some(l1::LeafCards::new(&tree, relative_source, &spec)?)
    } else {
        None
    };
    let buckets: &dyn l1::BucketSource = match &leaf_source {
        Some(source) => source,
        None => &relative_source,
    };
    // Load the base EHS2 table just as trunk_solve does, even though the recommended
    // relative source uses the separate 128-bucket strength table on every street.
    drop(abstraction);
    let layout = l1::Strategies::layout(&tree, buckets);
    println!(
        "L1: {} leaves; {} postflop decisions; {} slots; {} storage bytes; largest leaf {} slots",
        layout.leaves(),
        layout.decisions,
        layout.slots,
        layout.slots * 16,
        layout.largest_leaves(1)
    );
    let document: l0::ClassProfileDocument = serde_json::from_slice(&std::fs::read(profile_path)?)?;
    let profile = Profile::from_json(&tree, &document)?;
    drop(document);
    let mut strategies = l1::Strategies::new(&tree, buckets);
    strategies.read_average(&tree, &mut std::fs::File::open(postflop_path)?)?;
    let unit = if model.game().is_chip_ev() {
        "bb"
    } else {
        "payout"
    };
    let reach = l0::reaches(&tree, &profile, &model);
    let boards = pool.install(|| {
        l1::evaluation_boards(
            buckets,
            &l1::Options {
                l1_eval_boards: boards,
                l1_eval_seed: seed,
                ..Default::default()
            },
        )
    });
    let catalog = Classes::get();
    let paths: Vec<Vec<&str>> = {
        let mut paths: Vec<Vec<&str>> = Vec::with_capacity(tree.nodes.len());
        for node in &tree.nodes {
            let path = match node.parent {
                Some((parent, action)) => {
                    let mut path = paths[parent].clone();
                    path.push(&tree.nodes[parent].labels[action]);
                    path
                }
                None => Vec::new(),
            };
            paths.push(path);
        }
        paths
    };
    let mut out = String::new();
    write!(
        out,
        "{{\"format\":\"p2-node-ev-cards\",\"version\":1,\"unit\":\"{unit}\",\"boards\":{},\"seed\":{seed},\"min_reach\":{min_reach:e},\"actor_best_response\":{actor_best_response},\"classes\":[",
        boards.len()
    )?;
    for c in 0..169 {
        write!(
            out,
            "{}\"{}\"",
            if c > 0 { "," } else { "" },
            catalog.name(c)
        )?;
    }
    out.push_str("],\"combos\":[");
    for c in 0..169 {
        write!(out, "{}{}", if c > 0 { "," } else { "" }, catalog.n(c))?;
    }
    out.push_str("],\"nodes\":[");
    let mut written = 0;
    for hero in 0..tree.seats {
        let started = std::time::Instant::now();
        let mut leaf_values = Vec::new();
        for (z, node) in tree.nodes.iter().enumerate() {
            if !node
                .terminal
                .as_ref()
                .is_some_and(|t| t.joint().is_some() && t.active.contains(&hero))
            {
                continue;
            }
            let diagnostic = pool.install(|| {
                l1::leaf_diagnostic(
                    &tree,
                    &profile,
                    &model,
                    &strategies,
                    &boards,
                    (z, hero),
                    (buckets.relative_reach(), None, None),
                )
            })?;
            let values = std::array::from_fn(|c| {
                if diagnostic.mass[c] > 0.0 {
                    diagnostic.profile[c] / diagnostic.mass[c]
                        * opponent_mass(&reach[z], tree.seats, hero, c)
                } else {
                    0.0
                }
            });
            leaf_values.push((z, values));
        }
        let leaves = leaf_values.len();
        let values = if actor_best_response {
            l0::best_response_values(&tree, &profile, &model, &reach, hero, &leaf_values)?
        } else {
            l0::profile_values(&tree, &profile, &model, &reach, hero, &leaf_values)?
        };
        let root_mass: f64 = (0..169)
            .map(|c| {
                catalog.n(c) as f64
                    * model.weights()[hero][c]
                    * opponent_mass(&reach[0], tree.seats, hero, c)
            })
            .sum();
        for (z, node) in tree.nodes.iter().enumerate() {
            if node.actor != Some(hero) {
                continue;
            }
            let w: [f64; 169] = std::array::from_fn(|c| {
                catalog.n(c) as f64
                    * model.weights()[hero][c]
                    * reach[z].pi(hero, c)
                    * opponent_mass(&reach[z], tree.seats, hero, c)
                    / root_mass
            });
            let total: f64 = w.iter().sum();
            if total < min_reach || total <= 0.0 {
                continue;
            }
            let baseline = node.labels.iter().position(|l| l == "fold").unwrap_or(0);
            write!(
                out,
                "{}\n{{\"node\":{z},\"path\":{:?},\"actor\":{hero},\"actions\":{:?},\"baseline\":{baseline},\"reach\":{total:e},\"w\":[",
                if written > 0 { "," } else { "" },
                paths[z],
                node.labels
            )?;
            written += 1;
            for (c, w) in w.iter().enumerate() {
                write!(out, "{}{w:.6e}", if c > 0 { "," } else { "" })?;
            }
            out.push_str("],\"strategy\":[");
            for c in 0..169 {
                out.push_str(if c > 0 { ",[" } else { "[" });
                for (a, p) in profile.row(&tree, z, c).iter().enumerate() {
                    write!(out, "{}{p:.6e}", if a > 0 { "," } else { "" })?;
                }
                out.push(']');
            }
            out.push_str("],\"ev\":[");
            for (c, &base) in values[node.children[baseline]].iter().enumerate() {
                let opponent = opponent_mass(&reach[z], tree.seats, hero, c);
                out.push_str(if c > 0 { ",[" } else { "[" });
                for (a, &child) in node.children.iter().enumerate() {
                    out.push_str(if a > 0 { "," } else { "" });
                    if opponent > 0.0 {
                        let ev = (values[child][c] - base) / opponent;
                        write!(out, "{ev:.6e}")?;
                    } else {
                        out.push_str("null");
                    }
                }
                out.push(']');
            }
            out.push_str("]}");
        }
        eprintln!(
            "seat {hero}: {leaves} L1 leaves, {:.1} s",
            started.elapsed().as_secs_f64()
        );
    }
    out.push_str("\n]");
    if leaf3_solve {
        out.push_str(",\"l1_leaf3_transfer\":true");
    }
    out.push_str("}\n");
    std::fs::write(&output, out).with_context(|| output.display().to_string())?;
    println!("{written} decision nodes written to {}", output.display());
    Ok(())
}

fn opponent_mass(reach: &Reach, seats: usize, hero: usize, class: usize) -> f64 {
    (0..seats)
        .filter(|&seat| seat != hero)
        .map(|seat| reach.mass(seat, class))
        .product()
}
