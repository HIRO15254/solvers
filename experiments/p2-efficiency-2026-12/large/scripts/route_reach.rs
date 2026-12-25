// Append to trunk/l0/tests.rs in a private build. Only the single updating
// seat is compact; the solver's live reach and checkpoint layouts stay dense.
mod route_trial {
    use super::super::eval::{Reach, update_reach};
    use super::*;
    use rayon::prelude::*;
    use std::time::Instant;

    #[derive(Clone, Copy)]
    struct Edge {
        source: usize,
        decision: usize,
        action: usize,
    }

    struct Plan {
        edges: Vec<Edge>,
        owner: Vec<usize>,
        terminal: Vec<bool>,
    }

    impl Plan {
        fn new(tree: &Tree, seat: usize) -> Self {
            let mut edges = Vec::new();
            let mut owner = vec![0; tree.nodes.len()];
            let mut terminal = vec![false];
            for (z, node) in tree.nodes.iter().enumerate().skip(1) {
                let (parent, action) = node.parent.unwrap();
                let source = owner[parent];
                owner[z] = if tree.nodes[parent].actor == Some(seat) {
                    edges.push(Edge {
                        source,
                        decision: parent,
                        action,
                    });
                    terminal.push(false);
                    edges.len()
                } else {
                    source
                };
                if node.terminal.is_some() {
                    terminal[owner[z]] = true;
                }
            }
            Self {
                edges,
                owner,
                terminal,
            }
        }
    }

    type Row = [f64; 169];

    fn routed(
        tree: &Tree,
        model: &Model<'_>,
        profile: &Profile,
        seat: usize,
        reach: &mut [Reach],
        plan: &Plan,
        lines: &mut [(Row, Row)],
    ) {
        use std::sync::LazyLock;
        static TABLE: LazyLock<[[u8; 169]; 169]> = LazyLock::new(|| {
            let classes = Classes::get();
            std::array::from_fn(|d| std::array::from_fn(|c| classes.k(c, d)))
        });
        let counts = &*TABLE;
        let lines = &mut lines[..plan.edges.len() + 1];
        lines[0].0.fill(1.0);
        for (
            i,
            &Edge {
                source,
                decision,
                action,
            },
        ) in plan.edges.iter().enumerate()
        {
            let (previous, dest) = lines.split_at_mut(i + 1);
            let incoming = &previous[source].0;
            for (c, x) in dest[0].0.iter_mut().enumerate() {
                *x = incoming[c] * profile.row(tree, decision, c)[action];
            }
        }
        lines
            .par_iter_mut()
            .zip(&plan.terminal)
            .for_each(|((pi, mass), &needed)| {
                if !needed {
                    return;
                }
                mass.fill(std::iter::empty::<f64>().sum());
                for (d, &p) in pi.iter().enumerate() {
                    let r = model.weights[seat][d] * p;
                    if r > 0.0 {
                        for (x, &k) in mass.iter_mut().zip(&counts[d]) {
                            *x += f64::from(k) * r;
                        }
                    }
                }
            });
        let offset = seat * 169;
        reach
            .par_iter_mut()
            .zip(&tree.nodes)
            .zip(&plan.owner)
            .for_each(|((r, n), &i)| {
                r.pi[offset..offset + 169].copy_from_slice(&lines[i].0);
                if n.terminal.is_some() {
                    r.mass[offset..offset + 169].copy_from_slice(&lines[i].1);
                }
            });
    }

    fn digest(tree: &Tree, reach: &[Reach]) -> blake3::Hash {
        let mut h = blake3::Hasher::new();
        let mut bytes = [0; 169 * 8];
        for (node, r) in tree.nodes.iter().zip(reach) {
            let mass = node.terminal.as_ref().map(|_| &r.mass);
            for src in std::iter::once(&r.pi).chain(mass) {
                for line in src.chunks_exact(169) {
                    for (&p, out) in line.iter().zip(bytes.chunks_exact_mut(8)) {
                        out.copy_from_slice(&p.to_le_bytes());
                    }
                    h.update(&bytes);
                }
            }
        }
        h.finalize()
    }

    #[test]
    #[ignore = "routed reach differential and timing"]
    fn measured_routes() -> Result<()> {
        let file = std::path::PathBuf::from(std::env::var_os("GAME_FILE").unwrap());
        let game = game_from_config(&std::fs::read_to_string(&file)?, &file)?;
        let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
        let model = Model::new(&game, &Synthetic, EvaluationOptions::default())?;
        assert!(
            model
                .support
                .iter()
                .all(|r| r.len() == 169 && r.iter().copied().eq(0..169))
        );
        let reference = std::env::var_os("REFERENCE");
        let mut profile = if let Some(ref path) = reference {
            let doc = serde_json::from_reader(std::io::BufReader::new(std::fs::File::open(path)?))?;
            Profile::from_json(&tree, &doc)?
        } else {
            random_profile(&tree, 912)
        };
        let start = Instant::now();
        let plans: Vec<_> = (0..tree.seats).map(|s| Plan::new(&tree, s)).collect();
        let peak = plans.iter().map(|p| p.terminal.len()).max().unwrap();
        let mut lines = vec![([0.; 169], [0.; 169]); peak];
        let setup = start.elapsed().as_secs_f64();
        let n = tree.nodes.len();
        let required: usize = plans
            .iter()
            .flat_map(|p| &p.terminal)
            .filter(|&&x| x)
            .count();
        let old = tree.nodes.iter().filter(|x| x.terminal.is_some()).count() * tree.seats;
        println!(
            "ROUTE_PLAN {n} {} {peak} {setup} {old} {required}",
            tree.seats
        );
        let mut reach: Vec<_> = (0..n)
            .map(|_| Reach {
                pi: vec![0.; 169 * tree.seats],
                mass: vec![0.; 169 * tree.seats],
                cards: None,
            })
            .collect();
        for pure in [false, true] {
            if pure && reference.is_some() {
                break;
            }
            if pure {
                for (z, node) in tree.nodes.iter().enumerate() {
                    if node.actor.is_some() {
                        for c in 0..169 {
                            let row = profile.row_mut(&tree, z, c);
                            row.fill(0.);
                            row[c % row.len()] = 1.;
                        }
                    }
                }
            }
            let mut expected = None;
            for (i, mode) in [false, true, false, true, true, false, false, true]
                .into_iter()
                .enumerate()
            {
                for r in &mut reach {
                    r.pi.fill(f64::NAN);
                    r.mass.fill(f64::NAN);
                }
                let start = Instant::now();
                for (s, plan) in plans.iter().enumerate() {
                    if mode {
                        routed(&tree, &model, &profile, s, &mut reach, plan, &mut lines);
                    } else {
                        update_reach(&tree, &profile, &model, &mut reach, s);
                    }
                }
                let elapsed = start.elapsed().as_secs_f64();
                let key = digest(&tree, &reach);
                assert_eq!(*expected.get_or_insert(key), key);
                println!("ROUTE_MEASURE {pure} {i} {mode} {elapsed} {key}");
            }
        }
        Ok(())
    }
}
