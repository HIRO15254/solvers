use super::*;
use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};

pub fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    ensure!(args.len() == 5, "rank_live CONFIG CACHE SEED EVAL_SEED");
    let config = Path::new(&args[1]);
    let cache = Path::new(&args[2]);
    let doc = crate::prepare::prepare(&std::fs::read_to_string(config)?, config)?;
    let settings = &doc.lowered.trunk;
    ensure!(settings.bunching && settings.leaves.leaf_groups == "none");
    let RunPlan {
        tree, game, cards, ..
    } = plan_run(&doc.lowered)?;
    let tables = ProductTables::load(cache, tree.seats, true, None, &mut |_| Ok(()))?;
    let model = l0::Model::new(&game, &tables, evaluation_options(true))?;
    let params = Ehs2Params::STANDARD;
    let path =
        crate::card_abstraction::cache_path(Some(cache), params)?.context("no EHS2 cache")?;
    let strength = Ehs2Abstraction::load_or_build(
        params,
        &[nlh::Street::Flop, nlh::Street::Turn, nlh::Street::River],
        Some(&path),
    );
    let source = l1::LeafCards::new(
        &tree,
        cards.source(&strength),
        &l1::LeafCardSpec {
            flops: Vec::new(),
            low_spr_levels: cards.low_spr_levels,
        },
    )?;
    let mut o = l1::Options {
        state_phase: 2,
        action_values: true,
        l1_boards: settings.leaves.boards,
        l1_eval_boards: settings.leaves.eval_boards,
        l1_seed: args[3].parse()?,
        l1_eval_seed: args[4].parse()?,
        ..Default::default()
    };
    o.trunk.iterations = settings.stop.max_iterations;
    o.trunk.eval_every = settings.stop.check_every;
    ensure!(o.l1_seed != o.l1_eval_seed && std::env::var_os("SIX_MONITOR").is_none());
    let joints = tree
        .nodes
        .iter()
        .filter_map(|n| n.terminal.as_ref()?.joint())
        .filter(|j| j.nodes.iter().any(|n| n.actor.is_some()))
        .count();
    ensure!(joints > 0);
    eprintln!(
        "seats={} nodes={} postflop={} boards={} eval_boards={}",
        tree.seats,
        tree.nodes.len(),
        joints,
        o.l1_boards,
        o.l1_eval_boards
    );
    let result = l1::solve(&tree, &model, &source, o, |_| {})?;
    ensure!(result.iterations == o.trunk.iterations);
    Ok(())
}
