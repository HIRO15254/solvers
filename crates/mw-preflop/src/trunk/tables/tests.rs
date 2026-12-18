use super::*;
use crate::card_abstraction::buckets::canonical_river_set;
use nlh::iso::{all_suit_perms, permute_card};
use std::collections::BTreeSet;
use std::time::Instant;

fn workspace_cache() -> std::path::PathBuf {
    // Cargo runs library tests from the package directory. Keep regenerable
    // tables under the workspace's ignored cache, not a crate-local directory.
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../.cache/p2-trunk")
}

fn named(name: &str) -> usize {
    (0..169).find(|&c| Classes::get().name(c) == name).unwrap()
}

#[test]
fn trunk_classes_and_weights() {
    let classes = Classes::get();
    assert_eq!((0..169).map(|c| classes.n(c)).sum::<usize>(), 1326);
    for (size, count) in [(6, 13), (4, 78), (12, 78)] {
        assert_eq!((0..169).filter(|&c| classes.n(c) == size).count(), count);
    }
    for c in 0..169 {
        assert_eq!(
            (0..169)
                .map(|d| usize::from(classes.k(c, d)))
                .sum::<usize>(),
            1225
        );
        assert_eq!(
            classes.representative(c),
            *classes.combos(c).iter().min().unwrap()
        );
        for &v in classes.combos(c) {
            let [a, b] = classes.cards(v);
            assert_eq!(class(v), c);
            assert_eq!(
                class(v),
                nlh::class_index(
                    a.rank().max(b.rank()),
                    a.rank().min(b.rank()),
                    a.suit() == b.suit()
                )
            );
        }
        for d in 0..169 {
            assert!(classes.k(c, d) >= 1);
            assert_eq!(
                classes.n(c) * usize::from(classes.k(c, d)),
                classes.n(d) * usize::from(classes.k(d, c))
            );
        }
    }
    assert_eq!(classes.k(named("AA"), named("AA")), 1);
    assert_eq!(classes.k(named("AKs"), named("AKo")), 6);
    assert_eq!(classes.k(named("AKo"), named("AKs")), 2);
    let random = classes.weights(&"random".parse().unwrap());
    assert_eq!(random.weights, [1.0; 169]);
    assert!(random.warnings.is_empty());
    let asymmetry = classes.weights(&"AhKh".parse().unwrap());
    assert_eq!(asymmetry.weights[named("AKs")], 0.25);
    assert_eq!(asymmetry.warnings.len(), 1);
    let warning = &asymmetry.warnings[0];
    assert_eq!(
        (
            warning.class,
            warning.name.as_str(),
            warning.min,
            warning.max
        ),
        (named("AKs"), "AKs", 0.0, 1.0)
    );
    assert!(
        classes
            .weights(&"AA:0.5,AKs:0.25,72o:0.1".parse().unwrap())
            .warnings
            .is_empty()
    );
}

#[test]
fn trunk_weak_orderings() {
    let mut seen = BTreeSet::new();
    // All 27 input triples over three levels, including every realizable
    // comparison-sign triple. Nontransitive sign triples cannot be ranks.
    for h in 0..3 {
        for a in 0..3 {
            for b in 0..3 {
                let o = Ordering3::from_ranks(h, a, b);
                let [rh, ra, rb] = o.ranks();
                assert_eq!(
                    (h.cmp(&a), h.cmp(&b), a.cmp(&b)),
                    (rh.cmp(&ra), rh.cmp(&rb), ra.cmp(&rb))
                );
                assert_eq!(Ordering3::from_ranks(h, b, a), o.swap_opponents());
                seen.insert(o.index());
            }
        }
    }
    assert_eq!(seen.len(), 13);
    for o in Ordering3::ALL {
        assert_eq!(o.swap_opponents().swap_opponents(), o);
        let [h, a, b] = o.ranks();
        assert_eq!(Ordering3::from_ranks(h, a, b), o);
        assert_eq!(Ordering3::from_index(o.index()), Some(o));
    }
    assert!(Ordering3::from_index(13).is_none());
}

fn sampled_canonical_boards() -> Vec<([Card; 5], u32)> {
    let mut rng = entry_rng(123, 0, 0, 0, OpponentDeal::Independent);
    (0..137)
        .map(|_| {
            let raw = sample_board(&mut rng, 0);
            let (key, _) = canonical_river_set(raw);
            let board = key.map(Card::from_index);
            let orbit: BTreeSet<_> = all_suit_perms()
                .into_iter()
                .map(|perm| {
                    let mut key = board.map(|c| permute_card(&perm, c).index());
                    key.sort_unstable();
                    key
                })
                .collect();
            (board, orbit.len() as u32)
        })
        .collect()
}

fn brute_board(c: usize, d: usize, board: [Card; 5]) -> [u64; 3] {
    let catalog = Classes::get();
    let dead = board.iter().fold(0_u64, |bits, c| bits | (1 << c.index()));
    let mut result = [0; 3];
    for &h in catalog.combos(c) {
        for &v in catalog.combos(d) {
            if (catalog.combo_mask(h) | catalog.combo_mask(v)) & dead != 0
                || catalog.combo_mask(h) & catalog.combo_mask(v) != 0
            {
                continue;
            }
            let h = rank_of(board.into_iter().chain(catalog.cards(h)));
            let v = rank_of(board.into_iter().chain(catalog.cards(v)));
            result[if h > v {
                0
            } else if h == v {
                1
            } else {
                2
            }] += 1;
        }
    }
    result
}

#[test]
fn heads_up_product_solve_resume_and_eval_skip_t3_but_verify_used_tables() {
    use crate::checkpoint::TrunkCheckpoint;
    use crate::mwsol::MwSolReader;
    use crate::trunk_run::{
        ProductRunRequest, TrunkRunObservation, evaluate_artifact, plan_run, product_run,
    };

    // A symmetric all-tie game satisfies the full T2 mass invariants. Exercise
    // the real cache readers, including board-rank validation, in a fresh dir.
    let cache = tempfile::tempdir().unwrap();
    let tables = cache.path().join("p2-trunk");
    std::fs::create_dir(&tables).unwrap();
    let t2_path = tables.join("t2-v1.bin");
    let ranks_path = tables.join(BoardRankTable::FILE_NAME);
    let mut t2 = HuShowdownTable {
        selection: Selection::new(&(0..NUM_CLASSES).collect::<Vec<_>>()).unwrap(),
        w: (0..NUM_CLASSES)
            .flat_map(|c| {
                (0..NUM_CLASSES).map(move |d| {
                    let hands = Classes::get().n(c) as u64 * u64::from(Classes::get().k(c, d));
                    [0, hands * BOARDS_48, 0]
                })
            })
            .collect(),
        complete_boards: true,
        digest: OnceLock::new(),
    };
    t2.save(&t2_path).unwrap();
    let mut ranks = BoardRankTable {
        selection: t2.selection.clone(),
        w: t2
            .w
            .iter()
            .map(|&counts| std::array::from_fn(|r| if r < 5 { counts } else { [0; 3] }))
            .collect(),
        complete_boards: true,
        digest: OnceLock::new(),
    };
    ranks.save(&ranks_path).unwrap();
    let t3_path = tables.join(ThreeWayTable::file_name(
        DEFAULT_T3_SAMPLES,
        0,
        OpponentDeal::Disjoint,
    ));
    std::fs::write(&t3_path, b"unusable T3").unwrap();
    let run = tempfile::tempdir().unwrap();
    let checkpoint = run.path().join(runfiles::RUN_CHECKPOINT_FILE);
    let solve = |limit, resume| {
        let raw = format!(
            r#"schema = 'solvers.nlh/v1'
[table]
players = 2
stack = 3
[tree]
script = 'preflop {{ when unopened {{ replace raise [a] remove call }} }} flop, turn, river {{ checkdown }}'
[solver.stop]
max_iterations = {limit}
check_every = 1
[solver.leaves]
leaf_groups = 'none'
boards = 2
eval_boards = 2
[run]
threads = 1
"#
        );
        let p = crate::prepare::prepare(&raw, Path::new("input.toml")).unwrap();
        let plan = plan_run(&p.lowered).unwrap();
        assert_eq!(plan.resources().slots, 0);
        assert!(plan.resources().table_bytes < 100_000_000);
        let mut loaded = Vec::new();
        let result = product_run(
            ProductRunRequest {
                raw_config: &p.effective,
                plan,
                directory: run.path(),
                config_hash: *blake3::hash(p.effective.as_bytes()).as_bytes(),
                cancel: None,
                cache_root: Some(cache.path()),
            },
            resume,
            &mut |e| {
                if let TrunkRunObservation::Tables { table, .. } = e {
                    loaded.push(table);
                }
                Ok(())
            },
        )?;
        assert_eq!(loaded, ["T2", "T2 board ranks"]);
        Ok::<_, anyhow::Error>(result)
    };
    let fresh = solve(1, None).unwrap();
    assert_eq!(fresh.iterations, 1);
    let (metadata, _) = TrunkCheckpoint::open(&checkpoint).unwrap();
    assert_eq!(metadata.t2_hash, *t2.payload_hash().as_bytes());
    assert_eq!(metadata.t3_hash, [0; 32]);
    let resumed = solve(2, Some(&checkpoint)).unwrap();
    assert_eq!(resumed.iterations, 2);
    let reader = MwSolReader::open(&run.path().join(runfiles::RUN_SOLUTION_FILE)).unwrap();
    assert_eq!(reader.metadata().trunk.t3_hash, [0; 32]);
    assert_eq!(reader.metadata().trunk.t3_samples, 0);
    let evaluate = || evaluate_artifact(run.path(), Some(cache.path()), None, None);
    let too_many = evaluate_artifact(
        run.path(),
        Some(cache.path()),
        Some((u32::MAX - 1) as usize),
        None,
    )
    .unwrap_err();
    assert!(too_many.to_string().contains("memory limit"), "{too_many}");
    assert_eq!(
        evaluate().unwrap().evaluation.seats,
        resumed.evaluation.unwrap().seats
    );
    // Same T2 totals, different rank payload: the inner state binds this table too.
    ranks.w[0].swap(0, 6);
    ranks.digest.take();
    ranks.save(&ranks_path).unwrap();
    assert!(format!("{:#}", evaluate().unwrap_err()).contains("identity mismatch"));
    // A valid, different T2 must fail on its own identity, before rank loading.
    let mass = t2.w[0][1];
    t2.w[0] = [mass / 2, 0, mass / 2];
    t2.digest.take();
    t2.save(&t2_path).unwrap();
    for err in [
        evaluate().unwrap_err(),
        solve(3, Some(&checkpoint)).err().unwrap(),
    ] {
        assert!(
            format!("{err:#}").contains("table identity mismatch"),
            "{err:#}"
        );
    }
}

#[test]
fn trunk_t2_subset_and_brute_boards() {
    let classes = ["AA", "KK", "AKs", "72o", "T9s"].map(named);
    let boards = sampled_canonical_boards();
    let table = HuShowdownTable::build_for_boards(&classes, &boards).unwrap();
    table.validate().unwrap();
    assert!(table.counts(named("QQ"), classes[0]).is_err());
    assert!(table.t2(classes[0], classes[1]).is_err());
    for &c in &classes {
        for &d in &classes {
            let expected = boards.iter().fold([0; 3], |mut total, (board, m)| {
                let counts = brute_board(c, d, *board);
                for o in 0..3 {
                    total[o] += counts[o] * u64::from(*m);
                }
                total
            });
            assert_eq!(table.counts(c, d).unwrap(), expected);
        }
    }
    for &(board, m) in &boards[..3] {
        let single = HuShowdownTable::build_for_boards(&classes, &[(board, m)]).unwrap();
        for &c in &classes {
            for &d in &classes {
                assert_eq!(
                    single.counts(c, d).unwrap(),
                    brute_board(c, d, board).map(|n| n * u64::from(m))
                );
            }
        }
    }
    let single = rayon::ThreadPoolBuilder::new()
        .num_threads(1)
        .build()
        .unwrap()
        .install(|| HuShowdownTable::build_for_boards(&classes, &boards).unwrap());
    assert_eq!(table.w, single.w);
}

#[test]
fn trunk_board_ranks_spread_t2_over_the_board() {
    let classes = ["AA", "KK", "AKs", "72o", "T9s"].map(named);
    let boards = &sampled_canonical_boards()[..16];
    let table = BoardRankTable::build_for_boards(boards);
    assert!(table.tilt(classes[0], classes[1]).is_err());
    for &c in &classes {
        for &d in &classes {
            let mut expected = [[0; 3]; 13];
            for (board, m) in boards {
                let counts = brute_board(c, d, *board);
                for card in board {
                    for o in 0..3 {
                        expected[usize::from(card.rank())][o] += counts[o] * u64::from(*m);
                    }
                }
            }
            assert_eq!(table.counts(c, d), expected);
        }
    }
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("ranks.bin");
    table.save(&path).unwrap();
    assert_eq!(
        table.payload(),
        BoardRankTable::load(&path).unwrap().payload()
    );
    assert!(HuShowdownTable::load(&path).is_err());
    let mut corrupt = std::fs::read(&path).unwrap();
    corrupt[HEADER_LEN] ^= 0x80;
    std::fs::write(&path, &corrupt).unwrap();
    assert!(BoardRankTable::load(&path).is_err());
}

#[test]
fn trunk_t3_subset_deterministic() {
    let classes = ["AA", "KK", "72o", "32o"].map(named);
    let pool = |n| {
        rayon::ThreadPoolBuilder::new()
            .num_threads(n)
            .build()
            .unwrap()
    };
    let one = pool(1).install(|| ThreeWayTable::build_subset(&classes, 512, 0).unwrap());
    let two = pool(2).install(|| ThreeWayTable::build_subset(&classes, 512, 0).unwrap());
    assert_eq!(one.payload(), two.payload());
    for &c in &classes {
        for &d in &classes {
            for &e in &classes {
                let p = one.p3(c, d, e).unwrap();
                assert!((p.iter().sum::<f32>() - 1.0).abs() < 1e-6);
                assert_eq!(p, swap(one.p3(c, e, d).unwrap()));
                assert_eq!(p, ThreeWayTable::build_entry(c, d, e, 512, 0).unwrap());
                if d == e {
                    assert_eq!(p, swap(p));
                }
            }
        }
    }
    let sanity = one.p3(named("AA"), named("72o"), named("32o")).unwrap();
    // H>A>B is about 0.475, not >0.5: A=B is appreciable on shared boards.
    // The exhaustive ignored model check independently verifies this entry.
    assert!((0.40..0.55).contains(&sanity[0]));
    assert!(sanity[0] + sanity[1] + sanity[9] > 0.5);
    assert!(one.p3(named("QQ"), classes[0], classes[1]).is_err());
    assert!(ThreeWayTable::build_subset(&classes, 0, 0).is_err());
}

#[test]
fn trunk_k3_counts_disjoint_hands_and_t3_deals_them() {
    let catalog = Classes::get();
    for c in ["AA", "AKs", "AKo", "T9s", "72o"].map(named) {
        let dead = catalog.combo_mask(catalog.representative(c));
        for d in 0..169 {
            for e in 0..169 {
                let mut count = 0;
                for &a in catalog.combos(d) {
                    for &b in catalog.combos(e) {
                        let (a, b) = (catalog.combo_mask(a), catalog.combo_mask(b));
                        count += u8::from(a & dead == 0 && b & dead == 0 && a & b == 0);
                    }
                }
                assert_eq!(catalog.k3(c, d, e), count, "{c} {d} {e}");
            }
        }
    }
    // Next to AA only one AA is left, so two opponents cannot both hold it; and two
    // opponents with AKs never hold the same hand, where they would always tie.
    let classes = ["AA", "AKs", "72o"].map(named);
    let [aa, aks, low] = classes;
    assert_eq!(catalog.k3(aa, aa, aa), 0);
    assert_eq!(catalog.k3(low, aks, aks), 12);
    let independent = ThreeWayTable::build_subset(&classes, 256, 0).unwrap();
    let disjoint =
        ThreeWayTable::build_subset_dealt(&classes, 256, 0, OpponentDeal::Disjoint).unwrap();
    assert_eq!(disjoint.p3(aa, aa, aa).unwrap(), [0.0; 13]);
    assert_ne!(independent.p3(aa, aa, aa).unwrap(), [0.0; 13]);
    for &c in &classes {
        for &d in &classes {
            for &e in &classes {
                let p = disjoint.p3(c, d, e).unwrap();
                let sum = if catalog.k3(c, d, e) == 0 { 0.0 } else { 1.0 };
                assert!((p.iter().sum::<f32>() - sum).abs() < 1e-6);
                assert_eq!(p, swap(disjoint.p3(c, e, d).unwrap()));
                assert_eq!(
                    p,
                    ThreeWayTable::build_entry_dealt(c, d, e, 256, 0, OpponentDeal::Disjoint)
                        .unwrap()
                );
            }
        }
    }
    // Orderings where the two opponents tie: 8 (A=B>H), 9 (H>A=B) and 12 (H=A=B). A quarter
    // of the independent deals of AKs and AKs are the same hand, which always ties; two
    // different ones tie unless a flush comes.
    let ties = |deal| {
        let p = ThreeWayTable::build_entry_dealt(low, aks, aks, 16384, 0, deal).unwrap();
        p[8] + p[9] + p[12]
    };
    let (shared, apart) = (
        ties(OpponentDeal::Independent),
        ties(OpponentDeal::Disjoint),
    );
    assert!(shared > apart + 0.015 && apart > 0.8, "{shared} {apart}");
}

#[test]
fn trunk_cache_roundtrip_and_reject_corruption() {
    let dir = tempfile::tempdir().unwrap();
    let classes = [named("AA"), named("72o")];
    let t2 = HuShowdownTable::build_for_boards(&classes, &sampled_canonical_boards()[..2]).unwrap();
    let path2 = dir.path().join("t2.bin");
    t2.save(&path2).unwrap();
    assert_eq!(
        t2.payload(),
        HuShowdownTable::load(&path2).unwrap().payload()
    );
    let t3 = ThreeWayTable::build_subset(&classes, 32, 7).unwrap();
    let path3 = dir.path().join("t3.bin");
    t3.save(&path3).unwrap();
    assert_eq!(
        t3.payload(),
        ThreeWayTable::load(&path3, 32, 7).unwrap().payload()
    );
    assert!(ThreeWayTable::load(&path3, 31, 7).is_err());
    assert!(ThreeWayTable::load(&path3, 32, 8).is_err());
    assert!(HuShowdownTable::load(&path3).is_err());
    // A table of disjoint opponent hands is its own kind.
    let disjoint =
        ThreeWayTable::build_subset_dealt(&classes, 32, 7, OpponentDeal::Disjoint).unwrap();
    let path4 = dir.path().join("t3-disjoint.bin");
    disjoint.save(&path4).unwrap();
    let loaded = ThreeWayTable::load_dealt(&path4, 32, 7, OpponentDeal::Disjoint).unwrap();
    assert_eq!(disjoint.payload(), loaded.payload());
    assert_eq!(loaded.deal(), OpponentDeal::Disjoint);
    assert!(ThreeWayTable::load(&path4, 32, 7).is_err());
    assert!(ThreeWayTable::load_dealt(&path3, 32, 7, OpponentDeal::Disjoint).is_err());
    for path in [&path2, &path3] {
        let original = std::fs::read(path).unwrap();
        for offset in [0, 8, 12, 16, 24, 32, 40, 72, 241, HEADER_LEN] {
            let mut corrupt = original.clone();
            corrupt[offset] ^= 0x80;
            std::fs::write(path, &corrupt).unwrap();
            if path == &path2 {
                assert!(HuShowdownTable::load(path).is_err(), "offset {offset}");
            } else {
                assert!(ThreeWayTable::load(path, 32, 7).is_err(), "offset {offset}");
            }
        }
        std::fs::write(path, &original[..original.len() - 1]).unwrap();
        if path == &path2 {
            assert!(HuShowdownTable::load(path).is_err());
        } else {
            assert!(ThreeWayTable::load(path, 32, 7).is_err());
        }
    }
}

/// Independent explicit board enumeration outside a physical union of holes.
fn enumerate_boards(dead: u64, mut visit: impl FnMut([Card; 5])) {
    let deck: Vec<_> = (0..52_u8)
        .filter(|&i| dead & (1_u64 << i) == 0)
        .map(Card::from_index)
        .collect();
    for i in 0..deck.len() {
        for j in i + 1..deck.len() {
            for k in j + 1..deck.len() {
                for l in k + 1..deck.len() {
                    for m in l + 1..deck.len() {
                        visit([deck[i], deck[j], deck[k], deck[l], deck[m]]);
                    }
                }
            }
        }
    }
}

fn brute_representative(c: usize, d: usize) -> [u64; 3] {
    let catalog = Classes::get();
    let h = catalog.representative(c);
    catalog
        .combos(d)
        .par_iter()
        .map(|&v| {
            let mut counts = [0; 3];
            if catalog.combo_mask(h) & catalog.combo_mask(v) != 0 {
                return counts;
            }
            enumerate_boards(catalog.combo_mask(h) | catalog.combo_mask(v), |board| {
                let hr = rank_of(board.into_iter().chain(catalog.cards(h)));
                let vr = rank_of(board.into_iter().chain(catalog.cards(v)));
                counts[if hr > vr {
                    0
                } else if hr == vr {
                    1
                } else {
                    2
                }] += 1;
            });
            counts
        })
        .reduce(|| [0; 3], |a, b| std::array::from_fn(|i| a[i] + b[i]))
}

#[test]
#[ignore = "release-only complete T2 build and independent exhaustive checks"]
fn trunk_full_t2() {
    if cfg!(debug_assertions) {
        panic!("run trunk acceptance tests in release mode");
    }
    let start = Instant::now();
    let table = HuShowdownTable::build().unwrap();
    let elapsed = start.elapsed();
    table.validate().unwrap();
    let dir = workspace_cache();
    table.save(&dir.join("t2-v1.bin")).unwrap();
    eprintln!(
        "T2 full build {elapsed:?}; payload {} bytes; BLAKE3 {}",
        table.payload().len(),
        table.payload_hash()
    );
    for (c, d) in [("AA", "KK"), ("AKs", "QQ"), ("72o", "32o")] {
        let start = Instant::now();
        let (c, d) = (named(c), named(d));
        let counts = brute_representative(c, d);
        assert_eq!(
            table.counts(c, d).unwrap(),
            counts.map(|w| w * Classes::get().n(c) as u64)
        );
        eprintln!("T2 brute ({c},{d}) {:?}", start.elapsed());
    }
    let [w, t, _] = table.counts(named("AA"), named("KK")).unwrap();
    let denominator = Classes::get().n(named("AA")) as f64
        * f64::from(Classes::get().k(named("AA"), named("KK")))
        * BOARDS_48 as f64;
    let equity = (w as f64 + t as f64 / 2.0) / denominator;
    eprintln!("AA vs KK equity {equity:.12}");
    assert!((0.81..0.83).contains(&equity));
}

/// The showdown of `c`'s representative against `d` where a board comes as often as the
/// product of `chance` over its cards' ranks; sums to K like a T2 entry.
fn brute_tilted(c: usize, d: usize, chance: [f64; 13]) -> [f64; 3] {
    let catalog = Classes::get();
    let h = catalog.representative(c);
    catalog
        .combos(d)
        .par_iter()
        .map(|&v| {
            let (mut counts, mut total) = ([0.0; 3], 0.0);
            if catalog.combo_mask(h) & catalog.combo_mask(v) != 0 {
                return counts;
            }
            enumerate_boards(catalog.combo_mask(h) | catalog.combo_mask(v), |board| {
                let weight: f64 = board
                    .iter()
                    .map(|card| chance[usize::from(card.rank())])
                    .product();
                let hr = rank_of(board.into_iter().chain(catalog.cards(h)));
                let vr = rank_of(board.into_iter().chain(catalog.cards(v)));
                counts[if hr > vr {
                    0
                } else if hr == vr {
                    1
                } else {
                    2
                }] += weight;
                total += weight;
            });
            counts.map(|x| x / total)
        })
        .reduce(|| [0.0; 3], |a, b| std::array::from_fn(|i| a[i] + b[i]))
}

#[test]
#[ignore = "release-only complete board-rank build against T2 and exhaustive tilted boards"]
fn trunk_full_board_ranks() {
    if cfg!(debug_assertions) {
        panic!("run trunk acceptance tests in release mode");
    }
    let dir = workspace_cache();
    let t2 = HuShowdownTable::load_or_build(&dir).unwrap();
    let start = Instant::now();
    let table = BoardRankTable::build().unwrap();
    let elapsed = start.elapsed();
    table.validate(&t2).unwrap();
    table.save(&dir.join(BoardRankTable::FILE_NAME)).unwrap();
    eprintln!(
        "board-rank full build {elapsed:?}; payload {} bytes; BLAKE3 {}",
        table.payload().len(),
        table.payload_hash()
    );
    // Aces and queens come less often, sevens more: the tilt is the first order of it.
    let mut chance = [1.0; 13];
    for (rank, more) in [("A", -0.03), ("Q", -0.02), ("7", 0.02), ("2", 0.01)] {
        let card: Card = format!("{rank}s").parse().unwrap();
        chance[usize::from(card.rank())] += more;
    }
    for (c, d) in [("AKs", "QQ"), ("72o", "32o"), ("A7o", "KQs")] {
        let (c, d) = (named(c), named(d));
        let (plain, tilt) = (t2.t2(c, d).unwrap(), table.tilt(c, d).unwrap());
        let exact = brute_tilted(c, d, chance);
        let (mut moved, mut missed) = (0.0, 0.0);
        for o in 0..3 {
            let first: f64 = (0..13)
                .map(|rank| (chance[rank] - 1.0) * tilt[rank][o])
                .sum();
            moved += (exact[o] - plain[o]).abs();
            missed += (exact[o] - plain[o] - first).abs();
        }
        eprintln!("board-rank tilt ({c},{d}): moved {moved:.6}, missed {missed:.6}");
        assert!(moved > 1e-4 && missed < 0.05 * moved, "{moved} {missed}");
    }
}

#[test]
#[ignore = "release-only exhaustive three-way model versus large-N Monte Carlo"]
fn trunk_t3_exact_model() {
    if cfg!(debug_assertions) {
        panic!("run trunk acceptance tests in release mode");
    }
    check_exact_model("AA", "KK", "QQ");
    check_exact_model("AA", "72o", "32o");
}

fn check_exact_model(hero: &str, a: &str, b: &str) {
    let catalog = Classes::get();
    let (c, d, e) = (named(hero), named(a), named(b));
    let h = catalog.representative(c);
    let dead_h = catalog.combo_mask(h);
    let pairs: Vec<_> = catalog
        .combos(d)
        .iter()
        .flat_map(|&a| catalog.combos(e).iter().map(move |&b| (a, b)))
        .filter(|&(a, b)| dead_h & (catalog.combo_mask(a) | catalog.combo_mask(b)) == 0)
        .collect();
    let start = Instant::now();
    // Average each A,B world's normalized board distribution. In general
    // world sizes differ when opponents overlap; do not pool raw counts.
    let exact = pairs
        .par_iter()
        .map(|&(a, b)| {
            let mut counts = [0_u64; 13];
            enumerate_boards(
                dead_h | catalog.combo_mask(a) | catalog.combo_mask(b),
                |board| {
                    let rank = |v| rank_of(board.into_iter().chain(catalog.cards(v))).0;
                    counts[Ordering3::from_ranks(rank(h), rank(a), rank(b)).index()] += 1;
                },
            );
            let total = counts.iter().sum::<u64>() as f64;
            counts.map(|v| v as f64 / total)
        })
        .reduce(|| [0.0; 13], |a, b| std::array::from_fn(|i| a[i] + b[i]))
        .map(|v| v / pairs.len() as f64);
    let n = 2_000_000;
    let p = ThreeWayTable::build_entry(c, d, e, n, 0).unwrap();
    for i in 0..13 {
        let se = (exact[i] * (1.0 - exact[i]) / n as f64).sqrt();
        assert!(
            (f64::from(p[i]) - exact[i]).abs() <= 5.0 * se + 1e-7,
            "ordering {i}: MC {} exact {} se {se}",
            p[i],
            exact[i]
        );
    }
    eprintln!(
        "T3 exact {hero};{a},{b} versus N={n}: {:?}; exact {exact:?}; MC {p:?}",
        start.elapsed()
    );
    if (hero, a, b) == ("AA", "72o", "32o") {
        assert!((0.47..0.48).contains(&exact[0]));
    }
}

#[test]
#[ignore = "release-only full T3 N=4096 timing and cache"]
fn trunk_full_t3() {
    if cfg!(debug_assertions) {
        panic!("run trunk acceptance tests in release mode");
    }
    let start = Instant::now();
    let table = ThreeWayTable::build(4096, 0).unwrap();
    let elapsed = start.elapsed();
    let path = workspace_cache().join("t3-v1-n4096-seed0.bin");
    table.save(&path).unwrap();
    assert_eq!(table.payload_len(), 2_427_685 * 13 * 4);
    let loaded = ThreeWayTable::load(&path, 4096, 0).unwrap();
    assert_eq!(table.payload_hash(), loaded.payload_hash());
    eprintln!(
        "T3 full build {elapsed:?}; payload {} bytes; file {} bytes; BLAKE3 {}",
        table.payload_len(),
        std::fs::metadata(&path).unwrap().len(),
        table.payload_hash()
    );
}
