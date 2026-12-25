// Included after deal_replay.rs in the historical rfi_matched module.

/// Replay a Study232 cash terminal (six full starting ranges), conditional on
/// the hero's class and without their own action reach. `raw` is the frozen
/// native numerator (after applying any saved provider), divided by UNIT.
/// Each block returns physical mass, physical numerator, frozen native
/// numerator, and board-weighted MC mass.
fn cash_delta(
    tree: &Tree,
    model: &Model<'_>,
    reach: &[Reach],
    z: usize,
    p: usize,
    c: usize,
    raw: f64,
    saved: Option<f64>,
    seeds: &[u64],
    draws: usize,
) -> Result<Vec<[f64; 4]>> {
    let t = tree.nodes[z].terminal.as_ref().unwrap();
    let fixed = if !t.active.contains(&p) || t.active.len() == 1 {
        // In chip EV a folded player's utility cannot depend on downstream play.
        Some(t.payoffs[0][p])
    } else {
        saved
    };
    ensure!(tree.seats == 6 && model.game().is_chip_ev() && draws > 0);
    ensure!(fixed.is_some() || (t.active.len() >= 3 && model.joint.is_some()));
    let r = &reach[z];
    let catalog = Classes::get();
    // Each raw policy row is suit-symmetric, so one representative suffices.
    let h = catalog.representative(c);
    let hm = catalog.combo_mask(h);
    let mut opponents = [0; 5];
    let mut rows = [[0.; 169]; 5];
    let mut n_live = 0;
    let mut n_fold = 5;
    for q in 0..6 {
        if q == p {
            continue;
        }
        let i = if fixed.is_none() && t.active.contains(&q) {
            let i = n_live;
            opponents[i] = q;
            n_live += 1;
            i
        } else {
            n_fold -= 1;
            n_fold
        };
        let row = &mut rows[i];
        *row = std::array::from_fn(|d| r.pi(q, d));
        if row.iter().all(|&x| x == 0.) {
            return Ok(vec![[0., 0., raw, 0.]; seeds.len()]);
        }
    }
    let folds = Folds::new(&rows[n_live..]);
    let mean = 1. / draws as f64;
    // Seed keys distinguish node, hero, class and stream without XOR collisions.
    // Stream 0 draws hole cards / pre-board mass, stream 1 draws the board and
    // its conditional folds, and stream 2 calibrates K4 control mass.
    let stream = (z as u64) << 13 | (p as u64) << 10 | (c as u64) << 2;
    let rng_for = |seed, channel| {
        let mut rng = ChaCha8Rng::seed_from_u64(seed);
        rng.set_stream(stream | channel);
        rng
    };
    if let Some(pay) = fixed {
        // With fixed payoffs no board simulation is needed. Integrate the raw
        // joint reach for all five opponents, with the hero's cards removed.
        return Ok(seeds
            .iter()
            .map(|&seed| {
                let mut rng = rng_for(seed, 0);
                let mass = (0..draws).map(|_| folds.weight(hm, &mut rng)).sum::<f64>() * mean;
                [mass, mass * pay, raw, mass]
            })
            .collect());
    }

    let live = deal_likelihood::Live::new(&rows[..n_live]);
    let native_mass = r.others(6, p, c) / UNIT;
    let center = if native_mass > 0. {
        raw / native_mass
    } else {
        0.
    };
    // SIS weights target uniform sequential disjoint deals: each live step
    // contributes its available raw pi sum / C(50 - 2*i, 2). Native uses
    // disjoint *sums* times joint_scale, times the approximate folded factor.
    // Convert the sums to this proposal's units; in full starting ranges the
    // live combination factors cancel joint_scale. Divide the folded factor
    // by 1225 for each folded seat to obtain the common UNIT normalization.
    let native_scale = if native_mass > 0. {
        let count: f64 = (0..n_live)
            .map(|i| {
                let n = (50 - 2 * i) as f64;
                n * (n - 1.) / 2.
            })
            .product();
        r.folded(6, &t.active, p, c) * model.joint_scale(c, &opponents[..n_live]) * count / UNIT
    } else {
        0.
    };
    let range_factor = &r.cards.as_ref().unwrap().range;
    let native_weight = |wt: f64, hands: &[u64]| {
        if native_scale == 0. {
            return 0.;
        }
        hands.iter().fold(native_scale * wt, |w, &hand| {
            let a = hand.trailing_zeros() as usize;
            let b = 63 - hand.leading_zeros() as usize;
            w * range_factor[catalog.hand_class(a, b)]
        })
    };

    let mut payouts = rustc_hash::FxHashMap::default();
    let mut result = Vec::with_capacity(seeds.len());
    for &seed in seeds {
        let mut pre = rng_for(seed, 0);
        let mut post = rng_for(seed, 1);
        let mut mass = 0.;
        let mut diagnostic = 0.;
        let mut difference = 0.;
        let mut control_mass = 0.;
        let mut hands = [0; 5];
        let hands = &mut hands[..n_live];
        for _ in 0..draws {
            let Some((used, wt)) = live.draw(hm, hands, &mut pre) else {
                continue;
            };
            let native = native_weight(wt, hands);
            control_mass += native;
            mass += wt * folds.weight(used, &mut pre);
            let mut dead = used;
            let board: [nlh::Card; 5] = std::array::from_fn(|_| {
                loop {
                    let card = post.gen_range(0..52_u8);
                    let bit = 1_u64 << card;
                    if dead & bit == 0 {
                        dead |= bit;
                        break nlh::Card::from_index(card);
                    }
                }
            });
            let physical = wt * folds.weight(dead, &mut post);
            diagnostic += physical;
            if physical == native {
                continue;
            }
            let mut ranks = [0; 6];
            let mut others = hands.iter();
            for (&seat, rank) in t.active.iter().zip(&mut ranks) {
                let hole = if seat == p {
                    catalog.cards(h)
                } else {
                    let hand = *others.next().unwrap();
                    [
                        nlh::Card::from_index(hand.trailing_zeros() as u8),
                        nlh::Card::from_index((63 - hand.leading_zeros()) as u8),
                    ]
                };
                *rank = nlh::rank_of(board.into_iter().chain(hole)).0;
            }
            let pay = cash_payout(t, model, p, &ranks[..t.active.len()], &mut payouts)?;
            difference += (physical - native) * (pay - center);
        }
        // T3 mass is exact for two disjoint active opponents. For K4 the
        // historical r.others uses a product of pairwise non-overlap rates,
        // while its numerator samples joint non-overlap. Estimate the control
        // mass under that joint population, not r.others. Pool the paired
        // draws with an additional board-free calibration of the same size.
        let control_mass = if n_live == 2 {
            native_mass
        } else if native_scale == 0. || center == 0. {
            0.
        } else {
            let mut calibration = rng_for(seed, 2);
            for _ in 0..draws {
                if let Some((_, wt)) = live.draw(hm, hands, &mut calibration) {
                    control_mass += native_weight(wt, hands);
                }
            }
            control_mass * (0.5 * mean)
        };
        mass *= mean;
        // Physical folds are conditioned on the *same* live hands and board
        // used by the unconditioned-board native control. The baseline stays
        // the stored T3/K4 numerator, not the sampled control. If that baseline
        // differs from the control population (e.g. finite K4 sampling), the
        // restored physical numerator inherits the same offset; paired MC
        // uncertainty does not include it.
        let physical_value = raw + difference * mean + center * (mass - control_mass);
        result.push([mass, physical_value, raw, diagnostic * mean]);
    }
    Ok(result)
}

fn cash_payout(
    t: &crate::trunk::l0::Terminal,
    model: &Model<'_>,
    hero: usize,
    ranks: &[u16],
    payouts: &mut rustc_hash::FxHashMap<u64, f64>,
) -> Result<f64> {
    if let [a, b, c] = *ranks {
        let slot = crate::trunk::classes::Ordering3::from_ranks(a, b, c).index();
        return Ok(t.payoffs[slot][hero]);
    }
    // Same packed ordering as the historical terminal's settlement cache.
    let mut pattern = 0;
    let mut ordering = [0; 6];
    for (i, &rank) in ranks.iter().enumerate() {
        let below = ranks.iter().filter(|&&r| r < rank).count() as u16;
        ordering[i] = below + 1;
        pattern |= u64::from(ordering[i]) << (4 * i);
    }
    if let Some(&pay) = payouts.get(&pattern) {
        return Ok(pay);
    }
    let known = t
        .cache
        .read()
        .map_err(|_| anyhow::anyhow!("ordering cache poisoned"))?
        .get(&pattern)
        .map(|row| row[hero]);
    let pay = match known {
        Some(pay) => pay,
        None => t.ranked(model.game(), &ordering[..ranks.len()])?[hero],
    };
    payouts.insert(pattern, pay);
    Ok(pay)
}
