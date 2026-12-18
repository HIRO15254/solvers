//! Experiment-only: per-class action EVs at every Preflop decision of a saved profile and Postflop
//! average, in one pass. The numbers are those of `node_ev` (same L1 leaf diagnostic, same backward
//! pass, action minus fold), but every L1 leaf is evaluated once per seat instead of once per line.
//!
//! Output (`--output`, JSON): for every decision node whose reach is at least `--min-reach`,
//! - `w[c]`: probability, per hand dealt, that the actor is at the node holding class `c` (combo
//!   count * starting weight * own reach * opponents' mass, divided by the same product at the root);
//! - `strategy[c][a]`, `ev[c][a]`: the profile's probability and the EV of action `a` minus the EV of
//!   the `baseline` action (fold when the node has one, else action 0), per combo of the actor;
//! - `flop_pot[c][a][band]`: expected flop pot reached through an L1 leaf where the actor is active,
//!   given the class and the action (0 when no flop is reached), split by the number of raises on
//!   the line (`bands`: at most 1, 2, 3, 4 or more).
//!
//! The model is `node_ev`'s: hero-conditioned classes, no opponent/opponent overlap, T3/K4 sampled.
use anyhow::{Context, Result, bail, ensure};
use mw_preflop::{
    card_abstraction::{Ehs2Abstraction, Ehs2Params},
    trunk::{
        classes::Classes,
        l0::{self, EvaluationOptions, Model, Profile, Reach, Tree},
        l1,
        tables::{HuShowdownTable, ThreeWayTable},
    },
};
use nlh::Street;
use std::fmt::Write as _;
use std::path::PathBuf;

const USAGE: &str = "node_ev_all --config TOML --ehs2-cache PATH --profile JSON --postflop BIN \
    --output JSON [--min-reach 0] [--boards 2048] [--seed 0] [--tables-dir PATH] \
    [--l1-relative BUCKETS[xLEVELS]:STRENGTH_TABLE_128] \
    [--l1-relative-prior COMBOS] [--l1-flop-groups none|recommended|FILE[:flop]] \
    [--l1-relative-reach current|average] \
    [--l1-hand none|PART[,PART...]]";
const BANDS: [&str; 4] = ["srp", "3bet", "4bet", "5bet"];

fn main() -> Result<()> {
    let mut config = None;
    let mut ehs2 = None;
    let mut profile_path = None;
    let mut postflop_path = None;
    let mut output = None;
    let mut min_reach = 0.0_f64;
    let mut boards = 2048_u32;
    let mut seed = 0_u64;
    let mut flop_groups: Option<String> = None;
    let mut hand = None;
    let mut tables_dir = PathBuf::from(".cache/p2-trunk");
    let mut relative: Option<(usize, usize, PathBuf)> = None;
    let mut relative_prior: Option<f64> = None;
    let mut relative_reach = None;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}; {USAGE}"))?;
        match arg.as_str() {
            "--config" => config = Some(PathBuf::from(value)),
            "--ehs2-cache" => ehs2 = Some(PathBuf::from(value)),
            "--profile" => profile_path = Some(PathBuf::from(value)),
            "--postflop" => postflop_path = Some(PathBuf::from(value)),
            "--output" => output = Some(PathBuf::from(value)),
            "--min-reach" => min_reach = value.parse()?,
            "--boards" => boards = value.parse()?,
            "--seed" => seed = value.parse()?,
            "--l1-flop-groups" => flop_groups = Some(value),
            "--l1-hand" => hand = Some(l1::HandSplit::parse(&value)?),
            "--tables-dir" => tables_dir = value.into(),
            "--l1-relative" => {
                let (spec, path) = value
                    .split_once(':')
                    .context("--l1-relative is BUCKETS[xLEVELS]:STRENGTH_TABLE_128")?;
                let (n, levels) = spec.split_once('x').unwrap_or((spec, "1"));
                relative = Some((n.parse()?, levels.parse()?, PathBuf::from(path)));
            }
            "--l1-relative-prior" => relative_prior = Some(value.parse()?),
            "--l1-relative-reach" => {
                relative_reach = Some(match value.as_str() {
                    "current" => l1::RelativeReach::Current,
                    "average" => l1::RelativeReach::Average,
                    _ => bail!("--l1-relative-reach must be current or average"),
                })
            }
            _ => bail!("{USAGE}"),
        }
    }
    ensure!(
        boards >= 2 && boards.is_multiple_of(2),
        "--boards must be even and >= 2"
    );
    ensure!(
        relative.is_some()
            || (relative_prior.is_none()
                && flop_groups.is_none()
                && hand.is_none()
                && relative_reach.is_none()),
        "--l1-relative-prior, --l1-relative-reach, --l1-flop-groups and --l1-hand require --l1-relative"
    );
    let relative_reach = relative_reach.unwrap_or_default();
    let relative_prior = relative_prior.unwrap_or(0.0);
    ensure!(
        relative_prior.is_finite() && relative_prior >= 0.0,
        "--l1-relative-prior must be finite and nonnegative"
    );
    let config = config.context("--config")?;
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let t2 = HuShowdownTable::load_or_build(&tables_dir)?;
    let t3 = ThreeWayTable::load_or_build(&tables_dir, 4096, 0)?;
    let tables = (&t2, &t3);
    let model = Model::new(&game, &tables, EvaluationOptions::default())?;
    let abstraction = Ehs2Abstraction::load_or_build(
        Ehs2Params::STANDARD,
        &[Street::Flop, Street::Turn, Street::River],
        Some(ehs2.as_deref().context("--ehs2-cache")?),
    );
    let document: l0::ClassProfileDocument =
        serde_json::from_slice(&std::fs::read(profile_path.context("--profile")?)?)?;
    let profile = Profile::from_json(&tree, &document)?;
    drop(document);
    let strength = relative.as_ref().map(|(_, _, path)| {
        Ehs2Abstraction::load_or_build(
            Ehs2Params {
                flop_buckets: 128,
                turn_buckets: 128,
                river_buckets: 128,
            },
            &[Street::Flop, Street::Turn, Street::River],
            Some(path),
        )
    });
    let flop_groups = flop_groups
        .as_deref()
        .map(l1::FlopClusters::from_spec)
        .transpose()?
        .flatten();
    let relative_source =
        relative
            .as_ref()
            .zip(strength.as_ref())
            .map(|((n, levels, _), strength)| l1::Relative {
                strength,
                counts: [*n; 3],
                levels: *levels,
                prior: relative_prior,
                reach: relative_reach,
                flops: flop_groups.as_ref(),
                hand: hand.unwrap_or_default(),
                runout: l1::Runout::default(),
                opponent_levels: [false; 3],
            });
    let buckets: &dyn l1::BucketSource = match &relative_source {
        Some(source) => source,
        None => &abstraction,
    };
    let mut strategies = l1::Strategies::new(&tree, buckets);
    strategies.read_average(
        &tree,
        &mut std::fs::File::open(postflop_path.context("--postflop")?)?,
    )?;
    let output = output.context("--output")?;
    ensure!(
        model.game().is_chip_ev(),
        "flop pots are read from chip payoffs: chip EV only"
    );
    let reach = l0::reaches(&tree, &profile, &model);
    let boards = l1::evaluation_boards(
        buckets,
        &l1::Options {
            l1_eval_boards: boards,
            l1_eval_seed: seed,
            ..Default::default()
        },
    );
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
        "{{\"format\":\"p2-node-ev-all\",\"version\":1,\"unit\":\"bb\",\"boards\":{},\"seed\":{seed},\"min_reach\":{min_reach:e},\"bands\":{BANDS:?},\"classes\":[",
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
        // exposure[band][node][class]: opponents' mass times the flop pot of the L1 leaves below.
        let mut exposure = vec![vec![[0.0; 169]; tree.nodes.len()]; BANDS.len()];
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(terminal) = node
                .terminal
                .as_ref()
                .filter(|t| t.joint().is_some() && t.active.contains(&hero))
            else {
                continue;
            };
            let diagnostic =
                l1::leaf_diagnostic(&tree, &profile, &model, &strategies, &boards, (z, hero))?;
            let values = std::array::from_fn(|c| {
                if diagnostic.mass[c] > 0.0 {
                    diagnostic.profile[c] / diagnostic.mass[c]
                        * opponent_mass(&reach[z], tree.seats, hero, c)
                } else {
                    0.0
                }
            });
            leaf_values.push((z, values));
            ensure!(
                terminal.active.len() == 2 && terminal.payoffs.len() == 3,
                "L1 leaf {z} is not heads-up"
            );
            // The first active seat's payoff when it wins minus when it loses is the pot.
            let first = terminal.active[0];
            let pot = terminal.payoffs[0][first] - terminal.payoffs[2][first];
            let raises = paths[z]
                .iter()
                .filter(|l| l.starts_with("raise-to:"))
                .count();
            let band = raises.clamp(1, BANDS.len()) - 1;
            for (c, slot) in exposure[band][z].iter_mut().enumerate() {
                *slot = opponent_mass(&reach[z], tree.seats, hero, c) * pot;
            }
        }
        let leaves = leaf_values.len();
        let values = l0::profile_values(&tree, &profile, &model, &reach, hero, &leaf_values)?;
        for z in (0..tree.nodes.len()).rev() {
            let node = &tree.nodes[z];
            for (a, &child) in node.children.iter().enumerate() {
                for band in &mut exposure {
                    let below = band[child];
                    for (c, slot) in band[z].iter_mut().enumerate() {
                        let p = if node.actor == Some(hero) {
                            profile.row(&tree, z, c)[a]
                        } else {
                            1.0
                        };
                        *slot += p * below[c];
                    }
                }
            }
        }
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
            out.push_str("],\"flop_pot\":[");
            for c in 0..169 {
                let opponent = opponent_mass(&reach[z], tree.seats, hero, c);
                out.push_str(if c > 0 { ",[" } else { "[" });
                for (a, &child) in node.children.iter().enumerate() {
                    out.push_str(if a > 0 { ",[" } else { "[" });
                    for (b, band) in exposure.iter().enumerate() {
                        out.push_str(if b > 0 { "," } else { "" });
                        if opponent > 0.0 {
                            write!(out, "{:.5e}", band[child][c] / opponent)?;
                        } else {
                            out.push_str("null");
                        }
                    }
                    out.push(']');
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
    out.push_str("\n]}\n");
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
