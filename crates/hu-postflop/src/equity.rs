//! Range-vs-range showdown equity, averaged over remaining runouts.
//! The reporting path falls back to compatible-pair sums near cancellation.

use nlh::{Card, CardSet, HandRank, NUM_COMBOS, PerPlayer, Player, combo_cards, rank_of};

use crate::kernel::{self, Hand, RankedHands};

/// Every live combo's `(HandRank, combo)` pair for a completed 5-card
/// board, sorted ascending by rank — the same construction
/// `postflop::Builder::rank_table_id` uses for its showdown tables.
fn rank_table(
    board5: &[Card; 5],
    combos: impl Iterator<Item = usize>,
    sorted: &mut Vec<(HandRank, u32)>,
) -> RankedHands {
    let board_set: CardSet = board5.iter().copied().collect();
    sorted.clear();
    for combo in combos {
        let (c1, c2) = combo_cards(combo);
        if board_set.contains(c1) || board_set.contains(c2) {
            continue;
        }
        let rank = rank_of(board5.iter().copied().chain([c1, c2]));
        sorted.push((rank, combo as u32));
    }
    sorted.sort_unstable();
    let mut table = RankedHands::default();
    for &(rank, combo) in sorted.iter() {
        if table.groups.last().is_none_or(|&(r, _)| r != rank) {
            table.groups.push((rank, table.hands.len()));
        }
        let (a, b) = combo_cards(combo as usize);
        table.hands.push(Hand {
            local: combo as u16,
            cards: [a.index() as u8, b.index() as u8],
        });
        table.groups.last_mut().unwrap().1 = table.hands.len();
    }
    table
}

/// Every unordered completion of `board` (3, 4, or 5 cards) to a full
/// 5-card board, as the missing cards drawn from the rest of the deck. Each
/// returned runout is equally likely.
fn runouts(board: &[Card]) -> Vec<Vec<Card>> {
    let board_set: CardSet = board.iter().copied().collect();
    let remaining: Vec<Card> = nlh::ALL_CARDS
        .into_iter()
        .filter(|c| !board_set.contains(*c))
        .collect();
    match 5 - board.len() {
        0 => vec![Vec::new()],
        1 => remaining.iter().map(|&c| vec![c]).collect(),
        2 => {
            let mut out = Vec::with_capacity(remaining.len() * (remaining.len() - 1) / 2);
            for i in 0..remaining.len() {
                for j in (i + 1)..remaining.len() {
                    out.push(vec![remaining[i], remaining[j]]);
                }
            }
            out
        }
        _ => unreachable!("board must have 3, 4, or 5 cards"),
    }
}

/// Showdown equity of every combo in each player's range against the
/// other player's range, averaged uniformly over every remaining runout of
/// `board` (3, 4, or 5 cards).
///
/// For a hero combo `h`, `equity[h]` is
/// `sum(win + 0.5*tie) / sum(win + tie + lose)`, both sums taken over every
/// runout disjoint from `h`'s two cards and every opponent combo compatible
/// with both `h` and that runout, weighted by the opponent's range. Combos
/// with zero total compat across every runout (e.g. combos sharing a card
/// with `board`) get `0.0`.
pub fn range_equity(board: &[Card], ranges: &PerPlayer<Vec<f32>>) -> PerPlayer<Vec<f32>> {
    equity_impl::<false>(board, ranges)
}

/// Report-only equity for nonzero OOP root hands. Other entries are unspecified.
pub(crate) fn report_oop_equity(board: &[Card], ranges: &PerPlayer<Vec<f32>>) -> Vec<f32> {
    std::mem::take(&mut equity_impl::<true>(board, ranges)[Player::P0])
}

fn equity_impl<const REPORT: bool>(
    board: &[Card],
    ranges: &PerPlayer<Vec<f32>>,
) -> PerPlayer<Vec<f32>> {
    assert!(
        (3..=5).contains(&board.len()),
        "board must have 3 (flop), 4 (turn), or 5 (river) cards"
    );
    assert_eq!(ranges[Player::P0].len(), NUM_COMBOS);
    assert_eq!(ranges[Player::P1].len(), NUM_COMBOS);

    let mut numerator = PerPlayer::new(
        vec![0.0f64; NUM_COMBOS],
        if REPORT {
            Vec::new()
        } else {
            vec![0.0f64; NUM_COMBOS]
        },
    );
    let mut denominator = PerPlayer::new(
        vec![0.0f64; NUM_COMBOS],
        if REPORT {
            Vec::new()
        } else {
            vec![0.0f64; NUM_COMBOS]
        },
    );
    let mut num_out = vec![0.0f32; NUM_COMBOS];
    let mut denom_out = vec![0.0f32; NUM_COMBOS];
    let same: Vec<u16> = (0..NUM_COMBOS as u16).collect();
    let mut opponents = Vec::new();
    // The dense path does not need a support allocation.
    let support: Vec<usize> = if REPORT {
        (0..NUM_COMBOS)
            .filter(|&i| ranges[Player::P0][i] != 0.0 || ranges[Player::P1][i] != 0.0)
            .collect()
    } else {
        Vec::new()
    };
    let mut ranks = Vec::with_capacity(if REPORT { support.len() } else { NUM_COMBOS });

    for missing in runouts(board) {
        let mut board5 = [board[0]; 5];
        board5[..board.len()].copy_from_slice(board);
        board5[board.len()..].copy_from_slice(&missing);
        let sorted = if REPORT {
            rank_table(&board5, support.iter().copied(), &mut ranks)
        } else {
            rank_table(&board5, 0..NUM_COMBOS, &mut ranks)
        };

        for p in Player::BOTH {
            if REPORT && p == Player::P1 {
                continue;
            }
            let opp = p.opponent();
            num_out.fill(0.0);
            denom_out.fill(0.0);
            kernel::showdown_kernel(
                &sorted,
                &sorted,
                &same,
                [1.0, 0.5, 0.0],
                &ranges[opp],
                &mut num_out,
            );
            kernel::fold_kernel(
                &sorted.hands,
                &sorted.hands,
                &same,
                1.0,
                0,
                &ranges[opp],
                &mut denom_out,
            );
            let total: f64 = sorted
                .hands
                .iter()
                .map(|h| ranges[opp][h.local as usize] as f64)
                .sum();
            if total == 0.0 {
                continue;
            }
            // The kernels sum at most NUM_COMBOS terms and subtract card
            // totals. Recompute values near their accumulated rounding error.
            let error_factor = f64::EPSILON * (NUM_COMBOS as f64) * 8.0;
            let threshold = total * error_factor;
            opponents.clear();
            let mut opp_start = 0;
            for &(rank, end) in &sorted.groups {
                for hand in &sorted.hands[opp_start..end] {
                    let weight = ranges[opp][hand.local as usize] as f64;
                    if weight != 0.0 {
                        opponents.push((rank, *hand, weight));
                    }
                }
                opp_start = end;
            }
            let mut start = 0;
            let mut le_mass = 0.0;
            for &(rank, end) in &sorted.groups {
                le_mass += sorted.hands[start..end]
                    .iter()
                    .map(|hand| ranges[opp][hand.local as usize] as f64)
                    .sum::<f64>();
                for hero in &sorted.hands[start..end] {
                    let combo = hero.local as usize;
                    if REPORT && ranges[p][combo] == 0.0 {
                        continue;
                    }
                    let mut n = num_out[combo] as f64;
                    let mut d = denom_out[combo] as f64;
                    if n.abs() < le_mass * error_factor || d.abs() < threshold {
                        n = 0.0;
                        d = 0.0;
                        for &(opp_rank, hand, weight) in &opponents {
                            if hero.cards[0] == hand.cards[0]
                                || hero.cards[0] == hand.cards[1]
                                || hero.cards[1] == hand.cards[0]
                                || hero.cards[1] == hand.cards[1]
                            {
                                continue;
                            }
                            let score = if rank > opp_rank {
                                1.0
                            } else if rank == opp_rank {
                                0.5
                            } else {
                                0.0
                            };
                            n += score * weight;
                            d += weight;
                        }
                    }
                    numerator[p][combo] += n;
                    denominator[p][combo] += d;
                }
                start = end;
            }
        }
    }

    PerPlayer::new(
        (0..NUM_COMBOS)
            .map(|combo| {
                let d = denominator[Player::P0][combo];
                if d != 0.0 {
                    (numerator[Player::P0][combo] / d) as f32
                } else {
                    0.0
                }
            })
            .collect(),
        if REPORT {
            Vec::new()
        } else {
            (0..NUM_COMBOS)
                .map(|combo| {
                    let d = denominator[Player::P1][combo];
                    if d != 0.0 {
                        (numerator[Player::P1][combo] / d) as f32
                    } else {
                        0.0
                    }
                })
                .collect()
        },
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use nlh::combo_index;

    #[test]
    fn report_support_matches_dense_bits_on_each_street() {
        let combo = |a: &str, b: &str| combo_index(a.parse().unwrap(), b.parse().unwrap());
        let mut oop = vec![0.0; NUM_COMBOS];
        let mut ip = vec![0.0; NUM_COMBOS];
        for (a, b, weight) in [
            ("As", "Ah", 1.0),
            ("As", "Ks", 0.25),
            ("9c", "9d", 0.3),
            ("4c", "5d", 0.1),
            ("2c", "3d", 1e-20),
        ] {
            oop[combo(a, b)] = weight;
        }
        for (a, b, weight) in [
            ("As", "Ks", 1.0),
            ("9c", "9d", 0.7),
            ("2c", "3d", 1e-20),
            ("Qh", "Qs", 0.2),
        ] {
            ip[combo(a, b)] = weight;
        }
        let ranges = PerPlayer::new(oop, ip);
        for board in ["4c 5d 7h", "4c 5d 7h 9s", "4c 5d 7h 9s Jc"] {
            let cards: Vec<Card> = board
                .split_whitespace()
                .map(|c| c.parse().unwrap())
                .collect();
            let dense = range_equity(&cards, &ranges);
            let report = report_oop_equity(&cards, &ranges);
            for i in 0..NUM_COMBOS {
                if ranges[Player::P0][i] != 0.0 {
                    assert_eq!(
                        dense[Player::P0][i].to_bits(),
                        report[i].to_bits(),
                        "{board}, combo {i}"
                    );
                }
            }
            // Public API must still evaluate a hero absent from its own range.
            assert_ne!(dense[Player::P0][combo("Kd", "Kh")], 0.0);
        }
        let mut oop = vec![0.0; NUM_COMBOS];
        let mut ip = vec![0.0; NUM_COMBOS];
        oop[combo("As", "Ah")] = 1.0;
        ip[combo("As", "Ks")] = 1.0;
        ip[combo("9c", "9d")] = 1.0;
        ip[combo("2c", "3d")] = 1e-20;
        let ranges = PerPlayer::new(oop, ip);
        let board: Vec<Card> = "4c 5d 7h 9s Jc"
            .split_whitespace()
            .map(|c| c.parse().unwrap())
            .collect();
        let i = combo("As", "Ah");
        let dense = range_equity(&board, &ranges)[Player::P0][i];
        let report = report_oop_equity(&board, &ranges)[i];
        assert!((dense / 1e-20 - 1.0).abs() < 1e-5);
        assert_eq!(dense.to_bits(), report.to_bits());
    }
}
