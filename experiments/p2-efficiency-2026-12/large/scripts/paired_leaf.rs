// Include as a test module under trunk::l1::solve in a scratch copy.
// Retrain one HU continuation, never update the supplied preflop profile.
use super::*;
use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
use crate::trunk::{
    l0, l1,
    tables::{HuShowdownTable, OpponentDeal, ThreeWayTable},
};
use anyhow::Context;
use nlh::Street;
use serde_json::json;
use std::{fs, path::PathBuf};

fn profile(tree: &Tree, file: &Path) -> Result<Profile> {
    let doc = serde_json::from_slice(&fs::read(file)?)?;
    Profile::from_json(tree, &doc)
}

fn seat_swap(
    subtree: &l1::Subtree,
    leaf: &LeafStrategy,
    a: &mut [f64],
    b: &mut [f64],
    seat: usize,
) {
    let n = a.len();
    assert_eq!(n, b.len());
    for (i, node) in subtree.nodes.iter().enumerate() {
        if node.actor.map(|s| subtree.active[s]) == Some(seat) {
            let block = leaf.offsets[i]..leaf.offsets.get(i + 1).copied().unwrap_or(n);
            a[block.clone()].swap_with_slice(&mut b[block]);
        }
    }
}

fn all_checks(subtree: &l1::Subtree, leaf: &LeafStrategy, rows: &mut [f64]) -> Result<()> {
    let mut i = 0;
    while subtree.nodes[i].actor.is_some() {
        let node = &subtree.nodes[i];
        let a = node
            .labels
            .iter()
            .position(|s| s == "check")
            .context("check missing")?;
        let end = leaf.offsets.get(i + 1).copied().unwrap_or(rows.len());
        for row in rows[leaf.offsets[i]..end].chunks_exact_mut(node.labels.len()) {
            row.fill(0.0);
            row[a] = 1.0;
        }
        i = node.children[a];
    }
    ensure!(subtree.nodes[i].payoffs.len() == 3);
    Ok(())
}

#[test]
#[ignore = "needs game, profile, first-pass grouping, EHS2 and showdown cache"]
fn paired_leaf_walk() -> Result<()> {
    let path = |name| PathBuf::from(std::env::var_os(name).unwrap());
    let number = |name| std::env::var(name).unwrap().parse::<u64>().unwrap();
    let cfg = path("GAME_FILE");
    let game = l0::game_from_config(&fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let line = "fold/".repeat(tree.seats - 2) + &std::env::var("TAIL")?;
    let z = l1::leaf_of_line(&tree, &line)?;
    let terminal = tree.nodes[z].terminal.as_ref().unwrap();
    let subtree = terminal.joint().unwrap();
    ensure!(subtree.active == [1, 2]);
    let cache = path("EQUITY_DIR");
    let t2 = HuShowdownTable::load_or_build(&cache)?;
    let t3 = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&t2, &t3);
    let model = Model::new(
        &game,
        &tables,
        l0::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    let strength = Ehs2Abstraction::load_or_build(
        Ehs2Params {
            flop_buckets: 128,
            turn_buckets: 128,
            river_buckets: 128,
        },
        &[Street::Flop, Street::Turn, Street::River],
        Some(&path("STRENGTH")),
    );
    let spec = l1::CardSpec::recommended();
    let groups = {
        let basis = profile(&tree, &path("BASIS"))?;
        let (_, Some(w)) = l1::leaf_weights(&tree, &model, &basis)
            .into_iter()
            .find(|(t, _)| *t == z)
            .context("missing leaf")?
        else {
            anyhow::bail!("no range")
        };
        l1::FlopFeatures::new(&strength).groups(&w, spec.leaf_flops.unwrap())?
    };
    let source = l1::LeafCards::new(
        &tree,
        spec.source(&strength),
        &l1::LeafCardSpec {
            flops: vec![(z, Some(&groups))],
            low_spr_levels: spec.low_spr_levels,
        },
    )?;
    let fixed = profile(&tree, &path("REFERENCE"))?;
    let early = number("EARLY");
    let late = number("LATE");
    let options = Options {
        trunk: SolveOptions {
            iterations: late,
            ..Options::default().trunk
        },
        l1_seed: number("TRAIN_SEED"),
        l1_boards: number("TRAIN_BOARDS").try_into()?,
        l1_eval_seed: number("EVAL_SEED"),
        l1_eval_boards: number("EVAL_BOARDS").try_into()?,
        ..Options::default()
    };
    ensure!(early > 0 && early < late && options.l1_eval_boards >= 2);
    let mut young = Vec::new();
    let start = Instant::now();
    let result = solve_postflop_fixed(
        &tree,
        &model,
        &source,
        &fixed,
        options,
        Some(&[z]),
        None,
        |t, current| {
            if t == early {
                let leaf = current.leaves.iter().find(|a| a.terminal == z).unwrap();
                young.extend_from_slice(&leaf.profile(subtree, true));
            }
            if t == 1 || t == early || t == late || t.is_multiple_of(50) {
                println!("LEAF_AT {t} {:.3}s", start.elapsed().as_secs_f64());
            }
            Ok(())
        },
    )?;
    let train_time = start.elapsed().as_secs_f64();
    let leaf = result.leaves.iter().find(|a| a.terminal == z).unwrap();
    let mut mature = leaf.profile(subtree, true);
    ensure!(young.len() == mature.len() && !young.is_empty());
    let boards = evaluation_boards(&source, &options);
    let reach = solver_reaches(&tree, &fixed, &model);
    let score = |rows: &[f64]| -> Vec<[f64; 3]> {
        boards
            .par_iter()
            .map_init(scratch, |s, board| {
                let f = folded_expectations(&tree, &model, &reach[z], leaf, rows, board, s);
                [f.mass, f.payoffs[1], f.payoffs[2]]
            })
            .collect()
    };
    let yy = score(&young);
    let mm = score(&mature);
    seat_swap(subtree, leaf, &mut young, &mut mature, 1);
    let my = score(&young);
    let ym = score(&mature);
    all_checks(subtree, leaf, &mut young)?;
    let check = score(&young);
    for (i, &[mass, sb, bb]) in check.iter().enumerate() {
        ensure!(
            mass > 0. && ((sb + bb) / mass + 1.).abs() < 1e-8,
            "expected one-chip checkdown rake"
        );
        for outcome in [&yy, &mm, &my, &ym] {
            let [m, a, b] = outcome[i];
            ensure!(
                (m / mass - 1.).abs() < 1e-8 && (-4.0000001..=-0.9999999).contains(&((a + b) / m))
            );
        }
    }
    let report = json!({"line":line, "seats":tree.seats, "early":early, "late":late,
        "slots":young.len(), "nodes":subtree.nodes.len(), "train_seed":options.l1_seed,
        "batch":options.l1_boards,"eval_seed":options.l1_eval_seed,"train_time":train_time,
        "wall":start.elapsed().as_secs_f64(),"yy":yy,"mm":mm,"my":my,"ym":ym,"check":check});
    serde_json::to_writer(fs::File::create_new(path("REPORT"))?, &report)?;
    Ok(())
}
