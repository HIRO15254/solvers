// Append to seat_price.rs in the cash test harness. A change here costs one
// row of a strategy, not one action per deal or an amount of probability.
mod row_budget {
    use super::*;

    // Incremental utility with AT MOST k edits. Missing suffix = plateau.
    // An empty curve denotes all zeros. Branch utilities already include
    // chance and the opponents, but not the player's own earlier choices.
    #[derive(Default)]
    struct Curve(Vec<f64>);

    impl Curve {
        fn value(&self, k: usize) -> f64 {
            self.0
                .get(k)
                .or_else(|| self.0.last())
                .copied()
                .unwrap_or(0.)
        }

        fn trim(&mut self) {
            while self.0.len() > 1 && self.0.last() == self.0.get(self.0.len() - 2) {
                self.0.pop();
            }
            if self.0.len() == 1 {
                self.0.clear();
            }
        }

        // Combine disjoint sets of later rows. Splitting the budget is a
        // max-plus convolution; both curves include the zero-edit option.
        fn add(&mut self, rhs: &Self, weight: f64, cap: usize, tmp: &mut Vec<f64>) {
            if rhs.0.is_empty() || weight == 0. {
                return;
            }
            if self.0.is_empty() {
                self.0
                    .extend(rhs.0.iter().take(cap + 1).map(|v| weight * v));
                return;
            }
            let end = cap.min(self.0.len() + rhs.0.len() - 2);
            tmp.clear();
            tmp.resize(end + 1, 0.);
            for (j, &value) in rhs.0.iter().take(end + 1).enumerate() {
                let gain = value * weight;
                for (out, &v) in tmp[j..].iter_mut().zip(&self.0) {
                    *out = out.max(v + gain);
                }
            }
            std::mem::swap(&mut self.0, tmp);
            self.trim();
        }

        fn decision(
            &mut self,
            q: &[f64],
            p: &[f64],
            later: &[Curve],
            cap: usize,
            tmp: &mut Vec<f64>,
        ) {
            self.0.clear();
            // Keep the current row: every action's children can be edited.
            for (&prob, branch) in p.iter().zip(later) {
                self.add(branch, prob, cap, tmp);
            }
            let old: f64 = q.iter().zip(p).map(|(v, w)| v * w).sum();
            // Edit the row: for fixed descendants a pure action is optimal,
            // so only the chosen branch needs a continuation budget.
            let last = later
                .iter()
                .map(|v| v.0.len())
                .max()
                .unwrap()
                .max(1)
                .min(cap);
            if self.0.len() <= last {
                self.0.resize(last + 1, self.value(last));
            }
            for (&payoff, branch) in q.iter().zip(later) {
                let delta = payoff - old;
                for i in 1..=last {
                    self.0[i] = self.0[i].max(delta + branch.value(i - 1));
                }
            }
            // Combining unchanged branches can require more edits than a
            // pure continuation. A cheaper plan is always still available.
            let best = self.0[last];
            for x in &mut self.0[last + 1..] {
                *x = x.max(best);
            }
            self.trim();
        }
    }

    #[test]
    fn exhaustive_linked_decisions() {
        // Two alternative root actions. One leads to two later decisions
        // after distinct opponent responses, the other to one. Compare every
        // combination of unedited and pure choices, including a zero reach.
        for root in [0., 0.25, 1.] {
            let mut tmp = Vec::new();
            let mut leaves = [Curve::default(), Curve::default()];
            let mut result = Curve::default();
            let base = [root, 0.5, 0.25, 0.75];
            let score = |p: [f64; 4]| p[0] * (2. * p[1] - p[2]) + (1. - p[0]) * (4. * p[3] - 2.);
            for (i, pay) in [[2., 0.], [-1., 0.], [2., -2.]].into_iter().enumerate() {
                let prob = base[i + 1];
                result.decision(
                    &pay,
                    &[prob, 1. - prob],
                    &[Curve::default(), Curve::default()],
                    4,
                    &mut tmp,
                );
                leaves[usize::from(i == 2)].add(&result, 1., 4, &mut tmp);
            }
            let mut brute = [0f64; 5];
            for mut code in 0..81 {
                let mut p = base;
                let mut cost = 0;
                for x in &mut p {
                    let choice = code % 3;
                    code /= 3;
                    if choice != 0 {
                        *x = f64::from(choice - 1);
                        cost += 1;
                    }
                }
                for v in &mut brute[cost..] {
                    *v = v.max(score(p) - score(base));
                }
            }
            for cap in 1..=4 {
                result.decision(&[0.75, 1.], &[root, 1. - root], &leaves, cap, &mut tmp);
                for (k, expected) in brute.iter().take(cap + 1).enumerate() {
                    assert_eq!(result.value(k), *expected);
                }
            }
        }
    }

    fn solve(tree: &Tree, base: &Profile, q: &[Vec<f64>], checks: &[Value]) -> Result<Value> {
        let counts = [0usize, 1, 2, 4, 8, 16, 32, 64, 128, 256];
        let cap = *counts.last().unwrap();
        let mut index = vec![0; tree.nodes.len()];
        let mut rows = Vec::new();
        let mut actions = tree.seats;
        for (z, node) in tree.nodes.iter().enumerate() {
            let Some(s) = node.actor else { continue };
            let mut cursor = z;
            let mut dest = s;
            while let Some((u, a)) = tree.nodes[cursor].parent {
                if tree.nodes[u].actor == Some(s) {
                    ensure!(u < z);
                    dest = index[u] + a;
                    break;
                }
                cursor = u;
            }
            index[z] = actions;
            rows.push((z, actions, dest));
            actions += node.children.len();
        }
        let mut pending: Vec<_> = (0..actions).map(|_| Curve::default()).collect();
        let mut full = vec![0.; actions];
        let mut one = vec![0.; actions];
        let mut tmp = Vec::new();
        let mut result = Curve::default();
        for c in 0..169 {
            for &(z, start, dest) in rows.iter().rev() {
                let p = base.row(tree, z, c);
                let row = &q[z][c * p.len()..(c + 1) * p.len()];
                let end = start + p.len();
                result.decision(row, p, &pending[start..end], cap, &mut tmp);
                pending[dest].add(&result, 1., cap, &mut tmp);
                let old: f64 = row.iter().zip(p).map(|(v, w)| v * w).sum();
                let best = row
                    .iter()
                    .zip(&full[start..end])
                    .map(|(v, g)| v + g)
                    .fold(f64::NEG_INFINITY, f64::max);
                full[dest] += best - old;
                let mut single = row.iter().copied().fold(f64::NEG_INFINITY, f64::max) - old;
                for (a, w) in p.iter().enumerate() {
                    single = single.max(w * one[start + a]);
                    one[start + a] = 0.;
                    full[start + a] = 0.;
                    pending[start + a].0.clear();
                }
                one[dest] = one[dest].max(single);
            }
        }
        let mut gains = Vec::new();
        for (s, entry) in checks.iter().enumerate() {
            let curve = &pending[s];
            ensure!((full[s] - entry["gain"].as_f64().unwrap()).abs() < 1e-9);
            ensure!(curve.value(0) == 0. && (one[s] - curve.value(1)).abs() < 1e-10);
            ensure!(
                curve.value(cap) <= full[s] + 1e-9
                    && curve.0.windows(2).all(|w| w[0] <= w[1] + 1e-12)
            );
            gains.push(counts.map(|k| curve.value(k)));
        }
        Ok(json!({"checks":checks,"counts":counts,"gains":gains}))
    }

    #[test]
    #[ignore = "exact row budgets from a stored cash strategy"]
    fn budgeted_response() -> Result<()> {
        let path = |s| PathBuf::from(std::env::var_os(s).unwrap());
        let cfg = path("GAME_FILE");
        let folder = path("RUN_DIR");
        let cache = path("EQUITY_DIR");
        let game = super::super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
        ensure!(game.is_chip_ev());
        let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
        let profile = read_profile(&tree, &path("REFERENCE"))?;
        let run: Value = serde_json::from_slice(&std::fs::read(folder.join("run.json"))?)?;
        let mut q = read_values(&tree, &profile, &folder, &run)?;
        let checks = {
            let tables = (
                HuShowdownTable::load_or_build(&cache)?,
                ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?,
            );
            let refs = (&tables.0, &tables.1);
            let model = Model::new(
                &game,
                &refs,
                super::super::super::EvaluationOptions {
                    fold_cards: true,
                    disjoint_hands: true,
                    ..Default::default()
                },
            )?;
            ensure!(model.support.iter().all(|v| v.len() == 169));
            recover(&tree, &model, &profile, &mut q, &run, None)?
        };
        ensure!(checks.iter().all(|r| r["absent"] == 0));
        let report = solve(&tree, &profile, &q, &checks)?;
        serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &report)?;
        Ok(())
    }
}
