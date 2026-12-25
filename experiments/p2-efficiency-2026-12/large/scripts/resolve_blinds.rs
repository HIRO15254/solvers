// Scratch test under trunk::l1::solve. Hold every earlier decision fixed and
// vary every legal decision following folds to the SB. No tree reconstruction.
use super::*;
use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
use crate::trunk::{
    classes::Classes,
    l0::{
        self,
        solve::{regret_matching, update_row},
    },
    l1,
    tables::{HuShowdownTable, OpponentDeal, ThreeWayTable},
};
use nlh::Street;
use serde_json::{Value, json};
use std::{fs, path::PathBuf};

fn path(name: &str) -> PathBuf {
    std::env::var_os(name).unwrap().into()
}
fn profile(tree: &Tree, name: &str) -> Result<Profile> {
    let doc = serde_json::from_slice(&fs::read(path(name))?)?;
    let pf = Profile::from_json(tree, &doc)?;
    pf.validate(tree)?;
    ensure!(
        tree.nodes
            .iter()
            .enumerate()
            .all(|(z, n)| n.actor.is_none() || (0..169).all(|c| !pf.is_defaulted(z, c)))
    );
    Ok(pf)
}

struct Focus<'a> {
    tree: &'a Tree,
    model: &'a Model<'a>,
    root: usize,
    end: usize,
    opt: Options<'a>,
}

type Row = [f64; 169];
impl Focus<'_> {
    fn reach(&self, pf: &Profile) -> Vec<Reach> {
        let n = self.tree.seats * 169;
        let mut r: Vec<_> = (0..self.end)
            .map(|_| Reach {
                pi: vec![1.; n],
                mass: vec![0.; n],
                cards: None,
            })
            .collect();
        for p in 0..self.tree.seats {
            update_reach(self.tree, pf, self.model, &mut r, p);
        }
        l0::fold_cards::refresh(self.tree, self.model, &mut r);
        r
    }

    fn verify(&self, pf: &Profile) -> Result<()> {
        let r = self.reach(pf);
        let all = solver_reaches(self.tree, pf, self.model);
        for z in 0..self.end {
            ensure!(all[z].pi == r[z].pi && all[z].mass == r[z].mass);
            if let Some(t) = &self.tree.nodes[z].terminal {
                for p in [1, 2] {
                    for c in 0..169 {
                        ensure!(r[z].range(self.model, p, c) == all[z].range(self.model, p, c));
                        ensure!(
                            r[z].others(self.tree.seats, p, c)
                                == all[z].others(self.tree.seats, p, c)
                        );
                        if t.active.contains(&p) {
                            ensure!(
                                r[z].folded(self.tree.seats, &t.active, p, c)
                                    == all[z].folded(self.tree.seats, &t.active, p, c)
                            );
                        }
                    }
                }
            }
        }
        if self.tree.seats == 3 {
            let a = leaf_values(
                self.tree,
                self.model,
                &all,
                &[1, 2],
                self.opt.trunk.k4_plan(self.model, 1),
            )?;
            let b = leaf_values(
                self.tree,
                self.model,
                &r,
                &[1, 2],
                self.opt.trunk.k4_plan(self.model, 1),
            )?;
            for p in [1, 2] {
                ensure!(a.values[p][..self.end] == b.values[p][..]);
            }
        }
        println!("FOCUS_REACH_EXACT {} {}", self.root, self.end);
        Ok(())
    }

    fn rows(&self, pf: &Profile) -> Vec<Value> {
        (self.root..self.end).filter_map(|z| {
            let node=&self.tree.nodes[z];
            let p=node.actor?;
            let probabilities=pf.rows[z].chunks_exact(node.labels.len()).collect::<Vec<_>>();
            Some(json!({"path":self.tree.path(z),"actor":p,"actions":node.labels,"probabilities":probabilities}))
        }).collect()
    }

    fn mean(&self, pf: &mut Profile, sums: &[Vec<f64>]) {
        for (z, s) in sums.iter().enumerate().skip(self.root) {
            let k = self.tree.nodes[z].children.len();
            if k == 0 {
                continue;
            }
            for (a, b) in pf.rows[z].chunks_exact_mut(k).zip(s.chunks_exact(k)) {
                let total: f64 = b.iter().sum();
                if total > 0. {
                    for (x, &y) in a.iter_mut().zip(b) {
                        *x = y / total;
                    }
                } else {
                    a.fill(1. / k as f64);
                }
            }
        }
    }

    fn sum(&self, p: usize, v: &Row) -> f64 {
        (0..169)
            .map(|c| Classes::get().n(c) as f64 * self.model.weights[p][c] * v[c])
            .sum::<f64>()
            / self.model.normalizers[p]
    }

    // Each decision is evaluated under one fixed postflop continuation. The
    // two best responses use reverse action values from independent halves.
    fn score(&self, pf: &Profile, leaves: &[LeafStrategy], boards: &[Board]) -> Result<Value> {
        let reach = self.reach(pf);
        let mut scores = Vec::new();
        let tree = self.tree;
        for p in [1, 2] {
            let base = leaf_values(
                tree,
                self.model,
                &reach,
                &[p],
                self.opt.trunk.k4_plan(self.model, 1),
            )?;
            let mut ev = [base.values[p].to_vec(), base.values[p].to_vec()];
            for storage in leaves {
                let z = storage.terminal;
                let terminal = tree.nodes[z].terminal.as_ref().unwrap();
                let subtree = terminal.joint().unwrap();
                let (opponent, own, scale) = inputs(tree, self.model, &reach[z], z, p);
                if opponent.iter().all(|&x| x == 0.) {
                    continue;
                }
                let rows = storage.profile(subtree, true);
                let samples: Vec<_> = boards
                    .par_iter()
                    .map_init(scratch, |s, board| {
                        s.pass(
                            &Pass {
                                tree: subtree,
                                storage,
                                rows: &rows,
                                board,
                                hero: p,
                                opponent: &opponent,
                                own: &own,
                                scale: &scale,
                                auxiliary: false,
                                mapping: None,
                            },
                            None,
                        );
                        let v = class_values(&s.values, &scale);
                        let x = s.checkdown(board, terminal, p, &opponent, &scale);
                        (v, x)
                    })
                    .collect();
                let n = (samples.len() / 2) as f64;
                for (h, q) in ev.iter_mut().enumerate() {
                    for c in 0..169 {
                        let t2 = q[z][c];
                        let (mut md, mut mx, mut xx, mut dx) = (0., 0., 0., 0.);
                        for (v, x) in samples.iter().skip(h).step_by(2) {
                            let d = v[c] - x[c];
                            md += d / n;
                            mx += x[c];
                            xx += x[c] * x[c];
                            dx += d * x[c];
                        }
                        mx /= n;
                        xx /= n;
                        let variance = xx - mx * mx;
                        q[z][c] += md;
                        if variance > 1e-12 * xx.max(t2 * t2) {
                            q[z][c] -= (dx / n - md * mx) / variance * (mx - t2);
                        }
                    }
                }
            }
            let mut response = ev.clone();
            // Index by the optimizing half, but pay off on the other half.
            let mut held = [ev[1].clone(), ev[0].clone()];
            let mut pooled = ev[0].clone();
            for z in (self.root..self.end).rev() {
                let node = &tree.nodes[z];
                let Some(actor) = node.actor else {
                    pooled[z] = std::array::from_fn(|c| (ev[0][z][c] + ev[1][z][c]) * 0.5);
                    continue;
                };
                for c in 0..169 {
                    let children = &node.children;
                    if actor != p {
                        for row in ev
                            .iter_mut()
                            .chain(&mut response)
                            .chain(&mut held)
                            .chain([&mut pooled])
                        {
                            row[z][c] = children.iter().map(|&a| row[a][c]).sum();
                        }
                    } else {
                        pooled[z][c] = children
                            .iter()
                            .map(|&a| pooled[a][c])
                            .fold(f64::NEG_INFINITY, f64::max);
                        for h in 0..2 {
                            let best = children
                                .iter()
                                .copied()
                                .reduce(|a, b| {
                                    if response[h][b][c] > response[h][a][c] {
                                        b
                                    } else {
                                        a
                                    }
                                })
                                .unwrap();
                            ev[h][z][c] = pf
                                .row(tree, z, c)
                                .iter()
                                .zip(children)
                                .map(|(&w, &a)| w * ev[h][a][c])
                                .sum();
                            response[h][z][c] = response[h][best][c];
                            held[h][z][c] = held[h][best][c];
                        }
                    }
                }
            }
            let value = (self.sum(p, &ev[0][self.root]) + self.sum(p, &ev[1][self.root])) * 0.5;
            let gain = self.sum(p, &pooled[self.root]) - value;
            let cross = [0, 1]
                .map(|h| self.sum(p, &held[h][self.root]) - self.sum(p, &ev[1 - h][self.root]));
            ensure!(value.is_finite() && gain >= -1e-11 && cross.iter().all(|v| v.is_finite()));
            scores.push(json!({"hero":p,"value":value,"gain":gain,"held":cross}));
        }
        Ok(json!(scores))
    }
}

fn apply_control(row: &mut Row, values: LeafTraining, past: &mut Moments, n: f64) {
    let (d, m) = values;
    let Some(m) = m else {
        assert!(d.iter().all(|&x| x == 0.));
        return;
    };
    for (c, t2) in row.iter_mut().enumerate() {
        let mut delta = d[c];
        if past.weight > 0. {
            let [x, xx, y, yx] = past.sums.each_ref().map(|r| r[c] / past.weight);
            let var = xx - x * x;
            if var > 1e-12 * xx {
                delta -= (yx - y * x) / var * (m[0][c] / n - *t2);
            }
        }
        *t2 += delta;
    }
    past.weight = past.weight * REGRESSION_DECAY + n;
    for (x, y) in past.sums.iter_mut().flatten().zip(m.iter().flatten()) {
        *x = REGRESSION_DECAY * *x + y;
    }
}

#[test]
#[ignore = "requires fixed ranges, same game, HU groups, and an output directory"]
fn paired_leaf_walk() -> Result<()> {
    let number = |name| std::env::var(name).unwrap().parse::<u64>().unwrap();
    let cfg = path("GAME_FILE");
    let game = l0::game_from_config(&fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = &Tree::build_with(&game, l0::FlopValues::JOINT)?;
    let root = tree.seats - 2;
    ensure!(
        root >= 1 && tree.path(root) == vec!["fold"; root] && tree.nodes[root].actor == Some(1)
    );
    let end = tree.nodes[root + 1..]
        .iter()
        .position(|n| n.parent.unwrap().0 < root)
        .unwrap()
        + root
        + 1;
    let prefix = tree.path(root);
    let mut keep = Vec::new();
    for (z, node) in tree.nodes.iter().enumerate() {
        ensure!(tree.path(z).starts_with(&prefix) == (root..end).contains(&z));
        if !(root..end).contains(&z) {
            continue;
        }
        if let Some(t) = &node.terminal {
            ensure!(t.active.iter().all(|p| matches!(p, 1 | 2)));
            if let Some(st) = t.joint() {
                ensure!(st.active == [1, 2]);
                keep.push(z);
            }
        } else {
            ensure!(
                matches!(node.actor, Some(1 | 2))
                    && node.children.iter().all(|&j| j > z && j < end)
            );
        }
    }
    ensure!(!keep.is_empty());
    let opt = Options {
        l1_seed: number("TRAIN_SEED"),
        l1_boards: number("TRAIN_BOARDS").try_into()?,
        l1_eval_seed: number("EVAL_SEED"),
        l1_eval_boards: number("EVAL_BOARDS").try_into()?,
        ..Options::default()
    };
    let limit = number("LATE");
    ensure!(
        limit > 0 && opt.l1_boards > 0 && opt.l1_eval_boards >= 8 && opt.l1_eval_boards % 2 == 0
    );
    let cache = path("EQUITY_DIR");
    let t2 = HuShowdownTable::load_or_build(&cache)?;
    let t3 = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&t2, &t3);
    let model = &Model::new(
        &game,
        &tables,
        l0::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    ensure!(model.weights.iter().flatten().all(|&x| x == 1.));
    let focus = Focus {
        tree,
        model,
        root,
        end,
        opt,
    };
    let mut pf = profile(tree, "REFERENCE")?;
    focus.verify(&pf)?;
    let strength = Ehs2Abstraction::load_or_build(
        Ehs2Params {
            flop_buckets: 128,
            turn_buckets: 128,
            river_buckets: 128,
        },
        &[Street::Flop, Street::Turn, Street::River],
        Some(&path("STRENGTH")),
    );
    let spec = l1::CardSpec::recommended();
    let features = l1::FlopFeatures::new(&strength);
    let groups = l1::leaf_weights(tree, model, &profile(tree, "BASIS")?)
        .into_iter()
        .filter(|(z, _)| keep.contains(z))
        .map(|(z, w)| {
            Ok((
                z,
                w.map(|w| features.groups(&w, spec.leaf_flops.unwrap()))
                    .transpose()?,
            ))
        })
        .collect::<Result<Vec<_>>>()?;
    ensure!(groups.len() == keep.len());
    let source = l1::LeafCards::new(
        tree,
        spec.source(&strength),
        &l1::LeafCardSpec {
            flops: groups.iter().map(|(z, g)| (*z, g.as_ref())).collect(),
            low_spr_levels: spec.low_spr_levels,
        },
    )?;
    let mut hu = Strategies::new_for(tree, &source, Some(&keep));
    hu.leaves.retain(|l| keep.contains(&l.terminal));
    ensure!(
        hu.leaves
            .iter()
            .map(|l| l.terminal)
            .eq(keep.iter().copied())
    );
    println!(
        "FOCUS_SIZE {} {} {} {} {}",
        tree.nodes.len(),
        end - root,
        keep.len(),
        hu.slots,
        hu.slots * 16
    );
    let comparison = [
        pf.rows[root..end].to_vec(),
        profile(tree, "OTHER")?.rows[root..end].to_vec(),
    ];
    let initial = std::env::var("START")?;
    match initial.as_str() {
        "uniform" => {
            for z in root..end {
                let k = tree.nodes[z].children.len();
                if k > 0 {
                    pf.rows[z].fill(1. / k as f64);
                }
            }
        }
        "reference" => (),
        "other" => pf.rows[root..end].clone_from_slice(&comparison[1]),
        _ => anyhow::bail!("unknown initial profile"),
    }
    let mut avg = pf.clone();
    let mut regret: Vec<_> = pf.rows[..end].iter().map(|r| vec![0.; r.len()]).collect();
    let mut sums = regret.clone();
    let mut reach = focus.reach(&pf);
    let mut past = vec![
        [
            Moments {
                weight: 0.,
                sums: [[0.; 169]; 4]
            },
            Moments {
                weight: 0.,
                sums: [[0.; 169]; 4]
            }
        ];
        keep.len()
    ];
    let buffers = UpdatePool::default();
    let mut boards = Vec::new();
    let mapping = source.relative() && source.relative_reach() == l1::RelativeReach::Average;
    let start = Instant::now();
    let folder = path("OUT_DIR");
    for t in 1..=limit {
        ensure!(!folder.join("STOP").exists(), "requested stop");
        prepare_boards(&source, opt, t, &mut boards);
        l0::fold_cards::refresh(tree, model, &mut reach);
        let pf_clock = Discounts::new(t, opt.trunk)?;
        let hu_clock = Discounts::new(
            t,
            SolveOptions {
                beta: opt.l1_postflop_beta,
                ..opt.trunk
            },
        )?;
        for p in [1, 2] {
            let mut leaves = leaf_values(tree, model, &reach, &[p], opt.trunk.k4_plan(model, t))?;
            let values = &mut leaves.values[p];
            let map = mapping.then(|| {
                focus.mean(&mut avg, &sums);
                focus.reach(&avg)
            });
            let hu_values: Vec<_> = hu
                .leaves
                .par_iter_mut()
                .map(|s| {
                    train_leaf(
                        tree,
                        model,
                        s,
                        &reach,
                        map.as_deref(),
                        p,
                        &boards,
                        true,
                        true,
                        &hu_clock,
                        &buffers,
                    )
                    .unwrap()
                })
                .collect();
            for ((z, v), stats) in keep.iter().zip(hu_values).zip(&mut past) {
                apply_control(&mut values[*z], v, &mut stats[p - 1], boards.len() as f64);
            }
            for z in (root..end).rev() {
                let node = &tree.nodes[z];
                let Some(actor) = node.actor else {
                    continue;
                };
                for c in 0..169 {
                    let children = node.children.iter().map(|&a| values[a][c]);
                    let v = if actor == p {
                        children.zip(pf.row(tree, z, c)).map(|(x, &a)| x * a).sum()
                    } else {
                        children.sum()
                    };
                    values[z][c] = v;
                }
            }
            for z in root..end {
                let node = &tree.nodes[z];
                if node.actor != Some(p) {
                    continue;
                }
                let k = node.children.len();
                for c in 0..169 {
                    let row = pf.row_mut(tree, z, c);
                    let r = &mut regret[z][c * k..(c + 1) * k];
                    update_row(
                        r,
                        &mut sums[z][c * k..(c + 1) * k],
                        row,
                        node.children.iter().map(|&a| values[a][c]),
                        values[z][c],
                        reach[z].pi(p, c),
                        &pf_clock,
                    );
                    regret_matching(r, row);
                }
            }
            update_reach(tree, &pf, model, &mut reach, p);
        }
        if t.is_power_of_two() || t % 50 == 0 || t == limit {
            focus.mean(&mut avg, &sums);
            serde_json::to_writer(
                fs::File::create_new(folder.join(format!("rows-{t}.json")))?,
                &focus.rows(&avg),
            )?;
            println!("FOCUS_AT {t} {:.3}", start.elapsed().as_secs_f64());
        }
    }
    let train = start.elapsed().as_secs_f64();
    drop(boards);
    drop(buffers);
    let test = evaluation_boards(&source, &opt);
    let mut scores = Vec::new();
    for (i, name) in ["trained", "reference", "other"].into_iter().enumerate() {
        if i > 0 {
            avg.rows[root..end].clone_from_slice(&comparison[i - 1]);
        }
        avg.validate(tree)?;
        ensure!(avg.rows[..root] == pf.rows[..root] && avg.rows[end..] == pf.rows[end..]);
        let score = focus.score(&avg, &hu.leaves, &test)?;
        println!("FOCUS_SCORE {name} {score}");
        scores.push(json!({"method":name,"scores":score}));
    }
    let report = json!({"seats":tree.seats,"iteration":limit,"start":initial,"nodes":tree.nodes.len(),"focus":end-root,"keep":keep,"slots":hu.slots,"seed":opt.l1_seed,"eval_seed":opt.l1_eval_seed,"batch":opt.l1_boards,"boards":test.len(),"train":train,"wall":start.elapsed().as_secs_f64(),"scores":scores});
    serde_json::to_writer(fs::File::create_new(folder.join("result.json"))?, &report)?;
    Ok(())
}
