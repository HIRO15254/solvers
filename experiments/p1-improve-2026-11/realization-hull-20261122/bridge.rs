// Appended to the pinned river_lp_bridge.rs exporter by run.py. This tail replaces
// only its CLI and driver; the original public geometry and chip basis are unchanged.
const CHECKPOINTS: [u64; 5] = [50, 100, 150, 200, 300];
const CLEAN_STOP: u64 = 1_500;
const CADENCE: u64 = 10;

fn write_json(path: &Path, data: &impl Serialize) -> Result<()> {
    let mut out = BufWriter::new(std::fs::File::create_new(path)?);
    serde_json::to_writer(&mut out, data)?;
    out.flush()?;
    Ok(())
}

fn snapshot(solver: &Stock) -> Vec<PolicyRow<f32>> {
    let hu_engine::StorageArrays::F32 { strategy_sum, .. } = solver.storage().arrays() else {
        unreachable!()
    };
    let tree = &solver.game().tree;
    tree.nodes.iter().enumerate().filter(|(_, n)| n.kind == NodeKind::Action).map(|(id, node)| {
        let r = tree.storage_ref(node);
        PolicyRow { node: id as u32, probabilities: strategy_sum[r.offset..r.offset + r.len()].to_vec() }
    }).collect()
}

fn run_mode(args: &[String], began: Instant) -> Result<Value> {
    let path = Path::new(&args[1]);
    let p = prepare::prepare(&std::fs::read_to_string(path)?, path)?;
    let spot = &p.document.spot;
    let settings = &p.settings.solver;
    ensure!(p.config.board.len() == 5 && spot.profile.is_none() && p.payoff.pipeline().rake.is_free()
        && matches!(spot.economics.utility, economics::UtilityConfig::ChipEv), "require unlocked zero-rake chip-EV river");
    prepare::check_memory_limit(&p)?;
    ensure!(matches!(settings.algorithm, input::Algorithm::Dcfr { .. }) && settings.storage == input::Storage::F32
        && settings.cfr_precision == CfrPrecision::F32 && p.estimate.threads == 1 && !p.config.iso_merging,
        "require one-thread unmerged f32 DCFR");
    let cap = settings.stop.max_iterations;
    ensure!(matches!(settings.stop.check_every, input::CheckEvery::Fixed(k) if k == CADENCE)
        && cap >= CLEAN_STOP && p.estimate.nodes <= MAX_NODES && p.estimate.f32_bytes <= 512 << 20,
        "unexpected cadence, cap, or geometry");
    let pot = f64::from(p.config.pot.0) / p.config.scale.chips_per_bb() as f64;
    ensure!(pot > 0.0 && p.target.is_none(), "require positive pot and no configured target");
    let offset = pair(p.payoff.ev_offset());
    let prepared = Instant::now();
    let g = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
    let built = Instant::now();
    let dims = pair(g.game.tree.root_dims).map(u64::from);
    let cells = p.estimate.terminals * dims[0] * dims[1];
    ensure!(cells <= MAX_CELLS && g.game.tree.nodes.len() as u64 <= MAX_NODES, "raw geometry exceeded: {cells}");
    let meta = json!({"prepare": prepared.duration_since(began).as_secs_f64(),
        "tree": built.duration_since(prepared).as_secs_f64()});
    let mut basis = 0.0;
    let mut export_write = 0.0;
    if args[0] == "capture" {
        let start = Instant::now();
        let data = export(&p, &g, pot, offset)?;
        basis = start.elapsed().as_secs_f64();
        let start = Instant::now();
        write_json(&Path::new(&args[2]).join("game.json"), &data)?;
        export_write = start.elapsed().as_secs_f64();
    }
    let start = Instant::now();
    let mut solver = Stock::new(g.game, run::schedule(&settings.algorithm), Some(cap));
    solver.set_cfr_precision(settings.cfr_precision);
    solver.set_par(ParConfig { chance_depth: settings.parallel.chance_depth, min_children: settings.parallel.min_children });
    let arena = start.elapsed().as_secs_f64();
    if args[0] == "score" {
        let start = Instant::now();
        install(&mut solver, serde_json::from_reader(BufReader::new(std::fs::File::open(&args[2])?))?)?;
        let injection = start.elapsed().as_secs_f64();
        let start = Instant::now();
        let (_, result) = metrics(&solver, pot, offset);
        let br = start.elapsed().as_secs_f64();
        let start = Instant::now();
        let readback = policy(&solver);
        return Ok(json!({"metrics": result, "policy": readback, "seconds": meta, "arena_seconds": arena,
            "parse_and_inject_seconds": injection, "br_seconds": br, "readback_seconds": start.elapsed().as_secs_f64(),
            "cfr_iterations": solver.iteration()}));
    }
    let mut cfr = 0.0;
    let mut br = 0.0;
    let mut rows = Vec::new();
    if args[0] == "capture" {
        for at in CHECKPOINTS {
            let start = Instant::now();
            solver.run(at - solver.iteration());
            cfr += start.elapsed().as_secs_f64();
            ensure!(solver.iteration() == at, "wrong capture iteration");
            let start = Instant::now();
            let sums = snapshot(&solver);
            let copy = start.elapsed().as_secs_f64();
            let start = Instant::now();
            write_json(&Path::new(&args[2]).join(format!("sum-{at}.json")), &sums)?;
            rows.push(json!({"at": at, "cfr_seconds": cfr, "copy_seconds": copy,
                "write_seconds": start.elapsed().as_secs_f64()}));
        }
        return Ok(json!({"seconds": meta, "arena_seconds": arena, "terminal_basis_seconds": basis,
            "export_write_seconds": export_write, "checkpoints": rows}));
    }
    for at in (CADENCE..=CLEAN_STOP).step_by(CADENCE as usize) {
        let start = Instant::now();
        solver.run(CADENCE);
        cfr += start.elapsed().as_secs_f64();
        let start = Instant::now();
        let (_, measured) = metrics(&solver, pot, offset);
        br += start.elapsed().as_secs_f64();
        let mut row = json!({"at": at, "cfr_seconds": cfr, "br_seconds": br,
            "since_child_start_seconds": began.elapsed().as_secs_f64(), "pct_pot": measured["half_nashconv_pct_pot"]});
        if CHECKPOINTS.contains(&at) { row["metrics"] = measured; }
        rows.push(row);
    }
    Ok(json!({"seconds": meta, "arena_seconds": arena, "trace": rows}))
}

fn main() -> Result<()> {
    let began = Instant::now();
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    ensure!(matches!(args.as_slice(), [mode, _] if mode == "stock")
        || matches!(args.as_slice(), [mode, _, _] if mode == "capture" || mode == "score"),
        "usage: stock CONFIG | capture CONFIG DIR | score CONFIG POLICY");
    let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build().context("stock thread pool")?;
    let mut value = pool.install(|| run_mode(&args, began))?;
    value["internal_seconds"] = json!(began.elapsed().as_secs_f64());
    let mut out = BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &value)?;
    out.flush()?;
    Ok(())
}
