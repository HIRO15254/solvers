//! How often a saved class profile's Preflop lines end in each kind of end.
//!
//! A line's probability is the product over seats of the seat's class-weighted reach (no card removal
//! between seats), as in the W comparison scripts.
use anyhow::{Context, Result, bail};
use mw_preflop::trunk::{
    l0::{self, EvaluationOptions, Model, Profile, Tree},
    tables::{HuShowdownTable, ThreeWayTable},
};
use std::path::PathBuf;

fn main() -> Result<()> {
    let mut config = None;
    let mut profiles = Vec::new();
    let mut tables_dir = PathBuf::from(".cache/p2-trunk");
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--help" {
            println!(
                "line_ends --config TOML --profile LABEL=JSON [--profile ...] [--tables-dir PATH]"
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
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let t2 = HuShowdownTable::load_or_build(&tables_dir)?;
    let t3 = ThreeWayTable::load_or_build(&tables_dir, 4096, 0)?;
    let tables = (&t2, &t3);
    let model = Model::new(&game, &tables, EvaluationOptions::default())?;
    let kinds = [
        "flop with three or more players",
        "flop with two players",
        "all-in showdown",
        "uncontested",
    ];
    println!("| profile | {} | sum |", kinds.join(" | "));
    let mut counts = [0usize; 4];
    for node in &tree.nodes {
        if let Some(terminal) = &node.terminal {
            counts[kind(terminal.provider.is_some(), terminal.active.len())] += 1;
        }
    }
    eprintln!("terminals by kind: {counts:?}");
    println!("|---|{}---:|", "---:|".repeat(kinds.len()));
    for (label, path) in profiles {
        let document: l0::ClassProfileDocument = serde_json::from_slice(&std::fs::read(&path)?)?;
        let profile = Profile::from_json(&tree, &document)?;
        let reach = l0::reaches(&tree, &profile, &model);
        let mut shares = [0.0; 4];
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(terminal) = &node.terminal else {
                continue;
            };
            let p: f64 = (0..tree.seats)
                .map(|s| {
                    let weights = &model.weights()[s];
                    let total: f64 = weights.iter().sum();
                    (0..169)
                        .map(|c| weights[c] / total * reach[z].pi(s, c))
                        .sum::<f64>()
                })
                .product();
            shares[kind(terminal.provider.is_some(), terminal.active.len())] += p;
        }
        let total: f64 = shares.iter().sum();
        let cells: Vec<_> = shares
            .iter()
            .map(|x| format!("{:.3}%", 100.0 * x))
            .collect();
        println!("| {label} | {} | {:.5} |", cells.join(" | "), total);
    }
    Ok(())
}

/// 0: flop with three or more players, 1: flop with two, 2: all-in showdown, 3: uncontested.
fn kind(flop_leaf: bool, active: usize) -> usize {
    match (flop_leaf, active) {
        (_, 1) => 3,
        (true, n) if n >= 3 => 0,
        (true, _) => 1,
        (false, _) => 2,
    }
}
