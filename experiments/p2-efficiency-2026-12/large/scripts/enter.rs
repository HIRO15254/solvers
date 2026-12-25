// In the scratch engine: trunk/l0/three/enter.rs, with enter.patch.
use super::*;
use crate::trunk::l0::{FlopValues, Profile, Tree, game_from_config};
use serde_json::{Value, json};
use std::{fs::File, io::BufReader, path::PathBuf, time::Instant};

#[derive(Deserialize)]
struct Spot {
    node: usize,
    path: Vec<String>,
    fold: Vec<f64>,
}

#[derive(Clone, Copy, Default)]
struct Entry {
    diff: [f64; 2],
    calls: f64,
    visits: u64,
}
impl Entry {
    fn prob(&self) -> f64 {
        let [a, b] = self.diff.map(|v| v.max(0.));
        if a + b == 0. { 0.5 } else { b / (a + b) }
    }
    fn observe(&mut self, p: f64, adv: f64) {
        self.calls += p;
        self.visits += 1;
        self.diff[0] -= p * adv;
        self.diff[1] += (1. - p) * adv;
    }
}

fn train_entry(
    game: &HoldemGame,
    tree: &Tree,
    pf: &Profile,
    boards: &ThreeBoards,
    opt: &ThreeOptions,
    spot: &Spot,
) -> Result<Value> {
    let z = spot.node;
    let h = &spot.path;
    ensure!(h.len() == tree.seats && tree.path(z) == *h && spot.fold.len() == 169);
    ensure!(
        h.iter().filter(|a| a.starts_with("raise-to:")).count() == 1
            && h.iter().filter(|a| a.starts_with("call:")).count() == 2
    );
    let terminal = tree.nodes[z].terminal.as_ref().context("not a terminal")?;
    ensure!(terminal.active.len() == 3);
    let bb = terminal
        .active
        .iter()
        .position(|&p| p == 2)
        .context("no BB")?;
    let mut ranges = [[0.; 169]; 3];
    let mut old = [0.; 169];
    let mut cur = z;
    let mut used = vec![false; tree.seats];
    while let Some((u, a)) = tree.nodes[cur].parent {
        let node = &tree.nodes[u];
        let p = node.actor.unwrap();
        ensure!(!std::mem::replace(&mut used[p], true));
        if let Some(j) = terminal.active.iter().position(|&s| s == p) {
            if p == 2 {
                ensure!(cur == z && node.labels[a].starts_with("call:"));
                let f = node
                    .labels
                    .iter()
                    .position(|l| l == "fold")
                    .context("missing fold")?;
                for (c, r) in ranges[j].iter_mut().enumerate() {
                    let row = pf.row(tree, u, c);
                    old[c] = row[a];
                    *r = row[f] + row[a];
                }
            } else {
                for (c, r) in ranges[j].iter_mut().enumerate() {
                    *r = pf.row(tree, u, c)[a];
                }
            }
        }
        cur = u;
    }
    let mut draws = Vec::new();
    for range in &ranges {
        let mut cumulative = Vec::with_capacity(NUM_COMBOS);
        let mut total = 0.;
        for combo in &boards.combos {
            total += range[combo.class];
            cumulative.push(total);
        }
        ensure!(total > 0.);
        draws.push(RangeDraw::new(cumulative));
    }
    let subtree = ThreeTree::build(game, terminal)?;
    let mut engine = Engine {
        game,
        terminal,
        boards,
        options: opt,
        draws: draws.try_into().ok().unwrap(),
        infos: Infos::new(subtree.info_rows),
        payoffs: vec![None; subtree.payoff_slots],
        tree: subtree,
    };
    let seed = opt.seed ^ (z as u64).wrapping_mul(0x9e3779b97f4a7c15);
    let mut rng = ChaCha8Rng::seed_from_u64(seed);
    let mut entry = [Entry::default(); 169];
    let mut counts = [0usize; 3];
    let mut snapshots = Vec::new();
    let start = Instant::now();
    for t in 0..opt.iterations {
        let deal = engine
            .deal(&mut rng, t % opt.flops, None)?
            .context("empty deal")?;
        let hero = t % 3;
        let c = deal.classes[bb];
        let p = entry[c].prob();
        let play = rng.r#gen::<f64>() < p;
        if play {
            counts[hero] += 1;
        }
        if hero == bb || play {
            // BB learns the value of entering even on a sampled fold. The
            // shared postflop buckets must not learn from these extra deals.
            let v = engine.train(0, &deal, hero, &mut rng, play)?;
            if hero == bb {
                entry[c].observe(p, v - spot.fold[c]);
            }
        }
        if [opt.iterations / 4, opt.iterations / 2, opt.iterations].contains(&(t + 1)) {
            let call: Vec<_> = entry
                .iter()
                .enumerate()
                .map(|(c, e)| {
                    if e.visits > 0 {
                        ranges[bb][c] * (e.calls / e.visits as f64)
                    } else {
                        old[c]
                    }
                })
                .collect();
            snapshots.push(json!({"t":t+1,"call":call,"seconds":start.elapsed().as_secs_f64()}));
        }
    }
    ensure!(entry.iter().map(|e| e.visits).sum::<u64>() as usize == (opt.iterations + 2 - bb) / 3);
    engine.infos.freeze(&engine.tree.nodes, opt.buckets);
    let (root, mut steps) = engine.shared_steps();
    steps.begin_seat(2);
    let mut rng = ChaCha8Rng::seed_from_u64(seed ^ 0x616363657373);
    let mut values = Vec::new();
    for c in 0..169 {
        let mut sums = [0.; 2];
        for _ in 0..opt.samples {
            let d = engine
                .deal(&mut rng, 0, Some((bb, c)))?
                .context("no holdout")?;
            ensure!(d.classes[bb] == c);
            let v = engine.shared_value(&steps, &root, &d, 2)?;
            sums[0] += v;
            sums[1] += v * v;
        }
        values.push(moments(sums[0], sums[1], opt.samples));
    }
    let visits: Vec<_> = entry.iter().map(|e| e.visits).collect();
    eprintln!(
        "ENTER_NODE {z} {:?} {:.2}",
        counts,
        start.elapsed().as_secs_f64()
    );
    Ok(
        json!({"node":z,"path":h,"snapshots":snapshots,"visits":visits,"counts":counts,"values":values,"seconds":start.elapsed().as_secs_f64()}),
    )
}

#[test]
fn entry_regrets_with_unplayed_calls() {
    let mut x = Entry::default();
    x.observe(x.prob(), -2.);
    assert_eq!(x.prob(), 0.);
    x.observe(x.prob(), 4.);
    assert_eq!(x.prob(), 0.75);
    assert_eq!(x.calls, 0.5);
}

#[test]
#[ignore = "conditional participation training against two fixed entry ranges"]
fn enter_fit() -> Result<()> {
    let file = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = file("GAME_FILE");
    let game = game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let input = serde_json::from_reader(BufReader::new(File::open(file("REFERENCE"))?))?;
    let pf = Profile::from_json(&tree, &input)?;
    drop(input);
    let spots: Vec<Spot> = serde_json::from_reader(File::open(file("ENTRY_FILE"))?)?;
    let mut nodes: Vec<_> = spots.iter().map(|r| r.node).collect();
    nodes.sort_unstable();
    nodes.dedup();
    ensure!(spots.len() == nodes.len() && nodes.len() == (tree.seats - 1) * (tree.seats - 2) / 2);
    let opt = ThreeOptions {
        seed: std::env::var("FIT_SEED")?.parse()?,
        dealt_flops: true,
        ..Default::default()
    };
    let boards = ThreeBoards::new(&opt)?;
    let start = Instant::now();
    let rows: Vec<_> = spots
        .par_iter()
        .map(|r| train_entry(&game, &tree, &pf, &boards, &opt, r))
        .collect::<Result<_>>()?;
    let result = json!({"options":opt,"seconds":start.elapsed().as_secs_f64(),"rows":rows});
    serde_json::to_writer(File::create_new(file("REPORT"))?, &result)?;
    Ok(())
}
