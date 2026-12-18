//! Experiment bridge; all inference after injection uses the unlocked stock EV/BR engine.
use anyhow::{Context, Result, bail, ensure};
use hu_engine::{F32Storage, NodeId, NodeKind, PublicTree, ReachMap, Solver, Storage, StorageArrays, StorageArraysMut, StorageOps, StorageRef, TerminalEvaluator};
use hu_postflop::{PostflopEvaluator, PostflopGame, artifact, checkpoint, input, prepare, run};
use nlh::iso::{Board, DealGroup, SuitPerm, all_suit_perms, deal_groups_with, orbit_perms, permute_card, permute_combo, stabilizer};
use nlh::script::Condition;
use nlh::{Card, NUM_COMBOS, PerPlayer, Player, Range, combo_cards, rank_of};
use serde_json::{Value, json};
use std::collections::{BTreeMap, HashSet};
use std::path::Path;
use toml_edit::{DocumentMut, value};

#[path = "../orbit-path-lookup-20261122/audit.rs"]
mod path_audit;

type Stock = Solver<PostflopEvaluator, F32Storage>;
const ID: SuitPerm = [0, 1, 2, 3];
const P0: Player = Player::P0;
const P1: Player = Player::P1;

fn compose(a: SuitPerm, b: SuitPerm) -> SuitPerm { b.map(|s| a[s as usize]) }
fn inverse(p: SuitPerm) -> SuitPerm {
    let mut out = ID;
    for (i, s) in p.into_iter().enumerate() { out[s as usize] = i as u8; }
    out
}
fn on(p: SuitPerm, c: Card) -> Card { permute_card(&p, c) }
fn mask(c: Card) -> u64 { 1 << c.index() }
fn holes(c: u16) -> [Card; 2] { let (a, b) = combo_cards(c as usize); [a, b] }
fn allowed(r: &PerPlayer<Range>) -> Vec<SuitPerm> {
    all_suit_perms().into_iter().filter(|p| (0..NUM_COMBOS).all(|combo| {
        let m = permute_combo(p, combo);
        Player::BOTH.into_iter().all(|s| r[s].weight(combo).to_bits() == r[s].weight(m).to_bits())
    })).collect()
}
fn full_ranges(doc: &spot::Document) -> Result<PerPlayer<Range>> {
    let s = &doc.spot;
    let oop = s.context.oop.as_ref().context("missing OOP")?.seat;
    let ip = s.context.ip.as_ref().context("missing IP")?.seat;
    Ok(PerPlayer::new(s.ranges[oop].text.parse()?, s.ranges[ip].text.parse()?))
}
fn admitted(c: &Condition<spot::TreeVar>) -> bool {
    use spot::TreeVar::{Donk, Spr};
    match c {
        Condition::Const(_) => true,
        Condition::Truth(v) | Condition::Compare { var: v, .. } | Condition::Member { var: v, .. } => matches!(v, Donk | Spr),
        Condition::Not(a) => admitted(a),
        Condition::And(a,b) | Condition::Or(a,b) => admitted(a) && admitted(b),
    }
}

#[derive(Clone, Copy, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
struct Cards { cards: [Card; 5], len: usize }
impl Cards {
    fn new(cards: &[Card]) -> Self {
        let mut out = Self { cards: [Card::from_index(0); 5], len: cards.len() };
        out.cards[..out.len].copy_from_slice(cards);
        out
    }
    fn add(mut self, c: Card) -> Self { self.cards[self.len] = c; self.len += 1; self }
    fn slice(&self) -> &[Card] { &self.cards[..self.len] }
    fn board(&self) -> Board { Board::new(&self.cards[..3], &self.cards[3..self.len]) }
    fn mapped(&self, p: SuitPerm) -> Board {
        let cards = self.cards.map(|c| on(p, c));
        Board::new(&cards[..3], &cards[3..self.len])
    }
    fn strings(&self) -> Vec<String> { self.slice().iter().map(ToString::to_string).collect() }
    fn mask(&self) -> u64 { self.slice().iter().fold(0, |m, &c| m | mask(c)) }
}

struct Chart { groups: Vec<DealGroup>, by_card: [usize; 52], gauges: [SuitPerm; 52] }
impl Chart {
    fn new(cards: Cards, allowed: &[SuitPerm], iso: bool) -> Self {
        let b = cards.board();
        let group = if iso { allowed } else { &std::slice::from_ref(&ID)[..] };
        let stab: Vec<_> = stabilizer(&b).into_iter().filter(|p| group.contains(p)).collect();
        let groups = deal_groups_with(&b, &[], group);
        let mut by_card = [usize::MAX; 52];
        let mut gauges = [ID; 52];
        for (i, g) in groups.iter().enumerate() {
            let ps = orbit_perms(&stab, g.representative, &g.members);
            for (&m, p) in g.members.iter().zip(ps) { by_card[m.index()] = i; gauges[m.index()] = p; }
        }
        Self { groups, by_card, gauges }
    }
}

struct Side {
    game: PostflopGame,
    root: Cards,
    iso: bool,
    allowed: Vec<SuitPerm>,
    charts: BTreeMap<Cards, Chart>,
}
impl Side {
    fn build(p: &prepare::Prepared, iso: bool) -> Result<Self> {
        let mut cfg = p.config.clone();
        cfg.iso_merging = iso;
        let allowed = allowed(&cfg.ranges); // stock in-tree symmetry uses blocked weights
        let game = hu_postflop::try_build_postflop_game(&cfg, p.payoff.pipeline())?;
        Ok(Self { game, root: Cards::new(&cfg.board), iso, allowed, charts: BTreeMap::new() })
    }
    fn visit(&mut self, board: Cards, node: NodeId) -> Result<()> {
        let t = &self.game.game.tree;
        let n = t.node(node);
        match n.kind {
            NodeKind::Chance => {
                self.charts.entry(board).or_insert_with(|| Chart::new(board, &self.allowed, self.iso));
                let chart = &self.charts[&board];
                ensure!(chart.groups.len() == n.num_children as usize, "unexpected chance count at {node}, {:?}", board.strings());
                let paths: Vec<_> = t.children(node).zip(chart.groups.iter().map(|g| board.add(g.representative))).collect();
                for (child, b) in paths { self.visit(b, child)?; }
            }
            NodeKind::Action => {
                let info = &self.game.node_info[t.tags[node as usize] as usize];
                let cards = info.history.split('[').skip(1).map(|s| s.split_once(']').unwrap().0.parse::<Card>())
                    .collect::<std::result::Result<Vec<_>, _>>()?;
                ensure!(cards == board.slice()[self.root.len..], "builder history mismatch at {node}, {} vs {:?}", info.history, board.strings());
                for child in self.game.game.tree.children(node) { self.visit(board, child)?; }
            }
            NodeKind::Terminal => {}
        }
        Ok(())
    }
    fn tree(&self) -> &PublicTree { &self.game.game.tree }
    fn hands(&self, p: Player) -> &[u16] { self.game.game.evaluator.hands.combos(p) }
    fn local(&self, p: Player, h: u16, perm: SuitPerm) -> Result<usize> {
        self.game.game.evaluator.hands.local(p, permute_combo(&perm, h as usize)).context("mapped combo missing")
    }
}

fn map_hands(a: &Side, b: &Side, p: SuitPerm) -> Result<PerPlayer<Vec<usize>>> {
    let map = |seat| -> Result<Vec<usize>> {
        let mut seen = vec![false; b.hands(seat).len()];
        let mut mapped = Vec::with_capacity(seen.len());
        for (i, &h) in a.hands(seat).iter().enumerate() {
            let j = b.local(seat, h, p)?;
            ensure!(!std::mem::replace(&mut seen[j], true), "duplicate mapped combo");
            ensure!(a.game.game.root_ranges[seat][i].to_bits() == b.game.game.root_ranges[seat][j].to_bits(), "mapped root weight differs");
            mapped.push(j);
        }
        ensure!(seen.into_iter().all(|v| v), "missing mapped combo");
        Ok(mapped)
    };
    Ok(PerPlayer::new(map(P0)?, map(P1)?))
}

fn matrix(tree: &PublicTree, map: ReachMap, dim: usize) -> Result<Vec<(usize, usize, u32)>> {
    let mut entries: Vec<_> = match map {
        ReachMap::Mask(i) => {
            let mask = &tree.masks[i as usize];
            ensure!(mask.len() == dim, "invalid mask dimension");
            mask.iter().enumerate().filter(|(_, w)| **w != 0.).map(|(i, w)| (i, i, w.to_bits())).collect()
        }
        ReachMap::Transition(i) => {
            let t = &tree.transitions[i as usize];
            ensure!(t.in_dim as usize == dim && t.out_dim as usize == dim, "invalid transition dimension");
            t.entries.iter().map(|&(i,j,w)| (i as usize,j as usize,w.to_bits())).collect()
        }
        ReachMap::Identity => bail!("unexpected identity chance edge"),
    };
    entries.sort_unstable();
    Ok(entries)
}
fn matrix_expected(s: &Side, seat: Player, chart: &Chart, group: &DealGroup) -> Result<Vec<(usize, usize, u32)>> {
    let rep = group.representative;
    let w = (1. / group.members.len() as f32).to_bits();
    let mut out = Vec::new();
    for &m in &group.members {
        for (j, &h) in s.hands(seat).iter().enumerate() {
            if !holes(h).contains(&rep) {
                out.push((s.local(seat, h, chart.gauges[m.index()])?, j, w));
            }
        }
    }
    out.sort_unstable();
    Ok(out)
}

struct Edge<'a> { side: &'a Side, node: NodeId, board: Cards, pos: usize }
impl Edge<'_> {
    fn chart(&self) -> &Chart { &self.side.charts[&self.board] }
    fn group(&self) -> &DealGroup { &self.chart().groups[self.pos] }
    fn deal(&self) -> &hu_engine::Deal { self.side.tree().deal(self.side.tree().node(self.node), self.pos) }
    fn child(&self) -> NodeId { self.side.tree().node(self.node).first_child + self.pos as u32 }
}

#[derive(Clone, Copy)]
struct Decision { source: NodeId, target: NodeId, perm: SuitPerm, board: Cards }
struct Walk<'a> {
    a: &'a Side, b: &'a Side,
    hands: BTreeMap<SuitPerm, PerPlayer<Vec<usize>>>,
    visited_a: Vec<bool>, visited_b: Vec<bool>,
    maps_a: HashSet<(Cards, usize, ReachMapKey, usize)>, maps_b: HashSet<(Cards, usize, ReachMapKey, usize)>,
    commute: HashSet<(Cards, Cards, usize, usize, SuitPerm, SuitPerm)>,
    terminal_charts: HashSet<(Cards, Cards, SuitPerm)>,
    decisions: Vec<Decision>, counts: [usize; 3], by_street: [usize; 3],
    edge_count: usize, merged_edges: usize, recanonicalized_edges: usize,
    terminal_cells: usize, private_matchup_cells: usize,
    obstructed_edges: usize, first_gauge_obstruction: Option<Value>,
    compare_terminals: bool,
}
#[derive(Clone, Copy, Hash, Eq, PartialEq)]
struct ReachMapKey(bool, u32);
impl Walk<'_> {
    fn run<'a>(a: &'a Side, b: &'a Side, perm: SuitPerm, compare_terminals: bool) -> Result<Walk<'a>> {
        let mut walk = Walk { a, b, hands: BTreeMap::new(), visited_a: vec![false; a.tree().nodes.len()],
            visited_b: vec![false; b.tree().nodes.len()], maps_a: HashSet::new(), maps_b: HashSet::new(),
            commute: HashSet::new(), terminal_charts: HashSet::new(), decisions: Vec::new(), counts: [0; 3],
            by_street: [0; 3], edge_count: 0, merged_edges: 0, recanonicalized_edges: 0, terminal_cells: 0,
            private_matchup_cells: 0, obstructed_edges: 0, first_gauge_obstruction: None, compare_terminals };
        ensure!(a.root.mapped(perm) == b.root.board(), "ordered board prefix not mapped");
        ensure!((a.game.game.normalizer - b.game.game.normalizer).abs() <= 1e-10 && a.game.game.zero_sum == b.game.game.zero_sum,
            "mapped root joint mass or zero-sum convention differs");
        walk.node(0, 0, a.root, b.root, perm)?;
        ensure!(walk.visited_a.iter().all(|&x| x) && walk.visited_b.iter().all(|&x| x), "tree coverage incomplete");
        Ok(walk)
    }
    fn hmap(&mut self, perm: SuitPerm) -> Result<&PerPlayer<Vec<usize>>> {
        if let std::collections::btree_map::Entry::Vacant(e) = self.hands.entry(perm) {
            e.insert(map_hands(self.a, self.b, perm)?);
        }
        Ok(&self.hands[&perm])
    }
    fn node(&mut self, i: NodeId, j: NodeId, ac: Cards, bc: Cards, perm: SuitPerm) -> Result<()> {
        let a = *self.a.tree().node(i);
        let b = *self.b.tree().node(j);
        ensure!(a.kind == b.kind, "node kind mismatch at {i}:{j}, {:?}:{:?}", ac.strings(), bc.strings());
        let lift = self.a.iso && !self.b.iso;
        let seen = std::mem::replace(&mut self.visited_a[i as usize], true);
        ensure!((lift || !seen) && !std::mem::replace(&mut self.visited_b[j as usize], true), "duplicate node {i}:{j}");
        self.hmap(perm)?;
        match a.kind {
            NodeKind::Action => {
                let ai = &self.a.game.node_info[self.a.tree().tags[i as usize] as usize];
                let bi = &self.b.game.node_info[self.b.tree().tags[j as usize] as usize];
                ensure!(a.player == b.player && ai.street == bi.street && ai.contrib == bi.contrib && ai.actions == bi.actions,
                    "action menu/actor/pot mismatch at {} versus {}", ai.history, bi.history);
                let ra = self.a.tree().storage_ref(&a); let rb = self.b.tree().storage_ref(&b);
                ensure!(ra.num_hands == rb.num_hands && ra.num_actions == rb.num_actions, "storage shape mismatch");
                self.decisions.push(Decision { source: i, target: j, perm, board: bc });
                self.counts[0] += 1;
                self.by_street[ac.len - 3] += 1;
                for (l,r) in self.a.tree().children(i).zip(self.b.tree().children(j)) { self.node(l, r, ac, bc, perm)?; }
            }
            NodeKind::Chance => {
                self.counts[1] += 1;
                let ag = &self.a.charts[&ac]; let bg = &self.b.charts[&bc];
                if !lift { ensure!(ag.groups.len() == bg.groups.len(), "degree mismatch at {i}:{j}"); }
                for (pos, group) in bg.groups.iter().enumerate() {
                    let rep = group.representative;
                    let original = on(inverse(perm), rep);
                    let left_pos = ag.by_card[original.index()];
                    let x = Edge { side: self.a, node: i, board: ac, pos: left_pos };
                    let y = Edge { side: self.b, node: j, board: bc, pos };
                    let next_perm = compose(perm, ag.gauges[original.index()]);
                    if !lift {
                        let mut members: Vec<_> = x.group().members.iter().map(|&c| on(perm,c)).collect();
                        members.sort_unstable();
                        ensure!(members == group.members, "chance orbit mismatch at {i}:{j}");
                    }
                    self.edge_count += 1;
                    self.merged_edges += usize::from(x.group().members.len() > 1);
                    self.recanonicalized_edges += usize::from(ag.gauges[original.index()] != ID);
                    self.edge(&x, &y, perm, next_perm, lift)?;
                    self.node(x.child(), y.child(), ac.add(x.group().representative), bc.add(rep), next_perm)?;
                }
            }
            NodeKind::Terminal => {
                self.counts[2] += 1;
                if self.terminal_charts.insert((ac, bc, perm)) { self.matchups(ac, bc, perm)?; }
                if self.compare_terminals { self.terminal(a.aux, b.aux, perm, ac, bc)?; }
            }
        }
        Ok(())
    }
    fn edge(&mut self, x: &Edge<'_>, y: &Edge<'_>, perm: SuitPerm, next: SuitPerm, lift: bool) -> Result<()> {
        for (e, cache) in [(x, &mut self.maps_a), (y, &mut self.maps_b)] {
            let n = e.group().members.len();
            let denom = if e.board.len == 3 { 45.0 } else { 44.0 };
            ensure!(e.deal().weight == n as f32 / denom, "chance multiplicity/denominator differs at {}", e.node);
            for seat in Player::BOTH {
                let map = e.deal().maps[seat];
                let key = match map {
                    ReachMap::Mask(id) if n == 1 => ReachMapKey(false, id),
                    ReachMap::Transition(id) if n > 1 => ReachMapKey(true, id),
                    _ => bail!("unexpected reach-map kind at {}", e.node),
                };
                if cache.insert((e.board, e.pos, key, seat.index())) {
                    ensure!(matrix(e.side.tree(), map, e.side.hands(seat).len())? == matrix_expected(e.side, seat, e.chart(), e.group())?,
                        "stock transition differs from stock ISO card witness at node {}, {:?}", e.node, e.board.strings());
                }
            }
        }
        if lift || !self.commute.insert((x.board,y.board,x.pos,y.pos,perm,next)) { return Ok(()); }
        // Independent chart selection need not intertwine the two raw operators for an arbitrary,
        // non-stabilizer-invariant input vector. Record the smallest scalar obstruction.
        for seat in Player::BOTH {
            let (m0,m1) = (&self.hands[&perm][seat], &self.hands[&next][seat]);
            let mut lhs: Vec<_> = matrix(x.side.tree(), x.deal().maps[seat], m0.len())?.into_iter()
                .map(|(i,j,w)| (m0[i],m1[j],w)).collect();
            lhs.sort_unstable();
            let rhs = matrix(y.side.tree(), y.deal().maps[seat], m0.len())?;
            if lhs == rhs { continue; }
            self.obstructed_edges += 1;
            if self.first_gauge_obstruction.is_none() {
                let ((i,j,w1),(k,l,w2)) = lhs.iter().zip(&rhs).find(|(a,b)|a!=b).context("distinct matrix lengths")?;
                self.first_gauge_obstruction = Some(json!({"source_node":x.node,"member_node":y.node,
                    "source_prefix":x.board.strings(),"member_prefix":y.board.strings(),"seat":seat.index(),
                    "source_representative":x.group().representative.to_string(),"member_representative":y.group().representative.to_string(),
                    "source_group":x.group().members.iter().map(ToString::to_string).collect::<Vec<_>>(),
                    "member_group":y.group().members.iter().map(ToString::to_string).collect::<Vec<_>>(),
                    "first_sorted_entry_mapped_source":[self.b.hands(seat)[*i] as u64,self.b.hands(seat)[*j] as u64,*w1 as u64],
                    "first_sorted_entry_literal_member":[self.b.hands(seat)[*k] as u64,self.b.hands(seat)[*l] as u64,*w2 as u64],
                    "prefix_witness_cdhs":perm,"child_witness_cdhs":next}));
            }
        }
        Ok(())
    }
    fn matchups(&mut self, ac: Cards, bc: Cards, perm: SuitPerm) -> Result<()> {
        ensure!(ac.mapped(perm) == bc.board(), "terminal board not mapped");
        let h = &self.hands[&perm];
        let cards = |s: &Side, p| s.hands(p).iter().map(|&c| holes(c)).collect::<Vec<_>>();
        let a = PerPlayer::new(cards(self.a,P0),cards(self.a,P1));
        let b = PerPlayer::new(cards(self.b,P0),cards(self.b,P1));
        let bits = |cs: &[Card;2]| mask(cs[0]) | mask(cs[1]);
        let am = ac.mask(); let bm = bc.mask();
        for seat in Player::BOTH {
            for (i, ca) in a[seat].iter().enumerate() {
                let cb = b[seat][h[seat][i]];
                ensure!((bits(ca)&am==0)==(bits(&cb)&bm==0), "terminal blocker differs");
                if ac.len == 5 && bits(ca)&am==0 {
                    ensure!(rank_of(ac.slice().iter().copied().chain(*ca)) == rank_of(bc.slice().iter().copied().chain(cb)), "terminal hand rank differs");
                }
            }
        }
        for (i, l) in a[P0].iter().enumerate() {
            for (j, r) in a[P1].iter().enumerate() {
                ensure!((bits(l)&bits(r)==0) == (bits(&b[P0][h[P0][i]])&bits(&b[P1][h[P1][j]])==0), "terminal hole-pair overlap differs");
                self.private_matchup_cells += 1;
            }
        }
        Ok(())
    }
    fn terminal(&mut self, ai: u32, bi: u32, perm: SuitPerm, ac: Cards, bc: Cards) -> Result<()> {
        let h = &self.hands[&perm];
        for p in Player::BOTH {
            let l = h[p].len(); let r = h[p.opponent()].len();
            let (mut x,mut y,mut out_a,mut out_b) = (vec![0.;r],vec![0.;r],vec![0.;l],vec![0.;l]);
            for (j,&k) in h[p.opponent()].iter().enumerate() {
                x[j]=1.; y[k]=1.; out_a.fill(0.); out_b.fill(0.);
                self.a.game.game.evaluator.eval(ai,p,&x,&mut out_a);
                self.b.game.game.evaluator.eval(bi,p,&y,&mut out_b);
                for (i,&m) in h[p].iter().enumerate() {
                    ensure!(out_a[i] == out_b[m], "terminal basis mismatch {ai}:{bi}, {:?}:{:?}, seat {p:?}, hands {i}:{j}, utility {}:{}",
                        ac.strings(),bc.strings(),out_a[i],out_b[m]);
                }
                self.terminal_cells += l;
                x[j]=0.; y[k]=0.;
            }
        }
        Ok(())
    }
    fn stats(&self) -> Value {
        json!({"action_chance_terminal_nodes": self.counts,"actions_flop_turn_river":self.by_street,
            "chance_edges":self.edge_count,"source_merged_edges":self.merged_edges,"nonidentity_chance_recanonicalizations":self.recanonicalized_edges,
            "distinct_source_stock_reach_maps_verified":self.maps_a.len(),"distinct_member_stock_reach_maps_verified":self.maps_b.len(),
            "distinct_chance_charts_compared":self.commute.len(),"noncommuting_charts_seat_count":self.obstructed_edges,
            "first_noncommuting_basis_witness":self.first_gauge_obstruction,
            "terminal_basis_values_compared":self.terminal_cells,"private_pair_compatibilities_compared":self.private_matchup_cells})
    }
    fn copy(&self, source: &[f32]) -> Vec<f32> {
        let mut out = vec![0.;self.b.tree().storage_len];
        for Decision {source: i,target:j,perm,..} in &self.decisions {
            let na = self.a.tree().node(*i); let nb = self.b.tree().node(*j);
            let a = self.a.tree().storage_ref(na); let b = self.b.tree().storage_ref(nb);
            let map = &self.hands[perm][na.player]; let h = map.len();
            for d in 0..a.num_actions as usize {
                for (k,&l) in map.iter().enumerate() { out[b.offset+d*h+l]=source[a.offset+d*h+k]; }
            }
        }
        out
    }
}

fn raw_avg(s: &Stock) -> &[f32] {
    let StorageArrays::F32 { strategy_sum, .. } = s.storage().arrays() else { unreachable!() };
    strategy_sum
}
fn inject(s: &mut Stock, data: &[f32]) -> Result<()> {
    s.restore_stream(0, |storage| {
        let StorageArraysMut::F32 { strategy_sum, .. } = storage.arrays_mut() else { unreachable!() };
        strategy_sum.copy_from_slice(data);
        Ok(())
    })
}
fn score(s: &Stock, p: &prepare::Prepared) -> Value {
    let ev = Player::BOTH.map(|seat| s.expected_value(seat));
    let br = Player::BOTH.map(|seat| s.best_response_value(seat));
    let offset = p.payoff.ev_offset();
    let gain = [br[0] - ev[0], br[1] - ev[1]];
    let (dual_ev, dual_gain) = s.evaluate();
    json!({"iterations":s.iteration(),"ev_bb":[ev[0]+offset[P0],ev[1]+offset[P1]],
        "br_bb":[br[0]+offset[P0],br[1]+offset[P1]],"gain_bb":gain,"nashconv_bb":gain[0]+gain[1],
        "fused_ev_bb":[dual_ev[P0]+offset[P0],dual_ev[P1]+offset[P1]],"fused_gain_bb":dual_gain.0,
        "fused_nashconv_bb":dual_gain[P0]+dual_gain[P1]})
}
fn stock(side: Side, p: &prepare::Prepared) -> Stock {
    let mut s = Stock::new(side.game.game, run::schedule(&p.settings.solver.algorithm), Some(p.settings.solver.stop.max_iterations));
    s.set_cfr_precision(input::CfrPrecision::F64);
    s
}
fn solve_frozen(side: Side, p: &prepare::Prepared, policy: &[f32]) -> Result<Value> {
    let mut s = stock(side,p);
    inject(&mut s,policy)?;
    Ok(score(&s,p))
}
fn inline_cash(raw: &str) -> Result<DocumentMut> {
    let d: DocumentMut=raw.parse()?;
    let field=|table,key| d.get(table).and_then(|v|v.get(key));
    ensure!(d.get("profile").is_none() && field("tree","script").and_then(|s|s.as_str()).is_some(), "external tree or profile");
    ensure!(field("meta","derived_from").is_none(), "derived ranges are outside this experiment");
    ensure!(field("economics","kind").and_then(|s|s.as_str())==Some("cash"), "cash only");
    Ok(d)
}
fn same_input(a: &str,b: &str) -> Result<()> {
    let normalize = |raw: &str| -> Result<String> {
        let mut d=inline_cash(raw)?;
        d["spot"]["board"] = value("common");
        Ok(d.to_string())
    };
    ensure!(normalize(a)? == normalize(b)?, "different source config other than literal board");
    Ok(())
}
fn decode(loaded: &artifact::LoadedSol, side: &Side) -> Result<Vec<f32>> {
    let t = side.tree(); let o = &loaded.game.tree;
    let view = loaded.view();
    let idx = hu_postflop::index::GameIndex::from_game(&side.game.game, &side.game.node_info,
        loaded.nlh.0.context.street, loaded.config.scale, loaded.config.chip_rounding);
    let rebuilt = hu_postflop::index::TreeView {tree:t,index:&idx};
    ensure!(t.nodes.len()==o.nodes.len() && t.storage_len==o.storage_len && t.deals.len()==o.deals.len(), "artifact tree shape differs");
    for seat in Player::BOTH {
        ensure!(side.hands(seat)==view.hands().combos(seat) && side.game.game.root_ranges[seat]==view.root_ranges()[seat], "artifact root supports differ");
    }
    for (a,b) in t.deals.iter().zip(&o.deals) {
        ensure!(a.weight==b.weight && a.maps==b.maps, "artifact chance maps differ");
    }
    let mut buf=vec![0.;t.storage_len];
    for (i,(a,b)) in t.nodes.iter().zip(&o.nodes).enumerate() {
        let id = i as NodeId;
        ensure!((a.kind,a.player,a.num_children,a.first_child,a.aux)==(b.kind,b.player,b.num_children,b.first_child,b.aux), "artifact node identity differs at {i}");
        if a.kind != NodeKind::Action { continue; }
        ensure!(rebuilt.street(id)==view.street(id) && rebuilt.actions(id)==view.actions(id)
            && rebuilt.history(id)==view.history(id) && rebuilt.pot(id)==view.pot(id), "artifact decision identity differs at {i}");
        let s = t.storage_ref(a);
        let other = o.storage_ref(b);
        ensure!((s.offset,s.num_actions,s.num_hands)==(other.offset,other.num_actions,other.num_hands), "artifact strategy layout differs at {i}");
        let row = loaded.stored_strategy(id)?.with_context(|| format!("artifact missing action strategy {i}"))?;
        ensure!(row.iter().all(|x|x.is_finite()&&*x>=0.&&*x<=1.), "invalid quantized strategy {i}");
        buf[s.offset..s.offset+s.len()].copy_from_slice(&row);
    }
    Ok(buf)
}
fn input_witness(pa: &spot::Document, pb: &spot::Document) -> Result<(Vec<SuitPerm>, SuitPerm)> {
    for p in [pa,pb] {
        let s=input::Settings::parse(&p.spot,&p.solver,&p.output)?;
        ensure!(p.spot.product==spot::Product::HuPostflop && p.spot.profile.is_none() && s.solver.stop.target.is_none()
            && p.spot.run.max_time_seconds.is_none() && s.solver.storage==input::StorageChoice::F32
            && matches!(s.solver.stop.check_every,input::CheckEvery::Fixed(_))
            && p.spot.tree.compiled.rules.iter().all(|r|admitted(&r.condition)), "unsupported transfer configuration");
        input::lower(&p.spot,&s)?;
        input::NlhPayoff::new(&p.spot)?;
    }
    let a = Cards::new(&pa.spot.context.board); let b = Cards::new(&pb.spot.context.board);
    let ra=full_ranges(pa)?;
    let rb=full_ranges(pb)?;
    ensure!(Player::BOTH.into_iter().all(|s| ra[s].weights().iter().zip(rb[s].weights())
        .all(|(l,r)|l.to_bits()==r.to_bits())), "full weighted range bytes differ");
    let group = allowed(&ra);
    let perm = group.iter().copied().find(|&p| a.mapped(p)==b.board()).context("no full weighted-range-preserving suit witness")?;
    Ok((group,perm))
}

fn checkpoint_identity(cr: &checkpoint::CheckpointReader, p: &prepare::Prepared) -> Result<()> {
    ensure!(cr.mode==checkpoint::CheckpointMode::WholeTree && cr.iteration==p.settings.solver.stop.max_iterations
        && cr.config_hash==prepare::compatibility_hash(&p.effective)? && cr.frequency_lambdas.is_empty(),
        "checkpoint identity mismatch");
    Ok(())
}

fn index(side: &Side, p: &prepare::Prepared) -> hu_postflop::index::GameIndex {
    hu_postflop::index::GameIndex::from_game(&side.game.game, &side.game.node_info,
        p.document.spot.context.street, p.config.scale, p.config.chip_rounding)
}
fn requested(view: hu_postflop::index::TreeView<'_>, history: &str) -> Result<NodeId> {
    view.node_by_history(if history=="root" {""} else {history}).context("invalid literal action history")
}
fn combo(text: &str) -> Result<[Card;2]> {
    ensure!(text.is_ascii() && text.len()==4, "expected one concrete combo e.g. QcQd");
    let (a,b): (Card,Card)=(text[..2].parse()?,text[2..].parse()?);
    ensure!(a!=b, "duplicate card in concrete combo");
    Ok([a,b])
}
fn probabilities(s: &Stock, node: NodeId, local: usize) -> Vec<f32> {
    let n = s.game().tree.storage_ref(s.game().tree.node(node));
    s.average_strategy_at(node).into_iter().skip(local).step_by(n.num_hands as usize).collect()
}
enum Source {
    Checkpoint(checkpoint::CheckpointReader),
    Solution(Box<artifact::LoadedSol>, String),
}
impl Source {
    fn open(path: &Path, packed: bool) -> Result<Self> {
        if !packed {
            return Ok(Self::Checkpoint(checkpoint::CheckpointReader::open(path)?));
        }
        let raw=hu_postflop::sol::read_sol_config(path)?;
        inline_cash(&raw)?;
        let sol=artifact::load_sol(path,0,None)?;
        ensure!(sol.mode==hu_postflop::sol::StreetsStored::Full, "full representative .sol required; no-rivers is incomplete");
        Ok(Self::Solution(Box::new(sol),raw))
    }
    fn config(&self) -> Result<&str> {
        match self {
            Self::Checkpoint(cr) => cr.config_toml.as_deref().context("checkpoint lacks embedded config"),
            Self::Solution(_,raw) => Ok(raw),
        }
    }
}
fn query_inputs(source: &str, member: &str, path: &Path) -> Result<(spot::Document, spot::Document, SuitPerm)> {
    inline_cash(source)?;
    inline_cash(member)?;
    let a = spot::Document::parse_embedded(source, Path::new("embedded.toml"))?;
    let b = spot::Document::parse(member, path)?;
    let without_operations = |doc: &spot::Document| -> Result<String> {
        let mut d: DocumentMut = doc.normalize(&input::P1Sections)?.parse()?;
        d.remove("run");
        d["solver"].as_table_like_mut().context("missing normalized solver settings")?.remove("stop");
        Ok(d.to_string())
    };
    same_input(&without_operations(&a)?, &without_operations(&b)?)?;
    let (_, perm) = input_witness(&a, &b)?;
    Ok((a, b, perm))
}

fn solution_identity(sol: &artifact::LoadedSol, source: &spot::Document) -> Result<()> {
    let s = input::Settings::parse(&source.spot, &source.solver, &source.output)?;
    let (spot, actual) = &sol.nlh;
    let declared = input::Solver {
        storage: input::Storage::F32, iso_merging: s.solver.iso_merging, cfr_precision: s.solver.cfr_precision,
        algorithm: s.solver.algorithm, stop: s.solver.stop, parallel: s.solver.parallel,
    };
    ensure!(sol.board == source.spot.context.board && spot.profile.is_none() && sol.profile.is_none()
        && sol.meta.storage == "f32" && sol.meta.iterations == declared.stop.max_iterations
        && declared == actual.solver && s.output == actual.output, "solution artifact identity mismatch");
    // The stock index attaches the actual loaded spot. Bind it to the header text
    // used to validate the witness even though the stock APIs open the file twice.
    let loaded = spot::Document { spot: spot.clone(), solver: source.solver.clone(),
        output: source.output.clone(), warnings: Vec::new() };
    ensure!(loaded.normalize(&input::P1Sections)? == source.normalize(&input::P1Sections)?,
        "solution artifact configuration changed during load");
    Ok(())
}

// One verified artifact/member binding. Only the stock packed-chunk cache lives
// across requests; the public path, its gauge and private lookup are per query.
struct PackedQuery {
    sol: Box<artifact::LoadedSol>,
    member: Cards,
    root_perm: SuitPerm,
    stock_sym: Vec<SuitPerm>,
}

struct PackedDecision {
    id: NodeId,
    source: Cards,
    member: Cards,
    perm: SuitPerm,
    literal_history: String,
}

struct PackedBlock {
    values: Vec<f32>,
    shape: StorageRef,
}
impl PackedBlock {
    fn row(&self, local: usize) -> impl Iterator<Item = f32> + '_ {
        let n = self.shape.num_actions;
        let column = self.values.iter().skip(local).step_by(self.shape.num_hands as usize);
        // Values were validated nonnegative below. Match F32Storage's f64
        // sum in action order and f64 division, but only for the selected hand.
        let total = column.clone().map(|&v| v as f64).sum::<f64>();
        column.map(move |&v| if total > 0.0 { (v as f64 / total) as f32 } else { 1.0 / n as f32 })
    }
}

impl PackedQuery {
    fn open(member_path: &Path, path: &Path) -> Result<(Self, String, String)> {
        let Source::Solution(sol, source_raw) = Source::open(path, true)? else { unreachable!() };
        let member_raw = std::fs::read_to_string(member_path)?;
        let (source, member, root_perm) = query_inputs(&source_raw, &member_raw, member_path)?;
        solution_identity(&sol, &source)?;
        let stock_sym = if sol.config.iso_merging {
            // The game builder uses *board-blocked* weights and numeric
            // equality, not the pre-blocking bitwise root witness above.
            all_suit_perms().into_iter().filter(|p| (0..NUM_COMBOS).all(|h| {
                let m = permute_combo(p, h);
                Player::BOTH.into_iter().all(|s| sol.config.ranges[s].weight(h) == sol.config.ranges[s].weight(m))
            })).collect()
        } else {
            vec![ID]
        };
        let member = Cards::new(&member.spot.context.board);
        Ok((Self { sol, member, root_perm, stock_sym }, source_raw, member_raw))
    }

    fn decision(&self, history: &str) -> Result<PackedDecision> {
        let config = &self.sol.config;
        let selector = if history == "root" { "" } else { history };
        for tokens in nlh::selector::selector_history_steps(selector, config.scale, hu_engine::MAX_TREE_DEPTH) {
            if let Some(d) = self.walk(&tokens)? {
                ensure!(self.sol.game.tree.node(d.id).kind == NodeKind::Action, "invalid literal action history");
                return Ok(d);
            }
        }
        bail!("invalid literal action history: {history:?}")
    }

    fn walk(&self, tokens: &[&str]) -> Result<Option<PackedDecision>> {
        let mut d = PackedDecision {
            id: 0, source: Cards::new(&self.sol.board), member: self.member,
            perm: self.root_perm, literal_history: String::new(),
        };
        let view = self.sol.view();
        let mut actor = P0; // Stock starts each betting street OOP, then alternates.
        for token in tokens {
            let node = view.tree.node(d.id);
            match node.kind {
                NodeKind::Action => {
                    ensure!(node.player == actor, "wrong actor in stored action path at {}", d.id);
                    let config = &self.sol.config;
                    let mut actions = view.actions(d.id).into_iter().enumerate().filter_map(|(pos, label)| {
                        let actual = nlh::selector::history_token(label);
                        nlh::selector::history_token_matches(&actual, token, config.scale, config.chip_rounding)
                            .then_some((pos, actual))
                    });
                    let Some((pos, actual)) = actions.next() else { return Ok(None) };
                    ensure!(actions.next().is_none(), "colliding stored action selectors at {}", d.id);
                    d.id = node.first_child + pos as NodeId;
                    d.literal_history.push_str(&actual);
                    actor = actor.opponent();
                }
                NodeKind::Chance => {
                    let Some(card) = token.strip_prefix('[').and_then(|s| s.strip_suffix(']'))
                        .and_then(|s| s.parse::<Card>().ok()) else { return Ok(None) };
                    if d.member.len >= 5 || d.member.mask() & mask(card) != 0 {
                        return Ok(None);
                    }
                    // All-in runouts have no later betting decision, and
                    // may have opaque dealN branches with no indexed card.
                    if view.tree.node(node.first_child).kind != NodeKind::Action { return Ok(None); }
                    let (child, rep, q) = self.deal(d.id, d.source, on(inverse(d.perm), card))?;
                    d.id = child;
                    d.source = d.source.add(rep);
                    d.member = d.member.add(card);
                    d.perm = compose(d.perm, q);
                    ensure!(d.source.mapped(d.perm) == d.member.board(), "composed gauge does not map the dealt board");
                    d.literal_history.push_str(&format!("[{card}]"));
                    actor = P0;
                }
                NodeKind::Terminal => return Ok(None),
            }
        }
        let node = view.tree.node(d.id);
        ensure!(node.kind != NodeKind::Action || node.player == actor, "wrong actor in stored action path at {}", d.id);
        Ok(Some(d))
    }

    fn deal(&self, id: NodeId, board: Cards, card: Card) -> Result<(NodeId, Card, SuitPerm)> {
        let view = self.sol.view();
        let node = view.tree.node(id);
        let board = board.board();
        let groups = deal_groups_with(&board, &[], &self.stock_sym);
        let group = groups.iter().find(|g| g.members.contains(&card)).context("literal card absent from stock chance chart")?;
        ensure!(node.num_children as usize == groups.len(), "stored chance degree disagrees with stock chart at {id}");

        // Bind the chart's representatives to *actual* indexed edges; the
        // chart's ordinal alone is not evidence of what the artifact deals.
        let mut reps = [None; 52];
        for g in &groups { reps[g.representative.index()] = Some(g.members.len() > 1); }
        let mut selected = None;
        for (pos, child) in view.tree.children(id).enumerate() {
            let label = view.chance_label(id, pos);
            let plain = label.strip_suffix('*').unwrap_or(&label);
            let rep = plain.parse::<Card>().with_context(|| format!("missing indexed card at chance {id}:{pos}"))?;
            ensure!(reps[rep.index()].take() == Some(plain.len() != label.len())
                && view.tree.node(child).kind == NodeKind::Action, "invalid or colliding stored deal at {id}:{pos}");
            if rep == group.representative { selected = Some((pos, child)); }
        }
        let (pos, child) = selected.context("missing indexed representative deal")?;
        let stab: Vec<_> = stabilizer(&board).into_iter().filter(|p| self.stock_sym.contains(p)).collect();
        let gauges = orbit_perms(&stab, group.representative, &group.members);
        verify_packed_deal(view.tree, view.hands(), id, pos, board.flop.len() + board.later.len(), group, &gauges)?;
        let q = gauges[group.members.binary_search(&card).expect("selected group contains card")];
        Ok((child, group.representative, q))
    }

    fn private(&self, d: &PackedDecision, cards: [Card; 2], expected: Option<usize>) -> Result<(Player, usize, usize)> {
        let view = self.sol.view();
        let seat = view.tree.node(d.id).player;
        ensure!(expected.is_none_or(|p| seat.index() == p), "wrong actor: expected seat {}, found {}", expected.unwrap_or_default(), seat.index());
        let hand_mask = mask(cards[0]) | mask(cards[1]);
        ensure!(hand_mask & d.member.mask() == 0, "requested combo blocked by member board");
        let h = permute_combo(&inverse(d.perm), nlh::combo_index(cards[0], cards[1]));
        ensure!(holes(h as u16).iter().all(|&c| mask(c) & d.source.mask() == 0), "mapped combo blocked by source board");
        let i = view.hands().local(seat, h).context("combo outside acting player's range")?;
        ensure!(view.root_ranges()[seat].get(i).is_some_and(|&w| w > 0.0), "mapped combo has no stock root support");
        Ok((seat, h, i))
    }

    fn block(&self, id: NodeId) -> Result<PackedBlock> {
        let tree = &self.sol.game.tree;
        let node = tree.node(id);
        let shape = tree.storage_ref(node);
        ensure!(shape.num_hands as usize == self.sol.view().hands().len(node.player)
            && shape.num_actions == node.num_children && shape.num_actions > 0 && shape.num_hands > 0,
            "stored action shape disagrees with compact support");
        let values = self.sol.stored_strategy(id)?.context("missing stored action block")?;
        ensure!(values.len() == shape.len() && values.iter().all(|x| x.is_finite() && (0.0..=1.0).contains(x)),
            "invalid quantized strategy");
        Ok(PackedBlock { values, shape })
    }

    fn answer(&self, history: &str, text: &str, expected: Option<usize>) -> Result<Value> {
        let d = self.decision(history)?;
        let (seat, h, local) = self.private(&d, combo(text)?, expected)?;
        let view = self.sol.view();
        let p = self.block(d.id)?.row(local).collect();
        Ok(query_result([&self.sol.board, self.member.slice()], history, &d.literal_history, text,
            &view.history(d.id), h, self.root_perm, d.perm, seat, view.actions(d.id), p, self.sol.meta.iterations, true))
    }
}

fn verify_packed_deal(tree: &PublicTree, hands: &hu_postflop::PostflopHands, id: NodeId, pos: usize,
    board_len: usize, group: &DealGroup, gauges: &[SuitPerm]) -> Result<()> {
    let deal = tree.deal(tree.node(id), pos);
    let count = group.members.len();
    let rep = group.representative;
    ensure!(deal.weight == count as f32 / (48 - board_len) as f32, "invalid stored deal weight at {id}:{pos}");
    for seat in Player::BOTH {
        let combos = hands.combos(seat);
        match deal.maps[seat] {
            ReachMap::Mask(i) if count == 1 => {
                let actual = &tree.masks[i as usize];
                ensure!(actual.len() == combos.len() && actual.iter().zip(combos).all(|(&v,&h)| {
                    v == if holes(h).contains(&rep) { 0.0 } else { 1.0 }
                }), "invalid stored deal mask at {id}:{pos}, {seat:?}");
            }
            ReachMap::Transition(i) if count > 1 => {
                let t = &tree.transitions[i as usize];
                ensure!(t.in_dim as usize == combos.len() && t.out_dim as usize == combos.len(), "invalid stored deal dimensions at {id}:{pos}");
                let mut entries = t.entries.iter();
                let weight = 1.0 / count as f32;
                // Check both seats against the stock member-major tuples,
                // including multiplicities when different gauges fix a hand.
                for q in gauges {
                    for (out, &h) in combos.iter().enumerate() {
                        if holes(h).contains(&rep) { continue; }
                        let input = hands.local(seat, permute_combo(q, h as usize)).context("stock deal support not closed")?;
                        ensure!(entries.next() == Some(&(input as u32, out as u32, weight)),
                            "invalid stored deal transition at {id}:{pos}, {seat:?}");
                    }
                }
                ensure!(entries.next().is_none(), "extra stored deal transition entries at {id}:{pos}");
            }
            _ => bail!("invalid stored deal map kind at {id}:{pos}, {seat:?}"),
        }
    }
    Ok(())
}

fn query_batch(member_path: &Path, sol_path: &Path, queries_path: &Path) -> Result<Value> {
    let input: Value = serde_json::from_slice(&std::fs::read(queries_path)?)?;
    let rows = input.as_array().filter(|a| !a.is_empty()).context("expected a nonempty JSON query array")?;
    let (q, _, _) = PackedQuery::open(member_path, sol_path)?;
    let answers = rows.iter().enumerate().map(|(i, row)| {
        let answer = || -> Result<Value> {
            ensure!(row.as_object().is_some_and(|obj| obj.len() == 3), "expected history, combo and seat");
            let history = row["history"].as_str().context("expected a history string")?;
            let cards = row["combo"].as_str().context("expected a combo string")?;
            let seat = row["seat"].as_u64().filter(|&x| x <= 1).context("expected seat 0 (OOP) or 1 (IP)")?;
            q.answer(history, cards, Some(seat as usize))
        };
        answer().with_context(|| format!("batch query {}", i + 1))
    }).collect::<Result<Vec<_>>>()?;
    Ok(json!({"member_config":member_path, "source_artifact":sol_path, "answers":answers}))
}

// Normalize only the requested action block, using the same averaging as Solver.
fn root_block(sol: &artifact::LoadedSol, id: NodeId) -> Result<Vec<f32>> {
    let tree = &sol.game.tree;
    let r = tree.storage_ref(tree.node(id));
    let mut values = sol.stored_strategy(id)?.context("missing stored action block")?;
    ensure!(values.iter().all(|x| x.is_finite() && (0.0..=1.0).contains(x)), "invalid quantized strategy");
    let r = StorageRef { offset: 0, index: 0, ..r };
    let mut storage = F32Storage::new(r.len(), 1);
    storage.seed_strategy(r, 0, &values);
    storage.average_strategy(r, 0, &mut values);
    Ok(values)
}

fn query_result(boards: [&[Card]; 2], history: &str, member_history: &str, text: &str, source_history: &str,
    h: usize, root: SuitPerm, path: SuitPerm, seat: Player, labels: Vec<&str>, p: Vec<f32>, iter: u64, packed: bool) -> Value {
    let cards = |board: &[Card]| board.iter().map(ToString::to_string).collect::<Vec<_>>();
    json!({"source_board":cards(boards[0]),"member_board":cards(boards[1]),"requested_history":history,
        "literal_member_history":member_history,"requested_combo":text,"source_history":source_history,
        "source_combo":holes(h as u16).map(|c|c.to_string()),"source_to_member_root_cdhs":root,
        "source_to_member_at_node_cdhs":path,"seat":seat.index(),"actions":labels,"probabilities":p,
        "reference_literal_expanded_probabilities":null,
        "origin":if packed {"representative full .sol u16-decoded and stock-normalized strategy"}
                 else {"representative checkpoint native weighted-average strategy"},
        "source_representation":if packed {"full-sol-u16"} else {"checkpoint-f32"},
        "source_iterations":iter,"member_training_iterations":0})
}

fn audit_root(sol: &artifact::LoadedSol, member: &Stock, idx: &hu_postflop::index::GameIndex, perm: SuitPerm) -> Result<Value> {
    let source = sol.view();
    let game = member.game();
    let view = hu_postflop::index::TreeView { tree: &game.tree, index: idx };
    let mut nodes = 0;
    let mut rows = 0;
    let mut values = 0;
    let mut single = 0;
    for id in 0..game.tree.nodes.len() as NodeId {
        let node = game.tree.node(id);
        if node.kind != NodeKind::Action || view.street(id) != view.street(0) { continue; }
        let history = view.history(id);
        let src = requested(source, &history)?;
        let other = source.tree.node(src);
        let r = source.tree.storage_ref(other);
        ensure!(source.street(src) == source.street(0) && other.player == node.player
            && source.actions(src) == view.actions(id), "root-street decision labels/actor mismatch at {history}");
        let got = root_block(sol, src)?;
        let want = member.average_strategy_at(id);
        let hands = game.evaluator.hands.combos(node.player);
        for (j, &h) in hands.iter().enumerate() {
            let i = source.hands().local(node.player, permute_combo(&inverse(perm), h as usize)).context("audit combo missing")?;
            for k in 0..r.num_actions as usize {
                ensure!(got[k*r.num_hands as usize+i].to_bits() == want[k*hands.len()+j].to_bits(),
                    "root-street strategy mismatch at {history}, combo {h}");
                values += 1;
            }
            rows += 1;
        }
        nodes += 1;
        single += usize::from(r.num_actions == 1);
    }
    ensure!(nodes > 0, "no root-street decisions audited");
    Ok(json!({"root_street_decisions":nodes,"private_rows":rows,"action_probabilities":values,"single_action_decisions":single}))
}

fn query(member_path: &Path, path: &Path, history: &str, text: &str, audit: bool, packed: bool, all_root: bool) -> Result<Value> {
    let src = Source::open(path, packed)?;
    let raw = src.config()?;
    let member_raw = std::fs::read_to_string(member_path)?;
    let (source_doc, _, perm) = query_inputs(raw, &member_raw, member_path)?;
    if let Source::Solution(sol, _) = &src { solution_identity(sol, &source_doc)?; }
    let pa = prepare::prepare(raw, Path::new("embedded.toml"))?;
    let pb = prepare::prepare(&member_raw, member_path)?;
    let cards=combo(text)?;
    let mut a=Side::build(&pa,pa.config.iso_merging)?;
    let mut b=Side::build(&pb,false)?; // select actual card labels, not quotient branch ids
    a.visit(a.root,0)?;
    b.visit(b.root,0)?;
    let ia=index(&a,&pa); let ib=index(&b,&pb);
    let va=hu_postflop::index::TreeView {tree:a.tree(),index:&ia};
    let vb=hu_postflop::index::TreeView {tree:b.tree(),index:&ib};
    let node=requested(vb,history)?;
    let walk=Walk::run(&a,&b,perm,false)?;
    let decision=walk.decisions.iter().find(|d|d.target==node).context("literal decision not covered")?;
    ensure!(cards.iter().all(|c|!decision.board.slice().contains(c)), "requested combo blocked by member board");
    let seat=b.tree().node(node).player;
    let member_combo=nlh::combo_index(cards[0],cards[1]);
    let member_local=b.local(seat,member_combo as u16,ID).context("combo outside acting player's range")?;
    let source_combo=permute_combo(&inverse(decision.perm),member_combo);
    let source_local=a.local(seat,source_combo as u16,ID)?;
    let source_node=decision.source;
    let source_history=va.history(source_node);
    let member_history=vb.history(node);
    let labels: Vec<_>=vb.actions(node).into_iter().map(str::to_owned).collect();
    let root_boards=[a.root,b.root];
    let path_perm=decision.perm;
    drop(walk);
    // Audit uses the independent two-stage frozen lift path checked by replay.
    let mut direct_audit=None;
    let (iter, cr, sol) = match src {
        Source::Checkpoint(cr) => {
            checkpoint_identity(&cr, &pa)?;
            (cr.iteration, Some(cr), None)
        }
        Source::Solution(sol, _) => (sol.meta.iterations, None, Some(sol)),
    };
    let policy = sol.as_ref().map(|sol| decode(sol, &a)).transpose()?;
    let (source_side, audit_side) = if audit {
        (Side::build(&pa,pa.config.iso_merging)?,Some(a))
    } else { (a,None) };
    let mut source=stock(source_side,&pa);
    match cr {
        Some(cr) => source.restore_stream(iter,|s|cr.read_storage(s))?,
        None => inject(&mut source,policy.as_deref().context("missing decoded policy")?)?,
    }
    let values=probabilities(&source,source_node,source_local);
    if let Some(a)=audit_side {
        let mut x=Side::build(&pa,false)?;
        x.visit(x.root,0)?;
        let lift=Walk::run(&a,&x,ID,false)?.copy(raw_avg(&source));
        let direct=Walk::run(&x,&b,perm,false)?.copy(&lift);
        let mut replayed=stock(b,&pb);
        inject(&mut replayed,&direct)?;
        let member_values=probabilities(&replayed,node,member_local);
        ensure!(member_values==values && replayed.iteration()==0, "query disagrees with independent literal policy expansion");
        if all_root {
            let sol = sol.as_deref().context("root-street audit needs full .sol")?;
            return audit_root(sol, &replayed, &ib, perm);
        }
        direct_audit=Some(member_values);
    }
    let mut result = query_result(root_boards.each_ref().map(Cards::slice), history, &member_history, text,
        &source_history, source_combo, perm, path_perm, seat, labels.iter().map(String::as_str).collect(),
        values, iter, packed);
    result["reference_literal_expanded_probabilities"] = json!(direct_audit);
    Ok(result)
}

fn main() -> Result<()> {
    let argv: Vec<_> = std::env::args_os().skip(1).collect();
    rayon::ThreadPoolBuilder::new().num_threads(1).build()?.install(|| {
        let mode=argv.first().and_then(|s|s.to_str()).unwrap_or("");
        if mode == "query-sol" {
            ensure!((5..=6).contains(&argv.len()), "usage: transfer query-sol MEMBER.toml REP.sol HISTORY COMBO [SEAT]");
            let (q, _, _) = PackedQuery::open(Path::new(&argv[1]), Path::new(&argv[2]))?;
            let text = |i: usize| argv[i].to_str().context("invalid query encoding");
            let seat = if argv.len() == 6 {
                Some(match text(5)? { "0" => 0, "1" => 1, _ => bail!("expected seat 0 (OOP) or 1 (IP)") })
            } else { None };
            println!("{}", serde_json::to_string(&q.answer(text(3)?, text(4)?, seat)?)?);
            return Ok(());
        }
        if matches!(mode, "query-sol-batch" | "query-sol-path-audit") {
            let result = if mode == "query-sol-batch" {
                ensure!(argv.len() == 4, "usage: transfer query-sol-batch MEMBER.toml REP.sol QUERIES.json");
                query_batch(Path::new(&argv[1]), Path::new(&argv[2]), Path::new(&argv[3]))?
            } else {
                ensure!(argv.len() == 3, "usage: transfer query-sol-path-audit MEMBER.toml REP.sol");
                path_audit::run(Path::new(&argv[1]), Path::new(&argv[2]))?
            };
            println!("{}", serde_json::to_string(&result)?);
            return Ok(());
        }
        if matches!(mode,"query"|"query-audit"|"query-sol-audit"|"query-sol-root-audit") {
            ensure!(argv.len()==5,"usage: transfer (query|query-sol) MEMBER.toml REP_ARTIFACT HISTORY COMBO");
            let q=query(Path::new(&argv[1]),Path::new(&argv[2]),argv[3].to_str().context("invalid history encoding")?,
                argv[4].to_str().context("invalid combo encoding")?,mode.ends_with("-audit"),mode.starts_with("query-sol"),
                mode=="query-sol-root-audit")?;
            println!("{}",serde_json::to_string(&q)?);
            return Ok(());
        }
        ensure!(argv.len()==4,"usage: transfer REP.toml MEMBER.toml REP.ckpt REP.sol");
        go(&argv)
    })
}
fn go(argv: &[std::ffi::OsString]) -> Result<()> {
    let paths: Vec<_> = argv.iter().map(Path::new).collect();
    let raw = [std::fs::read_to_string(paths[0])?,std::fs::read_to_string(paths[1])?];
    same_input(&raw[0],&raw[1])?;
    let pa = prepare::prepare(&raw[0], paths[0])?;
    let pb = prepare::prepare(&raw[1], paths[1])?;
    let (group,perm)=input_witness(&pa.document,&pb.document)?;
    let a_board = Cards::new(&pa.config.board); let b_board = Cards::new(&pb.config.board);
    let mut a = Side::build(&pa,pa.config.iso_merging)?;
    let mut b = Side::build(&pb,pb.config.iso_merging)?;
    a.visit(a.root,0)?;
    b.visit(b.root,0)?;
    let qmap = Walk::run(&a,&b,perm,true)?;
    let q = qmap.stats();
    let mut qa = Side::build(&pa,pa.config.iso_merging)?;
    qa.visit(qa.root,0)?;
    let sol_cfg=hu_postflop::sol::read_sol_config(paths[3])?;
    ensure!(prepare::compatibility_hash(&sol_cfg)?==prepare::compatibility_hash(&pa.effective)?, "artifact effective config differs");
    let loaded = artifact::load_sol(paths[3],0,None)?;
    ensure!(loaded.board==pa.config.board && loaded.profile.is_none() && loaded.meta.iterations==pa.settings.solver.stop.max_iterations,
        "artifact board/profile/budget mismatch");
    let quant = decode(&loaded,&a)?;
    let cr = checkpoint::CheckpointReader::open(paths[2])?;
    checkpoint_identity(&cr,&pa)?;
    ensure!(cr.iteration==loaded.meta.iterations, "checkpoint and solution iterations differ");
    let iteration=cr.iteration;
    let mut trained=stock(qa,&pa);
    trained.restore_stream(iteration,|s|cr.read_storage(s))?;
    let native = raw_avg(&trained);
    ensure!(native.iter().all(|v|v.is_finite()&&*v>=0.), "bad checkpoint average storage");
    let qb_native = qmap.copy(native);
    let qb_quant = qmap.copy(&quant);
    let mut da = Side::build(&pa,pa.config.iso_merging)?;
    da.visit(da.root,0)?;
    let aq_native=score(&trained,&pa);
    let aq_quant=solve_frozen(da,&pa,&quant)?;
    let mut qtarget=stock(b,&pb);
    inject(&mut qtarget,&qb_native)?;
    let bq_native=score(&qtarget,&pb);
    inject(&mut qtarget,&qb_quant)?;
    let bq_quant=score(&qtarget,&pb);
    drop(qtarget);
    let mut out=json!({"source_board":a_board.strings(),"member_board":b_board.strings(),"group_size":group.len(),
        "source_to_member_cdhs":perm,"member_to_source_cdhs":inverse(perm),"stock_iso":pa.config.iso_merging,
        "stock_independent_saved_source":{"ev_bb":loaded.meta.ev,"gain_bb":loaded.meta.expl,"nashconv_bb":loaded.meta.nash_conv,"iterations":iteration},
        "root_normalizer":trained.game().normalizer,"root_combos":trained.game().tree.root_dims.0,
        "native_stock_tree_mapping":q,"native_checkpoint":{"source":aq_native,"member":bq_native},
        "decoded_sol_quantized":{"source":aq_quant,"member":bq_quant}});
    if pa.config.iso_merging {
        let mut x=Side::build(&pa,false)?; let mut y=Side::build(&pb,false)?;
        x.visit(x.root,0)?; y.visit(y.root,0)?;
        let lift=Walk::run(&a,&x,ID,false)?;
        let expanded_src=lift.copy(native);
        let lift_stats=lift.stats();
        drop(lift);
        let physical=Walk::run(&x,&y,perm,true)?;
        let expanded_dest=physical.copy(&expanded_src);
        let physical_stats=physical.stats();
        drop(physical);
        // Direct physical-member expansion using its own quotient gauges can differ;
        // report maximum native probability difference on legal hands, not just BR.
        let mut qmember=Side::build(&pb,true)?; qmember.visit(qmember.root,0)?;
        let blift=Walk::run(&qmember,&y,ID,false)?;
        let member_lift_stats=blift.stats();
        let other=blift.copy(&qb_native);
        let mut decisions = vec![None;y.tree().nodes.len()];
        for d in &blift.decisions {
            let info = &y.game.node_info[y.tree().tags[d.target as usize] as usize];
            decisions[d.target as usize] = Some((d.board, info.clone()));
        }
        drop(blift);
        let mut ys=stock(y,&pb);
        inject(&mut ys,&other)?;
        let other_score=score(&ys,&pb);
        let mut differences=0usize; let mut examined=0usize; let mut max=0f32; let mut witness=None;
        let mut state=Vec::with_capacity(ys.game().tree.storage_refs.len());
        for i in 0..ys.game().tree.nodes.len() as NodeId {
            if ys.game().tree.node(i).kind==NodeKind::Action { state.push(ys.average_strategy_at(i)); }
        }
        inject(&mut ys,&expanded_dest)?;
        for (i,old) in (0..ys.game().tree.nodes.len() as NodeId).filter(|&i|ys.game().tree.node(i).kind==NodeKind::Action).zip(state) {
            let n = ys.game().tree.node(i);
            let h = ys.game().evaluator.hands.combos(n.player);
            let (board, info) = decisions[i as usize].as_ref().context("missing literal decision")?;
            let m = board.mask();
            for (slot,(v,w)) in ys.average_strategy_at(i).into_iter().zip(old).enumerate() {
                let hand = holes(h[slot%h.len()]);
                if hand.iter().any(|&c| mask(c)&m!=0) { continue; }
                let d=(v-w).abs(); examined+=1; differences+=usize::from(d>0.);
                if d>max {
                    max=d;
                    witness=Some(json!({"member_board":board.strings(),"history":info.history,
                        "seat":n.player.index(),"combo":hand.map(|c|c.to_string()),
                        "action":info.actions[slot/h.len()],"from_source_literal":v,"from_member_quotient":w}));
                }
            }
        }
        let explicit_dest=score(&ys,&pb);
        drop(ys);
        let explicit_source=solve_frozen(x,&pa,&expanded_src)?;
        out["physical_stock_tree_mapping"]=physical_stats;
        out["source_quotient_to_physical_mapping"]=lift_stats;
        out["member_quotient_to_physical_mapping"]=member_lift_stats;
        out["exact_literal_expansion"]=json!({"source":explicit_source,"member":explicit_dest,
            "member_lifted_from_member_quotient":other_score,"two_lifts_positive_live_probability_deltas":differences,
            "two_lifts_live_probabilities_compared":examined,"two_lifts_max_live_probability_delta":max,
            "two_lifts_max_difference_witness":witness});
    }
    println!("{}",serde_json::to_string(&out)?);
    Ok(())
}
