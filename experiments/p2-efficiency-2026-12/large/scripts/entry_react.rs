// Place under trunk/l0/values/seat_price.rs with #[cfg(test)] mod seat_price;
// in values.rs. Train the original and the proposed closing ranges on the
// same boards, including the response of both opponents to the BB change.
use super::super::three::ThreeProvider;
use super::*;
use serde_json::json;

#[test]
#[ignore = "relearn affected continuations; no full PF update"]
fn entry_react() -> Result<()> {
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = path("GAME_FILE");
    let text = std::fs::read_to_string(&cfg)?;
    let game = super::super::game_from_config(&text, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(
        &game,
        FlopValues {
            three_way: FlopProvider::Solve,
            ..FlopValues::CHECKDOWN
        },
    )?;
    let open = format!("raise-to:{}", std::env::var("OPEN_SIZE")?.parse::<u64>()?);
    let classes = Classes::get();
    let weights: Vec<_> = game
        .config()
        .ranges
        .iter()
        .map(|range| classes.weights(&range.range).weights)
        .collect();
    ensure!(weights.iter().flatten().all(|&x| x > 0.));
    let ranges = |name| -> Result<Vec<_>> {
        let doc =
            serde_json::from_reader(std::io::BufReader::new(std::fs::File::open(path(name))?))?;
        let pf = Profile::from_json(&tree, &doc)?;
        drop(doc);
        let mut rows = Vec::new();
        for (z, n) in tree.nodes.iter().enumerate() {
            let Some(t) = n.terminal.as_ref().filter(|t| {
                t.active.len() == 3
                    && t.provider == Some(FlopProvider::Solve)
                    && t.active.contains(&2)
            }) else {
                continue;
            };
            let h = tree.path(z);
            if h.len() != tree.seats || !h.last().unwrap().starts_with("call:") {
                continue;
            }
            let mut it = h.iter().filter(|x| *x != "fold");
            if it.next() != Some(&open) || !it.all(|s| s.starts_with("call:")) {
                continue;
            }
            let mut current = z;
            let mut r = [[0.; 169]; 3];
            let mut seen = vec![false; tree.seats];
            while let Some((u, a)) = tree.nodes[current].parent {
                let p = tree.nodes[u].actor.unwrap();
                ensure!(!std::mem::replace(&mut seen[p], true));
                if current == z {
                    ensure!(p == 2);
                }
                if let Some(j) = t.active.iter().position(|&s| s == p) {
                    for (c, v) in r[j].iter_mut().enumerate() {
                        *v = weights[p][c] * pf.row(&tree, u, c)[a];
                    }
                }
                current = u;
            }
            rows.push((z, r));
        }
        ensure!(rows.len() == (tree.seats - 1) * (tree.seats - 2) / 2);
        Ok(rows)
    };
    let old = ranges("REFERENCE")?;
    let new = ranges("TRIAL")?;
    let options = ThreeOptions {
        seed: std::env::var("FIT_SEED")?.parse()?,
        ..Default::default()
    };
    let boards = ThreeBoards::new(&options)?;
    let provider = ThreeProvider {
        boards: &boards,
        options: &options,
    };
    let start = Instant::now();
    let paired: Vec<_> = old
        .par_iter()
        .zip(&new)
        .map(|((z, before), (v, after))| -> Result<_> {
            ensure!(z == v);
            let z = *z;
            let t = tree.nodes[z].terminal.as_ref().unwrap();
            for (j, &s) in t.active.iter().enumerate() {
                if s != 2 {
                    ensure!(before[j] == after[j]);
                }
            }
            let solve = |rows: &[[f64; 169]; 3]| -> Result<ThreeTable> {
                let table = provider.value(&game, t, z, rows)?.context("empty ranges")?;
                ensure!(
                    table.active.len() == 3
                        && table
                            .active
                            .iter()
                            .all(|r| r.len() == 169 && r.iter().all(Option::is_some))
                );
                Ok(table)
            };
            let a = solve(before)?;
            let b = if before == after {
                None
            } else {
                Some(solve(after)?)
            };
            let matched = b.as_ref().unwrap_or(&a);
            eprintln!(
                "REACT_NODE {z} {} {:.3}",
                b.is_some(),
                start.elapsed().as_secs_f64()
            );
            Ok(json!({
                "node":z,"path":tree.path(z),"active":t.active,
                "changed":b.is_some(),"base":a.active,"new":matched.active
            }))
        })
        .collect::<Result<_>>()?;
    let report = json!({"seed":options.seed,"seconds":start.elapsed().as_secs_f64(),"rows":paired});
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &report)?;
    eprintln!(
        "REACT_DONE {} {:.3}",
        paired.len(),
        start.elapsed().as_secs_f64()
    );
    Ok(())
}
