//! Reprice UTG responses from the saved f32 action EVs and u16 profile alone.
//! The original opponents and all postflop values remain fixed. Validate against
//! an unrounded checkpoint before interpreting the result as a diagnostic.
use anyhow::{Result, ensure};
use mw_preflop::{
    mwsol::MwSolReader,
    trunk::{
        l0::{self, EvaluationOptions, Model, Profile, Tree},
        tables::{HuShowdownTable, OpponentDeal, ThreeWayTable},
    },
};
use std::{collections::HashMap, path::PathBuf};

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args_os().skip(1).map(PathBuf::from).collect();
    let [dir, cache] = args.as_slice() else {
        anyhow::bail!("RUN CACHE")
    };
    let cfg = dir.join("run.toml");
    let game = l0::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    // Only the path and card-removal weights are needed. All continuation
    // values including HU and 3-way betting come from the original artifact.
    let tree = Tree::build_with(&game, l0::FlopValues::CHECKDOWN)?;
    let p = 3;
    ensure!(tree.seats == 6 && tree.nodes[0].actor == Some(p) && tree.nodes.len() == 5719);
    let t2 = HuShowdownTable::load_or_build(cache)?;
    let t3 = ThreeWayTable::load_or_build_dealt(cache, 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&t2, &t3);
    let model = Model::new(
        &game,
        &tables,
        EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    let mut reader = MwSolReader::open(&dir.join("solution.mwsol"))?;
    let mut profile = Profile::missing(&tree);
    let index: HashMap<_, _> = tree
        .nodes
        .iter()
        .enumerate()
        .map(|(z, n)| (n.history, z))
        .collect();
    let mut ev = vec![Vec::new(); tree.nodes.len()];
    let mut at = 0;
    while at < reader.strategy_count() {
        let page = reader.read_strategy_page(at, 169 * 24)?;
        profile.apply_blocks(&tree, &page.strategies)?;
        for block in &page.strategies {
            if usize::from(block.key.actor) != p {
                continue;
            }
            let z = index[&mw_preflop::HistoryKey(block.key.history)];
            ensure!(
                block.actions == tree.nodes[z].labels
                    && block.action_ev.len() == block.actions.len()
            );
            ensure!(ev[z].len() == block.key.bucket_path[0] as usize * block.actions.len());
            ev[z].extend(block.action_ev.iter().copied().map(f64::from));
        }
        at += page.strategies.len();
    }
    let reach = l0::reaches(&tree, &profile, &model);
    let mut depth = vec![0; tree.nodes.len()];
    let mut folds = depth.clone();
    for (z, n) in tree.nodes.iter().enumerate().skip(1) {
        let (parent, a) = n.parent.unwrap();
        depth[z] = depth[parent] + 1;
        folds[z] = folds[parent] + usize::from(tree.nodes[parent].labels[a] == "fold");
    }
    let mut result = Vec::new();
    // Each alternative carries only the change in unnormalized value, not a
    // new estimate of unchanged branches. Mass must be propagated separately.
    for c in 0..169 {
        let mut mass = vec![[0.; 4]; tree.nodes.len()];
        let mut delta = vec![[0.; 4]; tree.nodes.len()];
        for (z, n) in tree.nodes.iter().enumerate().skip(1).rev() {
            if n.terminal.is_some() {
                mass[z].fill(reach[z].others(tree.seats, p, c));
            } else if n.actor == Some(p) {
                let policy = profile.row(&tree, z, c);
                let price = |a: usize| ev[z][c * policy.len() + a];
                let mut old = 0.;
                let mut best = f64::NEG_INFINITY;
                for (a, &k) in n.children.iter().enumerate() {
                    let original = price(a) * mass[k][0];
                    old += policy[a] * original;
                    for m in 0..3 {
                        mass[z][m] += policy[a] * mass[k][m];
                        delta[z][m] += policy[a] * delta[k][m];
                    }
                    if original + delta[k][3] > best {
                        best = original + delta[k][3];
                        mass[z][3] = mass[k][3];
                    }
                }
                delta[z][3] = best - old;
                if depth[z] == 6 {
                    ensure!(n.labels[0] == "fold");
                    let k = n.children[0];
                    for m in (if folds[z] == 4 { 1 } else { 2 })..=2 {
                        mass[z][m] = mass[k][0];
                        delta[z][m] = price(0) * mass[k][0] - old;
                    }
                }
            } else {
                for &k in &n.children {
                    for m in 0..4 {
                        mass[z][m] += mass[k][m];
                        delta[z][m] += delta[k][m];
                    }
                }
            }
        }
        let o = tree.nodes[0].children[1];
        let v = ev[0][2 * c + 1] * mass[o][0];
        ensure!(mass[o].iter().all(|&x| x > 0.));
        result.push(std::array::from_fn::<_, 4, _>(|m| {
            (v + delta[o][m]) / mass[o][m]
        }));
    }
    println!("{}", serde_json::to_string(&result)?);
    Ok(())
}
