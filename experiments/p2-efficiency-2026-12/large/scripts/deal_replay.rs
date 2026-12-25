// Included by deal_build.sh after the historical Leaf mapper and streaming reader.
#[path = "deal_likelihood.rs"]
mod deal_likelihood;
use super::{Board, LeafStrategy, Subtree, cards::Q, pass::relative_leaf_buckets};
use crate::trunk::classes::Classes;
use deal_likelihood::Folds;
use nlh::{NUM_COMBOS, class_of_combo as class, combo_cards};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use std::collections::BTreeMap;
const MAX_SEATS: usize = 9;
type Request = (Vec<String>, usize, usize, Vec<usize>);
const UNIT: f64 = 1225. * 1225. * 1225. * 1225. * 1225.;

include!("delta_cash.rs");
include!("delta_routes.rs");

struct Case {
    id: usize,
    hero: usize,
    villain: usize,
    classes: Vec<usize>,
    folds: Folds,
    // Pre-board physical mass / native mass, native checkdown with and
    // without rank tilt. Indexed by requested hand, then by panel.
    physical: Vec<Vec<f64>>,
    native: Vec<f64>,
    tilted: Vec<f64>,
    plain: Vec<f64>,
    control_mass: Vec<f64>,
    picks: Vec<(f64, usize)>,
    total: f64,
    pay: [f64; 3],
}

fn mask(h: usize) -> u64 {
    let (a, b) = combo_cards(h);
    (1 << a.index()) | (1 << b.index())
}

fn leaf_view<'a>(
    tree: &'a Tree,
    model: &Model<'_>,
    reach: &Reach,
    storage: &'a LeafStrategy,
) -> Leaf<'a> {
    let z = storage.terminal;
    let subtree = tree.nodes[z].terminal.as_ref().unwrap().joint().unwrap();
    let mut n = 0;
    let decisions = subtree
        .nodes
        .iter()
        .map(|node| {
            let i = n;
            n += usize::from(node.actor.is_some() && subtree.plays_street(node.street));
            i
        })
        .collect();
    let (opp, own, scale) = inputs(tree, model, reach, z, subtree.active[0]);
    Leaf {
        subtree,
        storage,
        decisions,
        first: 0,
        entry: [(*own).clone(), (*opp).clone()],
        scale: (*scale).clone(),
        weights: std::array::from_fn(|_| Box::new([0.; 169])),
    }
}

// One independent double-check of payout orientation, normalization, and the
// complete public-information bucket walk against the native vector evaluator.
fn audit(leaf: &Leaf, board: &Board, maps: &[u32], p: usize) {
    let side = usize::from(p != leaf.subtree.active[0]);
    let opponent = &leaf.entry[1 - side];
    let mut work = scratch();
    work.pass(
        &Pass {
            tree: leaf.subtree,
            storage: leaf.storage,
            rows: &leaf.storage.sums,
            board,
            hero: p,
            opponent,
            own: &leaf.entry[side],
            scale: &leaf.scale,
            auxiliary: false,
            mapping: None,
        },
        None,
    );
    let h = board.sorted[board.sorted.len() / 2];
    let mut sum = 0.;
    for &v in &board.sorted {
        if mask(h) & mask(v) != 0 || opponent[v] == 0. {
            continue;
        }
        let hands = if side == 0 { [h, v] } else { [v, h] };
        let mut pay = [0.; 9];
        leaf.play(maps, 0, 1., hands, outcome(board, hands), &mut pay);
        sum += opponent[v] * pay[p];
    }
    assert!(
        (sum - work.values[h]).abs() <= 1e-8 * sum.abs().max(1.),
        "settlement mismatch {sum} {}",
        work.values[h]
    );
}
fn outcome(board: &Board, h: [usize; 2]) -> usize {
    match board.ranks[h[0]].cmp(&board.ranks[h[1]]) {
        std::cmp::Ordering::Greater => 0,
        std::cmp::Ordering::Equal => 1,
        _ => 2,
    }
}

// A fixed checkdown control and the product's fitted slope have different
// population limits if the stored T2 contains a board-rank tilt. Measure this
// at each leaf, using exact live combo sums, not sampled hand pairs.
fn controls(
    leaf: &Leaf,
    term: &crate::trunk::l0::Terminal,
    job: &Case,
    panels: &[Vec<Board>],
) -> Vec<Vec<[f64; 5]>> {
    let p = job.hero;
    let side = usize::from(p != leaf.subtree.active[0]);
    let opponent = &leaf.entry[1 - side];
    panels
        .iter()
        .map(|panel| {
            let parts: Vec<_> = panel
                .par_chunks(8)
                .map_init(scratch, |work, boards| {
                    let mut moments = vec![[0.; 5]; job.classes.len()];
                    for board in boards {
                        work.pass(
                            &Pass {
                                tree: leaf.subtree,
                                storage: leaf.storage,
                                rows: &leaf.storage.sums,
                                board,
                                hero: p,
                                opponent,
                                own: &leaf.entry[side],
                                scale: &leaf.scale,
                                auxiliary: false,
                                mapping: None,
                            },
                            None,
                        );
                        let play = class_values(&work.values, &leaf.scale);
                        let check = work.checkdown(board, term, p, opponent, &leaf.scale);
                        for (&c, row) in job.classes.iter().zip(&mut moments) {
                            let x = check[c] / UNIT;
                            let y = (play[c] - check[c]) / UNIT;
                            for (s, a) in row.iter_mut().zip([x, x * x, y, x * y, 1.]) {
                                *s += a;
                            }
                        }
                    }
                    moments
                })
                .collect();
            let mut result = vec![[0.; 5]; job.classes.len()];
            for part in parts {
                for (row, src) in result.iter_mut().zip(part) {
                    for (v, w) in row.iter_mut().zip(src) {
                        *v += w;
                    }
                }
            }
            result
        })
        .collect()
}

fn replay(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    mut options: Options,
    count: u32,
    input: &mut File,
    seeds: &[u64],
    avg: Profile,
    storage: &mut Strategies,
    sizes: &[usize],
    start: Instant,
) -> Result<()> {
    let requests: Vec<Request> = serde_json::from_reader(std::io::stdin().lock())?;
    let draws: usize = std::env::var("DEAL_DRAWS")?.parse()?;
    ensure!(draws > 0 && tree.seats == 6 && model.weights.iter().flatten().all(|&w| w == 1.));
    let reach = reaches(tree, &avg, model);
    let mut base = leaf_values(
        tree,
        model,
        &reach,
        &[0, 1, 2, 3, 4, 5],
        K4Plan::model(model),
    )?;
    input.seek(SeekFrom::Current(
        (tree.nodes.len() * tree.seats * 169 * 16) as i64,
    ))?;
    let mut pos = input.stream_position()?;
    let mut positions = BTreeMap::new();
    for (i, (leaf, &len)) in storage.leaves.iter().zip(sizes).enumerate() {
        positions.insert(leaf.terminal, (i, pos + 8 * len as u64, len));
        pos += 16 * len as u64;
    }
    let full = std::env::var_os("DEAL_DELTA").is_some();
    let mut saved = BTreeMap::new();
    if full {
        // Study232 saved the three-way conditional values, not a strategy.
        // Keep those values fixed, changing only the probability of arrival.
        let regressions = storage.leaves.len() * tree.seats * (1 + 4 * 169) * 8;
        input.seek(SeekFrom::Start(pos + regressions as u64))?;
        let len = u64::from_le_bytes(read_array(input)?) as usize;
        ensure!(len <= 64 * 1024 * 1024);
        let mut bytes = vec![0; len];
        input.read_exact(&mut bytes)?;
        let provider = tree.solve_values().expect("three-way provider");
        let tables = provider.decode_state(&bytes)?;
        let leaves = tree.nodes.iter().enumerate().filter_map(|(z, node)| {
            (node.terminal.as_ref()?.provider == Some(crate::trunk::l0::FlopProvider::Solve))
                .then_some(z)
        });
        for (z, table) in leaves.zip(&tables) {
            if let Some(table) = table {
                let active = &tree.nodes[z].terminal.as_ref().unwrap().active;
                for (&p, row) in active.iter().zip(&table.active) {
                    saved.insert((z, p), row.iter().map(Option::is_some).collect::<Vec<_>>());
                }
            }
        }
        provider.set_tables(tables)?;
        for p in 0..tree.seats {
            provider.apply(tree, model, &reach, p, [&mut base.values[p]]);
        }
    }
    let calibrate = std::env::var_os("DEAL_CONTROLS").is_some();
    let mut reference = Vec::new();
    if calibrate {
        options.l1_eval_boards = 1024;
        options.l1_eval_seed = 232501;
        for (j, b) in evaluation_boards(source, &options).into_iter().enumerate() {
            if j < 2 {
                reference.push(Vec::new());
            }
            reference[j % 2].push(b);
        }
    }
    options.l1_eval_boards = count;
    options.l1_eval_sampling = super::Sampling::Random;
    let boards: Vec<_> = seeds
        .iter()
        .map(|&seed| {
            options.l1_eval_seed = seed;
            evaluation_boards(source, &options)
        })
        .collect();
    let mut groups = BTreeMap::new();
    let mut cash = Vec::new();
    for (id, (path, p, q, classes)) in requests.into_iter().enumerate() {
        let mut z = 0;
        let mut folders = vec![];
        for action in &path {
            let n = &tree.nodes[z];
            if action == "fold" && folders.len() < 4 {
                folders.push(n.actor.unwrap());
            }
            z = n.children[n.labels.iter().position(|a| a == action).unwrap()];
        }
        if full && q == tree.seats {
            cash.push((id, z, p, classes));
            continue;
        }
        ensure!(p != q && folders.len() == 4 && !folders.contains(&p) && !folders.contains(&q));
        groups
            .entry(z)
            .or_insert_with(Vec::new)
            .push((id, p, q, classes, folders));
    }
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    if full {
        let start_cash = Instant::now();
        let prices = cash.par_iter().map(|&(id, z, p, ref classes)| {
            price_cash(tree, model, &reach, &base.values[p], saved.get(&(z,p)).map(Vec::as_slice),
                       id, z, p, classes, seeds, draws)
        }).collect::<Result<Vec<_>>>()?;
        for line in prices { out.write_all(&line)?; }
        out.flush()?;
        eprintln!("{} cash groups, {:.1}s", cash.len(), start_cash.elapsed().as_secs_f64());
    }
    let mut buf = vec![[0; 8]; 8192];
    let mut tested = 0;
    let catalog = Classes::get();
    let masks: Vec<_> = (0..NUM_COMBOS).map(mask).collect();
    let total_groups = groups.len();
    for (num, (z, group)) in groups.into_iter().enumerate() {
        let terminal = tree.nodes[z].terminal.as_ref().unwrap();
        let constant = terminal.active.len() == 1;
        ensure!(
            constant
                || (terminal.active.len() == 2
                    && (terminal.joint().is_some() || terminal.provider.is_none()))
        );
        let r = &reach[z];
        if calibrate && terminal.joint().is_none() {
            continue;
        }
        let mut cases = vec![];
        for (id, p, q, classes, folders) in group {
            let folds = Folds::new(&std::array::from_fn::<_, 4, _>(|j| {
                std::array::from_fn(|c| r.pi(folders[j], c))
            }));
            let mut total = 0.;
            let mut picks = vec![];
            for v in 0..NUM_COMBOS {
                let w = r.pi(q, class(v));
                if w > 0. {
                    total += w;
                    picks.push((total, v));
                }
            }
            let pay: [f64; 3] = if constant {
                [terminal.payoffs[0][p]; 3]
            } else {
                terminal.hero_payoffs(p).try_into().unwrap()
            };
            let mut job = Case {
                id,
                hero: p,
                villain: q,
                classes,
                folds,
                physical: vec![],
                native: vec![],
                tilted: vec![],
                plain: vec![],
                control_mass: vec![],
                picks,
                total,
                pay,
            };
            for &c in &job.classes {
                let m = r.others(6, p, c) / UNIT;
                let native = base.values[p][z][c] / UNIT;
                job.native.push(m);
                job.tilted.push(native);
                if constant {
                    job.plain.push(native);
                } else {
                    let scale = r.folded(6, &terminal.active, p, c) / UNIT;
                    let mut plain = 0.;
                    let mut raw = 0.;
                    for d in 0..169 {
                        let wt = scale * r.range(model, q, d);
                        if wt == 0. {
                            continue;
                        }
                        let t = model.tables().t2(c, d)?;
                        raw += wt * f64::from(catalog.k(c, d));
                        for k in 0..3 {
                            plain += wt * t[k] * pay[k];
                        }
                    }
                    job.plain.push(plain);
                    job.control_mass.push(raw);
                }
            }
            // All 1,225 compatible villain combos per panel. Reuse random
            // streams across continuations so their masses sum pathwise.
            if calibrate {
                cases.push(job);
                continue;
            }
            job.physical = job
                .classes
                .par_iter()
                .map(|&c| {
                    let hm = masks[catalog.representative(c)];
                    seeds
                        .iter()
                        .map(|seed| {
                            let mut rng =
                                ChaCha8Rng::seed_from_u64(seed ^ (c as u64) << 32 ^ 0x54c60ad);
                            let mut sum = 0.;
                            for (v, &vm) in masks.iter().enumerate() {
                                if vm & hm != 0 {
                                    continue;
                                }
                                sum += job.folds.weight(vm | hm, &mut rng) * r.pi(q, class(v));
                            }
                            sum / 1225.
                        })
                        .collect()
                })
                .collect();
            cases.push(job);
        }
        let mut data = if terminal.joint().is_some() {
            let &(i, at, len) = positions.get(&z).unwrap();
            let stash = &mut storage.leaves[i];
            input.seek(SeekFrom::Start(at))?;
            stash.sums.resize(len, 0.);
            read_numbers(input, &mut stash.sums, &mut buf)?;
            let sub = terminal.joint().unwrap();
            for (k, n) in sub.nodes.iter().enumerate() {
                if n.actor.is_none() || !sub.plays_street(n.street) {
                    continue;
                }
                let end = stash.offsets.get(k + 1).copied().unwrap_or(len);
                for row in stash.sums[stash.offsets[k]..end].chunks_mut(n.children.len()) {
                    let sum: f64 = row.iter().sum();
                    if sum == 0. {
                        row.fill(1. / n.children.len() as f64);
                    } else {
                        for v in row {
                            *v /= sum;
                        }
                    }
                }
            }
            tested += 1;
            Some(stash)
        } else {
            None
        };
        let leaf = data.as_deref().map(|s| leaf_view(tree, model, r, s));
        if calibrate {
            let view = leaf.as_ref().unwrap();
            for job in &cases {
                let old = controls(view, terminal, job, &reference);
                let fresh = controls(view, terminal, job, &boards);
                for (i, &c) in job.classes.iter().enumerate() {
                    let stats =
                        |r: &Vec<Vec<[f64; 5]>>| r.iter().map(|part| part[i]).collect::<Vec<_>>();
                    writeln!(
                        out,
                        "{}",
                        json!({"id":job.id,"c":c,"old":stats(&old),"fresh":stats(&fresh),
                        "tilted":job.tilted[i],"plain":job.plain[i]})
                    )?;
                }
            }
            data.unwrap().sums = Vec::new();
            out.flush()?;
            continue;
        }
        let length = cases.iter().map(|x| x.classes.len()).sum::<usize>();
        let blocks: Vec<_> = (0..seeds.len())
            .into_par_iter()
            .map(|block| {
                let mut result = vec![[0.; 3]; length];
                if constant {
                    return result;
                }
                let mut rng = ChaCha8Rng::seed_from_u64(seeds[block] ^ (z as u64) << 32);
                let mut reach = [vec![0.; NUM_COMBOS], vec![0.; NUM_COMBOS]];
                let mut maps = vec![
                    0;
                    leaf.as_ref()
                        .map_or(0, |l| l.subtree.nodes.len() * NUM_COMBOS)
                ];
                for (j, b) in boards[block].iter().enumerate() {
                    let board_mask = b.cards.iter().fold(0u64, |m, c| m | (1 << c.index()));
                    if let Some(l) = &leaf {
                        for (dest, src) in reach.iter_mut().zip(&l.entry) {
                            dest[..NUM_COMBOS].copy_from_slice(&src[..]);
                        }
                        l.map(b, 0, 0, [0, 0], &mut reach, &mut maps);
                        if j == 0 && block == 0 {
                            for job in &cases {
                                audit(l, b, &maps, job.hero);
                            }
                        }
                    }
                    let mut offset = 0;
                    for job in &cases {
                        if job.total == 0. {
                            offset += job.classes.len();
                            continue;
                        }
                        let p = job.hero;
                        for (i, &c) in job.classes.iter().enumerate() {
                            let hands = catalog.combos(c);
                            let center = if job.native[i] > 0. {
                                job.tilted[i] / job.native[i]
                            } else {
                                0.
                            };
                            let fit = r.folded(6, &terminal.active, p, c) / 1225f64.powi(4);
                            let row = &mut result[offset + i];
                            let step = job.total / draws as f64;
                            let phase = rng.r#gen::<f64>();
                            for sample in 0..draws {
                                let h = hands[rng.gen_range(0..hands.len())];
                                if masks[h] & board_mask != 0 {
                                    continue;
                                }
                                let u = (sample as f64 + phase) * step;
                                let v = job.picks[job.picks.partition_point(|x| x.0 <= u)].1;
                                if masks[v] & (board_mask | masks[h]) != 0 {
                                    continue;
                                }
                                let cd = job.pay[outcome(b, [h, v])];
                                let value = if let Some(l) = &leaf {
                                    let hs = if l.subtree.active[0] == p {
                                        [h, v]
                                    } else {
                                        [v, h]
                                    };
                                    let mut paid = [0.; MAX_SEATS];
                                    l.play(&maps, 0, 1., hs, outcome(b, hs), &mut paid);
                                    paid[p]
                                } else {
                                    cd
                                };
                                let native = fit * r.cards.as_ref().unwrap().range[class(v)];
                                let real =
                                    job.folds.weight(board_mask | masks[h] | masks[v], &mut rng);
                                let q = step / (1225. * Q * count as f64);
                                // E[checkdown] under the un-tilted native measure
                                // is the exact enumerated plain T2. Both estimators
                                // use this control, not the approximate board tilt.
                                row[0] += q * native * (value - cd);
                                row[1] += q * (real - native) * (value - center);
                                row[2] += q * real;
                            }
                        }
                        offset += job.classes.len();
                    }
                }
                result
            })
            .collect();
        let mut index = 0;
        for job in &cases {
            let fresh = if full {
                leaf.as_ref().map(|l| controls(l, terminal, job, &boards))
            } else {
                None
            };
            for (i, &c) in job.classes.iter().enumerate() {
                let mut panels = vec![];
                for (b, slab) in blocks.iter().enumerate() {
                    let [change, diff, blind] = slab[index];
                    let m = job.native[i];
                    let w = job.physical[i][b];
                    let center = if m > 0. { job.tilted[i] / m } else { 0. };
                    let model_value = job.tilted[i] + change;
                    let actual = if constant {
                        w * job.pay[0]
                    } else {
                        job.plain[i] + change + diff + (w - job.control_mass[i]) * center
                    };
                    panels.push([w, actual, model_value, blind]);
                }
                let mut record = json!({"id":job.id,"c":c,"mass":job.native[i],"q":job.villain,"pi":r.pi(job.hero,c),"kind":if constant {"fixed"}else if leaf.is_some(){"flop"}else{"jam"},"panels":panels});
                if let Some(moments) = &fresh {
                    record["fresh"] = json!(moments.iter().map(|part| part[i]).collect::<Vec<_>>());
                    record["tilted"] = json!(job.tilted[i]);
                    record["plain"] = json!(job.plain[i]);
                }
                writeln!(out, "{record}")?;
                index += 1;
            }
        }
        if let Some(stash) = data.take() {
            stash.sums = Vec::new();
        }
        out.flush()?;
        if num % 10 == 0 {
            eprintln!(
                "{}/{} terminals, {} saved HU policies, {:.1}s",
                num + 1,
                total_groups,
                tested,
                start.elapsed().as_secs_f64()
            );
        }
    }
    ensure!(tested > 0 || (full && !cash.is_empty()));
    eprintln!(
        "finished {} terminals, {} HU policies audited, {:.1}s",
        total_groups,
        tested,
        start.elapsed().as_secs_f64()
    );
    Ok(())
}
