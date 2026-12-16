//! How far saved class profiles of one Preflop tree are from the first one.
//!
//! Prints each profile's first-in action frequencies per seat, and per seat the expected
//! total-variation distance of its action rows from the first profile: every decision and
//! class is weighted by the chance that the first profile brings the seat there with that
//! class (the other seats' reaches are multiplied without card removal).
use anyhow::{Context, Result, bail, ensure};
use mw_preflop::trunk::{
    classes::Classes,
    l0::{self, EvaluationOptions, Model, Profile, Tree},
    tables::{HuShowdownTable, ThreeWayTable},
};
use serde_json::json;
use std::path::PathBuf;

fn main() -> Result<()> {
    let mut config = None;
    let mut profiles = Vec::new();
    let mut tables_dir = PathBuf::from(".cache/p2-trunk");
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--help" {
            println!(
                "profile_distance --config TOML --profile LABEL=JSON --profile LABEL=JSON [--profile ...] [--tables-dir PATH] (JSON on stdout; distances are from the first profile)"
            );
            return Ok(());
        }
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}"))?;
        match arg.as_str() {
            "--config" => config = Some(PathBuf::from(value)),
            "--profile" => {
                let (label, path) = value
                    .split_once('=')
                    .context("--profile needs LABEL=JSON")?;
                profiles.push((label.to_owned(), PathBuf::from(path)));
            }
            "--tables-dir" => tables_dir = value.into(),
            _ => bail!("unknown argument {arg}"),
        }
    }
    let config = config.context("--config is required")?;
    ensure!(profiles.len() >= 2, "give at least two profiles");
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let t2 = HuShowdownTable::load_or_build(&tables_dir)?;
    let t3 = ThreeWayTable::load_or_build(&tables_dir, 4096, 0)?;
    let tables = (&t2, &t3);
    let model = Model::new(&game, &tables, EvaluationOptions::default())?;
    let catalog = Classes::get();
    let seats = tree.seats;
    let prior: Vec<[f64; 169]> = model
        .weights()
        .iter()
        .map(|w| {
            let total: f64 = (0..169).map(|c| catalog.n(c) as f64 * w[c]).sum();
            std::array::from_fn(|c| catalog.n(c) as f64 * w[c] / total)
        })
        .collect();
    let loaded: Vec<(String, Profile)> = profiles
        .into_iter()
        .map(|(label, path)| {
            let document: l0::ClassProfileDocument =
                serde_json::from_slice(&std::fs::read(&path)?)?;
            Ok((label, Profile::from_json(&tree, &document)?))
        })
        .collect::<Result<_>>()?;

    // The first-in decisions: the root, then the child of every fold.
    let mut first_in = Vec::new();
    let mut z = 0;
    while let Some(actor) = tree.nodes[z].actor {
        first_in.push((z, actor));
        let Some(fold) = tree.nodes[z]
            .labels
            .iter()
            .position(|label| label == "fold")
        else {
            break;
        };
        z = tree.nodes[z].children[fold];
    }
    let opens: Vec<_> = loaded
        .iter()
        .map(|(label, profile)| {
            json!({
                "profile": label,
                "first_in": first_in.iter().map(|&(z, actor)| json!({
                    "seat": actor,
                    "actions": tree.nodes[z].labels,
                    "frequency": (0..tree.nodes[z].labels.len()).map(|a| {
                        (0..169).map(|c| prior[actor][c] * profile.row(&tree, z, c)[a]).sum::<f64>()
                    }).collect::<Vec<_>>(),
                })).collect::<Vec<_>>(),
            })
        })
        .collect();

    let reference = &loaded[0].1;
    let reach = l0::reaches(&tree, reference, &model);
    let distances: Vec<_> = loaded[1..]
        .iter()
        .map(|(label, profile)| {
            let mut by_seat = vec![0.0; seats];
            let mut visits = vec![0.0; seats];
            for (z, node) in tree.nodes.iter().enumerate() {
                let Some(actor) = node.actor else { continue };
                let others: f64 = (0..seats)
                    .filter(|&j| j != actor)
                    .map(|j| {
                        (0..169)
                            .map(|d| prior[j][d] * reach[z].pi(j, d))
                            .sum::<f64>()
                    })
                    .product();
                for (c, &own) in prior[actor].iter().enumerate() {
                    let weight = own * reach[z].pi(actor, c) * others;
                    if weight == 0.0 {
                        continue;
                    }
                    let a = reference.row(&tree, z, c);
                    let b = profile.row(&tree, z, c);
                    let moved: f64 = a.iter().zip(b).map(|(x, y)| (x - y).abs()).sum();
                    by_seat[actor] += weight * 0.5 * moved;
                    visits[actor] += weight;
                }
            }
            json!({
                "profile": label,
                "reference": loaded[0].0,
                "distance": by_seat,
                "decisions": visits,
            })
        })
        .collect();
    println!(
        "{}",
        serde_json::to_string_pretty(&json!({
            "format": "p2-profile-distance",
            "version": 1,
            "first_in": opens,
            "distances": distances,
        }))?
    );
    Ok(())
}
