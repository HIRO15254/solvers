// Install in trunk/l0/values/seat_price.rs. Include the single_chip verifier
// from half-chip.patch in the parent module without per-leaf logging.
use super::*;
use crate::trunk::l0::three::ThreeProvider;
use crate::trunk::tables::{HuShowdownTable, OpponentDeal, ThreeWayTable};
use serde_json::json;

#[test]
#[ignore = "scaled training on a fixed profile, not a full solve"]
fn chip_timer() -> Result<()> {
    let path = |key| PathBuf::from(std::env::var_os(key).unwrap());
    let cfg = path("GAME_FILE");
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    let tree = Tree::build_with(
        &game,
        FlopValues {
            three_way: FlopProvider::Solve,
            ..FlopValues::CHECKDOWN
        },
    )?;
    let solve = SolveValues::build(&tree, SolveValueOptions::default())?;
    let doc = serde_json::from_reader(std::io::BufReader::new(std::fs::File::open(path(
        "REFERENCE",
    ))?))?;
    let profile = Profile::from_json(&tree, &doc)?;
    drop(doc);
    let t2 = HuShowdownTable::load_or_build(&path("EQUITY_DIR"))?;
    let t3 =
        ThreeWayTable::load_or_build_dealt(&path("EQUITY_DIR"), 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&t2, &t3);
    let model = Model::new(
        &game,
        &tables,
        super::super::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    let reach = solver_reaches(&tree, &profile, &model);
    let options = ThreeOptions {
        iterations: 125000,
        samples: 250,
        ..ThreeOptions::default()
    };
    let boards = ThreeBoards::new(&options)?;
    let solver = ThreeProvider {
        boards: &boards,
        options: &options,
    };
    let mut sets = [Vec::new(), Vec::new()];
    let classify = Instant::now();
    for &z in &solve.leaves {
        let leaf = tree.nodes[z].terminal.as_ref().unwrap();
        let chip = single_chip(&game, leaf)?.is_some();
        sets[usize::from(chip)].push(z);
    }
    let classify_seconds = classify.elapsed().as_secs_f64();
    let mut rows = Vec::new();
    let mass = |z: usize| {
        (0..tree.seats)
            .map(|p| {
                (0..169)
                    .map(|c| Classes::get().n(c) as f64 * reach[z].pi(p, c))
                    .sum::<f64>()
                    / 1326.
            })
            .product::<f64>()
    };
    for (key, list) in sets.iter_mut().enumerate() {
        list.sort_by(|&a, &b| mass(b).total_cmp(&mass(a)));
        ensure!(list.len() >= 4);
        // Two largest independent reach products, then the median and last quartile.
        for slot in [0, 1, list.len() / 2, 3 * list.len() / 4] {
            let z = list[slot];
            let leaf = tree.nodes[z].terminal.as_ref().unwrap();
            let ranges: Vec<[f64; 169]> = leaf
                .active
                .iter()
                .map(|&s| std::array::from_fn(|c| model.weights[s][c] * reach[z].pi(s, c)))
                .collect();
            let mut check = None;
            for order in [0, 1] {
                let mut seconds = [0.; 2];
                let mut complete = false;
                for mode in [order, 1 - order] {
                    let now = Instant::now();
                    if mode == 0 {
                        let sampled = solver.value(&game, leaf, z, &ranges)?;
                        seconds[mode] = now.elapsed().as_secs_f64();
                        complete = sampled.is_some();
                        let hash = blake3::hash(&postcard::to_allocvec(&sampled)?);
                        ensure!(*check.get_or_insert(hash) == hash);
                    } else {
                        let result = std::hint::black_box(single_chip(&game, leaf)?);
                        seconds[mode] = now.elapsed().as_secs_f64();
                        ensure!(result.is_some() == (key == 1));
                    }
                }
                rows.push(json!({"node":z,"slot":slot,"side":key==1,"complete":complete,"order":order,"mass":mass(z),"sample":seconds[0],"classify":seconds[1],"hash":check.unwrap().to_hex().to_string()}));
            }
            eprintln!("CHIP_TIMER_LEAF {z} {key} {slot}");
        }
    }
    let report = json!({"leaves":solve.leaves.len(),"side":sets[1].len(),"options":options,"classify":classify_seconds,"rows":rows});
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &report)?;
    Ok(())
}
