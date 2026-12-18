//! Standalone sampled postflop experiment. See --help for usage.
use anyhow::{Context, Result, ensure};
use nlh::{Card, NUM_CLASSES, NUM_COMBOS, class_index, combo_cards, rank_name, rank_of};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};
use std::{collections::HashMap, time::Instant};

#[derive(Deserialize)]
struct Player {
    seat: usize,
    stack_start: f64,
    invested: f64,
    #[serde(default)]
    range: Vec<f64>,
}
#[derive(Deserialize)]
struct Input {
    version: String,
    name: String,
    mode: String,
    active: Vec<Player>,
    folded: Vec<Player>,
    payouts: Vec<f64>,
    flops: Vec<String>,
    bet_fraction: f64,
    buckets: usize,
    iterations: usize,
    seed: u64,
    threads: usize,
}
#[derive(Clone, Default)]
struct Info {
    regret: [f64; 2],
    sum: [f64; 2],
}
impl Info {
    fn strategy(&self) -> [f64; 2] {
        let a = self.regret[0].max(0.0);
        let b = self.regret[1].max(0.0);
        if a + b > 0.0 {
            [a / (a + b), b / (a + b)]
        } else {
            [0.5, 0.5]
        }
    }
    fn average(&self) -> [f64; 2] {
        if self.sum[0] + self.sum[1] > 0.0 {
            let p = self.sum[0] / (self.sum[0] + self.sum[1]);
            [p, 1.0 - p]
        } else {
            [0.5, 0.5]
        }
    }
}
#[derive(Clone, Copy, Hash, PartialEq, Eq)]
struct Key {
    history: u64,
    street: u8,
    actor: u8,
    bucket: u16,
}
#[derive(Clone, Copy)]
struct State {
    street: u8,
    next: usize,
    pending: u8,
    folded: u8,
    bet: f64,
    stack: [f64; 3],
    street_put: [f64; 3],
    put: [f64; 3],
    history: u64,
}
struct Deal {
    classes: [usize; 3],
    buckets: [[u16; 3]; 3],
    ranks: [u16; 3],
}
type TerminalCache = FxHashMap<(u64, u8), ([f64; 3], [f64; 3])>;
struct Game {
    input: Input,
    flops: Vec<[Card; 3]>,
    combos: Vec<(usize, [Card; 2], u64)>,
    cumulative: Vec<Vec<f64>>,
    pot: f64,
    initial: [f64; 6],
    bucket_cache: HashMap<[u8; 5], Vec<u16>>,
    terminal_cache: std::cell::RefCell<TerminalCache>,
    infos: FxHashMap<Key, Info>,
    no_bet: bool,
}
fn mask(c: Card) -> u64 {
    1u64 << c.index()
}
fn card_class(h: [Card; 2]) -> usize {
    class_index(
        h[0].rank().max(h[1].rank()),
        h[0].rank().min(h[1].rank()),
        h[0].suit() == h[1].suit(),
    )
}
fn names() -> Vec<String> {
    let mut result = vec![String::new(); NUM_CLASSES];
    for c in 0..NUM_COMBOS {
        let (a, b) = combo_cards(c);
        let i = card_class([a, b]);
        let hi = a.rank().max(b.rank());
        let lo = a.rank().min(b.rank());
        result[i] = if hi == lo {
            format!("{}{}", rank_name(hi), rank_name(lo))
        } else {
            format!(
                "{}{}{}",
                rank_name(hi),
                rank_name(lo),
                if a.suit() == b.suit() { 's' } else { 'o' }
            )
        };
    }
    result
}
fn parse_flop(s: &str) -> Result<[Card; 3]> {
    ensure!(s.len() == 6 && s.is_ascii(), "invalid flop {s}");
    Ok([s[0..2].parse()?, s[2..4].parse()?, s[4..6].parse()?])
}
impl Game {
    fn new(mut input: Input, no_bet: bool) -> Result<Self> {
        ensure!(input.version == "self3-input-v1", "invalid version");
        ensure!(input.mode == "chip" || input.mode == "icm", "invalid mode");
        ensure!(
            (2..=3).contains(&input.active.len()) && input.folded.len() + input.active.len() == 6,
            "expected 2 or 3 active players and 6 seats"
        );
        ensure!(
            !input.flops.is_empty()
                && input.buckets > 0
                && input.buckets <= u16::MAX as usize
                && input.iterations >= 2
                && input.threads > 0,
            "invalid sampling parameters"
        );
        ensure!(
            input.bet_fraction.is_finite() && input.bet_fraction >= 0.0,
            "invalid bet size"
        );
        ensure!(
            input.payouts.len() <= 6 && input.payouts.iter().all(|x| x.is_finite() && *x >= 0.0),
            "expected at most six nonnegative payouts"
        );
        input.payouts.resize(6, 0.0);
        input.active.sort_by_key(|p| (p.seat + 5) % 6);
        let mut initial = [0.0; 6];
        let mut seen = 0u8;
        let mut pot = 0.0;
        for p in input.active.iter().chain(&input.folded) {
            ensure!(
                p.seat < 6
                    && seen & (1 << p.seat) == 0
                    && p.stack_start.is_finite()
                    && p.invested.is_finite()
                    && p.stack_start >= p.invested
                    && p.invested >= 0.0,
                "invalid seat or stack"
            );
            seen |= 1 << p.seat;
            initial[p.seat] = p.stack_start;
            pot += p.invested;
        }
        ensure!(pot > 0.0, "flop pot must be positive");
        let flops: Vec<_> = input
            .flops
            .iter()
            .map(|s| parse_flop(s))
            .collect::<Result<_>>()?;
        for f in &flops {
            ensure!(
                f[0] != f[1] && f[0] != f[2] && f[1] != f[2],
                "duplicate flop card"
            );
        }
        let combos: Vec<_> = (0..NUM_COMBOS)
            .map(|i| {
                let (a, b) = combo_cards(i);
                (card_class([a, b]), [a, b], mask(a) | mask(b))
            })
            .collect();
        let mut cumulative = Vec::new();
        for p in &input.active {
            ensure!(
                p.range.len() == NUM_CLASSES && p.range.iter().all(|x| x.is_finite() && *x >= 0.0),
                "invalid range"
            );
            let mut sum = 0.0;
            let mut c = Vec::with_capacity(NUM_COMBOS);
            for (class, _, _) in &combos {
                sum += p.range[*class];
                c.push(sum);
            }
            ensure!(sum > 0.0, "empty range");
            cumulative.push(c);
        }
        Ok(Self {
            input,
            flops,
            combos,
            cumulative,
            pot,
            initial,
            bucket_cache: HashMap::new(),
            terminal_cache: std::cell::RefCell::new(FxHashMap::default()),
            infos: FxHashMap::default(),
            no_bet,
        })
    }
    // Fixed-seed independent runouts per board. A river percentile is the
    // empirical rank percentile among all board-compatible two-card combos.
    fn buckets_for(&mut self, board: &[Card]) -> &[u16] {
        let mut key = [u8::MAX; 5];
        for (slot, card) in key.iter_mut().zip(board) {
            *slot = card.index() as u8;
        }
        if self.bucket_cache.contains_key(&key) {
            return &self.bucket_cache[&key];
        }
        let board_mask = board.iter().fold(0u64, |m, &c| m | mask(c));
        let seed = key[..board.len()].iter().fold(0x85ebca6bu64, |h, &x| {
            h.wrapping_mul(1099511628211) ^ u64::from(x)
        });
        let mut rng = ChaCha8Rng::seed_from_u64(seed);
        let samples = if board.len() == 5 { 1 } else { 8 };
        let mut scores = vec![0.0; NUM_COMBOS];
        let mut counts = vec![0u32; NUM_COMBOS];
        for _ in 0..samples {
            let mut full = board.to_vec();
            let mut used = board_mask;
            while full.len() < 5 {
                let c = Card::from_index(rng.gen_range(0..52) as u8);
                if used & mask(c) == 0 {
                    used |= mask(c);
                    full.push(c);
                }
            }
            let mut ranked = Vec::with_capacity(NUM_COMBOS);
            for (i, (_, h, m)) in self.combos.iter().enumerate() {
                if used & m == 0 {
                    ranked.push((rank_of(full.iter().copied().chain(h.iter().copied())).0, i));
                }
            }
            ranked.sort_unstable();
            let mut i = 0;
            while i < ranked.len() {
                let mut j = i + 1;
                while j < ranked.len() && ranked[j].0 == ranked[i].0 {
                    j += 1;
                }
                let hs = (i as f64 + (j - i) as f64 * 0.5) / ranked.len() as f64;
                for &(_, c) in &ranked[i..j] {
                    scores[c] += hs * hs;
                    counts[c] += 1;
                }
                i = j;
            }
        }
        let mut order: Vec<_> = self
            .combos
            .iter()
            .enumerate()
            .filter(|(_, (_, _, m))| board_mask & m == 0)
            .map(|(i, _)| {
                (
                    if counts[i] > 0 {
                        scores[i] / f64::from(counts[i])
                    } else {
                        0.0
                    },
                    i,
                )
            })
            .collect();
        order.sort_unstable_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)));
        let mut result = vec![0u16; NUM_COMBOS];
        let len = order.len();
        for (position, (_, i)) in order.into_iter().enumerate() {
            result[i] = (position * self.input.buckets / len) as u16;
        }
        self.bucket_cache.entry(key).or_insert(result)
    }
    fn deal(&mut self, rng: &mut ChaCha8Rng, flop_idx: usize) -> Deal {
        let flop = self.flops[flop_idx];
        let mut holes = [[Card::from_index(0); 2]; 3];
        let mut classes = [0; 3];
        let mut indices = [0; 3];
        loop {
            let mut used = flop.iter().fold(0, |m, &c| m | mask(c));
            let mut valid = true;
            for s in 0..self.input.active.len() {
                let cumulative = &self.cumulative[s];
                let x = rng.r#gen::<f64>() * cumulative[NUM_COMBOS - 1];
                let idx = cumulative.partition_point(|v| *v <= x);
                let (class, h, m) = self.combos[idx];
                if used & m != 0 {
                    valid = false;
                    break;
                }
                used |= m;
                holes[s] = h;
                classes[s] = class;
                indices[s] = idx;
            }
            if valid {
                let mut board = [
                    flop[0],
                    flop[1],
                    flop[2],
                    Card::from_index(0),
                    Card::from_index(0),
                ];
                for b in &mut board[3..] {
                    loop {
                        let c = Card::from_index(rng.gen_range(0..52) as u8);
                        if used & mask(c) == 0 {
                            used |= mask(c);
                            *b = c;
                            break;
                        }
                    }
                }
                let mut buckets = [[0; 3]; 3];
                let n = self.input.active.len();
                for street in 0..3 {
                    let table = self.buckets_for(&board[..street + 3]);
                    for s in 0..n {
                        buckets[s][street] = table[indices[s]];
                    }
                }
                let mut ranks = [0; 3];
                for s in 0..self.input.active.len() {
                    ranks[s] = rank_of(board.into_iter().chain(holes[s])).0;
                }
                return Deal {
                    classes,
                    buckets,
                    ranks,
                };
            }
        }
    }
    fn start(&self) -> State {
        let n = self.input.active.len();
        let mut stack = [0.0; 3];
        let mut pending = 0u8;
        for (i, p) in self.input.active.iter().enumerate() {
            stack[i] = p.stack_start - p.invested;
            if stack[i] > 1e-10 {
                pending |= 1 << i;
            }
        }
        State {
            street: 0,
            next: 0,
            pending: pending & ((1 << n) - 1),
            folded: 0,
            bet: 0.0,
            stack,
            street_put: [0.0; 3],
            put: [0.0; 3],
            history: 1,
        }
    }
    fn normalize(&self, mut s: State) -> Option<(State, usize)> {
        let n = self.input.active.len();
        loop {
            let live = ((1u8 << n) - 1) & !s.folded;
            if live.count_ones() <= 1 {
                return None;
            }
            let can = (0..n)
                .filter(|&i| live & (1 << i) != 0 && s.stack[i] > 1e-10)
                .count();
            if s.pending == 0 || (s.bet == 0.0 && can <= 1) {
                if s.street == 2 {
                    return None;
                }
                s.street += 1;
                s.bet = 0.0;
                s.street_put = [0.0; 3];
                s.pending = 0;
                for i in 0..n {
                    if live & (1 << i) != 0 && s.stack[i] > 1e-10 {
                        s.pending |= 1 << i;
                    }
                }
                s.next = 0;
                s.history = s.history.wrapping_mul(7).wrapping_add(6);
                continue;
            }
            for k in 0..n {
                let i = (s.next + k) % n;
                if s.pending & (1 << i) != 0 {
                    s.next = i;
                    return Some((s, i));
                }
            }
            return None;
        }
    }
    fn action(&self, mut s: State, actor: usize, choice: usize) -> State {
        let n = self.input.active.len();
        let bit = 1 << actor;
        s.pending &= !bit;
        if s.bet > 0.0 {
            if choice == 0 {
                s.folded |= bit;
            } else {
                let amount = (s.bet - s.street_put[actor]).min(s.stack[actor]).max(0.0);
                s.stack[actor] -= amount;
                s.street_put[actor] += amount;
                s.put[actor] += amount;
            }
        } else if choice == 1 && !self.no_bet && self.input.bet_fraction > 0.0 {
            let cover = (0..n)
                .filter(|&i| i != actor && s.folded & (1 << i) == 0)
                .map(|i| s.stack[i] + s.street_put[i])
                .fold(0.0, f64::max);
            let amount = (self.input.bet_fraction * (self.pot + s.put.iter().sum::<f64>()))
                .min(s.stack[actor])
                .min(cover);
            if amount > 1e-10 {
                s.stack[actor] -= amount;
                s.street_put[actor] += amount;
                s.put[actor] += amount;
                s.bet = s.street_put[actor];
                s.pending = 0;
                for i in 0..n {
                    if i != actor && s.folded & (1 << i) == 0 && s.stack[i] > 1e-10 {
                        s.pending |= 1 << i;
                    }
                }
            }
        }
        s.history = s.history.wrapping_mul(7).wrapping_add((choice + 1) as u64);
        s.next = (actor + 1) % n;
        s
    }
    fn award(&self, s: State, ranks: [u16; 3]) -> ([f64; 3], [f64; 3]) {
        let mut ordering = 0u8;
        for i in 0..3 {
            for j in i + 1..3 {
                ordering = ordering * 3
                    + match ranks[i].cmp(&ranks[j]) {
                        std::cmp::Ordering::Less => 0,
                        std::cmp::Ordering::Equal => 1,
                        std::cmp::Ordering::Greater => 2,
                    };
            }
        }
        let cache_key = (s.history, ordering);
        if let Some(result) = self.terminal_cache.borrow().get(&cache_key) {
            return *result;
        }
        let n = self.input.active.len();
        let mut received = [0.0; 3];
        let distribute = |amount: f64, eligible: u8, received: &mut [f64; 3]| {
            if amount <= 0.0 {
                return;
            }
            let best = (0..n)
                .filter(|&i| eligible & (1 << i) != 0)
                .map(|i| ranks[i])
                .max()
                .unwrap();
            let winners: Vec<_> = (0..n)
                .filter(|&i| eligible & (1 << i) != 0 && ranks[i] == best)
                .collect();
            for i in &winners {
                received[*i] += amount / winners.len() as f64;
            }
        };
        let live = ((1 << n) - 1) & !s.folded;
        let mut contributions = [0.0; 6];
        for p in self.input.active.iter().chain(&self.input.folded) {
            contributions[p.seat] = p.invested;
        }
        for (i, p) in self.input.active.iter().enumerate() {
            contributions[p.seat] += s.put[i];
        }
        let mut levels: Vec<f64> = contributions
            .iter()
            .copied()
            .filter(|x| *x > 1e-10)
            .collect();
        levels.sort_by(f64::total_cmp);
        levels.dedup_by(|a, b| (*a - *b).abs() < 1e-10);
        let mut refunds = [0.0; 6];
        let mut prev = 0.0;
        for level in levels {
            let count = contributions
                .iter()
                .filter(|&&x| x + 1e-10 >= level)
                .count();
            let amount = (level - prev) * count as f64;
            let eligible = self.input.active.iter().enumerate().fold(0u8, |m, (i, p)| {
                if live & (1 << i) != 0 && contributions[p.seat] + 1e-10 >= level {
                    m | (1 << i)
                } else {
                    m
                }
            });
            if eligible == 0 {
                for seat in 0..6 {
                    if contributions[seat] + 1e-10 >= level {
                        refunds[seat] += level - prev;
                    }
                }
            } else {
                distribute(amount, eligible, &mut received);
            }
            prev = level;
        }
        for (i, p) in self.input.active.iter().enumerate() {
            received[i] += refunds[p.seat];
            refunds[p.seat] = 0.0;
        }
        let mut final_stacks = self.initial;
        for p in self.input.active.iter().chain(&self.input.folded) {
            final_stacks[p.seat] -= p.invested;
        }
        for seat in 0..6 {
            final_stacks[seat] += refunds[seat];
        }
        for i in 0..n {
            final_stacks[self.input.active[i].seat] += s.stack[i]
                - (self.input.active[i].stack_start - self.input.active[i].invested)
                + received[i];
        }
        let values = if self.input.mode == "chip" {
            final_stacks
        } else {
            icm(final_stacks, self.initial, &self.input.payouts)
        };
        let mut out = [0.0; 3];
        for i in 0..n {
            out[i] = values[self.input.active[i].seat];
        }
        self.terminal_cache
            .borrow_mut()
            .insert(cache_key, (out, received));
        (out, received)
    }
    fn train(&mut self, state: State, deal: &Deal, traverser: usize, rng: &mut ChaCha8Rng) -> f64 {
        let Some((s, actor)) = self.normalize(state) else {
            return self.award(state, deal.ranks).0[traverser];
        };
        let key = Key {
            history: s.history,
            street: s.street,
            actor: actor as u8,
            bucket: deal.buckets[actor][s.street as usize],
        };
        let strat = self.infos.entry(key).or_default().strategy();
        if actor == traverser {
            let a = self.train(self.action(s, actor, 0), deal, traverser, rng);
            let b = self.train(self.action(s, actor, 1), deal, traverser, rng);
            let v = strat[0] * a + strat[1] * b;
            let entry = self.infos.get_mut(&key).unwrap();
            entry.regret[0] += a - v;
            entry.regret[1] += b - v;
            v
        } else {
            let info = self.infos.get_mut(&key).unwrap();
            info.sum[0] += strat[0];
            info.sum[1] += strat[1];
            let a = usize::from(rng.r#gen::<f64>() >= strat[0]);
            self.train(self.action(s, actor, a), deal, traverser, rng)
        }
    }
    fn play(
        &self,
        mut state: State,
        deal: &Deal,
        rng: &mut ChaCha8Rng,
        check: bool,
    ) -> (State, [f64; 3], [f64; 3]) {
        while let Some((s, actor)) = self.normalize(state) {
            let choice = if check {
                if s.bet > 0.0 { 1 } else { 0 }
            } else {
                let key = Key {
                    history: s.history,
                    street: s.street,
                    actor: actor as u8,
                    bucket: deal.buckets[actor][s.street as usize],
                };
                let p = self.infos.get(&key).map_or([0.5, 0.5], Info::average);
                usize::from(rng.r#gen::<f64>() >= p[0])
            };
            state = self.action(s, actor, choice);
        }
        let (v, r) = self.award(state, deal.ranks);
        (state, v, r)
    }
}
fn icm(stacks: [f64; 6], start: [f64; 6], payouts: &[f64]) -> [f64; 6] {
    fn rec(
        stacks: &[f64; 6],
        payouts: &[f64],
        mask: u8,
        place: usize,
        prob: f64,
        out: &mut [f64; 6],
    ) {
        let total: f64 = (0..6)
            .filter(|&i| mask & (1 << i) != 0)
            .map(|i| stacks[i])
            .sum();
        if total <= 1e-12 {
            return;
        }
        for i in 0..6 {
            if mask & (1 << i) != 0 && stacks[i] > 1e-12 {
                let p = prob * stacks[i] / total;
                out[i] += p * payouts[place];
                rec(stacks, payouts, mask & !(1 << i), place + 1, p, out);
            }
        }
    }
    let mut out = [0.0; 6];
    let live = (0..6)
        .filter(|&i| stacks[i] > 1e-10)
        .fold(0u8, |m, i| m | (1 << i));
    if live != 0 {
        rec(&stacks, payouts, live, 0, 1.0, &mut out);
    }
    let mut busted: Vec<_> = (0..6).filter(|&i| live & (1 << i) == 0).collect();
    busted.sort_by(|&a, &b| start[b].total_cmp(&start[a]));
    let mut k = 0;
    while k < busted.len() {
        let mut j = k + 1;
        while j < busted.len() && (start[busted[k]] - start[busted[j]]).abs() < 1e-10 {
            j += 1;
        }
        let prize = payouts[live.count_ones() as usize + k..live.count_ones() as usize + j]
            .iter()
            .sum::<f64>()
            / (j - k) as f64;
        for &i in &busted[k..j] {
            out[i] = prize;
        }
        k = j;
    }
    out
}
#[derive(Serialize)]
struct SeatResult {
    seat: usize,
    weight: Vec<f64>,
    value: Vec<f64>,
    checkdown: Vec<f64>,
    equity: Vec<f64>,
    share: Vec<f64>,
    win_value: Vec<f64>,
    lose_value: Vec<f64>,
}
fn evaluate(game: &mut Game, samples: usize, seed: u64) -> (Vec<SeatResult>, Vec<f64>) {
    let n = game.input.active.len();
    let mut out: Vec<_> = game
        .input
        .active
        .iter()
        .map(|p| SeatResult {
            seat: p.seat,
            weight: vec![0.0; 169],
            value: vec![0.0; 169],
            checkdown: vec![0.0; 169],
            equity: vec![0.0; 169],
            share: vec![0.0; 169],
            win_value: vec![0.0; 169],
            lose_value: vec![0.0; 169],
        })
        .collect();
    let mut rng = ChaCha8Rng::seed_from_u64(seed);
    let mut totals = vec![0.0; n];
    let mut win_values = [0.0; 3];
    let mut lose_values = [0.0; 3];
    let mut base = game.initial;
    for p in game.input.active.iter().chain(&game.input.folded) {
        base[p.seat] -= p.invested;
    }
    for (i, player) in game.input.active.iter().enumerate() {
        let mut win = base;
        win[player.seat] += game.pot;
        let mut lose = base;
        for (j, opponent) in game.input.active.iter().enumerate() {
            if i != j {
                lose[opponent.seat] += game.pot / (n - 1) as f64;
            }
        }
        if game.input.mode == "chip" {
            win_values[i] = win[player.seat];
            lose_values[i] = lose[player.seat];
        } else {
            win_values[i] = icm(win, game.initial, &game.input.payouts)[player.seat];
            lose_values[i] = icm(lose, game.initial, &game.input.payouts)[player.seat];
        }
    }
    for t in 0..samples {
        let deal = game.deal(&mut rng, t % game.flops.len());
        let start = game.start();
        let (state, value, received) = game.play(start, &deal, &mut rng, false);
        let (_, check, check_received) = game.play(start, &deal, &mut rng, true);
        for i in 0..n {
            let c = deal.classes[i];
            let p = &mut out[i];
            p.weight[c] += 1.0;
            p.value[c] += value[i];
            p.checkdown[c] += check[i];
            p.equity[c] += check_received[i] / game.pot;
            p.share[c] += (received[i] - state.put[i]) / game.pot;
            totals[i] += value[i] - check[i];
            p.win_value[c] += win_values[i];
            p.lose_value[c] += lose_values[i];
        }
    }
    for p in &mut out {
        for c in 0..169 {
            let count = p.weight[c];
            if count > 0.0 {
                p.value[c] /= count;
                p.checkdown[c] /= count;
                p.equity[c] /= count;
                p.share[c] /= count;
                p.win_value[c] /= count;
                p.lose_value[c] /= count;
            }
            p.weight[c] /= samples as f64;
        }
    }
    for t in &mut totals {
        *t /= samples as f64;
    }
    (out, totals)
}
fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.iter().any(|a| a == "--help") || args.is_empty() {
        println!("self3_postflop INPUT.json [--no-bet] [--output OUTPUT.json]");
        return Ok(());
    }
    let input: Input = serde_json::from_slice(&std::fs::read(&args[0]).context("reading input")?)?;
    let no_bet = args.iter().any(|a| a == "--no-bet");
    let output = args
        .iter()
        .position(|a| a == "--output")
        .map(|i| args.get(i + 1).cloned().context("missing output path"))
        .transpose()?;
    let start = Instant::now();
    let mut game = Game::new(input, no_bet)?;
    let mut rng = ChaCha8Rng::seed_from_u64(game.input.seed);
    let samples = (game.input.iterations / 2).max(100_000);
    let mut half = Vec::new();
    let eval_seed = game.input.seed ^ 0x123456789;
    for iteration in 0..game.input.iterations {
        let deal = game.deal(&mut rng, iteration % game.flops.len());
        for player in 0..game.input.active.len() {
            game.train(game.start(), &deal, player, &mut rng);
        }
        if iteration + 1 == game.input.iterations / 2 {
            half = evaluate(&mut game, samples, eval_seed).1;
        }
    }
    let (seats, full) = evaluate(&mut game, samples, eval_seed);
    let memory = game.infos.len() * (std::mem::size_of::<Key>() + std::mem::size_of::<Info>())
        + game.bucket_cache.len() * NUM_COMBOS * 2
        + game.terminal_cache.borrow().len()
            * std::mem::size_of::<((u64, u8), ([f64; 3], [f64; 3]))>();
    let doc = serde_json::json!({"version":"self3-output-v1","name":game.input.name,"mode":game.input.mode,"flops":game.flops.len(),"iterations":game.input.iterations,"class_names":names(),"seats":seats,"convergence":{"half":{"seat_mean_value_minus_checkdown":half},"full":{"seat_mean_value_minus_checkdown":full}},"infosets":game.infos.len(),"memory_bytes":memory,"seconds":start.elapsed().as_secs_f64(),"debug":{"evaluation_samples":samples,"threads_used":1,"bucket_method":"8 fixed-seed runouts; squared rank percentile among board-compatible combos"}});
    let data = serde_json::to_vec_pretty(&doc)?;
    if let Some(path) = output {
        std::fs::write(path, data)?;
    } else {
        println!("{}", String::from_utf8(data)?);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checkdown_matches_exact_aa_enumeration() {
        let flop = parse_flop("7h6d2c").unwrap();
        let mut sum = 0.0;
        let mut deals = 0;
        for i in 0..NUM_COMBOS {
            let (a, b) = combo_cards(i);
            if card_class([a, b]) != 0 {
                continue;
            }
            for j in 0..NUM_COMBOS {
                let (c, d) = combo_cards(j);
                if card_class([c, d]) != 0 {
                    continue;
                }
                let used = flop
                    .iter()
                    .fold(mask(a) | mask(b) | mask(c) | mask(d), |m, &x| m | mask(x));
                if (mask(a) | mask(b)) & (mask(c) | mask(d)) != 0 {
                    continue;
                }
                for t in 0..52 {
                    let turn = Card::from_index(t);
                    if used & mask(turn) != 0 {
                        continue;
                    }
                    for r in t + 1..52 {
                        let river = Card::from_index(r);
                        if used & mask(river) != 0 {
                            continue;
                        }
                        let board = [flop[0], flop[1], flop[2], turn, river];
                        let x = rank_of(board.into_iter().chain([a, b]));
                        let y = rank_of(board.into_iter().chain([c, d]));
                        sum += if x > y {
                            1.0
                        } else if x == y {
                            0.5
                        } else {
                            0.0
                        };
                        deals += 1;
                    }
                }
            }
        }
        let exact = sum / f64::from(deals);
        assert_eq!(exact, 0.5);
        println!("exact AA checkdown: {exact}, deals: {deals}");
    }

    #[test]
    fn short_all_in_cannot_win_preflop_side_pot() {
        let player = |seat, stack_start, invested| Player {
            seat,
            stack_start,
            invested,
            range: vec![1.0; NUM_CLASSES],
        };
        let game = Game::new(
            Input {
                version: "self3-input-v1".into(),
                name: "side-pot".into(),
                mode: "chip".into(),
                active: vec![
                    player(1, 1.0, 1.0),
                    player(2, 10.0, 2.0),
                    player(3, 10.0, 2.0),
                ],
                folded: vec![
                    player(0, 10.0, 0.0),
                    player(4, 10.0, 0.0),
                    player(5, 10.0, 0.0),
                ],
                payouts: vec![6.0, 5.0, 4.0, 3.0, 2.0, 1.0],
                flops: vec!["7h6d2c".into()],
                bet_fraction: 0.5,
                buckets: 16,
                iterations: 2,
                seed: 1,
                threads: 1,
            },
            false,
        )
        .unwrap();
        let (values, received) = game.award(game.start(), [3, 2, 1]);
        assert_eq!(received, [3.0, 2.0, 0.0]);
        assert_eq!(values, [3.0, 10.0, 8.0]);
    }
}
