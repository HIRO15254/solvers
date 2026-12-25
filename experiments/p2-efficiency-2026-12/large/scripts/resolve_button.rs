// Preserve the full PF tree. After folds to the button train all remaining
// PF, joint HU, and three-way values, including the option to fold to SB.
use super::*;
use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
use crate::trunk::l0::leaves::leaf_values;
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
                for p in [0, 1, 2] {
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
                &[0, 1, 2],
                self.opt.trunk.k4_plan(self.model, 1),
            )?;
            let b = leaf_values(
                self.tree,
                self.model,
                &r,
                &[0, 1, 2],
                self.opt.trunk.k4_plan(self.model, 1),
            )?;
            for p in [0, 1, 2] {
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
        for p in [0, 1, 2] {
            let mut base = leaf_values(
                tree,
                self.model,
                &reach,
                &[p],
                self.opt.trunk.k4_plan(self.model, 1),
            )?;
            tree.solve_values()
                .unwrap()
                .apply(tree, self.model, &reach, p, [&mut base.values[p]]);
            let mut ev = [base.values[p].to_vec(), base.values[p].to_vec()];
            for storage in leaves {
                let z = storage.terminal;
                let terminal = tree.nodes[z].terminal.as_ref().unwrap();
                let subtree = terminal.joint().unwrap();
                if !subtree.active.contains(&p) {
                    continue;
                }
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
    let text = fs::read_to_string(&cfg)?;
    let game = l0::game_from_config(&text, &cfg)?;
    ensure!(game.is_chip_ev());
    let config: toml::Value = toml::from_str(&text)?;
    let values: crate::input::Values = config["solver"]["values"].clone().try_into()?;
    let leaves: crate::input::Leaves = config["solver"]
        .get("leaves")
        .cloned()
        .map(toml::Value::try_into)
        .transpose()?
        .unwrap_or_default();
    ensure!(
        values.two_way == l0::FlopProvider::Joint && values.three_way == l0::FlopProvider::Solve
    );
    let tree =
        &Tree::build_with_options(&game, values.flop(), values.solve_options(leaves.buckets))?;
    ensure!(tree.seats >= 3);
    let root = tree.seats - 3;
    ensure!(tree.path(root) == vec!["fold"; root] && tree.nodes[root].actor == Some(0));
    let end = tree.nodes[root + 1..]
        .iter()
        .position(|n| n.parent.unwrap().0 < root)
        .map_or(tree.nodes.len(), |z| z + root + 1);
    let solve = tree.solve_values().unwrap();
    let three = solve.leaves().iter().take_while(|&&z| z < end).count();
    ensure!(three > 0);
    let prefix = tree.path(root);
    let mut keep = Vec::new();
    for (z, node) in tree.nodes.iter().enumerate() {
        ensure!(tree.path(z).starts_with(&prefix) == (root..end).contains(&z));
        if !(root..end).contains(&z) {
            continue;
        }
        if let Some(t) = &node.terminal {
            ensure!(t.active.iter().all(|&p| p < 3));
            if let Some(st) = t.joint() {
                ensure!(st.active.iter().all(|&p| p < 3));
                keep.push(z);
            }
        } else {
            ensure!(
                matches!(node.actor, Some(0..=2))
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
    let layout = Strategies::layout(tree, &source)?;
    let count: usize = layout.leaf_slots[..keep.len()].iter().sum();
    let mut local = layout;
    local.leaf_slots.truncate(keep.len());
    local.leaf_update_slots.truncate(keep.len());
    let size = json!({"slots":count,"hu":keep.len(),"three":three,"focus":end-root,"seats":tree.seats,"nodes":tree.nodes.len(),"history":root,"strategy_bytes":16*count,"worker_bytes":8*local.training_buffer_slots(rayon::current_num_threads(),opt.l1_boards as usize),"settings":values.solve_options(leaves.buckets)});
    println!("BUTTON_PLAN {size}");
    serde_json::to_writer(
        fs::File::create_new(path("OUT_DIR").join("plan.json"))?,
        &size,
    )?;
    if std::env::var_os("PREFLIGHT").is_some() {
        return Ok(());
    }
    ensure!(count <= number("MAX_SLOTS") as usize);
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
    ensure!(hu.slots == count);
    let mut past = vec![
        Moments {
            weight: 0.,
            sums: [[0.; 169]; 4]
        };
        keep.len() * 3
    ];
    let mut covered = Vec::new();
    let mut refresh = Vec::new();
    let buffers = UpdatePool::default();
    let mut boards = Vec::new();
    let mapping = source.relative() && source.relative_reach() == l1::RelativeReach::Average;
    let start = Instant::now();
    let folder = path("OUT_DIR");
    for t in 1..=limit {
        ensure!(!folder.join("STOP").exists(), "requested stop");
        if (t == 1 || t.is_multiple_of(solve.options().every))
            && solve.options().until.is_none_or(|v| t <= v)
        {
            let fresh = if t == 1 {
                None
            } else {
                focus.mean(&mut avg, &sums);
                Some(focus.reach(&avg))
            };
            let event = solve
                .refresh_ranges(
                    tree,
                    model,
                    None,
                    fresh.as_deref().unwrap_or(&reach),
                    t,
                    || false,
                )?
                .unwrap();
            ensure!(!event.interrupted && event.solved_leaves + event.fallback_leaves == three);
            solve.mark_complete(tree, &mut covered);
            println!(
                "BUTTON_REFRESH {t} {} {} {:.3}",
                event.solved_leaves, event.fallback_leaves, event.seconds
            );
            refresh.push(event);
        }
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
        for p in [0, 1, 2] {
            let mut leaves = training_leaves(
                tree,
                model,
                &reach,
                &[p],
                opt.trunk.k4_plan(model, t),
                &covered,
            )?;
            let values = &mut leaves.values[p];
            solve.apply(tree, model, &reach, p, [values]);
            let map = mapping.then(|| {
                focus.mean(&mut avg, &sums);
                focus.reach(&avg)
            });
            let hu_values: Vec<_> = hu
                .leaves
                .par_iter_mut()
                .enumerate()
                .filter_map(|(i, s)| {
                    let v = train_leaf(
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
                    )?;
                    Some((i, v))
                })
                .collect();
            for (i, v) in hu_values {
                apply_control(
                    &mut values[keep[i]],
                    v,
                    &mut past[i * 3 + p],
                    boards.len() as f64,
                );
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
    if std::env::var_os("ORACLE").is_some() {
        ensure!(root == 0 && initial == "uniform");
        let mut check = opt;
        check.trunk.iterations = limit;
        check.trunk.eval_every = 0;
        check.trunk.target_nash_conv = None;
        let ordinary = super::solve(tree, model, &source, check, |_| {})?;
        ensure!(ordinary.iterations == limit && ordinary.average.rows == avg.rows);
        for (a, b) in ordinary.postflop.leaves.iter().zip(&hu.leaves) {
            ensure!(a.terminal == b.terminal && a.regrets == b.regrets && a.sums == b.sums);
        }
        println!("BUTTON_FULL_EXACT");
    }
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
    let report = json!({"seats":tree.seats,"iteration":limit,"start":initial,"nodes":tree.nodes.len(),"focus":end-root,"keep":keep,"slots":hu.slots,"seed":opt.l1_seed,"eval_seed":opt.l1_eval_seed,"batch":opt.l1_boards,"boards":test.len(),"train":train,"wall":start.elapsed().as_secs_f64(),"scores":scores,"refresh":refresh});
    serde_json::to_writer(fs::File::create_new(folder.join("result.json"))?, &report)?;
    Ok(())
}
