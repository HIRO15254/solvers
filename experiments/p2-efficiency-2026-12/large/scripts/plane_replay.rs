// Include only in the disposable current-engine replay, never in the distribution.
enum Plane {
    Byte(Box<[u8]>),
    Single(Box<[f32]>),
    Double(Box<[f64]>),
}
impl Plane {
    fn pack(k: usize, src: &[f64]) -> Self {
        if k == 3
            && src
                .iter()
                .all(|&x| f64::from(x as u8).to_bits() == x.to_bits())
        {
            Self::Byte(src.iter().map(|&x| x as u8).collect())
        } else if src
            .iter()
            .all(|&x| f64::from(x as f32).to_bits() == x.to_bits())
        {
            Self::Single(src.iter().map(|&x| x as f32).collect())
        } else {
            Self::Double(src.into())
        }
    }
    fn bytes(&self) -> usize {
        match self {
            Self::Byte(x) => std::mem::size_of_val(&**x),
            Self::Single(x) => std::mem::size_of_val(&**x),
            Self::Double(x) => std::mem::size_of_val(&**x),
        }
    }
}

pub(super) struct Planes {
    mask: u16,
    sides: bool,
    data: [Option<Plane>; 17],
}

#[test]
#[ignore = "requires the reference profile, input and local T3 tables"]
fn plane_replay() -> Result<()> {
    use super::{ClassProfileDocument, EvaluationOptions, Profile, eval::solver_reaches};
    use crate::trunk::tables::{HuShowdownTable, OpponentDeal, ThreeWayTable};
    use serde_json::json;
    use std::{
        fs::File,
        io::{BufRead, BufReader},
        path::PathBuf,
    };
    let path = |key| PathBuf::from(std::env::var_os(key).unwrap());
    let file = path("GAME_FILE");
    let game = super::game_from_config(&std::fs::read_to_string(&file)?, &file)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, super::FlopValues::CHECKDOWN)?;
    // Select the same work as mark_complete, retaining every difference table.
    let mut covered = vec![0u16; tree.nodes.len()];
    let mut tables_seen = 0;
    if let Some(file) = std::env::var_os("REPLAY_TABLES") {
        let mut seen = std::collections::HashSet::new();
        for line in BufReader::new(File::open(file)?).lines() {
            let row: serde_json::Value = serde_json::from_str(&line?)?;
            let z = row["node"].as_u64().unwrap() as usize;
            let terminal = tree.nodes[z].terminal.as_ref().unwrap();
            ensure!(
                seen.insert(z)
                    && terminal.active.len() == 3
                    && json!(terminal.active) == row["active"]
                    && json!(tree.path(z)) == row["path"]
            );
            tables_seen += 1;
            let table = &row["table"];
            if table.is_null() || table["excess"] == true {
                continue;
            }
            ensure!(table["excess"] == false && table["active"].as_array().unwrap().len() == 3);
            for (i, &p) in terminal.active.iter().enumerate() {
                let values = table["active"][i].as_array().unwrap();
                ensure!(values.len() == 169);
                if values.iter().all(|x| x.is_number()) {
                    covered[z] |= 1 << p;
                }
            }
        }
        ensure!(tables_seen > 0);
    }
    let profile = {
        let doc: ClassProfileDocument =
            serde_json::from_reader(BufReader::new(File::open(path("REFERENCE"))?))?;
        ensure!(tree.nodes.iter().filter(|n| n.actor.is_some()).count() == doc.nodes.len());
        Profile::from_json(&tree, &doc)?
    };
    let dir = path("EQUITY_DIR");
    ensure!(dir.join("t2-v1.bin").exists() && dir.join("t3-disjoint-v1-n4096-seed0.bin").exists());
    let hu = HuShowdownTable::load_or_build(&dir)?;
    let t3 = ThreeWayTable::load_or_build_dealt(&dir, 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&hu, &t3);
    let mut model = Model::new(
        &game,
        &tables,
        EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    let start = Instant::now();
    let reach = solver_reaches(&tree, &profile, &model);
    let seconds = start.elapsed().as_secs_f64();
    let stride: usize = std::env::var("STRIDE")?.parse()?;
    ensure!((1..=169).contains(&stride));
    let classes: Vec<_> = (0..169).step_by(stride).collect();
    let mut slots: Vec<_> = (0..169).map(|_| std::sync::OnceLock::new()).collect();
    let mut ledger = Vec::new();
    let mut digest = blake3::Hasher::new();
    for seat in 0..tree.seats {
        let mut items = Vec::new();
        for (node, n) in tree.nodes.iter().enumerate() {
            let Some(t) = &n.terminal else { continue };
            if t.active.len() != 3 || !t.active.contains(&seat) || covered[node] & (1 << seat) != 0
            {
                continue;
            }
            let mut others = t.active.iter().copied().filter(|&p| p != seat);
            let payoffs = t.hero_payoffs(seat);
            items.push(ThreeItem {
                node,
                hero: seat,
                q: reach[node].active_rho(&model, others.next().unwrap()),
                r: reach[node].active_rho(&model, others.next().unwrap()),
                terms: ThreeTerms::new(&payoffs),
                payoffs,
            });
        }
        let mut rows = vec![Vec::new(); classes.len()];
        let mut reference = Vec::new();
        let mut times = Vec::new();
        let order = if seat % 2 == 0 { "ABBA" } else { "BAAB" };
        for mode in order.chars() {
            if mode == 'B' {
                std::mem::swap(&mut slots, &mut model.planes);
            }
            let remaining = AtomicUsize::new(classes.len());
            let start = Instant::now();
            rows.par_iter_mut()
                .zip(&classes)
                .try_for_each(|(out, &c)| {
                    let result =
                        three_values_into(c, &items, &tree, &model, &reach, out, &remaining);
                    remaining.fetch_sub(1, Ordering::Relaxed);
                    result
                })?;
            times.push(start.elapsed().as_secs_f64());
            if mode == 'B' {
                std::mem::swap(&mut slots, &mut model.planes);
            }
            if reference.is_empty() {
                reference = rows.clone();
                for &(node, hero, x) in rows.iter().flatten() {
                    digest.update(&node.to_le_bytes());
                    digest.update(&hero.to_le_bytes());
                    digest.update(&x.to_le_bytes());
                }
            } else {
                for (row, before) in rows.iter().zip(&reference) {
                    ensure!(row.len() == before.len());
                    for (&(z, p, x), &(u, q, y)) in row.iter().zip(before) {
                        ensure!(
                            x.is_finite() && (z, p, x.to_bits()) == (u, q, y.to_bits()),
                            "different settlement at {z} {p}"
                        );
                    }
                }
            }
        }
        let checked = rows.iter().map(Vec::len).sum::<usize>();
        ensure!(checked > 0);
        ledger.push(json!({"seat":seat,"items":items.len(),"checked":checked,"order":order,"seconds":times}));
        eprintln!("REPLAY {seat} {} {checked} {times:?}", items.len());
    }
    let bytes = slots
        .iter()
        .filter_map(|s| s.get())
        .flat_map(|p| p.data.iter().flatten())
        .map(Plane::bytes)
        .sum::<usize>();
    ensure!(bytes > 0);
    let report = json!({"seats":tree.seats,"nodes":tree.nodes.len(),"classes":classes,"rows":ledger,"bytes":bytes,
        "tables":tables_seen,"covered":covered.iter().map(|m|m.count_ones()).sum::<u32>(),
        "threads":rayon::current_num_threads(),"blake3":digest.finalize().to_hex().as_str(),"reach_seconds":seconds});
    serde_json::to_writer_pretty(File::create_new(path("REPORT"))?, &report)?;
    Ok(())
}
