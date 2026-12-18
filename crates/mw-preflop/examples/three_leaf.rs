//! Solve one three-player flop leaf from a saved class profile.
use anyhow::{Context, Result, bail, ensure};
use mw_preflop::trunk::{
    l0::{
        self, EvaluationOptions, Model, Profile, Tree,
        three::{ThreeBoards, ThreeOptions, solve_leaf},
    },
    tables::{HuShowdownTable, ThreeWayTable},
};
use std::{path::PathBuf, time::Instant};

fn main() -> Result<()> {
    let mut config = None;
    let mut profile = None;
    let mut leaf = None;
    let mut output = None;
    let mut tables_dir = PathBuf::from(".cache/p2-trunk");
    let mut t3_samples = 4096;
    let mut t3_seed = 0;
    let mut model_options = EvaluationOptions::default();
    let mut options = ThreeOptions::default();
    let mut threads = None;
    let mut flops_from = None;
    let mut flops = None;
    let mut list = None;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--help" {
            println!(
                "three_leaf --config TOML --profile JSON (--leaf PATH | --list N (print the N three-player flop leaves reached most)) [--output FILE] [--tables-dir PATH] [--t3-samples N] [--t3-seed N] [--k4-samples N] [--model-seed N] [--threads N] [--l1-leaf3-d-iterations N] [--l1-leaf3-d-samples N] [--l1-leaf3-d-flops N] [--l1-leaf3-d-buckets N] [--l1-leaf3-d-seed N] [--l1-leaf3-d-own N (deals per sweep of each class's own response; the table mixes its value with the shared strategy's by the class's share of the range)] [--l1-leaf3-d-dealt-flops true|false (flops as often as the ranges leave them free)] [--responses N (deals per sweep of each class's own response; adds table.response.classes)] [--exploit N (deals per sweep of each seat's bucket-level response; adds table.response.exploit)] [--flops-from JSON (a self3 input; uses its \"flops\")] [--flops AhKd2c,... (these flops)]\nBetting uses the [tree] script (use flop_players == 3 to select these leaves)."
            );
            return Ok(());
        }
        let value = args
            .next()
            .with_context(|| format!("missing value for {arg}"))?;
        match arg.as_str() {
            "--config" => config = Some(PathBuf::from(value)),
            "--profile" => profile = Some(PathBuf::from(value)),
            "--leaf" => leaf = Some(value),
            "--output" => output = Some(PathBuf::from(value)),
            "--tables-dir" => tables_dir = value.into(),
            "--t3-samples" => t3_samples = value.parse()?,
            "--t3-seed" => t3_seed = value.parse()?,
            "--k4-samples" => model_options.k4_samples = value.parse()?,
            "--model-seed" => model_options.seed = value.parse()?,
            "--threads" => threads = Some(value.parse::<usize>()?),
            "--l1-leaf3-d-iterations" => options.iterations = value.parse()?,
            "--l1-leaf3-d-samples" => options.samples = value.parse()?,
            "--l1-leaf3-d-flops" => options.flops = value.parse()?,
            "--l1-leaf3-d-buckets" => options.buckets = value.parse()?,
            "--l1-leaf3-d-seed" => options.seed = value.parse()?,
            "--l1-leaf3-d-own" => options.own = value.parse()?,
            "--l1-leaf3-d-dealt-flops" => options.dealt_flops = value.parse()?,
            "--responses" => options.responses = value.parse()?,
            "--exploit" => options.exploit = value.parse()?,
            "--flops-from" => flops_from = Some(PathBuf::from(value)),
            "--flops" => flops = Some(value),
            "--list" => list = Some(value.parse::<usize>()?),
            _ => bail!("unknown argument {arg}"),
        }
    }
    ensure!(threads != Some(0), "threads must be positive");
    let config = config.context("--config is required")?;
    let profile = profile.context("--profile is required")?;
    let game = l0::game_from_config(&std::fs::read_to_string(&config)?, &config)?;
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let t2 = HuShowdownTable::load_or_build(&tables_dir)?;
    let t3 = ThreeWayTable::load_or_build(&tables_dir, t3_samples, t3_seed)?;
    let tables = (&t2, &t3);
    let model = Model::new(&game, &tables, model_options)?;
    let document: l0::ClassProfileDocument = serde_json::from_slice(&std::fs::read(profile)?)?;
    let profile = Profile::from_json(&tree, &document)?;
    let reach = l0::reaches(&tree, &profile, &model);
    if let Some(count) = list {
        // A leaf's reach: the product of every seat's share of hands that take the line
        // (card removal between the seats is ignored).
        let mut leaves: Vec<(f64, usize)> = tree
            .nodes
            .iter()
            .enumerate()
            .filter(|(_, node)| {
                node.terminal
                    .as_ref()
                    .is_some_and(|t| t.provider.is_some() && t.active.len() == 3)
            })
            .map(|(z, _)| {
                let share = model
                    .weights()
                    .iter()
                    .enumerate()
                    .map(|(seat, weights)| {
                        let taken: f64 = weights
                            .iter()
                            .enumerate()
                            .map(|(c, weight)| weight * reach[z].pi(seat, c))
                            .sum();
                        taken / weights.iter().sum::<f64>()
                    })
                    .product();
                (share, z)
            })
            .collect();
        leaves.sort_by(|a, b| b.0.total_cmp(&a.0));
        let total: f64 = leaves.iter().map(|leaf| leaf.0).sum();
        println!(
            "{} three-player flop leaves; total reach {total:.6}",
            leaves.len()
        );
        for (rank, (share, z)) in leaves.iter().take(count).enumerate() {
            let active = &tree.nodes[*z].terminal.as_ref().unwrap().active;
            println!(
                "{}\t{share:.6}\t{}\t{active:?}",
                rank + 1,
                tree.path(*z).join("/")
            );
        }
        return Ok(());
    }
    let leaf = leaf.context("--leaf is required")?;
    let z = (0..tree.nodes.len())
        .find(|&z| tree.path(z).join("/") == leaf)
        .with_context(|| format!("leaf path not found: {leaf}"))?;
    let terminal = tree.nodes[z]
        .terminal
        .as_ref()
        .context("path is not a terminal")?;
    ensure!(
        terminal.provider.is_some() && terminal.active.len() == 3,
        "path must be a three-player flop leaf"
    );
    let trunk = l0::three::trunk_values(&tree, &model, &reach, z)?;
    let ranges: [[f64; 169]; 3] = std::array::from_fn(|i| {
        let seat = terminal.active[i];
        std::array::from_fn(|c| model.weights()[seat][c] * reach[z].pi(seat, c))
    });
    ensure!(
        ranges.iter().all(|range| range.iter().sum::<f64>() > 1e-12),
        "leaf has an empty active range"
    );
    let mut builder = rayon::ThreadPoolBuilder::new();
    if let Some(threads) = threads {
        builder = builder.num_threads(threads);
    }
    let pool = builder.build()?;
    let started = Instant::now();
    let parse_flop = |s: &str| -> Result<[nlh::Card; 3]> {
        ensure!(s.len() == 6 && s.is_ascii(), "invalid flop {s}");
        Ok([s[0..2].parse()?, s[2..4].parse()?, s[4..6].parse()?])
    };
    ensure!(
        flops.is_none() || flops_from.is_none(),
        "--flops and --flops-from exclude each other"
    );
    let table = pool.install(|| -> Result<_> {
        let boards = match (&flops, &flops_from) {
            (Some(list), _) => {
                let flops = list
                    .split(',')
                    .map(parse_flop)
                    .collect::<Result<Vec<_>>>()?;
                ThreeBoards::with_flops(flops, options.buckets)?
            }
            (None, Some(path)) => {
                let input: serde_json::Value = serde_json::from_slice(&std::fs::read(path)?)?;
                let flops = input["flops"]
                    .as_array()
                    .context("flops-from file has no flops array")?
                    .iter()
                    .map(|f| parse_flop(f.as_str().context("flop must be a string")?))
                    .collect::<Result<Vec<_>>>()?;
                ThreeBoards::with_flops(flops, options.buckets)?
            }
            (None, None) => ThreeBoards::new(&options)?,
        };
        let seed = options.seed ^ (z as u64).wrapping_mul(0x9e3779b97f4a7c15);
        solve_leaf(&game, terminal, &ranges, &boards, &options, seed)?
            .ok_or_else(|| anyhow::anyhow!("the ranges leave no compatible deal"))
    })?;
    let reached: Vec<Vec<f64>> = terminal
        .active
        .iter()
        .map(|&seat| (0..169).map(|c| reach[z].pi(seat, c)).collect())
        .collect();
    // Chips every seat has put in before the flop.
    let pot: u64 = terminal
        .state
        .seats
        .iter()
        .map(|seat| seat.total_committed().raw())
        .sum();
    let result = serde_json::json!({"path": leaf, "active": terminal.active, "pot": pot, "infosets": table.infosets, "seconds": started.elapsed().as_secs_f64(), "options": options, "ranges": ranges.iter().map(|range| range.to_vec()).collect::<Vec<_>>(), "reach": reached, "table": table, "trunk": trunk});
    let json = serde_json::to_vec_pretty(&result)?;
    if let Some(path) = output {
        std::fs::write(path, json)?;
    } else {
        use std::io::Write;
        let mut stdout = std::io::stdout().lock();
        stdout.write_all(&json)?;
        writeln!(stdout)?;
    }
    Ok(())
}
