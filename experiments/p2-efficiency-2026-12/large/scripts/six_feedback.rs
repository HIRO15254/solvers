//! Read-only tap at UTG's real PF update; shadow values never enter any update.
use super::*;
use serde_json::{Value, json};

type Row = [f64; 169];
type Query = (Vec<String>, usize, usize, usize, usize);

pub(super) struct Trace {
    rows: Vec<(usize, usize)>,
    needed: Vec<bool>,
}

impl Trace {
    pub(super) fn read(tree: &Tree) -> Result<Self> {
        let queries: Vec<Query> = serde_json::from_reader(std::io::stdin().lock())?;
        let mut rows = Vec::new();
        let mut needed = vec![false; tree.nodes.len()];
        for (path, p, c, a, b) in queries {
            let mut z = 0;
            for token in path {
                let n = &tree.nodes[z];
                z = n.children[n.labels.iter().position(|l| *l == token).unwrap()];
            }
            let n = &tree.nodes[z];
            ensure!(p == 3 && n.actor == Some(p) && c < 169 && (a, b) == (2, 1));
            ensure!(
                n.labels.len() == 3
                    && n.labels[0] == "fold"
                    && n.labels[b].starts_with("call:")
                    && n.labels[a].starts_with("raise-to:")
            );
            rows.push((z, c));
            needed[z] = true;
        }
        for (z, n) in tree.nodes.iter().enumerate() {
            if needed[z] {
                for &child in &n.children {
                    needed[child] = true;
                }
            }
        }
        Ok(Self { rows, needed })
    }

    pub(super) fn shadow(
        &self,
        tree: &Tree,
        model: &Model,
        pf: &Profile,
        reach: &[Reach],
        hu: &Strategies,
        history: &[Moments],
        boards: &[Board],
        base: &[Row],
    ) -> Vec<Row> {
        let p = 3;
        let mut slab = base.to_vec();
        let output: Vec<_> = hu
            .leaves
            .par_iter()
            .enumerate()
            .filter_map(|(i, leaf)| {
                let k = leaf.terminal;
                let terminal = tree.nodes[k].terminal.as_ref().unwrap();
                if !self.needed[k] || !terminal.active.contains(&p) {
                    return None;
                }
                let (opponent, own, scale) = inputs(tree, model, &reach[k], k, p);
                if opponent.iter().all(|&x| x == 0.) {
                    return None;
                }
                let sub = terminal.joint().unwrap();
                let rows = leaf.profile(sub, false);
                let past = &history[i * tree.seats + p];
                let mut work = scratch();
                let mut x = [0.; 169];
                let mut d = [0.; 169];
                let n = boards.len() as f64;
                for board in boards {
                    work.pass(
                        &Pass {
                            tree: sub,
                            storage: leaf,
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
                    let v = class_values(&work.values, &scale);
                    let check = work.checkdown(board, terminal, p, &opponent, &scale);
                    for c in 0..169 {
                        x[c] += check[c];
                        d[c] += (v[c] - check[c]) / n;
                    }
                }
                for c in 0..169 {
                    let anchor = base[k][c];
                    if past.weight > 0. {
                        let [u, uu, r, ru] = past.sums.each_ref().map(|v| v[c] / past.weight);
                        if uu - u * u > 1e-12 * uu {
                            d[c] -= (ru - r * u) / (uu - u * u) * (x[c] / n - anchor);
                        }
                    }
                    d[c] += anchor;
                }
                Some((k, d))
            })
            .collect();
        for (k, d) in output {
            slab[k] = d;
        }
        tree.solve_values()
            .unwrap()
            .apply(tree, model, reach, p, [&mut slab]);
        backward_values(tree, pf, &model.support[p], p, &mut slab);
        slab
    }

    pub(super) fn before(
        &self,
        tree: &Tree,
        model: &Model,
        profile: &Profile,
        regrets: &Profile,
        sums: &Profile,
        reach: &[Reach],
        values: &[Row],
        other: Vec<Row>,
        check: Option<Vec<Row>>,
    ) -> Result<Vec<Value>> {
        let mut mass = vec![[0.; 169]; tree.nodes.len()];
        for (z, n) in tree.nodes.iter().enumerate() {
            if n.terminal.is_some() {
                mass[z] = std::array::from_fn(|c| reach[z].others(tree.seats, 3, c));
            }
        }
        backward_values(tree, profile, &model.support[3], 3, &mut mass);
        self.rows.iter().map(|&(z,c)| {
            let kids=&tree.nodes[z].children;
            let collect=|slab:&[Row]| std::array::from_fn::<_,3,_>(|a|slab[kids[a]][c]);
            let raw=collect(values);
            let denom=collect(&mass);
            let alt=collect(&other);
            let difference=check.as_ref().map(|test| {
                let v=collect(test);
                (0..3).map(|a|(v[a]-raw[a]).abs()/denom[a].max(1e-20)).fold(0.,f64::max)
            });
            ensure!(difference.is_none_or(|x|x<1e-8),"shadow parity z={z} c={c}: {difference:?}");
            Ok(json!({"cf":raw,"mass":denom,"node":values[z][c],"shadow":alt,"replay_error":difference,
                      "own":reach[z].pi(3,c),"p":profile.row(tree,z,c),"r":regrets.row(tree,z,c),"s":sums.row(tree,z,c)}))
        }).collect()
    }

    pub(super) fn after(
        &self,
        tree: &Tree,
        profile: &Profile,
        regrets: &Profile,
        sums: &Profile,
        t: u64,
        dcfr: &Discounts,
        mut rows: Vec<Value>,
    ) {
        for (&(z, c), row) in self.rows.iter().zip(&mut rows) {
            row["next_p"] = json!(profile.row(tree, z, c));
            row["next_r"] = json!(regrets.row(tree, z, c));
            row["next_s"] = json!(sums.row(tree, z, c));
        }
        println!(
            "{}",
            json!({"iteration":t,"discount":[dcfr.positive,dcfr.nonpositive,dcfr.average],"rows":rows})
        );
    }
}
