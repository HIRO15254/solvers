//! Private module of the campaign's L1 solver. Nothing in this file changes the product format.
use super::*;
use serde_json::json;
use std::{
    fs::File,
    io::{BufWriter, Write},
    path::PathBuf,
};

type Writer = zstd::Encoder<'static, BufWriter<File>>;
fn output(dir: &Path, name: &str) -> Result<Writer> {
    Ok(zstd::Encoder::new(
        BufWriter::new(File::create_new(dir.join(name))?),
        1,
    )?)
}
fn finish(w: Writer) -> Result<()> {
    w.finish()?.flush()?;
    Ok(())
}

// Normalizing two cumulative profiles before subtraction would erase own reach.
fn difference(now: &Profile, early: &Profile) -> Profile {
    let mut result = now.clone();
    for (x, &y) in result
        .rows
        .iter_mut()
        .flatten()
        .zip(early.rows.iter().flatten())
    {
        assert!(*x >= y);
        *x -= y;
    }
    result
}

// Same denominators as the native action prices, including terminal fold-card factors.
fn masses(
    tree: &Tree,
    model: &Model<'_>,
    p: usize,
    reach: &[Reach],
    pf: &Profile,
    out: &mut [[f64; 169]],
) {
    for (z, n) in tree.nodes.iter().enumerate() {
        if n.terminal.is_some() {
            for (c, x) in out[z].iter_mut().enumerate() {
                *x = reach[z].others(tree.seats, p, c);
            }
        }
    }
    backward_values(tree, pf, &model.support[p], p, out);
}

#[derive(Clone, Default)]
struct Sum {
    value: f64,
    mass: f64,
    regret: f64,
}
impl Sum {
    fn price(&self) -> Option<f64> {
        (self.mass > 0.).then(|| self.value / self.mass)
    }
}
struct Track {
    z: usize,
    path: Vec<String>,
    all: Vec<Sum>,
    tail: Vec<Sum>,
}

pub(super) struct Study {
    dir: PathBuf,
    cut: u64,
    mid: u64,
    mode: String,
    tracked: Vec<Vec<Track>>,
    mass: Vec<[f64; 169]>,
    early: Option<Profile>,
    middle: Option<Profile>,
    old_hu: Vec<Vec<f64>>,
    pub(super) budget: Vec<usize>,
    pub(super) prioritize: bool,
    pub(super) align: bool,
    started: Instant,
}

impl Study {
    pub(super) fn new(tree: &Tree, hu: &Strategies, opts: Options) -> Result<Self> {
        let limit = opts.trunk.iterations;
        let window: u64 = std::env::var("SYNC_WINDOW")?.parse()?;
        let mode = std::env::var("SYNC_MODE")?;
        ensure!(matches!(mode.as_str(), "single" | "cross" | "full"));
        ensure!(window >= 2 && window <= limit && (mode != "full" || window < limit));
        let mut tracked: Vec<Vec<Track>> = (0..tree.seats).map(|_| Vec::new()).collect();
        for (z, n) in tree.nodes.iter().enumerate() {
            if let Some(p) = n.actor {
                let path = tree.path(z);
                if path.iter().filter(|a| a.starts_with("raise-to:")).count() <= 2 {
                    let all = vec![Sum::default(); 169 * n.children.len()];
                    tracked[p].push(Track {
                        z,
                        path,
                        tail: all.clone(),
                        all,
                    });
                }
            }
        }
        let dir = PathBuf::from(std::env::var_os("PROBE_DIR").unwrap());
        let variant = std::env::var("SYNC_VARIANT")?;
        ensure!(matches!(
            variant.as_str(),
            "native" | "priority" | "aligned" | "fixed" | "plain"
        ));
        Ok(Self {
            dir,
            cut: limit - window,
            mid: limit - window / 2,
            mode,
            tracked,
            mass: vec![[0.; 169]; tree.nodes.len()],
            early: None,
            middle: None,
            old_hu: Vec::new(),
            budget: vec![opts.l1_boards as usize; hu.leaves.len()],
            prioritize: variant == "priority",
            align: variant == "aligned",
            started: Instant::now(),
        })
    }

    pub(super) fn before(
        &mut self,
        t: u64,
        tree: &Tree,
        sums: &Profile,
        hu: &Strategies,
        regrets: &Profile,
        boards: usize,
    ) -> Result<()> {
        if self.mode != "single" && t == self.cut + 1 {
            self.early = Some(sums.clone());
            self.old_hu = hu.leaves.iter().map(|l| l.sums.clone()).collect();
        }
        if self.mode == "full" && t == self.mid + 1 {
            self.middle = Some(sums.clone());
        }
        // Full budget on the half with the largest positive counterfactual regret at
        // the last PF decision, half elsewhere. No terminal or action is removed.
        if self.prioritize && t > 1 {
            ensure!(boards.is_multiple_of(2));
            let mut priority = vec![0.; tree.nodes.len()];
            for (z, n) in tree.nodes.iter().enumerate() {
                if n.actor.is_none() {
                    continue;
                }
                for (a, &child) in n.children.iter().enumerate() {
                    priority[child] = regrets.rows[z]
                        .chunks_exact(n.children.len())
                        .map(|r| r[a].max(0.))
                        .sum::<f64>();
                }
            }
            let mut indices = (0..hu.leaves.len()).collect::<Vec<_>>();
            indices.sort_by(|&a, &b| {
                priority[hu.leaves[b].terminal].total_cmp(&priority[hu.leaves[a].terminal])
            });
            for (rank, i) in indices.into_iter().enumerate() {
                self.budget[i] = if rank * 2 < hu.leaves.len() {
                    boards
                } else {
                    boards / 2
                };
            }
        }
        Ok(())
    }

    pub(super) fn observe(
        &mut self,
        t: u64,
        tree: &Tree,
        model: &Model<'_>,
        p: usize,
        reach: &[Reach],
        pf: &Profile,
        v: &[[f64; 169]],
    ) {
        masses(tree, model, p, reach, pf, &mut self.mass);
        for row in &mut self.tracked[p] {
            let z = row.z;
            let children = &tree.nodes[z].children;
            for c in 0..169 {
                for (a, &child) in children.iter().enumerate() {
                    let j = c * children.len() + a;
                    let add = |x: &mut Sum| {
                        x.value += v[child][c];
                        x.mass += self.mass[child][c];
                        x.regret += v[child][c] - v[z][c];
                    };
                    add(&mut row.all[j]);
                    if t > self.cut {
                        add(&mut row.tail[j]);
                    }
                }
            }
        }
    }
    fn training(&self, tree: &Tree, regrets: &Profile) -> Result<()> {
        let mut w = output(&self.dir, "training.jsonl.zst")?;
        for (p, group) in self.tracked.iter().enumerate() {
            for r in group {
                let n = &tree.nodes[r.z];
                let k = n.children.len();
                let prices = |s: &[Sum]| {
                    s.chunks_exact(k)
                        .map(|row| row.iter().map(Sum::price).collect::<Vec<_>>())
                        .collect::<Vec<_>>()
                };
                let gains = |s: &[Sum]| {
                    s.chunks_exact(k)
                        .map(|row| row.iter().map(|x| x.regret).collect::<Vec<_>>())
                        .collect::<Vec<_>>()
                };
                serde_json::to_writer(
                    &mut w,
                    &json!({"path":r.path,"actor":p,"actions":n.labels,
                    "all_ev":prices(&r.all),"recent_ev":prices(&r.tail),"all_regret":gains(&r.all),
                    "recent_regret":gains(&r.tail),"dcfr":regrets.rows[r.z].chunks_exact(k).collect::<Vec<_>>() }),
                )?;
                writeln!(w)?;
            }
        }
        finish(w)
    }
    fn grade(
        &mut self,
        tree: &Tree,
        model: &Model<'_>,
        pf: &Profile,
        hu: &Strategies,
        boards: &[Board],
        opt: Options,
        name: &str,
    ) -> Result<()> {
        let (control, regression) = opt.evaluation_variates();
        let (eval, prices) = evaluate_with_action_values::<false>(
            tree, pf, model, hu, boards, control, regression, true,
        )?;
        let prices = prices.unwrap();
        let reach = solver_reaches(tree, pf, model);
        let mut w = output(&self.dir, &format!("{name}-{}.jsonl.zst", opt.l1_eval_seed))?;
        for (p, group) in self.tracked.iter().enumerate() {
            masses(tree, model, p, &reach, pf, &mut self.mass);
            for r in group {
                let z = r.z;
                let n = &tree.nodes[z];
                let live = (0..169)
                    .map(|c| reach[z].pi(p, c) * self.mass[z][c])
                    .collect::<Vec<_>>();
                let ev = (0..169)
                    .map(|c| {
                        let v = prices.row(tree, z, c);
                        v.iter().all(|x| x.is_finite()).then_some(v)
                    })
                    .collect::<Vec<_>>();
                serde_json::to_writer(
                    &mut w,
                    &json!({"path":r.path,"actor":p,"actions":n.labels,
                    "probabilities":pf.rows[z].chunks_exact(n.children.len()).collect::<Vec<_>>(),"ev":ev,"reach":live}),
                )?;
                writeln!(w)?;
            }
        }
        finish(w)?;
        eprintln!(
            "SYNC_SCORE {}",
            json!({"name":name,"seed":opt.l1_eval_seed,"eval":eval})
        );
        Ok(())
    }
    pub(super) fn report(
        mut self,
        tree: &Tree,
        model: &Model<'_>,
        source: &dyn BucketSource,
        opt: Options,
        sums: &Profile,
        regrets: &Profile,
        hu: &mut Strategies,
    ) -> Result<()> {
        eprintln!(
            "SYNC_TIME {}",
            json!({"seconds":self.started.elapsed().as_secs_f64(),"start":self.cut+1,"end":opt.trunk.iterations,"slots":hu.slots})
        );
        self.training(tree, regrets)?;
        let full = average_profile(tree, sums, model);
        let mut variants = vec![("all", full.clone())];
        let mut recent_sums = None;
        if let Some(early) = self.early.take() {
            let tail = difference(sums, &early);
            let recent = average_profile(tree, &tail, model);
            variants.push(("recent", recent.clone()));
            if let Some(mid) = self.middle.take() {
                let old = average_profile(tree, &early, model);
                let first = average_profile(tree, &difference(&mid, &early), model);
                let second = average_profile(tree, &difference(sums, &mid), model);
                let (adaptive, stable) = adaptive_rows(
                    tree, &full, &recent, &old, &first, &second, &early, &mid, sums,
                );
                variants.extend([("adaptive", adaptive), ("stable", stable)]);
            }
            recent_sums = Some(tail);
            for (leaf, old) in hu.leaves.iter().zip(&mut self.old_hu) {
                for (x, &v) in old.iter_mut().zip(&leaf.sums) {
                    ensure!(v >= *x);
                    *x = v - *x;
                }
            }
        }
        for (name, pf) in &variants {
            let mut file =
                BufWriter::new(File::create_new(self.dir.join(format!("pf-{name}.json")))?);
            serde_json::to_writer(&mut file, &pf.export(tree))?;
            file.flush()?;
        }
        let seeds = [opt.l1_eval_seed, opt.l1_eval_seed.checked_add(1).unwrap()];
        let blocks = seeds.map(|seed| {
            let options = Options {
                l1_eval_seed: seed,
                ..opt
            };
            (options, evaluation_boards(source, &options))
        });
        for (name, pf) in &variants {
            for (o, b) in &blocks {
                self.grade(tree, model, pf, hu, b, *o, &format!("{name}-all"))?;
            }
        }
        // Score competing PF strategies in one common independently trained continuation.
        if let Some(paths) = std::env::var_os("SYNC_COMPARE") {
            for (i, path) in std::env::split_paths(&paths).enumerate() {
                let doc = serde_json::from_reader(std::io::BufReader::new(File::open(path)?))?;
                let other = Profile::from_json(tree, &doc)?;
                for (o, b) in &blocks {
                    self.grade(tree, model, &other, hu, b, *o, &format!("control{i}-all"))?;
                }
            }
        }
        if let Some(tail) = recent_sums {
            let swap = |strategies: &mut Strategies, other: &mut Vec<Vec<f64>>| {
                for (leaf, old) in strategies.leaves.iter_mut().zip(other) {
                    std::mem::swap(&mut leaf.sums, old);
                }
            };
            swap(hu, &mut self.old_hu);
            for (name, pf) in &variants[..2] {
                for (o, b) in &blocks {
                    self.grade(tree, model, pf, hu, b, *o, &format!("{name}-recent"))?;
                }
            }
            // Three-way leaves are refreshed tables, not per-iteration HU accumulators.
            // Re-solve them separately at the recent PF ranges, then restore the native tables.
            if self.mode == "full"
                && let Some(tables) = tree.solve_values()
            {
                let saved = tables.encode_state()?;
                let refresh = tables
                    .refresh_if_due(tree, model, &tail, &[], 1, || false)?
                    .ok_or_else(|| anyhow::anyhow!("no three-way refresh"))?;
                eprintln!(
                    "SYNC_TABLE {} {}",
                    refresh.solved_leaves, refresh.fallback_leaves
                );
                for (o, b) in &blocks {
                    self.grade(tree, model, &variants[1].1, hu, b, *o, "recent-refreshed")?;
                }
                tables.set_tables(tables.decode_state(&saved)?)?;
                ensure!(tables.encode_state()? == saved);
            }
            swap(hu, &mut self.old_hu);
        }
        Ok(())
    }
}

// Select without looking at any evaluation board. Drift towards the tail is
// damped when successive movements reverse direction or a block has no visits.
fn adaptive_rows(
    tree: &Tree,
    full: &Profile,
    tail: &Profile,
    old: &Profile,
    first: &Profile,
    second: &Profile,
    early: &Profile,
    mid: &Profile,
    end: &Profile,
) -> (Profile, Profile) {
    let mut adaptive = full.clone();
    let mut stable = full.clone();
    for (z, n) in tree.nodes.iter().enumerate() {
        if n.actor.is_none() {
            continue;
        }
        for c in 0..169 {
            let mass = |p: &Profile| p.row(tree, z, c).iter().sum::<f64>();
            if mass(early) <= 0. || mass(mid) <= mass(early) || mass(end) <= mass(mid) {
                continue;
            }
            let a = old.row(tree, z, c);
            let b = first.row(tree, z, c);
            let d = second.row(tree, z, c);
            let tv = |s: &[f64], t: &[f64]| {
                s.iter().zip(t).map(|(u, v)| (u - v).abs()).sum::<f64>() * 0.5
            };
            let drift = tv(a, d);
            let path = tv(a, b) + tv(b, d);
            if path == 0. {
                continue;
            }
            let weight = drift / (drift + 0.1);
            for (out, w) in [
                (&mut adaptive, weight),
                (&mut stable, weight * (drift / path).min(1.)),
            ] {
                for (x, &y) in out.row_mut(tree, z, c).iter_mut().zip(tail.row(tree, z, c)) {
                    *x += w * (y - *x);
                }
            }
        }
    }
    (adaptive, stable)
}
