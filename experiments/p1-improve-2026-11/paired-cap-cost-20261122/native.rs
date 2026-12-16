// Appended to the authenticated stock exporter and paid-domain runner core.
use std::collections::BTreeSet;

const RANGE: [u32; 2] = [700, 800];
const DONOR: u32 = 750;

fn same_value(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Object(a), Value::Object(b)) => a.len() == b.len() && a.iter().all(|(k, x)| b.get(k).is_some_and(|y| same_value(x, y))),
        (Value::Array(a), Value::Array(b)) => a.len() == b.len() && a.iter().zip(b).all(|(x, y)| same_value(x, y)),
        (Value::Number(a), Value::Number(b)) if a.is_f64() && b.is_f64() => {
            let (x, y) = (a.as_f64().unwrap(), b.as_f64().unwrap());
            (x - y).abs() <= 4.0 * f64::EPSILON * x.abs().max(y.abs()).max(f64::MIN_POSITIVE)
        }
        _ => a == b,
    }
}

struct Endpoint {
    input: Identity,
    exact: Exact,
    score: Score,
    wall_s: f64,
}
impl Endpoint {
    fn record(&self) -> Value {
        json!({"input": self.input, "score": self.score, "wall_s": self.wall_s})
    }
}

fn endpoint(req: &Requests, bundle: &mut Bundle, cap: u32, rows: &[PolicyRow]) -> Result<Endpoint> {
    let start = Instant::now();
    let b = Built::new(req.input(cap)?)?;
    bundle.geometry(&b.geometry)?;
    let exact = b.exact()?;
    let score = exact.score(rows)?;
    Ok(Endpoint { input: b.input.identity, exact, score, wall_s: start.elapsed().as_secs_f64() })
}

fn ranges(thresholds: &BTreeSet<u32>, requested: &[u32]) -> Vec<[u32; 2]> {
    let [first, last] = RANGE;
    let breaks = [first].into_iter().chain(thresholds.range(first+1..last).copied()).chain([last]).collect::<Vec<_>>();
    let mut intervals = Vec::new();
    for edge in breaks.windows(2) {
        for parity in 0..=1 {
            let lo = edge[0] + u32::from(edge[0] % 2 != parity);
            let hi = edge[1] - u32::from(edge[1] % 2 != parity);
            if let (Some(&first), Some(&last)) = (requested.iter().find(|&&c| (lo..=hi).contains(&c) && c % 2 == parity),
                requested.iter().rev().find(|&&c| (lo..=hi).contains(&c) && c % 2 == parity)) {
                let interval = [first, last];
                if !intervals.contains(&interval) { intervals.push(interval); }
            }
        }
    }
    intervals
}

fn weights(cap: u32, [lo, hi]: [u32; 2]) -> Result<[i64; 3]> {
    ensure!(lo <= cap && cap <= hi && cap % 2 == lo % 2 && cap % 2 == hi % 2, "would extrapolate cap {cap}");
    if lo == hi { return Ok([1, 0, 1]); }
    Ok([i64::from(hi-cap), i64::from(cap-lo), i64::from(hi-lo)])
}

fn upper(cap: u32, ends: [u32; 2], endpoints: &BTreeMap<u32, Endpoint>) -> Result<[f64; 2]> {
    let [a,b,n] = weights(cap, ends)?;
    let [x,y] = ends.map(|c| endpoints[&c].score.gain_bb);
    Ok(std::array::from_fn(|p| (x[p] * a as f64 + y[p] * b as f64) / n as f64 + MARGIN))
}

fn affine_control(cap: u32, ends: [u32; 2], control: &Exact, endpoints: &BTreeMap<u32, Endpoint>) -> Result<()> {
    let [a, b, d] = weights(cap, ends)?;
    let [lo, hi] = ends.map(|c| &endpoints[&c].exact);
    ensure!(control.terminal_gross == lo.terminal_gross && control.terminal_gross == hi.terminal_gross, "changed terminal gross geometry");
    for (&i, _) in &control.terminal_gross {
        let Node::Terminal { raw_chips: c } = &control.nodes[i] else { bail!("control terminal missing"); };
        let Node::Terminal { raw_chips: l } = &lo.nodes[i] else { bail!("lower terminal missing"); };
        let Node::Terminal { raw_chips: h } = &hi.nodes[i] else { bail!("upper terminal missing"); };
        for p in 0..2 {
            ensure!(c[p].len() == l[p].len() && c[p].len() == h[p].len()
                && c[p].iter().zip(&l[p]).zip(&h[p]).all(|((&x,&y),&z)| d*x == a*y + b*z), "nonaffine stock terminal {i}, cap {cap}");
        }
    }
    Ok(())
}

fn proof_panel(req: &Requests, bundle: &mut Bundle, requested: &[u32]) -> Result<Value> {
    let start = Instant::now();
    let b = Built::new(req.input(DONOR)?)?;
    bundle.geometry(&b.geometry)?;
    let donor_build = [b.input.setup_s, b.build_s];
    let model = b.exact()?;
    let gross = model.terminal_gross.clone();
    let pot = model.pot_bb;
    let thresholds = gross.values().map(|g| (g * 5 / 100) as u32).collect::<BTreeSet<_>>();
    ensure!(thresholds.contains(&DONOR), "750-chip breakpoint missing in paid donor tree");
    let result = train(b, req, DONOR_TARGET, Some(&model))?;
    ensure!(result.current.evaluator == "chip_basis_f64_both_seats", "donor lacks original f64 score");
    let id = policy_id(&result.rows);
    let donor_wall = start.elapsed().as_secs_f64();
    let donor_record = json!({"input": result.input, "policy_ref": id, "score": result.current, "prior_check": result.previous,
        "prepare_s": donor_build[0], "build_s": donor_build[1], "training": result.cost, "wall_s": donor_wall});
    let domain = ranges(&thresholds, requested);
    let mut endpoints = BTreeMap::from([(DONOR, Endpoint { input: result.input, exact: model,
        score: result.current.score, wall_s: 0.0 })]);
    let panel_start = Instant::now();
    let mut controls = Vec::new();
    for ends @ [lo, hi] in &domain {
        ensure!(lo == hi || thresholds.range(lo.saturating_add(1)..*hi).next().is_none(), "terminal breakpoint inside a chord");
        for &c in ends {
            if let std::collections::btree_map::Entry::Vacant(e) = endpoints.entry(c) {
                let p = endpoint(req, bundle, c, &result.rows)?;
                ensure!(p.exact.terminal_gross == gross, "endpoint changed terminal geometry");
                e.insert(p);
            }
        }
        if hi-lo >= 4 {
            let c = lo + 2 * ((hi-lo)/4);
            let panel = endpoint(req, bundle, c, &result.rows)?;
            affine_control(c, *ends, &panel.exact, &endpoints)?;
            let bound = upper(c, *ends, &endpoints)?;
            ensure!(panel.score.gain_bb.into_iter().zip(bound).all(|(x, y)| x <= y), "control BR exceeded chord");
            controls.push(json!({"endpoint_caps": ends, "point": panel.record(), "upper_gain_bb": bound}));
        }
    }
    let panel_s = panel_start.elapsed().as_secs_f64();
    let targets = Instant::now();
    let (mut bound_count, mut fallback_count, mut fallback_wall_s) = (0, 0, 0.0);
    for &cap in requested {
        let input = req.input(cap)?;
        let ends = domain.iter().find(|&&[lo,hi]| (lo..=hi).contains(&cap) && lo%2 == cap%2).context("missing proof interval")?;
        let gain = upper(cap, *ends, &endpoints)?;
        let pct = gain.iter().sum::<f64>() * 50.0 / pot;
        if pct <= TARGET {
            bound_count += 1;
            bundle.answers.push(Answer { input: input.identity, policy_ref: id.clone(), certificate: json!({
                "method": "parity_chord", "upper_half_nashconv_pct_pot": pct, "upper_gain_bb": gain,
                "endpoint_caps": ends, "prepare_s": input.setup_s}) });
        } else {
            fallback_count += 1;
            let start = Instant::now();
            bundle.direct(input, req, "fallback_dcfr")?;
            bundle.answers.last_mut().unwrap().certificate["rejected_chord"] = json!({
                "endpoint_caps": ends, "upper_gain_bb": gain, "upper_half_nashconv_pct_pot": pct});
            fallback_wall_s += start.elapsed().as_secs_f64();
        }
    }
    bundle.policies.insert(id, result.rows);
    Ok(json!({"donor": donor_record, "endpoints": endpoints.values().map(Endpoint::record).collect::<Vec<_>>(),
        "gain_margin_bb": MARGIN, "controls": controls, "uncapped_withhold_chips": thresholds, "intervals": domain,
        "counts": {"chord": bound_count, "fallback": fallback_count}, "panel_s": panel_s,
        "fallback_wall_s_excluding_already_charged_identity": fallback_wall_s, "target_delivery_s": targets.elapsed().as_secs_f64()}))
}

fn workload(args: &[String], began: Instant) -> Result<Value> {
    let [mode, scope, root, out, stop] = args else { bail!("usage: direct|certificate one|stride10|family CONFIG_DIR OUT_DIR STOP_FILE"); };
    let caps = match scope.as_str() {
        "one" => vec![DONOR], "stride10" => (RANGE[0]..=RANGE[1]).step_by(10).collect(),
        "family" => (RANGE[0]..=RANGE[1]).collect(), _ => bail!("unknown scope"),
    };
    let req = Requests::open(PathBuf::from(root), PathBuf::from(stop))?;
    let start = Instant::now();
    let mut bundle = Bundle::new();
    match mode.as_str() {
        "direct" => for &c in &caps { bundle.direct(req.input(c)?, &req, "dcfr")?; },
        "certificate" => bundle.proof = proof_panel(&req, &mut bundle, &caps)?,
        _ => bail!("unknown arm"),
    }
    let workload_s = start.elapsed().as_secs_f64();
    req.guard()?;
    let receipt = materialize(Path::new(out), &bundle)?;
    req.guard()?;
    Ok(json!({"mode": mode, "scope": scope, "receipt": receipt, "workload_s": workload_s,
        "internal_s": began.elapsed().as_secs_f64(), "process_peak_working_set_bytes": win::guard_memory()?}))
}

fn audit_cadences(args: &[String]) -> Result<Value> {
    let [_, root, cap, iteration, stop] = args else { bail!("usage: cadences CONFIG_DIR CAP ITERS STOP_FILE"); };
    let cap = cap.parse()?;
    let iteration: u64 = iteration.parse()?;
    ensure!(iteration > 0 && iteration <= DEADLINE && iteration % CADENCE == 0, "invalid audit cadence");
    let req = Requests::open(PathBuf::from(root), PathBuf::from(stop))?;
    let b = Built::new(req.input(cap)?)?;
    let pot = b.pot();
    let p = b.input.prepared;
    let mut solver = Stock::new(b.game.game, run::schedule(&p.settings.solver.algorithm), Some(DEADLINE));
    solver.set_cfr_precision(CfrPrecision::F32);
    let mut checks = Vec::new();
    while solver.iteration() < iteration {
        req.guard()?;
        solver.run(CADENCE);
        checks.push(json!({"iteration": solver.iteration(), "policy": policy(&solver),
            "score": Score::native(&solver, pot, p.payoff.ev_offset().0)?}));
    }
    Ok(json!({"input": b.input.identity, "checks": checks}))
}

fn main() -> Result<()> {
    let began = Instant::now();
    win::affinity()?;
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let mode = args.first().context("missing mode")?.as_str();
    let result = if mode == "startup" {
        json!({"mode": "startup", "internal_s": began.elapsed().as_secs_f64(), "process_peak_working_set_bytes": win::guard_memory()?})
    } else {
        let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build().context("one stock worker")?;
        pool.install(|| match mode {
            "export" | "score" => run_mode(&args, began),
            "cadences" => audit_cadences(&args),
            _ => workload(&args, began),
        })?
    };
    let mut out = BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &result)?;
    out.flush()?;
    Ok(())
}
