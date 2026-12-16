//! Experiment-only: mix two saved L1 Postflop averages of the same tree and card options seat by seat.
//!
//! usage: l1_store_swap --config TOML --ehs2-cache PATH --a A.bin --b B.bin --seats I[,I...] --output OUT
//!     [--l1-relative BUCKETS[xLEVELS]:STRENGTH_TABLE_128] [--l1-relative-prior COMBOS]
//!     [--l1-flop-groups none|recommended|FILE[:flop]] [--l1-hand none|PART[,PART...]]
//!
//! OUT is A with the accumulated average strategy of every Postflop decision whose actor is one of
//! `--seats` (seat indices of the tree) taken from B. A row of the average is normalized per decision
//! and bucket when it is read, so rows of different stores can stand side by side. With relative
//! buckets a row's meaning depends on the ranges at the leaf: this tool copies rows by position and
//! says nothing about whether B's row fits the ranges A's Preflop strategy produces.
use anyhow::{Context, Result, bail, ensure};
use mw_preflop::{
    Street,
    card_abstraction::{Ehs2Abstraction, Ehs2Params},
    trunk::{
        l0::{self, Tree},
        l1,
    },
};
use std::path::PathBuf;

fn main() -> Result<()> {
    let mut config = None;
    let mut ehs2 = None;
    let (mut a_path, mut b_path, mut output) = (None, None, None);
    let mut seats: Vec<usize> = Vec::new();
    let mut flop_groups: Option<String> = None;
    let mut hand = None;
    let mut relative: Option<(usize, usize, PathBuf)> = None;
    let mut relative_prior = 0.0_f64;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}"))?;
        match arg.as_str() {
            "--config" => config = Some(PathBuf::from(value)),
            "--ehs2-cache" => ehs2 = Some(PathBuf::from(value)),
            "--a" => a_path = Some(PathBuf::from(value)),
            "--b" => b_path = Some(PathBuf::from(value)),
            "--output" => output = Some(PathBuf::from(value)),
            "--seats" => seats = value.split(',').map(str::parse).collect::<Result<_, _>>()?,
            "--l1-flop-groups" => flop_groups = Some(value),
            "--l1-hand" => hand = Some(l1::HandSplit::parse(&value)?),
            "--l1-relative" => {
                let (spec, path) = value
                    .split_once(':')
                    .context("--l1-relative is BUCKETS[xLEVELS]:STRENGTH_TABLE_128")?;
                let (n, levels) = spec.split_once('x').unwrap_or((spec, "1"));
                relative = Some((n.parse()?, levels.parse()?, PathBuf::from(path)));
            }
            "--l1-relative-prior" => relative_prior = value.parse()?,
            _ => bail!("unknown option {arg}"),
        }
    }
    ensure!(
        relative.is_some() || (flop_groups.is_none() && hand.is_none()),
        "--l1-flop-groups and --l1-hand require --l1-relative"
    );
    let config = config.context("--config")?;
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let counts = &game.config().abstraction;
    let abstraction = Ehs2Abstraction::load_or_build(
        Ehs2Params {
            flop_buckets: u32::from(counts.flop_buckets),
            turn_buckets: u32::from(counts.turn_buckets),
            river_buckets: u32::from(counts.river_buckets),
        },
        &[Street::Flop, Street::Turn, Street::River],
        Some(ehs2.as_deref().context("--ehs2-cache")?),
    );
    let refined = l1::Refined {
        base: &abstraction,
        refinement: l1::Refinement::NONE,
    };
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
                prior_fraction: 0.0,
                reach: l1::RelativeReach::default(),
                refinement: l1::Refinement::NONE,
                flops: flop_groups.as_ref(),
                hand: hand.unwrap_or_default(),
                runout: l1::Runout::default(),
                opponent_levels: [false; 3],
                // Rows are copied by position: the population does not move them.
                population: l1::Population::default(),
            });
    let buckets: &dyn l1::BucketSource = match &relative_source {
        Some(source) => source,
        None => &refined,
    };
    let read = |path: Option<PathBuf>, name: &str| -> Result<l1::Strategies> {
        let path = path.context(name.to_owned())?;
        let mut strategies = l1::Strategies::new(&tree, buckets);
        strategies
            .read_average(&tree, &mut std::fs::File::open(&path)?)
            .with_context(|| path.display().to_string())?;
        Ok(strategies)
    };
    let mut a = read(a_path, "--a")?;
    let b = read(b_path, "--b")?;
    let (mut decisions, mut slots) = (0_usize, 0_usize);
    for (mine, theirs) in a.leaves.iter_mut().zip(&b.leaves) {
        ensure!(
            mine.terminal == theirs.terminal && mine.offsets == theirs.offsets,
            "leaf layouts differ"
        );
        let subtree = tree.nodes[mine.terminal]
            .terminal
            .as_ref()
            .and_then(|t| t.joint())
            .context("stored leaf is not an L1 leaf")?;
        for (n, node) in subtree.nodes.iter().enumerate() {
            // A subtree's actor is 0 or 1, an index into the leaf's two active seats.
            if !node
                .actor
                .is_some_and(|local| seats.contains(&subtree.active[local]))
            {
                continue;
            }
            let end = mine.offsets.get(n + 1).copied().unwrap_or(mine.sums.len());
            let rows = mine.offsets[n]..end;
            mine.sums[rows.clone()].copy_from_slice(&theirs.sums[rows.clone()]);
            decisions += 1;
            slots += rows.len();
        }
    }
    let output = output.context("--output")?;
    a.write_average(&tree, &mut std::fs::File::create(&output)?)?;
    println!(
        "seats {seats:?}: {decisions} Postflop decisions ({slots} of {} slots) taken from B; wrote {}",
        a.slots,
        output.display()
    );
    Ok(())
}
