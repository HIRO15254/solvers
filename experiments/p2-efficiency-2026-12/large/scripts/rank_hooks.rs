// Compiled alongside the compact kernel in the isolated study build only.
use super::{ActionValues, Evaluation, Options};
use crate::trunk::{
    classes::Classes,
    l0::{Model, Profile, Reach, Tree},
    scratch::Reused,
};
use anyhow::{Context, Result, ensure};
use std::io::Write;

struct Site {
    seats: [usize; 2],  // caller, aggressor
    leaves: [usize; 2], // fold, call
    payoff: [[f64; 3]; 2],
    last: Option<Box<[Four; N]>>,
    matrix: Matrix,
    shared: Option<Arc<Matrix>>,
    support: bool,
    folders: Vec<usize>,
}

pub(super) struct Plan {
    rows: Vec<Entry>,
    sites: Vec<Site>,
    scale: f64,
    walks: Option<Walks>,
    corrections: Option<Corrections>,
    mass_only: bool,
    training: bool,
}

impl Plan {
    pub(super) fn new(tree: &Tree, model: &Model<'_>) -> Result<Self> {
        Self::build(
            tree,
            model,
            &std::env::var("ORDERED_JUDGE").unwrap_or_else(|_| "rank".into()),
            false,
        )
    }

    pub(super) fn training(tree: &Tree, model: &Model<'_>) -> Result<Self> {
        Self::build(tree, model, &std::env::var("RANK_TRAIN")?, true)
    }

    fn build(tree: &Tree, model: &Model<'_>, mode: &str, training: bool) -> Result<Self> {
        ensure!(matches!(
            mode,
            "1" | "rank" | "ordered" | "fresh" | "ordered4" | "mass" | "delta1" | "delta8"
        ));
        let interval = match mode {
            "delta1" => Some(1),
            "delta8" => Some(8),
            _ => None,
        };
        ensure!(
            interval.is_none() || training,
            "never evaluate with stale corrections"
        );
        ensure!(model.game().is_chip_ev() && model.evaluation_options().board_cards);
        ensure!((3..=6).contains(&tree.seats) && model.weights.iter().flatten().all(|&w| w == 1.));
        let mut sites = Vec::new();
        for (z, n) in tree.nodes.iter().enumerate() {
            let Some(caller) = n.actor else { continue };
            if n.labels.len() != 2 || n.labels[0] != "fold" || !n.labels[1].starts_with("call:") {
                continue;
            }
            let [f, a] = [n.children[0], n.children[1]];
            let (Some(fold), Some(call)) = (&tree.nodes[f].terminal, &tree.nodes[a].terminal)
            else {
                continue;
            };
            if fold.active.len() != 1 || call.active.len() != 2 || call.provider.is_some() {
                continue;
            }
            let path = tree.path(z);
            let Some(last) = path.iter().rev().find(|l| l.starts_with("raise-to:")) else {
                continue;
            };
            if !last.ends_with(":all-in") {
                continue;
            }
            let seats = [caller, fold.active[0]];
            ensure!(seats.iter().all(|p| call.active.contains(p)));
            let payoff = seats.map(|p| call.hero_payoffs(p).try_into().unwrap());
            let mut folders = Vec::new();
            let mut at = z;
            while let Some((parent, action)) = tree.nodes[at].parent {
                if tree.nodes[parent].labels[action] == "fold" {
                    folders.push(tree.nodes[parent].actor.unwrap());
                }
                at = parent;
            }
            folders.reverse();
            ensure!(folders.len() == tree.seats - 2);
            sites.push(Site {
                seats,
                leaves: [f, a],
                payoff,
                last: None,
                matrix: Vec::new(),
                shared: None,
                support: false,
                folders,
            });
        }
        ensure!(!sites.is_empty(), "no closing jam in the test tree");
        if mode == "mass" {
            return Ok(Self {
                rows: Vec::new(),
                sites,
                scale: 1.,
                walks: None,
                corrections: None,
                mass_only: true,
                training,
            });
        }
        let tables = model.tables();
        let mut data = Vec::with_capacity(N * (N + 1) / 2 * 28);
        for c in 0..N {
            for d in c..N {
                let k = f64::from(Classes::get().k(c, d));
                let [win, tie, _] = tables.t2(c, d)?;
                data.extend([win / k, tie / k]);
                let g = tables.board_ranks(c, d)?.context("rank table missing")?;
                for o in 0..2 {
                    for r in 0..13 {
                        let left = 4 - [c / 13, c % 13, d / 13, d % 13]
                            .into_iter()
                            .filter(|&x| x == r)
                            .count();
                        data.push(if left == 0 {
                            0.
                        } else {
                            -48. * 47. / (46. * 43.) * g[12 - r][o] / (k * left as f64)
                        });
                    }
                }
            }
        }
        let rows = prepare(&mut data.into_iter());
        // Each absent seat has reach 1. Restore the trunk's measure of
        // 1225 possible hands per opponent, not the conditional 1128.
        let scale = 1225f64.powi(tree.seats as i32 - 2);
        let corrections = interval.map(|k| Corrections::new(sites.len(), k));
        let walks = (corrections.is_some() || matches!(mode, "ordered" | "fresh" | "ordered4"))
            .then(|| Walks {
                kernel: Ordered::new(&rows),
                saved: Vec::new(),
                used: 0,
                step: 0,
                stride: if mode == "ordered4" { 4 } else { 1 },
                share: mode != "fresh",
                counts: [0; 3],
            });
        Ok(Self {
            rows,
            sites,
            scale,
            walks,
            corrections,
            mass_only: false,
            training,
        })
    }

    pub(super) fn apply(
        &mut self,
        tree: &Tree,
        reach: &mut [Reach],
        p: usize,
        values: &mut [[f64; N]],
    ) -> Result<()> {
        let classes = Classes::get();
        if p == 0
            && let Some(walks) = &mut self.walks
        {
            walks.begin();
            if walks.step <= 4 || (walks.step - 1).is_multiple_of(walks.stride) {
                for s in &mut self.sites {
                    s.shared = None;
                }
            }
        }
        for (index, site) in self.sites.iter_mut().enumerate() {
            let Some(i) = site.seats.iter().position(|&q| q == p) else {
                continue;
            };
            let q = site.seats[1 - i];
            let [f, a] = site.leaves;
            if self.mass_only {
                native_mass(tree, reach, site, p, q, values)?;
                continue;
            }
            if let Some(corrections) = &mut self.corrections {
                // Use current native conditional prices on every step. Cache
                // only the high-minus-low adjustment, not the old action EV.
                native_mass(tree, reach, site, p, q, values)?;
                let walks = self.walks.as_mut().unwrap();
                let refresh = corrections.refresh(walks.step);
                let last = &mut corrections.snapshots[index][i];
                let sample = || Residual {
                    ratio: site
                        .leaves
                        .map(|z| std::array::from_fn(|c| reach[z].others(tree.seats, p, c))),
                    delta: values[a],
                };
                if !refresh {
                    let mut v = sample();
                    if last.as_ref().unwrap().transfer(&mut v, site.payoff[i]) {
                        let fold_pay = tree.nodes[f].terminal.as_ref().unwrap().payoffs[0][p];
                        for c in 0..N {
                            if i == 0 {
                                ensure!(v.ratio[0][c] == v.ratio[1][c]);
                            }
                            values[f][c] = fold_pay * v.ratio[0][c];
                            values[a][c] = v.delta[c] * v.ratio[1][c];
                            for (j, z) in site.leaves.into_iter().enumerate() {
                                set_mass(&mut reach[z], tree.seats, p, c, v.ratio[j][c])?;
                            }
                        }
                        walks.counts[2] += 1;
                        continue;
                    }
                    corrections.unsupported += 1;
                }
                if let Some(stored) = last {
                    **stored = sample();
                } else {
                    *last = Some(Box::new(sample()));
                }
                corrections.refreshed += 1;
            }
            let mut w = [[1.; 4]; N];
            for (j, &seat) in site.folders.iter().enumerate() {
                for (c, row) in w.iter_mut().enumerate() {
                    row[j] = reach[a].pi(seat, c);
                }
            }
            // Alternating CFR may have updated a folder between the two turns.
            // Only the background distribution is cached, never q's strategy.
            if let Some(walks) = &mut self.walks {
                walks.apply(&self.rows, site, &w, tree.seats - 2);
            } else if site.last.as_deref() != Some(&w) {
                site.matrix.resize(self.rows.len(), [0.; 3]);
                update(&self.rows, &w, &mut site.matrix);
                *site.last.get_or_insert_with(|| Box::new(w)).as_mut() = w;
            }
            let [win, tie, loss] = site.payoff[i];
            let mut mass = [[0.; N]; 2];
            values[a].fill(0.);
            let matrix = site.shared.as_deref().unwrap_or(&site.matrix);
            for (entry, &[chance, u, v]) in self.rows.iter().zip(matrix) {
                if chance == 0. {
                    continue;
                }
                let l = 1. - u - v;
                ensure!(
                    chance > 0. && u >= -1e-12 && v >= -1e-12 && l >= -1e-12,
                    "invalid live pair {} {}: {chance} {u} {v} {l}",
                    entry.a,
                    entry.b
                );
                let mut add = |c: usize, d: usize, won: f64, lost: f64| {
                    let k = f64::from(classes.k(c, d)) * chance * self.scale;
                    let call = k * reach[a].pi(q, d);
                    mass[0][c] += k * reach[f].pi(q, d);
                    mass[1][c] += call;
                    values[a][c] += call * (won * win + v * tie + lost * loss);
                };
                add(entry.a, entry.b, u, l);
                if entry.a != entry.b {
                    add(entry.b, entry.a, l, u);
                }
            }
            if let Some(corrections) = &mut self.corrections {
                corrections.snapshots[index][i]
                    .as_mut()
                    .unwrap()
                    .calibrate(&mass, &values[a]);
            }
            let fold_pay = tree.nodes[f].terminal.as_ref().unwrap().payoffs[0][p];
            for c in 0..N {
                if i == 0 {
                    ensure!(mass[0][c] == mass[1][c], "caller CF mass mismatch");
                }
                values[f][c] = mass[0][c] * fold_pay;
                for (j, z) in site.leaves.into_iter().enumerate() {
                    set_mass(&mut reach[z], tree.seats, p, c, mass[j][c])?;
                }
            }
        }
        Ok(())
    }

    // On the frozen evaluation profile the two contractions must agree
    // on joint probability, and pay exactly what the cash game awards.
    pub(super) fn audit(
        &self,
        tree: &Tree,
        reach: &[Reach],
        slabs: &[Reused<Vec<[f64; N]>>],
    ) -> Result<()> {
        for s in &self.sites {
            for z in s.leaves {
                let term = tree.nodes[z].terminal.as_ref().unwrap();
                let net = |pay: &Vec<f64>| pay[s.seats[0]] + pay[s.seats[1]];
                let award = net(&term.payoffs[0]);
                ensure!(term.payoffs.iter().all(|r| (net(r) - award).abs() < 1e-10));
                let mut sums = [0.; 2];
                let mut value = 0.;
                for (i, p) in s.seats.into_iter().enumerate() {
                    for c in 0..N {
                        let w = Classes::get().n(c) as f64 * reach[z].pi(p, c);
                        sums[i] += w * reach[z].others(tree.seats, p, c);
                        value += w * slabs[p][z][c];
                    }
                }
                let tol = 1e-9 * sums[0].max(1.);
                // Native T2 uses f32 board tilt coefficients, unlike the
                // trial's f64 contraction. Compare value in bb, not raw counts.
                let value_tol = if self.mass_only {
                    2e-5 * sums[0].max(1.)
                } else {
                    tol
                };
                ensure!(
                    (sums[0] - sums[1]).abs() <= tol
                        && (value - award * sums[0]).abs() <= value_tol,
                    "two-sided ledger mismatch at {z}: {sums:?} {value} {award}"
                );
            }
        }
        Ok(())
    }
}

impl Drop for Plan {
    fn drop(&mut self) {
        if let Some(c) = &self.corrections {
            eprintln!("CORRECTIONS {} {}", c.refreshed, c.unsupported);
        }
        if self.training
            && let Some(w) = &self.walks
        {
            eprintln!(
                "WALKS {} {} {} {}",
                w.step, w.counts[0], w.counts[1], w.counts[2]
            );
        }
    }
}

pub(super) fn record(
    tree: &Tree,
    profile: &Profile,
    av: &ActionValues,
    e: &Evaluation,
    options: &Options,
    t: u64,
    seconds: f64,
    judge: &str,
) -> Result<()> {
    use serde_json::json;
    let nodes = tree.nodes.iter().enumerate().filter_map(|(id,n)| {
        let seat = n.actor?;
        Some(json!({"id":id,"seat":seat,"path":tree.path(id),"actions":n.labels,"strategy":profile.rows[id],"ev":av.0[id]}))
    }).collect::<Vec<_>>();
    let label = std::env::var("RANK_TRAIN").unwrap_or_else(|_| "native".into());
    let arm = if label == "1" { "rank" } else { label.as_str() };
    let judge = if judge == "rank" {
        std::env::var("ORDERED_JUDGE").unwrap_or_else(|_| "rank".into())
    } else {
        judge.to_owned()
    };
    let game = std::env::var("RANK_GAME")?;
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(
        &mut out,
        &json!({"game":game,"arm":arm,"judge":judge,"seed":options.l1_seed,"eval_seed":options.l1_eval_seed,"t":t,"seconds":seconds,"evaluation_seconds":e.seconds,"nash":e.nash_conv,"held":e.held_nash_conv,"nodes":nodes}),
    )?;
    writeln!(out)?;
    out.flush()?;
    Ok(())
}
