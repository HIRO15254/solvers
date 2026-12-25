//! Isolated training comparison. A partial result is never evaluated or resumed.
use super::*;
use std::{
    fs,
    io::{BufReader, BufWriter, Read, Write},
    path::PathBuf,
};

fn out() -> PathBuf {
    std::env::var_os("OUT_DIR").unwrap().into()
}
fn root_folder() -> PathBuf {
    std::env::var_os("TAPES").unwrap().into()
}

pub(super) struct Replay {
    block: Option<usize>,
    groups: Vec<usize>,
    prior: Vec<Option<(usize, BufReader<fs::File>)>>,
    writer: Option<BufWriter<fs::File>>,
}

impl Replay {
    pub(super) fn start(
        tree: &Tree,
        model: &Model,
        source: &dyn BucketSource,
        options: Options,
    ) -> Result<Self> {
        ensure!(
            model.game().is_chip_ev()
                && options.trunk.eval_every == 0
                && options.max_seconds.is_none()
        );
        let block = std::env::var("OPEN_INDEX")
            .ok()
            .map(|v| v.parse::<usize>())
            .transpose()?;
        let mut prior: Vec<_> = (0..tree.seats).map(|_| None).collect();
        let mut writer = None;
        let mut groups = vec![0; tree.nodes.len()];
        for (z, n) in tree.nodes.iter().enumerate().skip(1) {
            let (parent, a) = n.parent.unwrap();
            groups[z] = groups[parent]
                + usize::from(parent == groups[parent] && tree.nodes[parent].labels[a] == "fold");
            ensure!(groups[z] == tree.path(z).iter().take_while(|s| *s == "fold").count());
        }
        if let Some(index) = block {
            ensure!(index <= tree.seats - 2);
            let mut hash = blake3::Hasher::new();
            hash.update(&tree.game_fingerprint);
            hash.update(&source.state_identity());
            hash.update(&serde_json::to_vec(&options)?);
            if let Some(tables) = tree.solve_values() {
                hash.update(&serde_json::to_vec(tables.options())?);
            }
            for pos in 0..tree.seats - 2 {
                let n = &tree.nodes[pos];
                ensure!(n.labels[0] == "fold" && n.children[0] == pos + 1);
                let actor = n.actor.unwrap();
                let file = root_folder().join(format!("{pos}.tape"));
                hash.update(&[pos as u8, actor as u8]);
                if pos < index {
                    let mut reader = BufReader::new(fs::File::open(file)?);
                    let mut header = [0; 32];
                    reader.read_exact(&mut header)?;
                    ensure!(header == *hash.finalize().as_bytes(), "different run");
                    prior[actor] = Some((pos, reader));
                } else if index == pos {
                    let mut w = BufWriter::new(fs::File::create_new(file)?);
                    w.write_all(hash.finalize().as_bytes())?;
                    writer = Some(w);
                }
            }
        }
        Ok(Self {
            block,
            groups,
            prior,
            writer,
        })
    }
    pub(super) fn keep(&self, z: usize) -> bool {
        self.block.is_none_or(|b| self.groups[z] == b)
    }
    pub(super) fn read(
        &mut self,
        actor: usize,
        pf: &mut Profile,
        sums: &mut Profile,
    ) -> Result<bool> {
        let Some((z, reader)) = &mut self.prior[actor] else {
            return Ok(false);
        };
        for v in pf.rows[*z].iter_mut().chain(&mut sums.rows[*z]) {
            let mut b = [0; 8];
            reader.read_exact(&mut b)?;
            *v = f64::from_le_bytes(b);
            ensure!(v.is_finite() && *v >= 0.);
        }
        Ok(true)
    }
    pub(super) fn record(
        &mut self,
        tree: &Tree,
        p: usize,
        pf: &Profile,
        sums: &Profile,
        values: &[[f64; 169]],
    ) -> Result<()> {
        if let Some(i) = self.block
            && let Some(w) = &mut self.writer
            && tree.nodes[i].actor == Some(p)
        {
            ensure!(
                values[i + 1].iter().all(|&v| v == 0.),
                "opener has a nonzero fold payoff"
            );
            for x in pf.rows[i].iter().chain(&sums.rows[i]) {
                w.write_all(&x.to_le_bytes())?;
            }
        }
        Ok(())
    }
    pub(super) fn complete(
        &mut self,
        tree: &Tree,
        pf: &Profile,
        regrets: &Profile,
        sums: &Profile,
        average: &Profile,
        hu: &Strategies,
    ) -> Result<()> {
        if let Some(w) = &mut self.writer {
            w.flush()?;
        }
        for (_, r) in self.prior.iter_mut().flatten() {
            ensure!(r.read(&mut [0])? == 0);
        }
        let hash = |rows: &[&[f64]]| {
            let mut h = blake3::Hasher::new();
            for row in rows {
                h.update(&(row.len() as u64).to_le_bytes());
                for v in *row {
                    h.update(&v.to_le_bytes());
                }
            }
            h.finalize().to_hex().to_string()
        };
        let pf_state: Vec<_> = tree
            .nodes
            .iter()
            .enumerate()
            .filter(|(z, n)| self.keep(*z) && n.actor.is_some())
            .map(|(z, _)| {
                (
                    z,
                    hash(&[
                        &pf.rows[z],
                        &regrets.rows[z],
                        &sums.rows[z],
                        &average.rows[z],
                    ]),
                )
            })
            .collect();
        let hu_state: Vec<_> = hu
            .leaves
            .iter()
            .map(|l| (l.terminal, hash(&[&l.regrets, &l.sums])))
            .collect();
        let doc =
            serde_json::json!({"block":self.block,"pf":pf_state,"hu":hu_state,"slots":hu.slots});
        serde_json::to_writer(fs::File::create_new(out().join("state.json"))?, &doc)?;
        Ok(())
    }
}

#[test]
#[ignore = "controlled cash run; no checkpoint or scoring"]
fn opener_training() -> Result<()> {
    use crate::card_abstraction::{Ehs2Abstraction, Ehs2Params};
    use crate::trunk::{
        l0, l1,
        tables::{HuShowdownTable, OpponentDeal, ThreeWayTable},
    };
    let path = |k| PathBuf::from(std::env::var_os(k).unwrap());
    let cfg = path("GAME_FILE");
    let text = fs::read_to_string(&cfg)?;
    let game = l0::game_from_config(&text, &cfg)?;
    let data: toml::Value = toml::from_str(&text)?;
    let values: crate::input::Values = data["solver"]["values"].clone().try_into()?;
    let leaves: crate::input::Leaves = data["solver"]["leaves"].clone().try_into()?;
    let tree =
        &Tree::build_with_options(&game, values.flop(), values.solve_options(leaves.buckets))?;
    let cache = path("EQUITY_DIR");
    let two = HuShowdownTable::load_or_build(&cache)?;
    let three = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&two, &three);
    let model = &Model::new(
        &game,
        &tables,
        l0::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            ..Default::default()
        },
    )?;
    let base = Profile::from_json(tree, &serde_json::from_slice(&fs::read(path("BASIS"))?)?)?;
    use nlh::Street;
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
    let groups = l1::leaf_weights(tree, model, &base)
        .into_iter()
        .map(|(z, w)| {
            Ok((
                z,
                w.map(|w| features.groups(&w, spec.leaf_flops.unwrap()))
                    .transpose()?,
            ))
        })
        .collect::<Result<Vec<_>>>()?;
    let source = l1::LeafCards::new(
        tree,
        spec.source(&strength),
        &l1::LeafCardSpec {
            flops: groups.iter().map(|(z, g)| (*z, g.as_ref())).collect(),
            low_spr_levels: spec.low_spr_levels,
        },
    )?;
    let mut opt = Options {
        l1_seed: 984,
        l1_boards: 8,
        ..Default::default()
    };
    opt.trunk.iterations = std::env::var("LATE")?.parse()?;
    opt.trunk.eval_every = 0;
    opt.trunk.target_nash_conv = None;
    let mut refresh = Vec::new();
    let solution = solve_observed(tree, model, &source, opt, None, |e| {
        if let Observation::Refresh(r) = e {
            refresh.push((r.iteration, r.solved_leaves, r.fallback_leaves));
        }
        Ok(())
    })?;
    ensure!(solution.iterations == opt.trunk.iterations);
    let report = serde_json::json!({"t":solution.iterations,"nodes":tree.nodes.len(),"seats":tree.seats,"training":solution.seconds,"refresh":refresh,"seed":opt.l1_seed,"boards":opt.l1_boards});
    serde_json::to_writer(fs::File::create_new(out().join("result.json"))?, &report)?;
    println!("OPEN_TRAIN {report}");
    Ok(())
}
