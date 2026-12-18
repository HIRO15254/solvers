// Appended to the archived river LP bridge's imports, policy install and stock metrics.
use std::{cmp::Ordering, fs, io::{Cursor, Read}};
use nlh::{Card, combo_index, NUM_COMBOS};
use sha2::{Digest, Sha256};

const TAG: &[u8; 8] = b"RNGFIX01";
const POLICY_SHA: &str = "c698c61e32388c5731ed8f8e69a4cfd30ea3839a8643c1c9cdca28904f94cb42";
const CONFIG_SHA: &str = "1d42a4873cbfd17008774c9ca33054386d46bc363aa6b2bf8cb2ede1ab5b8727";
const WS_LIMIT: usize = 512 * 1024 * 1024;

#[derive(Clone, Copy)]
struct Hand { id: u16, cards: [usize; 2], mask: u64, rank: u16, weight: f64 }
impl Hand {
    fn new(id: usize, weight: f64, board: &[Card]) -> Self {
        let (a, b) = combo_cards(id);
        let cards = [a.index(), b.index()];
        Self { id: id as u16, cards, mask: (1 << cards[0]) | (1 << cards[1]),
            rank: rank_of(board.iter().copied().chain([a,b])).0, weight }
    }
}

#[derive(Clone, Copy)]
enum Node {
    Action { actor: usize, count: usize, first: usize, offset: usize },
    Showdown(f64), // signed centered BB per win, tie is zero
    Fold([f64; 2]),
}

fn stock_meta(p: &prepare::Prepared, g: &PostflopGame) -> Result<Vec<Value>> {
    let mut nodes = Vec::new();
    for (i, node) in g.game.tree.nodes.iter().enumerate() {
        nodes.push(match node.kind {
            NodeKind::Action => {
                let info = &g.node_info[g.game.tree.tags[i] as usize];
                json!({"actor": seat(node.player), "children": g.game.tree.children(i as u32).collect::<Vec<_>>(),
                    "history": info.history, "actions": info.actions, "contrib_chips": pair(info.contrib).map(|c| c.0)})
            }
            NodeKind::Terminal => json!(null),
            NodeKind::Chance => bail!("not a fixed river"),
        });
    }
    ensure!(p.estimate.nodes == nodes.len() as u64 && p.estimate.nodes <= MAX_NODES, "unexpected tree size");
    Ok(nodes)
}

fn build(config: &Path, timed: bool) -> Result<(prepare::Prepared, PostflopGame)> {
    let mut text = fs::read_to_string(config)?;
    if timed {
        text = text.replace('\r', "");
        ensure!(format!("{:x}", Sha256::digest(text.as_bytes())) == CONFIG_SHA, "changed frozen fixture");
    }
    let p = prepare::prepare(&text, config)?;
    ensure!(p.config.board.len() == 5 && p.document.spot.profile.is_none() && p.payoff.pipeline().rake.is_free()
        && matches!(p.document.spot.economics.utility, economics::UtilityConfig::ChipEv)
        && p.estimate.threads == 1 && !p.config.iso_merging, "expected unlocked single-thread zero-rake chip-EV river");
    prepare::check_memory_limit(&p)?;
    let g = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
    Ok((p,g))
}

fn source_hands(p: &prepare::Prepared, g: &PostflopGame) -> [Vec<Hand>; 2] {
    [P0,P1].map(|s| g.game.evaluator.hands.combos(s).iter().zip(&g.game.root_ranges[s])
        .map(|(&id,&w)| Hand::new(id as usize, f64::from(w), &p.config.board)).collect())
}

struct Game {
    hands: [Vec<Hand>; 2], nodes: Vec<Node>, policy: Vec<f64>, reaches: [Vec<f64>; 2],
    offset_bb: [f64; 2], pot: f64, source_mass: f64,
}
impl Game {
    fn new(p: &prepare::Prepared, g: &PostflopGame, rows: Vec<PolicyRow<f64>>) -> Result<Self> {
        let hands = source_hands(p,g);
        ensure!(hands.each_ref().map(Vec::len) == [118,129]
            && hands.iter().all(|hs| hs.windows(2).all(|p| p[0].id < p[1].id)), "unexpected source support/order");
        let d = hands.each_ref().map(Vec::len);
        let scale = p.config.scale.chips_per_bb() as f64;
        let pot = f64::from(p.config.pot.0) / scale;
        let offset_bb = pair(p.payoff.ev_offset());
        ensure!(g.game.zero_sum && offset_bb == [pot/2.; 2] && p.config.pot.0 % 2 == 0, "not even, centered, zero-sum cash");
        let tree = &g.game.tree;
        // Tree geometry is built from untouched stock input, not supplied as a free grid.
        let mut nodes = vec![Node::Showdown(f64::NAN); tree.nodes.len()];
        let mut rows = rows.into_iter();
        let mut policy = Vec::new();
        let mut mixed = false;
        for (i,n) in tree.nodes.iter().enumerate() {
            if n.kind == NodeKind::Terminal { continue; }
            ensure!(n.kind == NodeKind::Action, "unexpected chance node");
            let r = tree.storage_ref(n);
            let s = seat(n.player);
            let count = r.num_actions as usize;
            let row = rows.next().context("incomplete frozen policy")?;
            ensure!(row.node as usize == i && row.probabilities.len() == count*d[s], "wrong policy shape");
            ensure!(row.probabilities.iter().all(|x| (0.0..=1.0).contains(x)), "invalid probability");
            for h in 0..d[s] {
                let col = &row.probabilities[h..];
                mixed |= col.iter().step_by(d[s]).filter(|&&x| x > 1e-12).count() > 1;
                ensure!((col.iter().step_by(d[s]).sum::<f64>() - 1.).abs() < 1e-12, "unnormalized frozen policy");
            }
            let info = &g.node_info[tree.tags[i] as usize];
            let contrib = pair(info.contrib).map(|x| x.0);
            let mut children = tree.children(i as u32);
            let first = children.next().context("missing children")? as usize;
            ensure!(std::iter::once(first as u32).chain(children)
                .zip(first..first+count).all(|(a,b)| a as usize == b && b > i), "noncontiguous stock children");
            nodes[i] = Node::Action { actor:s, count, first, offset:policy.len() };
            policy.extend(row.probabilities);
            // Zero rake, no pending root wager and equal starting shares: each
            // terminal pays centered ±(total matched contribution per seat).
            for (a,action) in info.actions.iter().enumerate() {
                let j = first+a;
                if tree.nodes[j].kind != NodeKind::Terminal { continue; }
                nodes[j] = match action.as_str() {
                    "fold" => {
                        ensure!(contrib[s] < contrib[1-s], "fold without a wager");
                        let x = f64::from(contrib[s]) / scale;
                        Node::Fold(if s == 0 { [-x,x] } else { [x,-x] })
                    }
                    "call" => {
                        ensure!(contrib[s] < contrib[1-s], "call without a wager");
                        Node::Showdown(f64::from(contrib[1-s]) / scale)
                    }
                    "check" => {
                        ensure!(contrib[0] == contrib[1], "showdown check with a wager");
                        Node::Showdown(f64::from(contrib[0]) / scale)
                    }
                    _ => bail!("unexpected terminal action {action}"),
                };
            }
        }
        ensure!(rows.next().is_none() && mixed && nodes.iter().all(|n| !matches!(n, Node::Showdown(x) if !x.is_finite())),
            "expected one complete nonuniform policy and a complete tree");
        let mut reaches = std::array::from_fn(|s| vec![0.; nodes.len()*d[s]]);
        // Every target inherits the replaced hand's root weight and policy at
        // every action. Opponent reach at a slot is exactly the same for all targets.
        for s in 0..2 {
            for (i,h) in hands[s].iter().enumerate() { reaches[s][i] = h.weight; }
            let dim = d[s];
            for (i, n) in nodes.iter().enumerate() {
                let Node::Action { actor, count, first, offset } = *n else { continue; };
                let (seen, later) = reaches[s].split_at_mut(first*dim);
                let input = &seen[i*dim..(i+1)*dim];
                for (a, out) in later[..count*dim].chunks_exact_mut(dim).enumerate() {
                    if actor == s {
                        for (j,(out,x)) in out.iter_mut().zip(input).enumerate() { *out = x*policy[offset+a*dim+j]; }
                    } else { out.copy_from_slice(input); }
                }
            }
        }
        Ok(Self { hands,nodes,policy,reaches,offset_bb,pot,source_mass:g.game.normalizer })
    }

    fn replacements(&self, board: &[Card], count: usize) -> [Vec<Hand>; 2] {
        let dead = board.iter().fold(0u64, |m,c| m | 1 << c.index());
        self.hands.each_ref().map(|hs| {
            (0..52).flat_map(|a| (a+1..52).map(move |b| (a,b)))
                .filter(|&(a,b)| dead & ((1 << a) | (1 << b)) == 0)
                .map(|(a,b)| combo_index(Card::from_index(a as u8), Card::from_index(b as u8)))
                .filter(|&id| hs.binary_search_by_key(&(id as u16), |h| h.id).is_err())
                .take(count).zip(hs).map(|(id,h)| Hand::new(id,h.weight,board)).collect()
        })
    }

    fn terminal_full(&self, hs: &[Vec<Hand>; 2], layout: &Layout, out: &mut [Vec<f64>; 2]) {
        for (i,n) in self.nodes.iter().enumerate() {
            for s in 0..2 {
                let (h,o) = (&hs[s],&hs[1-s]);
                let dst = &mut out[s][i*h.len()..(i+1)*h.len()];
                let w = &self.reaches[1-s][i*o.len()..(i+1)*o.len()];
                match *n {
                    Node::Action { .. } => {},
                    Node::Showdown(p) => showdown(h,o,w,&layout.by_rank[s],&layout.by_rank[1-s],p,dst),
                    Node::Fold(p) => {
                        let mass = Totals::new(o,w);
                        for (k,(v,hand)) in dst.iter_mut().zip(h).enumerate() {
                            *v = p[s] * mass.legal(hand) + p[s] * layout.same[s][k].map_or(0., |j| w[j]);
                        }
                    }
                }
            }
        }
    }

    fn terminal_update(&self, baseline: &[Vec<f64>; 2], i: usize, delta: &Delta, out: &mut [Vec<f64>; 2]) {
        for s in 0..2 {
            let d = self.hands[s].len();
            let foe = self.hands[1-s].len();
            for (j,n) in self.nodes.iter().enumerate() {
                let (amount, class) = match *n {
                    Node::Action { .. } => continue,
                    Node::Showdown(x) => (x,1),
                    Node::Fold(x) => (x[s],0),
                };
                let w = &self.reaches[1-s][j*foe..(j+1)*foe];
                let v = &mut out[s][j*d..(j+1)*d];
                v.copy_from_slice(&baseline[s][j*d..(j+1)*d]);
                for &(k, change) in &delta.column[s] {
                    v[k] += amount * w[i] * f64::from(change[class]);
                }
                let sum: f64 = delta.row[s].iter().map(|&(k, c)| w[k] * f64::from(c[class])).sum();
                v[i] = amount*sum;
            }
        }
    }

    fn score(&self, work: &mut Work, mass: f64) -> [f64; 8] {
        let mut ev = [0.; 2];
        let mut br = [0.; 2];
        for s in 0..2 {
            let hands = &self.hands[s];
            let d = hands.len();
            let v = &mut work.ev[s];
            let b = &mut work.br[s];
            for (i,n) in self.nodes.iter().enumerate().rev() {
                let Node::Action { actor, count, first, offset } = *n else {
                    b[i*d..(i+1)*d].copy_from_slice(&v[i*d..(i+1)*d]);
                    continue;
                };
                let (ev_out, ev_child) = v.split_at_mut(first*d);
                let (br_out, br_child) = b.split_at_mut(first*d);
                let ev_out = &mut ev_out[i*d..(i+1)*d];
                let br_out = &mut br_out[i*d..(i+1)*d];
                ev_out.fill(0.);
                br_out.fill(if s == actor { f64::NEG_INFINITY } else { 0. });
                for a in 0..count {
                    for h in 0..d {
                        let k = a*d+h;
                        if actor == s {
                            ev_out[h] += self.policy[offset+k]*ev_child[k];
                            br_out[h] = br_out[h].max(br_child[k]);
                        } else {
                            ev_out[h] += ev_child[k];
                            br_out[h] += br_child[k];
                        }
                    }
                }
            }
            let reduce = |q: &[f64]| hands.iter().zip(q).map(|(h,x)| h.weight*x).sum::<f64>() / mass + self.offset_bb[s];
            ev[s] = reduce(v);
            br[s] = reduce(b);
        }
        let gain = [br[0]-ev[0],br[1]-ev[1]];
        [ev[0],ev[1],br[0],br[1],gain[0],gain[1],50.*(gain[0]+gain[1])/self.pot,mass]
    }
}

struct Work { ev: [Vec<f64>; 2], br: [Vec<f64>; 2] }
impl Work {
    fn empty(g: &Game) -> Self {
        let shape = || g.hands.each_ref().map(|hs| vec![0.; hs.len()*g.nodes.len()]);
        Self { ev:shape(), br:shape() }
    }
}

struct Layout { by_rank: [Vec<usize>; 2], same: [Vec<Option<usize>>; 2] }
impl Layout {
    fn new(hs: &[Vec<Hand>; 2]) -> Self {
        let by_rank = hs.each_ref().map(|h| {
            let mut ix = (0..h.len()).collect::<Vec<_>>();
            ix.sort_unstable_by_key(|&i| h[i].rank);
            ix
        });
        let mut lookup = [[None; NUM_COMBOS]; 2];
        for s in 0..2 { for (i,h) in hs[s].iter().enumerate() { lookup[s][h.id as usize] = Some(i); } }
        let same = std::array::from_fn(|s| hs[s].iter().map(|h| lookup[1-s][h.id as usize]).collect());
        Self { by_rank, same }
    }

    fn mass(&self, hs: &[Vec<Hand>; 2], w: &[f64]) -> f64 {
        let m = Totals::new(&hs[1],w);
        hs[0].iter().zip(&self.same[0]).map(|(h,same)| h.weight*(m.legal(h)+same.map_or(0., |j| w[j]))).sum()
    }
}

struct Totals { all: f64, card: [f64; 52] }
impl Totals {
    fn empty() -> Self { Self { all:0.,card:[0.;52] } }
    fn new(h: &[Hand], w: &[f64]) -> Self {
        let mut m = Self::empty();
        for (h,&x) in h.iter().zip(w) { m.add(h,x); }
        m
    }
    fn add(&mut self, h: &Hand, x: f64) {
        self.all += x;
        self.card[h.cards[0]] += x;
        self.card[h.cards[1]] += x;
    }
    fn legal(&self, h: &Hand) -> f64 { self.all-self.card[h.cards[0]]-self.card[h.cards[1]] }
}

// Linear rank/overlap sweep, not a quadratic full control. The identical
// combo needs no correction: it is tied and contributes zero signed reach.
fn showdown(h: &[Hand], o: &[Hand], w: &[f64], hi: &[usize], oi: &[usize], p: f64, v: &mut [f64]) {
    let total = Totals::new(o,w);
    let mut before = Totals::empty();
    let mut j = 0;
    for group in hi.chunk_by(|&a,&b| h[a].rank == h[b].rank) {
        let r = h[group[0]].rank;
        while j < oi.len() && o[oi[j]].rank < r {
            let i = oi[j]; before.add(&o[i],w[i]); j += 1;
        }
        for &i in group { v[i] = before.legal(&h[i]) - total.legal(&h[i]); }
        while j < oi.len() && o[oi[j]].rank == r {
            let i = oi[j]; before.add(&o[i],w[i]); j += 1;
        }
        for &i in group { v[i] = p*(v[i] + before.legal(&h[i])); }
    }
}

fn cell(h: &Hand, o: &Hand) -> [i8; 2] {
    if h.mask & o.mask != 0 { return [0,0]; }
    [1, match h.rank.cmp(&o.rank) { Ordering::Less => -1, Ordering::Equal => 0, Ordering::Greater => 1 }]
}

struct Delta {
    // Replaced own row is recomputed; the changed opposing column supplies
    // old/new class differences on unchanged rows. The intersection is never doubled.
    row: [Vec<(usize,[i8;2])>; 2], column: [Vec<(usize,[i8;2])>; 2],
    mass: f64, changed: usize, blocker_changed: usize, touched: usize,
}
impl Delta {
    fn discover(g: &Game, target: &[Vec<Hand>; 2], i: usize, source_mass: f64) -> Self {
        let mut row = [Vec::new(),Vec::new()];
        let mut column = [Vec::new(),Vec::new()];
        let (mut mass,mut changed,mut blocker_changed) = (source_mass,0,0);
        for s in 0..2 {
            let old = &g.hands[s][i];
            let new = &target[s][i];
            for (j, foe) in target[1-s].iter().enumerate() {
                let c = cell(new,foe);
                if c[0] != 0 { row[s].push((j,c)); }
                if s == 1 && j == i { continue; } // intersection was counted in P0's row
                let old_c = cell(old,&g.hands[1-s][j]);
                let d = [c[0]-old_c[0],c[1]-old_c[1]];
                changed += usize::from(d != [0,0]);
                blocker_changed += usize::from(d[0] != 0);
                mass += f64::from(d[0]) * new.weight * foe.weight;
                if j != i && d != [0,0] { column[1-s].push((j,[d[0],-d[1]])); }
            }
        }
        Self { row,column,mass,changed,blocker_changed,touched:target[0].len()+target[1].len()-1 }
    }
}

#[derive(Debug,PartialEq)]
struct Answer {
    change: [[u16; 2]; 2],
    support: [Vec<(u16,f64)>; 2],
    policies: Vec<(u32,Vec<f64>)>,
    scores: [f64; 8],
    pass: bool,
}
impl Answer {
    fn new(g: &Game, target: &[Vec<Hand>; 2], i: usize, scores: [f64; 8]) -> Self {
        let order = target.each_ref().map(|hs| {
            let mut ix = (0..hs.len()).collect::<Vec<_>>();
            ix.sort_unstable_by_key(|&j| hs[j].id);
            ix
        });
        let support = std::array::from_fn(|s| order[s].iter().map(|&j| (target[s][j].id,target[s][j].weight)).collect());
        let change = std::array::from_fn(|s| [g.hands[s][i].id,target[s][i].id]);
        let policies = g.nodes.iter().enumerate().filter_map(|(id,n)| {
            let Node::Action { actor, count, offset, .. } = *n else { return None; };
            let d = order[actor].len();
            let row = g.policy[offset..offset+count*d].chunks_exact(d)
                .flat_map(|p| order[actor].iter().map(move |&j| p[j])).collect();
            Some((id as u32,row))
        }).collect();
        Self { change,support,policies,scores,pass:scores[6] <= 0.1 }
    }

    fn write(&self, out: &mut impl Write) -> Result<()> {
        for (&[old,new], hands) in self.change.iter().zip(&self.support) {
            out.write_all(&old.to_le_bytes())?;
            out.write_all(&new.to_le_bytes())?;
            put_u32(out,hands.len())?;
            for &(id,w) in hands { out.write_all(&id.to_le_bytes())?; out.write_all(&w.to_le_bytes())?; }
        }
        put_u32(out,self.policies.len())?;
        for (node, row) in &self.policies {
            out.write_all(&node.to_le_bytes())?;
            put_u32(out,row.len())?;
            for v in row { out.write_all(&v.to_le_bytes())?; }
        }
        for v in self.scores { out.write_all(&v.to_le_bytes())?; }
        out.write_all(&[u8::from(self.pass)])?;
        Ok(())
    }

    fn read(in_: &mut Cursor<&[u8]>) -> Result<Self> {
        let mut change = [[0;2];2];
        let mut support = [Vec::new(),Vec::new()];
        for (c,hs) in change.iter_mut().zip(&mut support) {
            for x in c { *x = u16::from_le_bytes(take(in_)?); }
            let n = get_u32(in_)? as usize;
            ensure!(n <= NUM_COMBOS, "oversized decoded support");
            hs.reserve_exact(n);
            for _ in 0..n { hs.push((u16::from_le_bytes(take(in_)?),f64::from_le_bytes(take(in_)?))); }
        }
        let n = get_u32(in_)? as usize;
        ensure!(n <= MAX_NODES as usize, "oversized decoded policy");
        let mut policies = Vec::with_capacity(n);
        for _ in 0..n {
            let id = get_u32(in_)?;
            let d = get_u32(in_)? as usize;
            ensure!(d <= 16384, "oversized decoded policy row");
            let row = (0..d).map(|_| Ok(f64::from_le_bytes(take(in_)?))).collect::<Result<_>>()?;
            policies.push((id,row));
        }
        let mut scores = [0.; 8];
        for x in &mut scores { *x = f64::from_le_bytes(take(in_)?); }
        let [pass] = take(in_)?;
        ensure!(pass <= 1 && scores.iter().all(|x| x.is_finite()), "invalid decoded metrics");
        Ok(Self { change,support,policies,scores,pass:pass==1 })
    }
}
fn expand(donor: &Answer, actors: &[u8], change: [[u16; 2]; 2], scores: [f64; 8], pass: bool) -> Result<Answer> {
    let mut order: [Vec<usize>; 2] = [Vec::new(), Vec::new()];
    let mut support = donor.support.clone();
    for s in 0..2 {
        let [old, new] = change[s];
        ensure!(old != new && !support[s].iter().any(|x| x.0 == new), "invalid substitution");
        let slot = support[s].iter().position(|x| x.0 == old).ok_or_else(|| anyhow::anyhow!("missing donor slot"))?;
        support[s][slot].0 = new;
        order[s] = (0..support[s].len()).collect();
        order[s].sort_unstable_by_key(|&j| support[s][j].0);
        support[s] = order[s].iter().map(|&j| support[s][j]).collect();
    }
    ensure!(actors.len() == donor.policies.len(), "actor count mismatch");
    let mut policies = Vec::with_capacity(actors.len());
    for ((node, row), &actor) in donor.policies.iter().zip(actors) {
        ensure!(actor < 2, "invalid actor");
        let ix = &order[actor as usize];
        ensure!(!ix.is_empty() && row.len() % ix.len() == 0, "invalid row shape");
        let values = row.chunks_exact(ix.len()).flat_map(|r| ix.iter().map(move |&j| r[j])).collect();
        policies.push((*node, values));
    }
    ensure!(scores.iter().all(|x| x.is_finite()) && pass == (scores[6] <= 0.1), "invalid metrics");
    Ok(Answer { change, support, policies, scores, pass })
}
fn take<const N: usize>(in_: &mut impl Read) -> Result<[u8; N]> {
    let mut b = [0; N]; in_.read_exact(&mut b)?; Ok(b)
}
fn get_u32(in_: &mut impl Read) -> Result<u32> { Ok(u32::from_le_bytes(take(in_)?)) }
fn put_u32(out: &mut impl Write,n: usize) -> Result<()> { out.write_all(&u32::try_from(n)?.to_le_bytes())?; Ok(()) }

fn stock_answer(config: &Path, policy_file: Option<&Path>) -> Result<Value> {
    let (p,g) = build(config,false)?;
    let hands = source_hands(&p,&g);
    let meta = stock_meta(&p,&g)?;
    let pot = f64::from(p.config.pot.0) / p.config.scale.chips_per_bb() as f64;
    let offset = pair(p.payoff.ev_offset());
    let mut answer = json!({"hands": hands.map(|hs| hs.iter().map(|h| (h.id,h.weight)).collect::<Vec<_>>()),
        "nodes":meta,"pot_bb":pot,"pot_chips":p.config.pot.0,"chip_scale":p.config.scale.chips_per_bb(),
        "board":p.config.board.iter().map(ToString::to_string).collect::<Vec<_>>(),
        "mass":g.game.normalizer,"offset_bb":offset,"zero_sum":g.game.zero_sum});
    if let Some(path) = policy_file {
        let mut solver = Stock::new(g.game, run::schedule(&p.settings.solver.algorithm),Some(p.settings.solver.stop.max_iterations));
        solver.set_cfr_precision(CfrPrecision::F32);
        install(&mut solver,serde_json::from_reader(BufReader::new(fs::File::open(path)?))?)?;
        answer["scores"] = metrics(&solver,pot,offset).1;
        answer["iterations"] = json!(solver.iteration());
    }
    Ok(answer)
}

fn stop(path: &Path) -> Result<()> { ensure!(!path.try_exists()?, "continuation stop marker"); Ok(()) }

fn timed(route: &str, n: usize, config: &Path, policy_file: &Path, output: &Path, sentinel: &Path) -> Result<Value> {
    let t0 = Instant::now();
    let (p,g) = build(config,true)?;
    let bytes = fs::read(policy_file)?;
    let policy_id: [u8;32] = Sha256::digest(&bytes).into();
    ensure!(format!("{:x}", Sha256::digest(&bytes)) == POLICY_SHA, "unexpected archived medium-one LP policy");
    let game = Game::new(&p,&g,serde_json::from_slice(&bytes)?)?;
    let board = p.config.board.clone();
    drop((p,g,bytes));
    let replacements = game.replacements(&board,n);
    ensure!([1,32].contains(&n) && replacements.iter().all(|h| h.len() == n), "invalid request scope");
    let mut work = Work::empty(&game);
    let mut target = game.hands.clone();
    let setup = t0.elapsed();
    let cache = false;
    let t = Instant::now();
    let baseline = if cache {
        let layout = Layout::new(&game.hands);
        let mass = layout.mass(&game.hands,&game.reaches[1]);
        ensure!((mass/game.source_mass-1.).abs() < 1e-10, "source baseline mass disagrees with stock");
        let mut leaf = game.hands.each_ref().map(|h| vec![0.; game.nodes.len()*h.len()]);
        game.terminal_full(&game.hands,&layout,&mut leaf);
        Some((leaf,mass))
    } else { None };
    let baseline_s = t.elapsed().as_secs_f64();
    let (mut discovery,mut contractions,mut traversal,mut delivery) = (0.,0.,0.,0.);
    let mut counts = Vec::new();
    let mut answers = Vec::with_capacity(n);
    for i in 0..n {
        stop(sentinel)?;
        for s in 0..2 { target[s][i] = replacements[s][i]; }
        let t = Instant::now();
        let mass = if let Some((leaf, mass)) = &baseline {
            let delta = Delta::discover(&game,&target,i,*mass);
            counts.push([delta.touched,delta.changed,delta.blocker_changed,delta.column[0].len()+1,delta.column[1].len()+1,
                usize::from(target[0][i].mask & target[1][i].mask != 0)]);
            discovery += t.elapsed().as_secs_f64();
            let t = Instant::now();
            game.terminal_update(leaf,i,&delta,&mut work.ev);
            contractions += t.elapsed().as_secs_f64();
            delta.mass
        } else {
            let layout = Layout::new(&target);
            let mass = layout.mass(&target,&game.reaches[1]);
            discovery += t.elapsed().as_secs_f64();
            let t = Instant::now();
            game.terminal_full(&target,&layout,&mut work.ev);
            contractions += t.elapsed().as_secs_f64();
            mass
        };
        ensure!(mass > 0. && mass.is_finite(), "invalid target deal mass");
        let t = Instant::now();
        let score = game.score(&mut work,mass);
        ensure!(score.iter().all(|x| x.is_finite()) && score[4].min(score[5]) >= -1e-10, "invalid seat-response score");
        traversal += t.elapsed().as_secs_f64();
        let t = Instant::now();
        answers.push(Answer::new(&game,&target,i,score));
        for s in 0..2 { target[s][i] = game.hands[s][i]; }
        delivery += t.elapsed().as_secs_f64();
    }
    stop(sentinel)?;
    let t = Instant::now();
    let mut out = BufWriter::new(fs::OpenOptions::new().create_new(true).write(true).open(output)?);
    out.write_all(if route == "compact" { b"RNGSHR01" } else { TAG })?;
    out.write_all(CONFIG_SHA.as_bytes())?;
    out.write_all(&policy_id)?;
    put_u32(&mut out,n)?;
    if route == "compact" {
        let donor = Answer::new(&game, &game.hands, 0, [0.; 8]);
        donor.write(&mut out)?;
        let actors: Vec<u8> = game.nodes.iter().filter_map(|node| match *node {
            Node::Action { actor, .. } => Some(actor as u8), _ => None
        }).collect();
        put_u32(&mut out, actors.len())?;
        out.write_all(&actors)?;
        for answer in &answers {
            for pair in answer.change { for x in pair { out.write_all(&x.to_le_bytes())?; } }
            for x in answer.scores { out.write_all(&x.to_le_bytes())?; }
            out.write_all(&[u8::from(answer.pass)])?;
        }
    } else {
        for a in &answers { a.write(&mut out)?; }
    }
    out.flush()?;
    drop(out);
    let write_s = t.elapsed().as_secs_f64();
    let t = Instant::now();
    let data = fs::read(output)?;
    let mut in_ = Cursor::new(data.as_slice());
    ensure!(&take::<8>(&mut in_)? == if route == "compact" { b"RNGSHR01" } else { TAG }
        && take::<64>(&mut in_)? == CONFIG_SHA.as_bytes()
        && take::<32>(&mut in_)? == policy_id && get_u32(&mut in_)? as usize == n, "wrong answer header on readback");
    if route == "compact" {
        let donor = Answer::read(&mut in_)?;
        let count = get_u32(&mut in_)? as usize;
        ensure!(count == donor.policies.len(), "actor count mismatch");
        let mut actors = vec![0; count];
        in_.read_exact(&mut actors)?;
        for a in answers {
            let mut change = [[0; 2]; 2];
            for pair in &mut change { for x in pair { *x = u16::from_le_bytes(take(&mut in_)?); } }
            let mut scores = [0.; 8];
            for x in &mut scores { *x = f64::from_le_bytes(take(&mut in_)?); }
            let [pass] = take(&mut in_)?;
            ensure!(pass <= 1 && expand(&donor, &actors, change, scores, pass == 1)? == a, "answer differs on readback");
        }
    } else {
        for a in answers { ensure!(Answer::read(&mut in_)? == a,"answer differs on readback"); }
    }
    ensure!(in_.position() as usize == data.len(), "trailing answer bytes");
    let answer_sha = format!("{:x}",Sha256::digest(&data));
    let read_decode_s = t.elapsed().as_secs_f64();
    stop(sentinel)?;
    Ok(json!({"route":route,"requests":n,"output_sha256":answer_sha,"output_bytes":data.len(),"cache_counts":counts,
        "seconds":{"setup":setup.as_secs_f64(),"paid_source_baseline":baseline_s,"target_layout_or_discovery_and_mass":discovery,
        "terminal_contractions_or_updates":contractions,"two_seat_profile_and_br":traversal,"answer_materialization":delivery,
        "write":write_s,"read_and_decode":read_decode_s,"native_through_readback":t0.elapsed().as_secs_f64()}}))
}

#[repr(C)]
struct Memory { size: u32, faults: u32, peak_ws: usize, ws: usize, other: [usize; 6] }
#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetCurrentProcess() -> *mut std::ffi::c_void;
    fn GetProcessAffinityMask(p: *mut std::ffi::c_void, proc: *mut usize, sys: *mut usize) -> i32;
    fn K32GetProcessMemoryInfo(p: *mut std::ffi::c_void, mem: *mut Memory, size: u32) -> i32;
}
fn affinity() -> Result<()> {
    let (mut a,mut b) = (0,0);
    let status = unsafe { GetProcessAffinityMask(GetCurrentProcess(),&mut a,&mut b) };
    ensure!(status != 0 && a == (1 << 7), "process did not inherit single CPU 7 affinity");
    Ok(())
}
fn peak() -> Result<usize> {
    let size = std::mem::size_of::<Memory>() as u32;
    let mut m = Memory { size,faults:0,peak_ws:0,ws:0,other:[0;6] };
    let status = unsafe { K32GetProcessMemoryInfo(GetCurrentProcess(), &mut m,size) };
    ensure!(status != 0 && m.peak_ws > 0 && m.peak_ws <= WS_LIMIT, "kernel working-set guard failed: {}",m.peak_ws);
    Ok(m.peak_ws)
}

fn main() -> Result<()> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let [sentinel, rest @ ..] = args.as_slice() else { bail!("expected STOP followed by mode/arguments"); };
    let sentinel = Path::new(sentinel);
    stop(sentinel)?;
    affinity()?;
    let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build()?;
    let mut value = pool.install(|| match rest {
        [mode,config] if mode == "inspect" => stock_answer(Path::new(config),None),
        [mode,config,policy] if mode == "stock" => stock_answer(Path::new(config),Some(Path::new(policy))),
        [route,scope,config,policy,output] if route == "full" || route == "compact" => {
            timed(route,scope.parse()?,Path::new(config),Path::new(policy),Path::new(output),sentinel)
        }
        _ => bail!("usage: STOP inspect CONFIG | stock CONFIG POLICY | full|cache 1|32 CONFIG POLICY OUTPUT"),
    })?;
    stop(sentinel)?;
    value["kernel_peak_working_set_bytes"] = json!(peak()?);
    let mut out = BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out,&value)?;
    out.flush()?;
    Ok(())
}
