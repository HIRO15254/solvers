//! Independent all-in reference, conditioned on one hero class (whole initial ranges).
//! The first proposal row is the live villain. Reject the entire tuple on collision.
use anyhow::{Result, ensure};
use nlh::{ALL_CARDS, Card, class_of_combo, combo_cards, rank_of};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use serde::Deserialize;
use std::io::{self, BufRead};

#[derive(Deserialize)]
struct Site {
    hero: usize,
    ranges: Vec<Vec<f64>>,
    pot: u32,
    tie: u32,
    samples: usize,
    seed: u64,
}

fn simulate(s: Site) -> Result<()> {
    ensure!(s.hero < 169 && s.ranges.len() == 5 && s.pot.abs_diff(2 * s.tie) <= 1);
    let hand = |i| {
        let (a, b) = combo_cards(i);
        ([a, b], (1u64 << a.index()) | (1u64 << b.index()))
    };
    let (hero, mask) = hand((0..1326).find(|&i| class_of_combo(i) == s.hero).unwrap());
    let mut proposals = Vec::new();
    let mut scale = 1.;
    for (j, w) in s.ranges.iter().enumerate() {
        ensure!(w.len() == 169 && w.iter().all(|x| (0.0..=1.0).contains(x)));
        let mut sum = 0.;
        let mut choices = Vec::new();
        for i in 0..1326 {
            let (cards, bits) = hand(i);
            let x = w[class_of_combo(i)];
            if bits & mask == 0 && x > 0. {
                sum += x;
                choices.push((sum, cards, bits));
            }
        }
        ensure!(sum > 0.);
        let n = 50 - 2 * j;
        scale *= sum / (n * (n - 1) / 2) as f64;
        proposals.push((sum, choices));
    }
    let mut rng = ChaCha8Rng::seed_from_u64(s.seed);
    const BLOCKS: usize = 32;
    ensure!(s.samples >= BLOCKS && s.samples.is_multiple_of(BLOCKS));
    let deck: Vec<Card> = ALL_CARDS.into_iter().collect();
    ensure!(deck.iter().enumerate().all(|(i,c)| i == c.index()));
    let mut batches = [[0u64; 2]; BLOCKS];
    for batch in &mut batches {
        'deal: for _ in 0..s.samples / BLOCKS {
            let mut used = mask;
            let mut villain = hero;
            for (j, (sum, choices)) in proposals.iter().enumerate() {
                let x = rng.gen_range(0.0..*sum);
                let (_, cards, bits) = choices[choices.partition_point(|v| v.0 <= x)];
                if bits & used != 0 { continue 'deal; }
                used |= bits;
                if j == 0 { villain = cards; }
            }
            let board: [Card; 5] = std::array::from_fn(|_| loop {
                let i = rng.gen_range(0..52usize);
                if used & (1u64 << i) == 0 {
                    used |= 1u64 << i;
                    break deck[i];
                }
            });
            let [a,b] = [hero, villain].map(|h| rank_of(board.into_iter().chain(h)));
            batch[0] += 1;
            batch[1] += u64::from(if a > b { s.pot } else if a == b { s.tie } else { 0 });
        }
    }
    println!("{}", serde_json::to_string(&(scale, batches))?);
    Ok(())
}

fn main() -> Result<()> {
    for line in io::stdin().lock().lines() {
        simulate(serde_json::from_str(&line?)?)?;
    }
    Ok(())
}
