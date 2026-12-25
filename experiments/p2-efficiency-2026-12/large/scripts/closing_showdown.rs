//! Cash only. One equal main pot, optionally a two-seat side pot.
//! Input lines are separate reach-weighted decisions, not conditional deals.
use anyhow::{Result, ensure};
use nlh::{ALL_CARDS, Card, rank_of};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use serde::Deserialize;
use std::io::{self, BufRead};

#[derive(Deserialize)]
struct Trial {
    // Seat 0 is the caller, seat 1 the other covering seat and seat 2 the short stack.
    reaches: Vec<Vec<f64>>,
    main: usize,
    side: usize,
    samples: usize,
    seed: u64,
    #[serde(flatten)]
    mode: Mode,
}

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Mode {
    Closing { calls: Vec<Vec<f64>>, cost: usize },
    // BB is seat 2. Bits 0 and 1 say which covering players still contest the main pot.
    Payout { live: usize },
    // Same deals as Payout; return accepted count and hero payout by class.
    ByClass { by_class: usize },
}

struct Hands {
    sums: Vec<f64>,
    cards: Vec<([Card; 2], usize, u64)>,
    mass: f64,
}

impl Hands {
    fn new(reach: &[f64]) -> Result<Self> {
        ensure!(reach.len() == 169 && reach.iter().all(|p| (0.0..=1.0).contains(p)));
        let mut out = Self {
            sums: Vec::with_capacity(1326),
            cards: Vec::with_capacity(1326),
            mass: 0.0,
        };
        for a in ALL_CARDS {
            for b in ALL_CARDS.into_iter().take(a.index()) {
                let x = 12 - a.rank() as usize;
                let y = 12 - b.rank() as usize;
                let c = if a.suit() == b.suit() {
                    x.min(y) * 13 + x.max(y)
                } else {
                    x.max(y) * 13 + x.min(y)
                };
                if reach[c] > 0.0 {
                    out.mass += reach[c];
                    out.sums.push(out.mass);
                    out.cards
                        .push(([a, b], c, (1u64 << a.index()) | (1u64 << b.index())));
                }
            }
        }
        Ok(out)
    }
}

fn share<T: Ord>(ranks: &[T]) -> f64 {
    let best = ranks.iter().max().unwrap();
    if &ranks[0] == best {
        1.0 / ranks.iter().filter(|&x| x == best).count() as f64
    } else {
        0.0
    }
}

const BLOCKS: usize = 40;

fn run(t: Trial) -> Result<()> {
    ensure!(
        (3..=9).contains(&t.reaches.len()) && t.samples > 0 && t.samples.is_multiple_of(BLOCKS)
    );
    ensure!(t.main > 0 && matches!(t.side, 0 | 2));
    match &t.mode {
        Mode::Closing { calls, cost } => {
            ensure!(t.main > *cost && *cost > 0 && calls.len() == 2);
            for row in calls {
                ensure!(row.len() == 169 && row.iter().all(|x| (0.0..=1.0).contains(x)));
            }
        }
        Mode::Payout { live } | Mode::ByClass { by_class: live } => {
            ensure!(*live <= 3 && (t.side == 0 || *live == 3))
        }
    }
    let hands = t
        .reaches
        .iter()
        .map(|row| Hands::new(row))
        .collect::<Result<Vec<_>>>()?;
    // Divide by the size of the physical deal space. A collision contributes zero;
    // resampling just the colliding seat would bias the reach and the hand mix.
    let mut scale = 1.0;
    for (seat, range) in hands.iter().enumerate() {
        let n = 52 - 2 * seat;
        scale *= range.mass / (n * (n - 1) / 2) as f64;
    }
    let mut cards = ALL_CARDS.into_iter();
    let deck: [Card; 52] = std::array::from_fn(|_| cards.next().unwrap());
    ensure!(deck.iter().enumerate().all(|(i, card)| i == card.index()));
    let mut rng = ChaCha8Rng::seed_from_u64(t.seed);
    let mut blocks = [[0.0; 8]; BLOCKS];
    let mut groups = matches!(t.mode, Mode::ByClass { .. }).then(|| vec![[[0.0; 2]; 169]; BLOCKS]);
    if scale > 0.0 {
        for (block, row) in blocks.iter_mut().enumerate() {
            'deal: for _ in 0..t.samples / BLOCKS {
                let mut used = 0u64;
                let mut active = [[deck[0]; 2]; 3];
                let mut hero = 0;
                for (i, h) in hands.iter().enumerate() {
                    let x = rng.gen_range(0.0..h.mass);
                    let (pair, c, mask) = h.cards[h.sums.partition_point(|&v| v <= x)];
                    if mask & used != 0 {
                        continue 'deal;
                    }
                    used |= mask;
                    if i == 0 {
                        hero = c;
                    }
                    if i < 3 {
                        active[i] = pair;
                    }
                }
                if let Mode::Payout { live: 0 } | Mode::ByClass { by_class: 0 } = t.mode {
                    if let Some(groups) = &mut groups {
                        groups[block][hero][0] += 1.0;
                    } else {
                        row[0] += 1.0;
                        row[3] += t.main as f64;
                    }
                    continue;
                }
                let mut board = [deck[0]; 5];
                for card in &mut board {
                    loop {
                        let i = rng.gen_range(0..52);
                        if used & (1u64 << i) == 0 {
                            *card = deck[i];
                            used |= 1u64 << i;
                            break;
                        }
                    }
                }
                let ranks = active.map(|pair| rank_of(board.into_iter().chain(pair)));
                let Mode::Closing { ref calls, cost } = t.mode else {
                    let pot = t.main as f64;
                    if let Mode::ByClass { by_class } = t.mode {
                        let entry = &mut groups.as_mut().unwrap()[block][hero];
                        entry[0] += 1.0;
                        entry[1] += match by_class {
                            1 => pot * share(&[ranks[0], ranks[2]]),
                            3 => pot * share(&ranks) + t.side as f64 * share(&ranks[..2]),
                            _ => 0.0,
                        };
                        continue;
                    }
                    let Mode::Payout { live } = t.mode else {
                        unreachable!()
                    };
                    row[0] += 1.0;
                    if live == 3 {
                        let x = pot * share(&ranks);
                        let y = pot * share(&[ranks[1], ranks[0], ranks[2]]);
                        let extra = t.side as f64 * share(&ranks[..2]);
                        row[1] += x + extra;
                        row[2] += y + (t.side as f64 - extra);
                        row[3] += pot - x - y;
                    } else {
                        let seat = live - 1;
                        let x = pot * share(&[ranks[seat], ranks[2]]);
                        row[seat + 1] += x;
                        row[3] += pot - x;
                    }
                    continue;
                };
                let equity = share(&ranks);
                let value =
                    t.main as f64 * equity + t.side as f64 * share(&ranks[..2]) - cost as f64;
                let a = calls[0][hero];
                let b = calls[1][hero];
                for (total, x) in row.iter_mut().zip([
                    1.0,
                    equity,
                    a,
                    b,
                    a * value,
                    b * value,
                    (b - a).abs(),
                    value,
                ]) {
                    *total += x;
                }
            }
        }
    }
    if let Some(groups) = groups {
        let mut entries = Vec::new();
        for (block, counts) in groups.iter().enumerate() {
            for (hero, &[n, paid]) in counts.iter().enumerate() {
                if n > 0.0 {
                    entries.push((block, hero, n, paid));
                }
            }
        }
        println!("{}", serde_json::to_string(&(scale, entries))?);
    } else {
        println!("{}", serde_json::to_string(&(scale, blocks.as_slice()))?);
    }
    Ok(())
}

fn main() -> Result<()> {
    for line in io::stdin().lock().lines() {
        run(serde_json::from_str(&line?)?)?;
    }
    Ok(())
}
