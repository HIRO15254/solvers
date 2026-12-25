//! Probe for the isolated depth190 copy, attached before any HU update for the acting seat.
use super::*;
use serde_json::json;
use std::io::{BufReader, Read};

pub(super) struct Bridge {
    cut: u64,
    final_pf: Profile,
    final_reach: Vec<Reach>,
    final_hu: Vec<Vec<f64>>,
    boards: [Vec<Board>; 2],
    rfi: Vec<Option<usize>>,
}

impl Bridge {
    pub(super) fn new(
        tree: &Tree,
        model: &Model<'_>,
        hu: &Strategies,
        source: &dyn BucketSource,
        opt: Options,
    ) -> Result<Self> {
        let dir = std::path::PathBuf::from(std::env::var("ID_REFERENCE")?);
        let window: u64 = std::env::var("SYNC_WINDOW")?.parse()?;
        let cut = opt.trunk.iterations - window;
        ensure!(
            cut >= 16
                && opt.training_variates() == (true, true)
                && opt.evaluation_variates() == (true, true)
        );
        let doc = serde_json::from_reader(BufReader::new(std::fs::File::open(
            dir.join("pf-all.json"),
        )?))?;
        let final_pf = Profile::from_json(tree, &doc)?;
        let final_reach = solver_reaches(tree, &final_pf, model);
        let mut input = BufReader::new(zstd::Decoder::new(std::fs::File::open(
            dir.join("hu-all.bin.zst"),
        )?)?);
        let mut fingerprint = tree.game_fingerprint;
        input.read_exact(&mut fingerprint)?;
        ensure!(fingerprint == tree.game_fingerprint);
        let mut next = || -> Result<u64> {
            let mut bytes = [0; 8];
            input.read_exact(&mut bytes)?;
            Ok(u64::from_le_bytes(bytes))
        };
        ensure!(next()? as usize == hu.leaves.len());
        let mut final_hu = Vec::new();
        for leaf in &hu.leaves {
            for x in [
                leaf.terminal,
                leaf.variant,
                leaf.offsets.len(),
                leaf.sums.len(),
            ]
            .into_iter()
            .chain(leaf.offsets.iter().copied())
            {
                ensure!(next()? as usize == x);
            }
            let mut sums = Vec::with_capacity(leaf.sums.len());
            for _ in 0..leaf.sums.len() {
                sums.push(f64::from_bits(next()?));
            }
            final_hu.push(sums);
        }
        ensure!(input.read(&mut [0])? == 0);
        let boards = [0, 1].map(|n| {
            evaluation_boards(
                source,
                &Options {
                    l1_eval_seed: opt.l1_eval_seed + n,
                    ..opt
                },
            )
        });
        let mut rfi = vec![None; tree.seats];
        let mut z = 0;
        for _ in 0..tree.seats - 2 {
            let node = &tree.nodes[z];
            ensure!(
                node.labels.len() == 2
                    && node.labels[0] == "fold"
                    && node.labels[1].starts_with("raise-to:")
            );
            rfi[node.actor.unwrap()] = Some(z);
            z = node.children[0];
        }
        Ok(Self {
            cut,
            final_pf,
            final_reach,
            final_hu,
            boards,
            rfi,
        })
    }

    pub(super) fn observe(
        &mut self,
        t: u64,
        p: usize,
        tree: &Tree,
        model: &Model<'_>,
        opt: Options,
        pf: &Profile,
        reach: &[Reach],
        hu: &mut Strategies,
        train: &[Board],
        past: &[Moments],
        dcfr: &Discounts,
        pool: &UpdatePool,
    ) -> Result<()> {
        let Some(z) = self.rfi[p] else { return Ok(()) };
        if t <= self.cut {
            return Ok(());
        }
        let open = tree.nodes[z].children[1];
        for avg_pf in [false, true] {
            let (policy, reach) = if avg_pf {
                (&self.final_pf, self.final_reach.as_slice())
            } else {
                (pf, reach)
            };
            let base = leaf_values(tree, model, reach, &[p], opt.trunk.k4_plan(model, t))?;
            let mut mass = vec![[0.; 169]; tree.nodes.len()];
            for (k, n) in tree.nodes.iter().enumerate() {
                if n.terminal.is_some() {
                    for (c, x) in mass[k].iter_mut().enumerate() {
                        *x = reach[k].others(tree.seats, p, c);
                    }
                }
            }
            backward_values(tree, policy, &model.support[p], p, &mut mass);
            let mut record = json!({"actor":p,"t":t,"pf":avg_pf,"mass":mass[open].as_slice()});
            for avg_hu in [false, true] {
                if avg_pf && avg_hu && t != self.cut + 1 {
                    continue;
                }
                let swap = |hu: &mut Strategies, other: &mut Vec<Vec<f64>>| {
                    for (leaf, sums) in hu.leaves.iter_mut().zip(other) {
                        std::mem::swap(&mut leaf.regrets, sums);
                    }
                };
                // Both regret and sum profiles use the same row normalizer. No discount or update runs here.
                if avg_hu {
                    swap(hu, &mut self.final_hu);
                }
                for (name, boards) in [
                    ("train", train),
                    ("a", &self.boards[0]),
                    ("b", &self.boards[1]),
                ] {
                    if name == "train" && (avg_pf || avg_hu) {
                        continue;
                    }
                    let mut v = base.values[p].clone();
                    let mut fitted = (name == "train").then(|| v.clone());
                    let leaves: Vec<_> = hu
                        .leaves
                        .par_iter_mut()
                        .enumerate()
                        .filter_map(|(i, leaf)| {
                            let (v, m) = train_leaf(
                                tree,
                                model,
                                leaf,
                                reach,
                                None,
                                p,
                                boards,
                                None,
                                true,
                                name == "train",
                                false,
                                false,
                                dcfr,
                                pool,
                            )?;
                            Some((i, leaf.terminal, v, m))
                        })
                        .collect();
                    for (i, k, delta, moments) in leaves {
                        for (c, d) in delta.into_iter().enumerate() {
                            let exact = v[k][c];
                            v[k][c] += d;
                            if let Some(f) = &mut fitted {
                                let history = &past[i * tree.seats + p];
                                let mut correction = d;
                                if let Some(m) = &moments
                                    && history.weight > 0.
                                {
                                    let [x, xx, y, xy] =
                                        history.sums.each_ref().map(|row| row[c] / history.weight);
                                    let variance = xx - x * x;
                                    if variance > 1e-12 * xx {
                                        correction -= (xy - y * x) / variance
                                            * (m[0][c] / boards.len() as f64 - exact);
                                    }
                                }
                                f[k][c] = exact + correction;
                            }
                        }
                    }
                    let settle = |values: &mut [[f64; 169]]| {
                        if let Some(table) = tree.solve_values() {
                            table.apply(tree, model, reach, p, [values]);
                        }
                        backward_values(tree, policy, &model.support[p], p, values);
                        json!(values[open].as_slice())
                    };
                    record[format!("{name}{}", if avg_hu { "1" } else { "0" })] = settle(&mut v);
                    if let Some(mut f) = fitted {
                        record["fitted"] = settle(&mut f);
                    }
                }
                if avg_hu {
                    swap(hu, &mut self.final_hu);
                }
            }
            eprintln!("ID_BRIDGE {record}");
        }
        Ok(())
    }
}
