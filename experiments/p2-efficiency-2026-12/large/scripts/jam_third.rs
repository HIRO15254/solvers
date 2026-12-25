//! Offline T2 extension: outcomes for two live classes and a third, folded class.
//! Read c,d as space-separated indices. Each output is one integer JSON record.
use nlh::{ALL_CARDS, BoardRanker, Card, class_of_combo, combo_cards};
use rayon::prelude::*;
use std::collections::BTreeMap;
use std::io::{self, BufRead};

const BOARDS: u64 = 1_712_304; // C(48,5)
const DEAD_BOARDS: u64 = 1_370_754; // C(46,5)

type Hand = [Card; 2];

fn orbit(h: Hand, v: Hand) -> [u32; 4] {
    let mut suits = [0; 4];
    for c in h {
        suits[c.suit() as usize] |= 1 << c.rank();
    }
    for c in v {
        suits[c.suit() as usize] |= 1 << (13 + c.rank());
    }
    suits.sort_unstable();
    suits
}

// Only wins and ties are needed. Pack their counters into the two halves of
// a u64: a fixed live pair has far fewer than 2^32 boards. No carry occurs.
fn boards(h: Hand, v: Hand, deck: &[Card; 48]) -> (u64, [u64; 48], [[u64; 48]; 48]) {
    let mut both = [[0u64; 48]; 48];
    let mut hit = [0u64; 48];
    let mut total = 0;
    for e in 4..48 {
        for d in 3..e {
            for c in 2..d {
                for b in 1..c {
                    let mut subtotal = 0;
                    for a in 0..b {
                        let r = BoardRanker::new([deck[a], deck[b], deck[c], deck[d], deck[e]]);
                        let x = r.rank(h);
                        let y = r.rank(v);
                        let value = u64::from(x > y) | (u64::from(x == y) << 32);
                        subtotal += value;
                        hit[a] += value;
                        both[a][b] += value;
                        both[a][c] += value;
                        both[a][d] += value;
                        both[a][e] += value;
                    }
                    total += subtotal;
                    for j in [b, c, d, e] {
                        hit[j] += subtotal;
                    }
                    both[b][c] += subtotal;
                    both[b][d] += subtotal;
                    both[b][e] += subtotal;
                    both[c][d] += subtotal;
                    both[c][e] += subtotal;
                    both[d][e] += subtotal;
                }
            }
        }
    }
    (total, hit, both)
}

fn table(c: usize, d: usize, hands: &[Vec<Hand>], classes: &[[usize; 52]; 52]) -> String {
    let h = hands[c][0];
    let mut groups = BTreeMap::new();
    for &v in &hands[d] {
        if h.iter().all(|a| !v.contains(a)) {
            groups.entry(orbit(h, v)).or_insert((v, 0u64)).1 += 1;
        }
    }
    // Entries per folded class: compatible combo pairs, W/T ignoring board
    // removal, W/T after board removal, W/T summed over its two single hits.
    let mut out = vec![[0u64; 7]; 169];
    for &(v, multiplicity) in groups.values() {
        let mut free = ALL_CARDS
            .into_iter()
            .filter(|a| !h.contains(a) && !v.contains(a));
        let deck = std::array::from_fn(|_| free.next().unwrap());
        let (total, hit, both) = boards(h, v, &deck);
        let unpack = |x: u64| [x & 0xffff_ffff, x >> 32];
        let [w, t] = unpack(total);
        assert!(w + t <= BOARDS);
        for b in 1..48 {
            for a in 0..b {
                let [sw, st] = unpack(hit[a] + hit[b]);
                let [bw, bt] = unpack(both[a][b]);
                let (win, tie) = (w + bw - sw, t + bt - st);
                assert!(win + tie <= DEAD_BOARDS);
                let k = classes[deck[a].index()][deck[b].index()];
                for (entry, x) in out[k].iter_mut().zip([1, w, t, win, tie, sw, st]) {
                    *entry += multiplicity * x;
                }
            }
        }
    }
    serde_json::to_string(&(c, d, groups.len(), out)).unwrap()
}

fn main() -> io::Result<()> {
    let mut hands = vec![Vec::new(); 169];
    let mut classes = [[usize::MAX; 52]; 52];
    for i in 0..1326 {
        let (a, b) = combo_cards(i);
        let k = class_of_combo(i);
        classes[a.index()][b.index()] = k;
        classes[b.index()][a.index()] = k;
        hands[k].push([a, b]);
    }
    let mut pairs = Vec::new();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let (c, d) = line.split_once(' ').unwrap();
        pairs.push((c.parse::<usize>().unwrap(), d.parse::<usize>().unwrap()));
    }
    let results: Vec<_> = pairs
        .par_iter()
        .map(|&(c, d)| table(c, d, &hands, &classes))
        .collect();
    for row in results {
        println!("{row}");
    }
    Ok(())
}
