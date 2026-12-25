use super::Board;
use crate::trunk::l0::ordered::Ordered;
use nlh::{ALL_CARDS, Card, NUM_COMBOS, combo_index};

/// A board's joint folded likelihood, in showdown order on both axes. Only
/// opponents with positive entry reach need a column. Chips and action
/// reaches do not enter the matrix, so all action leaves can reuse it.
#[derive(Default)]
pub(in crate::trunk::l1) struct Matchups {
    weights: Vec<f64>,
    opponents: Vec<usize>,
    breaks: Vec<(usize, usize)>,
}

impl Matchups {
    pub(in crate::trunk::l1) fn prepare(
        &mut self,
        board: &Board,
        folds: &Ordered,
        opponent: &[f64],
    ) {
        let mut column = [usize::MAX; NUM_COMBOS];
        self.opponents.clear();
        for &hand in &board.sorted {
            if opponent[hand] > 0.0 {
                column[hand] = self.opponents.len();
                self.opponents.push(hand);
            }
        }
        let width = self.opponents.len();
        self.weights.clear();
        self.weights.resize(board.sorted.len() * width, 0.0);
        self.breaks.clear();
        if width == 0 {
            return;
        }
        let mut row = [0; NUM_COMBOS];
        let mut end = 0;
        for &(start, stop) in &board.groups {
            let begin = end;
            let rank = board.ranks[board.sorted[start]];
            while end < width && board.ranks[self.opponents[end]] == rank {
                end += 1;
            }
            self.breaks.resize(stop, (begin, end));
            for (i, &hand) in board.sorted[start..stop].iter().enumerate() {
                row[hand] = (start + i) * width;
            }
        }
        let public = board.cards.iter().fold(0_u64, |mask, c| mask | bit(*c));
        let mut undealt = ALL_CARDS.into_iter().filter(|&c| public & bit(c) == 0);
        let cards: [Card; 47] = std::array::from_fn(|_| undealt.next().unwrap());
        let bits = cards.map(bit);
        let slots: [[(usize, usize); 47]; 47] = std::array::from_fn(|i| {
            std::array::from_fn(|j| {
                if j > i {
                    let h = combo_index(cards[i], cards[j]);
                    (row[h], column[h])
                } else {
                    (0, usize::MAX)
                }
            })
        });
        // All three partitions of a four-card set, in both directions, have
        // one likelihood. Colliding pairs never get written.
        for a in 0..44 {
            let mask_a = public | bits[a];
            for b in a + 1..45 {
                let mask_b = mask_a | bits[b];
                for c in b + 1..46 {
                    let mask_c = mask_b | bits[c];
                    for d in c + 1..47 {
                        let pairs = [
                            (slots[a][b], slots[c][d]),
                            (slots[a][c], slots[b][d]),
                            (slots[a][d], slots[b][c]),
                        ];
                        if pairs
                            .iter()
                            .all(|(x, y)| x.1 == usize::MAX && y.1 == usize::MAX)
                        {
                            continue;
                        }
                        let weight = folds.probability(mask_c | bits[d]);
                        for ((x_row, x_col), (y_row, y_col)) in pairs {
                            if y_col != usize::MAX {
                                self.weights[x_row + y_col] = weight;
                            }
                            if x_col != usize::MAX {
                                self.weights[y_row + x_col] = weight;
                            }
                        }
                    }
                }
            }
        }
    }

    /// Sum opponent reach times folded likelihood into hero-win/tie/lose
    /// masses. Both output and the work vector are recycled by the walk.
    pub(in crate::trunk::l1) fn outcomes(
        &self,
        board: &Board,
        opponent: &[f64],
        compact: &mut Vec<f64>,
        out: &mut [[f64; 3]],
    ) {
        let width = self.opponents.len();
        compact.clear();
        compact.extend(self.opponents.iter().map(|&h| opponent[h]));
        if compact.iter().all(|&r| r == 0.0) {
            for &h in &board.sorted {
                out[h] = [0.0; 3];
            }
            return;
        }
        for ((&h, row), &(a, b)) in board
            .sorted
            .iter()
            .zip(self.weights.chunks_exact(width))
            .zip(&self.breaks)
        {
            out[h] = [
                dot(&row[..a], &compact[..a]),
                dot(&row[a..b], &compact[a..b]),
                dot(&row[b..], &compact[b..]),
            ];
        }
    }
}

fn bit(card: Card) -> u64 {
    1 << card.index()
}

fn dot(a: &[f64], b: &[f64]) -> f64 {
    a.iter().zip(b).map(|(x, y)| x * y).sum()
}
