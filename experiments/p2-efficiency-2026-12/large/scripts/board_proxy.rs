//! For each five-card board, return class counts and the signed showdown
//! margin versus all legal opponent combos. No betting or range input.
use nlh::{ALL_CARDS, Card, rank_of};
use std::io::{self, BufRead};

fn class(a: Card, b: Card) -> usize {
    let x = 12 - a.rank() as usize;
    let y = 12 - b.rank() as usize;
    if a.suit() == b.suit() {
        x.min(y) * 13 + x.max(y)
    } else {
        x.max(y) * 13 + x.min(y)
    }
}

fn profile(board: [Card; 5], verify: bool) -> ([i32; 169], [i32; 169]) {
    let mut hands = Vec::with_capacity(1081);
    for a in ALL_CARDS {
        if board.contains(&a) {
            continue;
        }
        for b in ALL_CARDS.into_iter().take(a.index()) {
            if !board.contains(&b) {
                hands.push((rank_of(board.into_iter().chain([a, b])), a, b));
            }
        }
    }
    assert_eq!(hands.len(), 1081, "repeated board card");
    hands.sort_unstable_by_key(|h| h.0);
    let mut counts = [0; 169];
    let mut margin = [0; 169];
    let mut used = [0; 52];
    let mut start = 0;
    while start < hands.len() {
        let mut end = start;
        let mut tied = [0; 52];
        while end < hands.len() && hands[end].0 == hands[start].0 {
            let (_, a, b) = hands[end];
            tied[a.index()] += 1;
            tied[b.index()] += 1;
            end += 1;
        }
        for &(rank, a, b) in &hands[start..end] {
            let win = start as i32 - used[a.index()] - used[b.index()];
            let tie = (end - start) as i32 - tied[a.index()] - tied[b.index()] + 1;
            // C(45,2) legal opponents. The +1 in tie restores the hero hand
            // subtracted twice when removing opponents with either card.
            let diff = 2 * win + tie - 990;
            if verify {
                let mut exact = 0;
                for &(opponent, u, v) in &hands {
                    if u != a && u != b && v != a && v != b {
                        exact += i32::from(rank > opponent) - i32::from(rank < opponent);
                    }
                }
                assert_eq!(diff, exact);
            }
            let c = class(a, b);
            counts[c] += 1;
            margin[c] += diff;
        }
        for i in 0..52 {
            used[i] += tied[i];
        }
        start = end;
    }
    assert_eq!(margin.iter().sum::<i32>(), 0);
    (counts, margin)
}

fn main() {
    let verify = std::env::args().nth(1).as_deref() == Some("--verify");
    for line in io::stdin().lock().lines() {
        let hand: Vec<Card> = line
            .unwrap()
            .split_whitespace()
            .map(|s| s.parse().unwrap())
            .collect();
        let (counts, margin) = profile(hand.try_into().expect("need five cards"), verify);
        println!("[{counts:?},{margin:?}]");
    }
}
