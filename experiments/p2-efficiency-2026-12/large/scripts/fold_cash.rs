// Append to l0/values/seat_price.rs. One read-only solver profile per process.
#[test]
#[ignore = "compare folded-card lanes at a fixed trained strategy"]
fn fold_cash() -> Result<()> {
    let path = |key| PathBuf::from(std::env::var_os(key).unwrap());
    let cfg = path("GAME_FILE");
    let cache = path("EQUITY_DIR");
    let game = super::super::game_from_config(&std::fs::read_to_string(&cfg)?, &cfg)?;
    ensure!(game.is_chip_ev());
    let tree = Tree::build_with(&game, FlopValues::CHECKDOWN)?;
    let profile = read_profile(&tree, &path("REFERENCE"))?;
    let t2 = HuShowdownTable::load_or_build(&cache)?;
    let t3 = ThreeWayTable::load_or_build_dealt(&cache, 4096, 0, OpponentDeal::Disjoint)?;
    let tables = (&t2, &t3);
    let model = Model::new(
        &game,
        &tables,
        super::super::EvaluationOptions {
            fold_cards: true,
            disjoint_hands: true,
            board_cards: false,
            ..Default::default()
        },
    )?;
    ensure!(model.weights.iter().flatten().all(|&x| x == 1.));
    let start = std::time::Instant::now();
    let mut reach = solver_reaches(&tree, &profile, &model);
    let initial = start.elapsed().as_secs_f64();
    let start = std::time::Instant::now();
    super::super::fold_cards::refresh(&tree, &model, &mut reach);
    let refresh = start.elapsed().as_secs_f64();
    let mut hash = blake3::Hasher::new();
    let mut count = 0usize;
    for (r, n) in reach.iter().zip(&tree.nodes) {
        ensure!(r.cards.is_some() == n.terminal.is_some());
        if let Some(f) = &r.cards {
            for v in f
                .folded
                .iter()
                .chain(&f.range)
                .chain(f.fit.iter().flatten())
                .chain(f.others.iter().flatten())
                .chain(&f.board)
            {
                ensure!(v.is_finite());
                count += 1;
                hash.update(&v.to_le_bytes());
            }
        }
    }
    let row = json!({"hash":hash.finalize().to_hex().to_string(), "values":count,
        "nodes":tree.nodes.len(), "initial":initial,"refresh":refresh});
    eprintln!("CASH_REACH {row}");
    serde_json::to_writer(std::fs::File::create_new(path("REPORT"))?, &row)?;
    Ok(())
}
