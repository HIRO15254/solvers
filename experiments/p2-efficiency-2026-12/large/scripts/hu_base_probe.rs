//! Use as trunk/l0/values/seat_price.rs in an isolated test build with hu-base.patch.
use super::*;
use crate::trunk::tables::{BoardRankTable, HuShowdownTable, OpponentDeal, ThreeWayTable};
use serde_json::json;

#[test]
#[ignore = "compare raw two-way training leaves for a fixed profile"]
fn hu_base_probe() -> Result<()> {
    use super::super::leaves::{K4Plan, TEST_WIDTH, leaf_values};
    let path = |key| PathBuf::from(std::env::var_os(key).unwrap());
    let cfg = path("GAME_FILE");
    let cache = path("EQUITY_DIR");
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let source = std::io::BufReader::new(std::fs::File::open(path("REFERENCE"))?);
    let doc: crate::trunk::l0::ClassProfileDocument = serde_json::from_reader(source)?;
    let profile = Profile::from_json(&tree, &doc)?;
    drop(doc);
    let table = HuShowdownTable::load_or_build(&cache)?;
    let tri = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
    let ranks = BoardRankTable::load_or_build(&cache, &table)?;
    let tables = (&table, &tri, Some(&ranks));
    let model = Model::new(
        &game,
        &tables,
        super::super::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            board_cards: true,
            ..Default::default()
        },
    )?;
    ensure!(model.support.iter().all(|v| v.len() == 169));
    let reach = solver_reaches(&tree, &profile, &model);
    let mut rows = Vec::new();
    let order = std::env::var("ORDER")?;
    ensure!(order.contains('A') && order.contains('C'));
    let seats = std::env::var("SEATS").map_or_else(
        |_| (0..tree.seats).collect::<Vec<_>>(),
        |s| s.split(',').map(|n| n.parse::<usize>().unwrap()).collect(),
    );
    for &seat in &seats {
        let mut reference = None;
        for mode in order.chars() {
            let width = match mode {
                'A' => 1,
                'B' => 4,
                'C' => 8,
                'D' => 16,
                _ => anyhow::bail!("bad width"),
            };
            TEST_WIDTH.store(width, Ordering::Relaxed);
            let eval = leaf_values(
                &tree,
                &model,
                &reach,
                &[seat],
                K4Plan {
                    samples: 2,
                    min_samples: None,
                    seed: 12861,
                },
            )?;
            ensure!(eval.t3 == 0.0 && eval.k4 == 0.0);
            let mut hash = blake3::Hasher::new();
            for x in eval.values[seat].iter().flatten() {
                ensure!(x.is_finite());
                hash.update(&x.to_le_bytes());
            }
            let h = hash.finalize();
            ensure!(
                *reference.get_or_insert(h) == h,
                "different terminal value at seat {seat} width {width}"
            );
            rows.push(
                json!({"seat":seat,"width":width,"t2":eval.t2,"hash":h.to_hex().to_string()}),
            );
        }
        eprintln!("BASE_TIMED {seat}");
    }
    TEST_WIDTH.store(0, Ordering::Relaxed);
    let report =
        json!({"values":tree.nodes.len()*seats.len()*169,"nodes":tree.nodes.len(),"rows":rows});
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &report)?;
    Ok(())
}
