// Append to l0/tests.rs in two separate benchmark builds. The class weights,
// including exact zeros in partial ranges, come from the solver fixtures.
#[test]
#[ignore = "compare fold factors between separate builds"]
fn fold_factor_replay() {
    use super::eval::solver_reaches;
    use super::fold_cards::refresh;
    let tables = Disjoint(Synthetic);
    for partial in [false, true] {
        for game in [game(&fold_cards_config(partial)), prizes_three(partial)] {
            let tree = Tree::build_with(&game, FlopValues::CHECKDOWN).unwrap();
            let model = Model::new(&game, &tables, DISJOINT_HANDS).unwrap();
            let mut profile = random_profile(&tree, 18468);
            for pure in [false, true] {
                if pure {
                    for (z, node) in tree.nodes.iter().enumerate() {
                        if node.actor.is_none() {
                            continue;
                        }
                        for c in 0..169 {
                            let row = profile.row_mut(&tree, z, c);
                            row.fill(0.0);
                            row[(17 * c + z) % row.len()] = 1.0;
                        }
                    }
                }
                let mut reach = solver_reaches(&tree, &profile, &model);
                let mut digest = blake3::Hasher::new();
                let start = std::time::Instant::now();
                for _ in 0..5 {
                    refresh(&tree, &model, &mut reach);
                }
                let seconds = start.elapsed().as_secs_f64();
                for (node, r) in tree.nodes.iter().zip(&reach) {
                    assert_eq!(node.terminal.is_some(), r.cards.is_some());
                    if let Some(f) = &r.cards {
                        for v in f
                            .folded
                            .iter()
                            .chain(&f.range)
                            .chain(f.fit.iter().flatten())
                            .chain(f.others.iter().flatten())
                            .chain(&f.board)
                        {
                            assert!(v.is_finite());
                            digest.update(&v.to_le_bytes());
                        }
                    }
                }
                println!(
                    "REPLAY_FACTORS {}",
                    serde_json::json!({
                        "hash":digest.finalize().to_hex().to_string(), "seconds":seconds,
                        "partial":partial, "cash":game.is_chip_ev(), "pure":pure, "nodes":tree.nodes.len(),
                    })
                );
            }
        }
    }
}
