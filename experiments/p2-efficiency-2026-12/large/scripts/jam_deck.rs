// Append to fold_cards.rs in a test build. For a full-range cash caller,
// expose the expected count per class just before the last fold. A card
// removed by this last fold cannot affect another decision on this branch.
#[cfg(test)]
pub(crate) fn closing_counts(
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    decision: usize,
) -> Vec<[f64; 169]> {
    assert!(model.game().is_chip_ev() && model.weights.iter().flatten().all(|&x| x == 1.));
    let catalog = Classes::get();
    let mut earlier = Vec::new();
    let mut z = decision;
    while let Some((parent, a)) = tree.nodes[z].parent {
        if tree.nodes[parent].labels[a] == "fold" {
            earlier.push((z, tree.nodes[parent].actor.unwrap()));
        }
        z = parent;
    }
    earlier.reverse();
    let cards: Vec<[u8; 2]> = (0..COMBOS)
        .map(|v| catalog.cards(v).map(|card| card.index() as u8))
        .collect();
    let classes: Vec<u8> = (0..COMBOS).map(|v| class(v) as u8).collect();
    (0..169)
        .into_par_iter()
        .map(|hero| {
            let counts = std::array::from_fn(|d| f64::from(catalog.k(hero, d)));
            let total = counts.iter().sum::<f64>();
            let mut decks = Decks {
                lines: [1.; 52],
                ranges: [1.; 52],
            };
            for card in catalog.cards(catalog.representative(hero)) {
                decks.lines[card.index()] = 0.;
            }
            let walk = Walk {
                tree,
                reach,
                weights: &model.weights,
                cards: &cards,
                classes: &classes,
                order: &[],
                edge: &[],
                hero,
                partial: false,
                counts,
                totals: vec![total; tree.seats],
                out: Vec::new(),
                ranks: Vec::new(),
                prizes: false,
                slots: &[],
                sub: Vec::new(),
            };
            for &(child, p) in &earlier {
                if walk.step(&mut decks, p, &walk.line(child, p))[0] == 0. {
                    return [0.; 169];
                }
            }
            let mut row = [0.; 169];
            let mut norm = 0.;
            for (pair, &d) in cards.iter().zip(&classes) {
                let [a, b] = pair.map(usize::from);
                let free = decks.lines[a] * decks.lines[b];
                norm += free;
                row[d as usize] += free;
            }
            row.map(|x| x * total / norm)
        })
        .collect()
}
