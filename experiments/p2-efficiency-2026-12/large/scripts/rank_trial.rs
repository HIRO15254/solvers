//! Compare identical hand and board draws while changing the showdown work.
use super::*;
use crate::trunk::{
    l0,
    tables::{HuShowdownTable, OpponentDeal, ThreeWayTable},
};
use std::{fs, path::PathBuf};

#[test]
#[ignore = "reads the experiment input and reference PF"]
fn rank_trial() -> Result<()> {
    let path = |name| PathBuf::from(std::env::var_os(name).unwrap());
    let cfg = path("GAME_FILE");
    let game = l0::game_from_config(&fs::read_to_string(&cfg)?, &cfg)?;
    let tree = &Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let cache = path("EQUITY_DIR");
    let two = HuShowdownTable::load_or_build(&cache)?;
    let profile = l0::Profile::from_json(
        tree,
        &serde_json::from_slice(&fs::read(path("REFERENCE"))?)?,
    )?;
    profile.validate(tree)?;
    let mut report = Vec::new();
    for joint in [false, true] {
        let deal = if joint {
            OpponentDeal::Disjoint
        } else {
            OpponentDeal::Independent
        };
        let three = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, deal)?;
        let tables = (&two, &three);
        let model = &Model::new(
            &game,
            &tables,
            l0::EvaluationOptions {
                disjoint_hands: joint,
                fold_cards: joint,
                ..Default::default()
            },
        )?;
        let reach = l0::eval::reaches(tree, &profile, model);
        let mut cases = Vec::new();
        for n in 4..=tree.seats {
            let places: Vec<_> = tree
                .nodes
                .iter()
                .enumerate()
                .filter_map(|(z, node)| {
                    let t = node.terminal.as_ref()?;
                    (t.active.len() == n
                        && t.active.iter().all(|&j| {
                            model.support[j]
                                .iter()
                                .any(|&d| reach[z].range(model, j, d) > 0.)
                        }))
                    .then_some((z, t))
                })
                .collect();
            if places.is_empty() {
                continue;
            }
            for k in 0..places.len().min(8) {
                let (z, t) = places[k * places.len() / places.len().min(8)];
                let mask = t.active.iter().fold(0u64, |m, &p| m | (1 << p));
                for &p in &t.active {
                    for c in (0..169).step_by(13) {
                        let key = sample_key(p, c, mask, 771);
                        let words: Vec<[u32; 64]> = (0..128)
                            .map(|i| {
                                let mut r = ChaCha8Rng::from_seed(key);
                                r.set_stream(i);
                                std::array::from_fn(|_| r.next_u32())
                            })
                            .collect();
                        cases.push((z, t, p, c, key, words));
                    }
                }
            }
        }
        ensure!(!cases.is_empty());
        let mut reference = Vec::new();
        let mut results = vec![0; cases.len()];
        let mut runs = Vec::new();
        for mode in [0, 0, 1, 2, 3, 3, 2, 1, 0, 3, 2, 1, 0, 0, 1, 2, 3] {
            let start = Instant::now();
            for (out, (z, t, p, c, key, words)) in results.iter_mut().zip(&cases) {
                let r = &reach[*z];
                *out = match mode {
                    0 => sample_run::<0>(t, *p, *c, model, r, *key, words),
                    1 => sample_run::<1>(t, *p, *c, model, r, *key, words),
                    2 => sample_run::<2>(t, *p, *c, model, r, *key, words),
                    _ => sample_run::<3>(t, *p, *c, model, r, *key, words),
                }?
                .to_bits();
            }
            let seconds = start.elapsed().as_secs_f64();
            if reference.is_empty() {
                reference = results.clone();
                continue;
            }
            ensure!(reference == results, "changed payoffs");
            runs.push((mode, seconds));
        }
        let mut hash = blake3::Hasher::new();
        for x in &reference {
            hash.update(&x.to_le_bytes());
        }
        let nonzero = reference
            .iter()
            .filter(|&&x| f64::from_bits(x) != 0.)
            .count();
        ensure!(nonzero > 0);
        println!("RANKS_EXACT {joint} {} {nonzero}", cases.len());
        report.push(serde_json::json!({"disjoint":joint,"cases":cases.len(),"samples":128,"nonzero":nonzero,"hash":hash.finalize().to_hex().to_string(),"runs":runs}));
    }
    serde_json::to_writer(fs::File::create_new(path("RESULT"))?, &report)?;
    Ok(())
}
