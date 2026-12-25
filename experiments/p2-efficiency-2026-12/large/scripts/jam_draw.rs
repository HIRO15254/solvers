// In a trial copy, rename closing_showdown.rs's main to original_main and append.
// Keep the two contesting hands weighted. Put diffuse folds at the end;
// when drawing them uniformly from the remaining deck, correct the density.
#[derive(Deserialize)]
struct DealTrial {
    reaches: Vec<Vec<f64>>,
    main: usize,
    cost: usize,
    samples: usize,
    seed: u64,
    modes: String,
    ratios: Vec<Vec<f64>>,
}

fn valid_card(rng: &mut ChaCha8Rng, used: &mut u64, deck: &[Card; 52]) -> Card {
    loop {
        let i = rng.gen_range(0..52);
        let bit = 1u64 << i;
        if *used & bit == 0 {
            *used |= bit;
            return deck[i];
        }
    }
}

fn compare_draws(t: DealTrial) -> Result<()> {
    let n = t.reaches.len();
    ensure!(
        (3..=9).contains(&n)
            && t.main > t.cost
            && t.samples > 0
            && t.samples.is_multiple_of(BLOCKS)
    );
    ensure!(
        !t.ratios.is_empty()
            && t.ratios
                .iter()
                .all(|v| v.len() == 169 && v.iter().all(|x| x.abs() <= 1.))
    );
    let hands = t
        .reaches
        .iter()
        .map(|r| Hands::new(r))
        .collect::<Result<Vec<_>>>()?;
    let mut cards = ALL_CARDS.into_iter();
    let deck: [Card; 52] = std::array::from_fn(|_| cards.next().unwrap());
    ensure!(deck.iter().enumerate().all(|(i, c)| i == c.index()));
    let mut index = [[0usize; 52]; 52];
    for &([a, b], c, _) in &Hands::new(&[1.; 169])?.cards {
        index[a.index()][b.index()] = c;
        index[b.index()][a.index()] = c;
    }
    let mut scale = 1.;
    let mut density = Vec::new();
    for (i, h) in hands.iter().enumerate() {
        ensure!(h.mass > 0.);
        let size = 52 - 2 * i;
        scale *= h.mass / (size * (size - 1) / 2) as f64;
        let second: f64 = h
            .cards
            .iter()
            .map(|&(_, c, _)| t.reaches[i][c].powi(2))
            .sum();
        density.push(h.mass * h.mass / second);
    }
    let mut ordered: Vec<usize> = (0..n).collect();
    ordered.sort_by(|&a, &b| density[a].total_cmp(&density[b]));
    let mut reports = Vec::new();
    for variant in t.modes.bytes() {
        ensure!(matches!(variant, b'A' | b'B' | b'C'));
        let mut order = if variant == b'A' {
            (0..n).collect::<Vec<_>>()
        } else {
            ordered.clone()
        };
        let mut tail = Vec::new();
        if variant == b'C' {
            // A folded hand keeps its weighted proposal when it is narrow.
            // Counting effective combinations only chooses the proposal;
            // every pair with positive reach remains in its support.
            let mut left = n;
            for &s in ordered.iter().rev() {
                if s == 0 || s == 2 {
                    continue;
                }
                let cards = 52 - 2 * (left - 1);
                let remaining = (cards * (cards - 1) / 2) as f64;
                if density[s] <= remaining {
                    break;
                }
                tail.push((s, remaining / hands[s].mass));
                left -= 1;
            }
            tail.reverse();
            order.retain(|s| !tail.iter().any(|(j, _)| s == j));
        }
        let mut rng = ChaCha8Rng::seed_from_u64(t.seed);
        let mut blocks = vec![[[0.; 3]; BLOCKS]; t.ratios.len()];
        let mut valid = 0;
        let start = std::time::Instant::now();
        for block in 0..BLOCKS {
            'deal: for _ in 0..t.samples / BLOCKS {
                let mut used = 0u64;
                let mut hole = [[deck[0]; 2]; 2];
                let mut hero = 0;
                for &s in &order {
                    let h = &hands[s];
                    let x = rng.gen_range(0.0..h.mass);
                    let (pair, c, mask) = h.cards[h.sums.partition_point(|&v| v <= x)];
                    if used & mask != 0 {
                        continue 'deal;
                    }
                    used |= mask;
                    if s == 0 {
                        hero = c;
                        hole[0] = pair;
                    }
                    if s == 2 {
                        hole[1] = pair;
                    }
                }
                let mut mass = 1.;
                for &(s, ratio) in &tail {
                    let a = valid_card(&mut rng, &mut used, &deck);
                    let b = valid_card(&mut rng, &mut used, &deck);
                    mass *= t.reaches[s][index[a.index()][b.index()]] * ratio;
                    if mass == 0. {
                        continue 'deal;
                    }
                }
                valid += 1;
                let board: [Card; 5] =
                    std::array::from_fn(|_| valid_card(&mut rng, &mut used, &deck));
                let ranks = hole.map(|pair| rank_of(board.into_iter().chain(pair)));
                let net = t.main as f64 * share(&ranks) - t.cost as f64;
                for (out, r) in blocks.iter_mut().zip(&t.ratios) {
                    let w = mass * r[hero];
                    out[block][0] += w;
                    out[block][1] += w.abs();
                    out[block][2] += w * net;
                }
            }
        }
        let elapsed = start.elapsed().as_secs_f64();
        let rows: Vec<_> = blocks.iter().map(|x| x.as_slice()).collect();
        reports.push(serde_json::json!([
            variant as char,
            elapsed,
            tail.len(),
            valid,
            rows
        ]));
    }
    println!("{}", serde_json::to_string(&(scale, reports))?);
    Ok(())
}

fn main() -> Result<()> {
    if std::env::var_os("COMPARE_DRAWS").is_none() {
        return original_main();
    }
    for line in io::stdin().lock().lines() {
        compare_draws(serde_json::from_str(&line?)?)?;
    }
    Ok(())
}
