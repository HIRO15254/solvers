use aya_poker::base::{CARDS, Hand};
use aya_poker::poker_rank;

use crate::card::Card;

/// Comparable strength of a 5-7 card hand under standard poker rules.
/// Higher is stronger. Only used at tree-build time (showdown tables),
/// never inside the solve loop.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Debug)]
pub struct HandRank(pub u16);

/// Ranks a standard-poker hand of up to 7 cards.
pub fn rank_of(cards: impl IntoIterator<Item = Card>) -> HandRank {
    let mut hand = Hand::new();
    for card in cards {
        hand.insert_unchecked(&CARDS[card.index()]);
    }
    HandRank(poker_rank(&hand).0)
}

/// Ranks hole cards against a fixed, complete board.
pub struct BoardRanker(Hand);

impl BoardRanker {
    /// The five board cards must be distinct.
    #[inline]
    pub fn new(board: [Card; 5]) -> Self {
        let mut hand = Hand::new();
        for card in board {
            hand.insert_unchecked(&CARDS[card.index()]);
        }
        Self(hand)
    }

    /// Both hole cards must be distinct from each other and from the board.
    #[inline]
    pub fn rank(&self, hole: [Card; 2]) -> HandRank {
        let mut hand = self.0;
        for card in hole {
            hand.insert_unchecked(&CARDS[card.index()]);
        }
        HandRank(poker_rank(&hand).0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rank(s: &str) -> HandRank {
        rank_of(s.split_whitespace().map(|c| c.parse::<Card>().unwrap()))
    }

    #[test]
    fn hand_category_ordering() {
        let royal_flush = rank("As Ks Qs Js Ts");
        let quads = rank("Ac Ad Ah As Kc");
        let full_house = rank("Ac Ad Ah Kc Kd");
        let flush = rank("As Ks 9s 7s 3s");
        let straight = rank("9c 8d 7h 6s 5c");
        let trips = rank("Ac Ad Ah Kc Qd");
        let two_pair = rank("Ac Ad Kc Kd Qh");
        let pair = rank("Ac Ad Kc Qd Jh");
        let high_card = rank("Ac Kd Qh Js 9c");
        let hands = [
            high_card,
            pair,
            two_pair,
            trips,
            straight,
            flush,
            full_house,
            quads,
            royal_flush,
        ];
        for w in hands.windows(2) {
            assert!(w[0] < w[1], "{:?} should rank below {:?}", w[0], w[1]);
        }
    }

    #[test]
    fn seven_card_uses_best_five() {
        // Board gives a straight; both hole-card sets play the board.
        let a = rank("9c 8d 7h 6s 5c 2c 2d");
        let b = rank("9c 8d 7h 6s 5c 3h 2h");
        assert_eq!(a, b);
    }

    #[test]
    fn fixed_board_matches_seven_card_rank() {
        let mut seed = 1u64;
        for _ in 0..4096 {
            let mut used = 0u64;
            let [a, b, c, d, e, f, g] = std::array::from_fn(|_| {
                loop {
                    seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
                    let index = ((seed >> 32) % 52) as u8;
                    if used & (1 << index) == 0 {
                        used |= 1 << index;
                        break Card::from_index(index);
                    }
                }
            });
            let ranker = BoardRanker::new([a, b, c, d, e]);
            assert_eq!(ranker.rank([f, g]), rank_of([a, b, c, d, e, f, g]));
        }
    }

    #[test]
    fn kickers_matter() {
        assert!(rank("Ac Ad Kc Qd Jh") > rank("Ac Ad Kc Qd Th"));
    }
}
