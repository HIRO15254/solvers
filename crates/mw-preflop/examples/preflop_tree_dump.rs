//! Experiment-only: list the Preflop decision nodes of a config's tree without solving.
//!
//! usage: preflop_tree_dump --config TOML --output JSON
//!
//! Writes the same `p2-l0-tree` document as `l0_eval --export-tree` (path, actor seat and action labels of
//! every Preflop decision) and stops. Flops are closed as checkdown leaves, so the Postflop menus of the
//! config do not matter here.
use anyhow::{Context, Result, bail};
use mw_preflop::trunk::l0::{self, Tree};
use std::path::PathBuf;

fn main() -> Result<()> {
    let (mut config, mut output) = (None, None);
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}"))?;
        match arg.as_str() {
            "--config" => config = Some(PathBuf::from(value)),
            "--output" => output = Some(PathBuf::from(value)),
            _ => bail!("unknown option {arg}"),
        }
    }
    let config = config.context("--config")?;
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let tree = Tree::build_with(&game, l0::FlopValues::CHECKDOWN)?;
    let export = tree.export();
    println!(
        "{} seats, {} Preflop decisions, {} nodes, {} flop leaves",
        tree.seats,
        export.nodes.len(),
        tree.nodes.len(),
        tree.flop_leaves
    );
    std::fs::write(output.context("--output")?, serde_json::to_vec(&export)?)?;
    Ok(())
}
