//! Experiment only. Same f32 training/checkpoints, with a separate f64 BR reference.
use std::collections::HashMap;
use std::io::{self, Write};
use std::ops::Range;
use std::path::Path;
use std::time::Instant;

use anyhow::{Context, Result, ensure};
use hu_engine::{
    CfrPrecision, F32Storage, NodeId, NodeKind, ParConfig, ReachMap, Solver, Storage,
    StorageArrays, StorageArraysMut,
};
use hu_postflop::game::{BakedPayoffs, PayoffPipeline, TerminalDescriptor, TerminalKind};
use hu_postflop::input::{Algorithm, CheckEvery, Storage as StorageKind};
use hu_postflop::{PostflopConfig, PostflopEvaluator, PostflopGame, prepare};
use nlh::{ALL_CARDS, Card, Chips, PerPlayer, Player, Street, combo_cards, rank_of};
use rayon::prelude::*;
use serde_json::{Value, json};

const P0: Player = Player::P0;
const P1: Player = Player::P1;
const TARGETS: [f64; 3] = [0.1, 0.05, 0.02];
type P1Solver = Solver<PostflopEvaluator, F32Storage>;

fn bit(card: Card) -> u64 {
    1 << card.index()
}

fn pair<T: Copy>(v: PerPlayer<T>) -> [T; 2] {
    [v[P0], v[P1]]
}

#[derive(Clone, Copy)]
struct Leaf {
    matrix: usize,
    payoff: BakedPayoffs,
}

// Flattened compatible-pair outcome tables, one per seat orientation, shared
// across betting lines. 0/1/2 are P0 win/tie/P1 win; 3 is impossible.
struct Exact {
    hands: PerPlayer<Vec<(Card, Card)>>,
    hand_masks: PerPlayer<Vec<u64>>,
    matrices: Vec<PerPlayer<Vec<u8>>>,
    board_id: HashMap<u64, usize>,
    leaves: Vec<Option<Leaf>>,
    normalizer: f64,
    terminal_error: f64,
}

impl Exact {
    fn new(built: &PostflopGame, cfg: &PostflopConfig, pipeline: PayoffPipeline<'_>, c: f64) -> Self {
        let game = &built.game;
        let combos = |p| -> Vec<(Card, Card)> {
            game.evaluator.hands.combos(p).iter().map(|&h| combo_cards(h as usize)).collect()
        };
        let hands = PerPlayer::new(combos(P0), combos(P1));
        let hand_mask = |p| hands[p].iter().map(|&(a, b)| bit(a) | bit(b)).collect();
        let mut exact = Self {
            hand_masks: PerPlayer::new(hand_mask(P0), hand_mask(P1)),
            hands,
            matrices: Vec::new(),
            board_id: HashMap::new(),
            leaves: vec![None; game.tree.nodes.len()],
            normalizer: 0.0,
            terminal_error: 0.0,
        };
        exact.matrices.push(exact.matrix(0, None)); // fold: no rank, masks applied on chance edges
        exact.normalizer = exact.matrices[0][P0]
            .chunks_exact(game.root_ranges[P1].len())
            .zip(&game.root_ranges[P0])
            .map(|(row, &r0)| {
                row.iter().zip(&game.root_ranges[P1])
                    .filter(|&(outcome, _)| *outcome != 3)
                    .map(|(_, &r1)| f64::from(r0) * f64::from(r1))
                    .sum::<f64>()
            })
            .sum();
        assert!((exact.normalizer / game.normalizer - 1.0).abs() < 1e-10);
        let shares = PerPlayer::new(cfg.starting_share(P0), cfg.starting_share(P1));
        exact.build(built, cfg, &pipeline, c, 0, &mut cfg.board.clone(), shares, None);
        exact
    }

    fn matrix(&self, board_mask: u64, board: Option<&[Card]>) -> PerPlayer<Vec<u8>> {
        let ranks = self.hands.as_ref().map(|hands| {
            hands.iter().map(|&(a, b)| {
                board.filter(|_| (bit(a) | bit(b)) & board_mask == 0)
                    .map_or(0, |cards| rank_of(cards.iter().copied().chain([a, b])).0)
            }).collect::<Vec<_>>()
        });
        let m = self.hands[P0].len();
        let n = self.hands[P1].len();
        let mut a = vec![3; m * n];
        let mut b = vec![3; m * n];
        for i in 0..m {
            let h0 = self.hand_masks[P0][i];
            for j in 0..n {
                let h1 = self.hand_masks[P1][j];
                if h0 & h1 == 0 && (h0 | h1) & board_mask == 0 {
                    let outcome = match ranks[P0][i].cmp(&ranks[P1][j]) {
                        std::cmp::Ordering::Greater => 0,
                        std::cmp::Ordering::Equal => 1,
                        std::cmp::Ordering::Less => 2,
                    };
                    a[i * n + j] = outcome;
                    b[j * m + i] = outcome;
                }
            }
        }
        PerPlayer::new(a, b)
    }

    #[allow(clippy::too_many_arguments)]
    fn build(
        &mut self, built: &PostflopGame, cfg: &PostflopConfig, pipeline: &PayoffPipeline<'_>,
        c: f64, id: NodeId, board: &mut Vec<Card>, contrib: PerPlayer<Chips>, folder: Option<Player>,
    ) {
        let tree = &built.game.tree;
        let node = tree.node(id);
        match node.kind {
            NodeKind::Action => {
                let info = &built.node_info[tree.tags[id as usize] as usize];
                assert_eq!(info.actions.len(), node.num_children as usize);
                for (child, label) in tree.children(id).zip(&info.actions) {
                    let mut next = info.contrib;
                    if label == "call" {
                        let p = node.player;
                        next[p] = cfg.starting_share(p) + next[p.opponent()] - cfg.starting_share(p.opponent());
                    }
                    assert!(label == "fold" || label == "check" || label == "call"
                        || tree.node(child).kind == NodeKind::Action);
                    self.build(built, cfg, pipeline, c, child, board, next,
                        (label == "fold").then_some(node.player));
                }
            }
            NodeKind::Chance => {
                let board_mask = board.iter().copied().map(bit).fold(0, |a, b| a | b);
                let cards = ALL_CARDS.into_iter().filter(|&card| board_mask & bit(card) == 0);
                assert_eq!(node.num_children as usize, 52 - board.len());
                for (i, (child, card)) in tree.children(id).zip(cards).enumerate() {
                    let deal = tree.deal(node, i);
                    assert_eq!(deal.weight, 1.0_f32 / (48 - board.len()) as f32);
                    for p in Player::BOTH {
                        let ReachMap::Mask(m) = deal.maps[p] else { panic!("unmerged chance only") };
                        assert_eq!(tree.masks[m as usize].len(), self.hand_masks[p].len());
                        assert!(tree.masks[m as usize].iter().zip(&self.hand_masks[p])
                            .all(|(&mask, &hand)| mask == if hand & bit(card) == 0 { 1.0 } else { 0.0 }));
                    }
                    board.push(card);
                    self.build(built, cfg, pipeline, c, child, board, contrib, None);
                    board.pop();
                }
            }
            NodeKind::Terminal => {
                let (kind, matrix) = if let Some(folder) = folder {
                    (TerminalKind::Fold { folder }, 0)
                } else {
                    assert_eq!(board.len(), 5);
                    let mask = board.iter().copied().map(bit).fold(0, |a, b| a | b);
                    let m = match self.board_id.get(&mask) {
                        Some(&m) => m,
                        None => {
                            let m = self.matrices.len();
                            self.matrices.push(self.matrix(mask, Some(board)));
                            self.board_id.insert(mask, m);
                            m
                        }
                    };
                    (TerminalKind::Showdown, m)
                };
                let payoff = pipeline.bake(&TerminalDescriptor {
                    kind,
                    street: match board.len() {
                        3 => Street::Flop,
                        4 => Street::Turn,
                        5 => Street::River,
                        _ => unreachable!(),
                    },
                    pot: contrib[P0] + contrib[P1],
                    contrib,
                    stacks_before: PerPlayer::new(cfg.effective_stack + cfg.starting_share(P0),
                                                   cfg.effective_stack + cfg.starting_share(P1)),
                });
                for u in [payoff.win_p0, payoff.tie, payoff.win_p1] {
                    self.terminal_error = self.terminal_error.max((u[P0] + u[P1] - c).abs());
                }
                self.leaves[id as usize] = Some(Leaf { matrix, payoff });
            }
        }
    }

    fn br(&self, solver: &P1Solver) -> [f64; 2] {
        let solve = |p: Player| {
            let pass = Br { exact: self, solver, sum: sum(solver), p };
            let root = &solver.game().root_ranges;
            let reach = root[p.opponent()].iter().map(|&x| f64::from(x)).collect::<Vec<_>>();
            let mut values = vec![0.0; root[p].len()];
            pass.visit(0, &reach, &mut values, &mut Work::default(), true);
            values.iter().zip(&root[p]).map(|(&v, &r)| v * f64::from(r)).sum::<f64>()
                / self.normalizer
        };
        let (a, b) = rayon::join(|| solve(P0), || solve(P1));
        [a, b]
    }
}

#[derive(Default)]
struct Work(Vec<Vec<f64>>);
impl Work {
    fn take(&mut self, n: usize) -> Vec<f64> {
        let mut v = self.0.pop().unwrap_or_default();
        v.resize(n, 0.0);
        v.fill(0.0);
        v
    }
    fn put(&mut self, v: Vec<f64>) {
        self.0.push(v);
    }
}

struct Br<'a> {
    exact: &'a Exact,
    solver: &'a P1Solver,
    sum: &'a [f32],
    p: Player,
}
impl Br<'_> {
    fn visit(&self, id: NodeId, opp: &[f64], out: &mut [f64], work: &mut Work, parallel: bool) {
        if opp.iter().all(|&w| w == 0.0) {
            return;
        }
        let tree = &self.solver.game().tree;
        let node = tree.node(id);
        match node.kind {
            NodeKind::Terminal => {
                let leaf = self.exact.leaves[id as usize].unwrap();
                let u = [leaf.payoff.win_p0[self.p], leaf.payoff.tie[self.p], leaf.payoff.win_p1[self.p]];
                for (dst, row) in out.iter_mut().zip(self.exact.matrices[leaf.matrix][self.p].chunks_exact(opp.len())) {
                    *dst = row.iter().zip(opp).filter(|&(o, _)| *o != 3)
                        .map(|(&o, &r)| u[o as usize] * r).sum();
                }
            }
            NodeKind::Action => {
                let mut child = work.take(out.len());
                let own = node.player == self.p;
                if own {
                    // Values may all be negative, in particular at earlier checkpoints.
                    out.fill(f64::NEG_INFINITY);
                    for id in tree.children(id) {
                        child.fill(0.0);
                        self.visit(id, opp, &mut child, work, parallel);
                        for (dst, &v) in out.iter_mut().zip(&child) { *dst = dst.max(v); }
                    }
                } else {
                    let r = tree.storage_ref(node);
                    let mut total = work.take(opp.len());
                    let mut next = work.take(opp.len());
                    let rows = self.sum[r.offset..r.offset + r.len()].chunks_exact(opp.len());
                    for row in rows.clone() {
                        for (t, &w) in total.iter_mut().zip(row) { *t += f64::from(w); }
                    }
                    for (id, row) in tree.children(id).zip(rows) {
                        for (((dst, &w), &t), &r) in next.iter_mut().zip(row).zip(&total).zip(opp) {
                            *dst = r * if t > 0.0 { f64::from(w) / t } else { 1.0 / f64::from(node.num_children) };
                        }
                        child.fill(0.0);
                        self.visit(id, &next, &mut child, work, parallel);
                        for (dst, &v) in out.iter_mut().zip(&child) { *dst += v; }
                    }
                    work.put(next);
                    work.put(total);
                }
                work.put(child);
            }
            NodeKind::Chance => {
                let mask = |i, p| match tree.deal(node, i).maps[p] {
                    ReachMap::Mask(m) => tree.masks[m as usize].as_slice(),
                    _ => unreachable!("unmerged chance only"),
                };
                let weight = 1.0 / f64::from(node.num_children - 4);
                let visit = |w: &mut Work, i, child: &mut [f64]| {
                    let mut next = w.take(opp.len());
                    for ((dst, &r), &m) in next.iter_mut().zip(opp).zip(mask(i, self.p.opponent())) {
                        *dst = r * f64::from(m);
                    }
                    self.visit(node.first_child + i as u32, &next, child, w, false);
                    w.put(next);
                };
                let reduce = |i, child: &[f64], out: &mut [f64]| {
                    for ((dst, &v), &m) in out.iter_mut().zip(child).zip(mask(i, self.p)) {
                        *dst += weight * v * f64::from(m);
                    }
                };
                let indices = 0..node.num_children as usize;
                if parallel {
                    // Indexed collection keeps card order, not task completion order.
                    let rows: Vec<_> = indices.into_par_iter().map_init(Work::default, |w, i| {
                        let mut child = vec![0.0; out.len()];
                        visit(w, i, &mut child);
                        child
                    }).collect();
                    for (i, child) in rows.iter().enumerate() { reduce(i, child, out); }
                } else {
                    let mut child = work.take(out.len());
                    for i in indices {
                        child.fill(0.0);
                        visit(work, i, &mut child);
                        reduce(i, &child, out);
                    }
                    work.put(child);
                }
            }
        }
    }
}

fn sum(solver: &P1Solver) -> &[f32] {
    let StorageArrays::F32 { strategy_sum, .. } = solver.storage().arrays() else { unreachable!() };
    strategy_sum
}

struct Seat {
    spans: Vec<Range<usize>>,
    len: usize,
    saved: Vec<f32>,
    score: f64,
    age: u64,
}
impl Seat {
    fn new(solver: &P1Solver, p: Player) -> Self {
        let tree = &solver.game().tree;
        let mut spans: Vec<Range<usize>> = tree.nodes.iter()
            .filter(|node| node.kind == NodeKind::Action && node.player == p)
            .map(|node| { let r = tree.storage_ref(node); r.offset..r.offset + r.len() })
            .collect();
        spans.sort_unstable_by_key(|r| r.start);
        let mut merged: Vec<Range<usize>> = Vec::new();
        for span in spans {
            if let Some(last) = merged.last_mut().filter(|r| r.end == span.start) {
                last.end = span.end;
            } else {
                merged.push(span);
            }
        }
        let len = merged.iter().map(Range::len).sum();
        Self { spans: merged, len, saved: Vec::new(), score: f64::INFINITY, age: 0 }
    }
    fn update(&mut self, score: f64, age: u64, sum: &[f32]) -> usize {
        if score >= self.score { return 0; } // keep earliest on ties
        self.score = score;
        self.age = age;
        self.saved.clear();
        self.saved.reserve_exact(self.len);
        for span in &self.spans { self.saved.extend_from_slice(&sum[span.clone()]); }
        self.len * size_of::<f32>()
    }
    fn swap(&mut self, arena: &mut [f32]) {
        let mut saved = self.saved.as_mut_slice();
        for span in &self.spans {
            let (row, rest) = saved.split_at_mut(span.len());
            row.swap_with_slice(&mut arena[span.clone()]);
            saved = rest;
        }
        assert!(saved.is_empty());
    }
}

fn swap(solver: &mut P1Solver, seats: &mut [Seat; 2]) {
    let iteration = solver.iteration();
    solver.restore_stream(iteration, |storage| {
        let StorageArraysMut::F32 { strategy_sum, .. } = storage.arrays_mut() else { unreachable!() };
        for seat in seats.iter_mut().filter(|s| s.age != iteration) { seat.swap(strategy_sum); }
        Ok::<_, std::convert::Infallible>(())
    }).unwrap();
}

#[derive(Clone, Copy)]
struct Stock {
    ev: [f64; 2],
    gain: [f64; 2],
    br: [f64; 2],
}
impl Stock {
    fn get(solver: &P1Solver) -> Self {
        let (ev, gain) = solver.evaluate();
        let ev_for_gain = if solver.game().zero_sum { -ev[P0] } else { ev[P1] };
        Self { ev: pair(ev), gain: pair(gain), br: [ev[P0] + gain[P0], ev_for_gain + gain[P1]] }
    }
    fn half(self) -> f64 { (self.gain[0] + self.gain[1]) / 2.0 }
    fn json(self, pot: f64) -> Value {
        json!({"ev_bb": self.ev, "gain_bb": self.gain, "br_bb": self.br, "pct_pot": self.half() / pot * 100.0})
    }
}

fn max_err(a: [f64; 2], b: [f64; 2]) -> f64 {
    (a[0] - b[0]).abs().max((a[1] - b[1]).abs())
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    ensure!(args.len() == 2, "usage: p1_seat_portfolio_1122 CONFIG FIXED_INTERVAL|auto");
    rayon::ThreadPoolBuilder::new().num_threads(2).build()?.install(|| run(Path::new(&args[0]), &args[1]))
}

fn run(path: &Path, cadence: &str) -> Result<()> {
    let started = Instant::now();
    let p = prepare::prepare(&std::fs::read_to_string(path)?, path)?;
    let doc = &p.document.spot;
    let pipeline = p.payoff.pipeline();
    ensure!(doc.profile.is_none() && pipeline.rake.is_free()
        && matches!(doc.economics.utility, economics::UtilityConfig::ChipEv), "unlocked zero-rake cash only");
    let settings = &p.settings.solver;
    ensure!(matches!(settings.algorithm, Algorithm::Dcfr { .. }) && settings.storage == StorageKind::F32
        && settings.cfr_precision == CfrPrecision::F32 && !p.config.iso_merging, "require unmerged f32 DCFR");
    let offset = p.payoff.ev_offset();
    let c = f64::from(p.config.pot.0) / p.config.scale.chips_per_bb() as f64 - offset[P0] - offset[P1];
    let pot = hu_postflop::input::resolve_target(doc, "100%pot")?;
    let target = p.target.context("configure a target for auto cadence")?;
    let cap = settings.stop.max_iterations;
    let cadence = if cadence == "auto" { CheckEvery::Auto } else {
        let n: u64 = cadence.parse()?;
        ensure!(n > 0, "positive cadence required");
        CheckEvery::Fixed(n)
    };
    let stock_started = Instant::now();
    let built = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
    let tree_sec = stock_started.elapsed().as_secs_f64();
    let started_exact = Instant::now();
    let exact = Exact::new(&built, &p.config, pipeline, c);
    let exact_init_sec = started_exact.elapsed().as_secs_f64();
    ensure!(exact.terminal_error <= 1e-11 * pot, "nonconstant terminal payoff sum");
    ensure!(!built.game.zero_sum || c.abs() <= 1e-11 * pot, "stock zero-sum accounting requires zero offset");
    let solver_init = Instant::now();
    let mut solver = P1Solver::new(built.game, hu_postflop::run::schedule(&settings.algorithm), Some(cap));
    drop(built.node_info);
    solver.set_cfr_precision(settings.cfr_precision);
    solver.set_par(ParConfig { chance_depth: settings.parallel.chance_depth, min_children: settings.parallel.min_children });
    let solver_init_sec = solver_init.elapsed().as_secs_f64();
    let setup = Instant::now();
    let mut seats = [Seat::new(&solver, P0), Seat::new(&solver, P1)];
    let seat_init_sec = setup.elapsed().as_secs_f64();
    assert_eq!(seats[0].len + seats[1].len, sum(&solver).len());
    let tol = pot * 2e-6;
    let mut out = io::BufWriter::new(io::stdout().lock());
    writeln!(out, "{}", json!({"type": "meta", "config": path, "cadence": cadence, "threads": 2,
        "cap": cap, "auto_target_bb": target, "targets_pct_pot": TARGETS, "seat_order": ["OOP", "IP"],
        "engine_zero_sum": solver.game().zero_sum, "payoff_sum_bb": c, "terminal_sum_max_abs_err_bb": exact.terminal_error,
        "pot_bb": pot, "spr": f64::from(p.config.effective_stack.0) / f64::from(p.config.pot.0),
        "board": p.config.board.iter().map(ToString::to_string).collect::<Vec<_>>(),
        "nodes": solver.game().tree.nodes.len(), "chance_edges": solver.game().tree.deals.len(),
        "hands": pair(solver.game().tree.root_dims), "incumbent_bytes": seats.each_ref().map(|s| s.len * size_of::<f32>()),
        "abs_tolerance_bb": tol, "exact_init_sec": exact_init_sec, "seat_init_sec": seat_init_sec,
        "prepare_sec": stock_started.duration_since(started).as_secs_f64(), "tree_sec": tree_sec,
        "solver_init_sec": solver_init_sec }))?;
    out.flush()?;
    let mut history = Vec::new();
    let mut proxy = [(f64::INFINITY, 0_u64); 2];
    let mut last: Option<([u64; 2], Stock)> = None;
    let mut audited = false;
    while solver.iteration() < cap {
        let i = hu_postflop::run::next_evaluation(&history, Some(target), solver.iteration(), cap, cadence);
        let t = Instant::now();
        solver.run(i - solver.iteration());
        let cfr_sec = t.elapsed().as_secs_f64();
        let t = Instant::now();
        let stock = Stock::get(&solver);
        let stock_sec = t.elapsed().as_secs_f64();
        history.push((i, stock.half()));
        let t = Instant::now();
        let exact_br = exact.br(&solver);
        let exact_br_sec = t.elapsed().as_secs_f64();
        let br_error = max_err(exact_br, stock.br);
        ensure!(br_error <= tol, "stock vs exact f64 BR at {i}: {br_error:e} BB");
        let t = Instant::now();
        let copies = [seats[0].update(exact_br[1], i, sum(&solver)), seats[1].update(exact_br[0], i, sum(&solver))];
        let copy_sec = t.elapsed().as_secs_f64();
        for seat in 0..2 {
            if stock.br[1 - seat] < proxy[seat].0 { proxy[seat] = (stock.br[1 - seat], i); }
        }
        let age = [seats[0].age, seats[1].age];
        let split = age[0] != age[1];
        let chosen = [seats[1].score, seats[0].score];
        let certified = (chosen[0] + chosen[1] - c) / 2.0;
        let mut swap_sec = 0.0;
        let mut mixed_sec = 0.0;
        let mut audit_sec = 0.0;
        let mut audit_err = None;
        let mixed = match last {
            Some((a, cached)) if a == age => cached,
            _ if age == [i, i] => stock,
            _ => {
                let audit_now = split && !audited;
                // Check both the independently recomputed mixed BR and the exact
                // restoration of the training sums once, outside candidate timings.
                let before = audit_now.then(|| sum_bits(&solver));
                let t = Instant::now();
                swap(&mut solver, &mut seats);
                swap_sec += t.elapsed().as_secs_f64();
                let t = Instant::now();
                let e = Stock::get(&solver);
                mixed_sec = t.elapsed().as_secs_f64();
                if audit_now {
                    let t = Instant::now();
                    audit_err = Some(max_err(exact.br(&solver), chosen));
                    audit_sec = t.elapsed().as_secs_f64();
                }
                let t = Instant::now();
                swap(&mut solver, &mut seats);
                swap_sec += t.elapsed().as_secs_f64();
                if let Some(before) = before {
                    ensure!(sum_bits(&solver) == before && solver.iteration() == i, "training state changed at {i}");
                    ensure!(audit_err.unwrap() <= 4e-13 * pot, "independent mixed BR identity at {i}");
                    audited = true;
                }
                e
            }
        };
        last = Some((age, mixed));
        let mix_br_error = max_err(chosen, mixed.br);
        let mix_cert_error = (certified - mixed.half()).abs();
        let mix_sum_error = (mixed.ev[0] + mixed.ev[1] - c).abs();
        let stock_sum_error = (stock.ev[0] + stock.ev[1] - c).abs();
        ensure!([mix_br_error, mix_cert_error, mix_sum_error, stock_sum_error].into_iter().all(|e| e <= tol),
            "stock mix disagrees at {i}: BR {mix_br_error:e}, certificate {mix_cert_error:e}, EV sums {mix_sum_error:e}/{stock_sum_error:e}");
        writeln!(out, "{}", json!({"type": "check", "i": i, "stock": stock.json(pot), "mixed": mixed.json(pot),
            "ages": age, "stock_proxy_ages": [proxy[0].1, proxy[1].1], "exact_br_bb": exact_br,
            "incumbent_br_bb": chosen, "certificate_pct_pot": certified / pot * 100.0,
            "error_bb": {"stock_br": br_error, "mixed_br": mix_br_error, "mixed_half": mix_cert_error,
                "stock_ev_sum": stock_sum_error, "mixed_ev_sum": mix_sum_error, "exact_mixed_br": audit_err},
            "capture_bytes": copies, "sec": {"cfr": cfr_sec, "stock": stock_sec, "exact_br": exact_br_sec,
                "capture": copy_sec, "swap": swap_sec, "verify_mixed": mixed_sec, "audit_br_only": audit_sec} }))?;
        out.flush()?;
    }
    writeln!(out, "{}", json!({"type": "stop", "i": cap, "reason": "iteration_cap", "split_audited": audited}))?;
    Ok(())
}

fn sum_bits(solver: &P1Solver) -> blake3::Hash {
    let mut h = blake3::Hasher::new();
    for &v in sum(solver) { h.update(&v.to_le_bytes()); }
    h.finalize()
}
