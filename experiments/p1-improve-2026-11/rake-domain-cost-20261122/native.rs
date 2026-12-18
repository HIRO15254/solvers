// Appended to the authenticated stock bridge, excluding its main. Stock export
// and replay modes remain available exclusively for the external audit.
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs::{self, File}, path::PathBuf};

const LIMIT: u64 = 512 * 1024 * 1024;
const CADENCE: u64 = 10;
const DEADLINE: u64 = 40_000;
const TARGET: f64 = 0.1;
const DONOR_TARGET: f64 = 0.001;
const MARGIN: f64 = 2e-8;
const STOCK_MARGIN: f64 = 5e-6;
const ENDS: [[u32; 2]; 2] = [[300, 400], [301, 399]];

fn sha(bytes: &[u8]) -> String { format!("{:x}", Sha256::digest(bytes)) }
fn policy_id(rows: &[PolicyRow]) -> String {
    let mut h = Sha256::new();
    for r in rows {
        h.update(r.node.to_le_bytes());
        h.update((r.probabilities.len() as u32).to_le_bytes());
        for &p in &r.probabilities { h.update((p as f32).to_le_bytes()); }
    }
    format!("{:x}", h.finalize())
}

#[derive(Serialize, Deserialize)]
struct Identity { cap_chips: u32, config_sha256: String, compatibility_hash: String }

struct Input { identity: Identity, prepared: prepare::Prepared, setup_s: f64 }
struct Requests { root: PathBuf, stop: PathBuf, base: String }
impl Requests {
    fn open(root: PathBuf, stop: PathBuf) -> Result<Self> {
        let base = fs::read_to_string(root.join("cap-299.toml"))?;
        ensure!(base.matches("cap = \"299c\"").count() == 1
            && base.contains("[economics.rake]\nrate = 0.05\ncap = \"299c\"\nwhen = \"flop_dealt\"\nrounding = \"down\"\nrounding_unit = \"1c\"\n"),
            "unexpected donor rake template");
        Ok(Self { root, stop, base })
    }
    fn guard(&self) -> Result<()> {
        ensure!(!self.stop.exists(), "continuation stop marker appeared");
        win::guard_memory().map(|_| ())
    }
    fn input(&self, cap: u32) -> Result<Input> {
        ensure!((299..=400).contains(&cap), "outside the fixed request family");
        self.guard()?;
        let start = Instant::now();
        let path = self.root.join(format!("cap-{cap}.toml"));
        let text = fs::read_to_string(&path)?;
        ensure!(text == self.base.replace("cap = \"299c\"", &format!("cap = \"{cap}c\"")), "cap-only identity violation at {cap}");
        let p = prepare::prepare(&text, &path)?;
        let s = &p.settings.solver;
        ensure!(p.config.board.len() == 5 && p.document.spot.profile.is_none()
            && matches!(p.document.spot.economics.utility, economics::UtilityConfig::ChipEv)
            && p.limit <= LIMIT && p.estimate.nodes <= MAX_NODES && p.estimate.threads == 1
            && !p.config.iso_merging && s.storage == input::Storage::F32 && s.cfr_precision == CfrPrecision::F32
            && matches!(s.algorithm, input::Algorithm::Dcfr { .. }) && p.target.is_none()
            && matches!(s.stop.check_every, input::CheckEvery::Fixed(CADENCE)) && s.stop.max_iterations == DEADLINE,
            "not the preregistered stock config");
        prepare::check_memory_limit(&p)?;
        Ok(Input { identity: Identity { cap_chips: cap, config_sha256: sha(text.as_bytes()),
            compatibility_hash: prepare::compatibility_hash(&p.effective)?.iter().map(|b| format!("{b:02x}")).collect() },
            prepared: p, setup_s: start.elapsed().as_secs_f64() })
    }
}

struct Built { input: Input, game: PostflopGame, geometry: Value, build_s: f64 }
impl Built {
    fn new(input: Input) -> Result<Self> {
        let start = Instant::now();
        let p = &input.prepared;
        let game = hu_postflop::try_build_postflop_game(&p.config, p.payoff.pipeline())?;
        let g = &game.game;
        let tree = &g.tree;
        let terminal_count = tree.nodes.iter().filter(|n| n.kind == NodeKind::Terminal).count() as u64;
        let [m, n] = tree.root_dims.0.map(u64::from);
        ensure!(tree.nodes.len() as u64 <= MAX_NODES && terminal_count * m * n * 2 <= MAX_CELLS, "game exceeds matrix bounds");
        let combos = PLAYERS.map(|pl| g.evaluator.hands.combos(pl).iter().map(|&id| {
            let (a, b) = combo_cards(id as usize);
            format!("{a}{b}")
        }).collect::<Vec<_>>());
        let weights = PLAYERS.map(|pl| g.root_ranges[pl].iter().map(|&w| f64::from(w)).collect::<Vec<_>>());
        let nodes = tree.nodes.iter().enumerate().map(|(id, node)| Ok(match node.kind {
            NodeKind::Action => {
                let info = &game.node_info[tree.tags[id] as usize];
                let r = tree.storage_ref(node);
                ensure!(r.num_hands as usize == combos[seat(node.player)].len()
                    && r.num_actions as usize == info.actions.len(), "bad action shape");
                json!({"actor": seat(node.player), "children": tree.children(id as u32).collect::<Vec<_>>(),
                    "history": info.history, "actions": info.actions, "contrib_chips": info.contrib.0.map(|c| c.0)})
            }
            NodeKind::Terminal => json!({"terminal": true}),
            NodeKind::Chance => bail!("only fixed river"),
        })).collect::<Result<Vec<_>>>()?;
        let geometry = json!({"board": p.config.board.iter().map(ToString::to_string).collect::<Vec<_>>(),
            "chip_scale": p.config.scale.chips_per_bb(), "pot_chips": p.config.pot.0,
            "ev_offset_bb": p.payoff.ev_offset().0, "root_ranges": weights, "combos": combos,
            "nodes": nodes, "normalizer": g.normalizer});
        Ok(Self { input, game, geometry, build_s: start.elapsed().as_secs_f64() })
    }
    fn pot(&self) -> f64 {
        f64::from(self.input.prepared.config.pot.0) / self.input.prepared.config.scale.chips_per_bb() as f64
    }
    fn exact(&self) -> Result<Exact> {
        let p = &self.input.prepared;
        let exported = export(p, &self.game, self.pot(), p.payoff.ev_offset().0)?;
        Exact::new(exported, self.input.identity.cap_chips)
    }
}

#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
struct Score { ev_bb: [f64; 2], br_bb: [f64; 2], gain_bb: [f64; 2], half_nashconv_pct_pot: f64 }
impl Score {
    fn new(ev_bb: [f64; 2], br_bb: [f64; 2], pot: f64) -> Result<Self> {
        let gain_bb = std::array::from_fn(|p| br_bb[p] - ev_bb[p]);
        ensure!(pot > 0.0 && ev_bb.into_iter().chain(br_bb).all(f64::is_finite)
            && gain_bb.into_iter().all(|g| g >= -STOCK_MARGIN), "invalid full BR score");
        Ok(Self { ev_bb, br_bb, gain_bb, half_nashconv_pct_pot: gain_bb.iter().sum::<f64>() * 50.0 / pot })
    }
    fn native(solver: &Stock, pot: f64, offset: [f64; 2]) -> Result<Self> {
        let ev = PLAYERS.map(|p| solver.expected_value(p) + offset[seat(p)]);
        let br = PLAYERS.map(|p| solver.best_response_value(p) + offset[seat(p)]);
        Self::new(ev, br, pot)
    }
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Node {
    Action { actor: usize, children: Vec<usize>, actions: Vec<String>, contrib_chips: [i64; 2] },
    Terminal { raw_chips: [Vec<i64>; 2] },
}

#[derive(Deserialize)]
struct Exact {
    nodes: Vec<Node>, root_ranges: [Vec<f64>; 2], combos: [Vec<String>; 2], normalizer: f64,
    chip_scale: f64, pot_bb: f64, pot_chips: i64, ev_offset_bb: [f64; 2],
    #[serde(skip)] terminal_gross: BTreeMap<usize, i64>,
}
impl Exact {
    fn new(game: Value, cap: u32) -> Result<Self> {
        let mut g: Exact = serde_json::from_value(game)?;
        let Node::Action { contrib_chips: root, .. } = g.nodes[0] else { bail!("no river decisions"); };
        ensure!(root[0] == root[1] && root.iter().sum::<i64>() == g.pot_chips
            && (0..2).all(|p| (g.ev_offset_bb[p] * g.chip_scale - root[p] as f64).abs() <= 1e-8), "not equal river starting shares");
        let [m, n] = g.root_ranges.each_ref().map(Vec::len);
        ensure!(m > 0 && n > 0 && g.normalizer > 0.0 && g.combos.each_ref().map(Vec::len) == [m, n], "invalid hand layout");
        let mut compatible_mass = 0.0;
        let mut compat = Vec::with_capacity(m * n);
        for (i, a) in g.combos[0].iter().enumerate() {
            for (j, b) in g.combos[1].iter().enumerate() {
                let legal = [&a[..2], &a[2..]].iter().all(|c| *c != &b[..2] && *c != &b[2..]);
                if legal { compatible_mass += g.root_ranges[0][i] * g.root_ranges[1][j]; }
                compat.push(legal);
            }
        }
        ensure!((compatible_mass / g.normalizer - 1.0).abs() <= 1e-10, "stock normalizer mismatch");
        for node in &g.nodes {
            let Node::Action { actor, children, actions, contrib_chips } = node else { continue; };
            ensure!(children.len() == actions.len(), "action provenance mismatch");
            for (&child, action) in children.iter().zip(actions) {
                let Node::Terminal { raw_chips } = &g.nodes[child] else { continue; };
                let added = [contrib_chips[0] - root[0], contrib_chips[1] - root[1]];
                let matched = match action.as_str() {
                    "fold" if added[*actor] < added[1 - actor] => added[*actor],
                    "call" if added[*actor] < added[1 - actor] => added[1 - actor],
                    "check" if added[0] == added[1] => added[0],
                    _ => bail!("unsupported terminal settlement"),
                };
                let gross = g.pot_chips + 2 * matched;
                let withheld = (gross * 5 / 100).min(i64::from(cap));
                let net = gross - withheld;
                ensure!(matched >= 0 && raw_chips.each_ref().map(Vec::len) == [m*n, m*n]
                    && g.terminal_gross.insert(child, gross).is_none(), "invalid terminal cells");
                for (k, &legal) in compat.iter().enumerate() {
                    let a = raw_chips[0][k]; let b = raw_chips[1][k];
                    if !legal {
                        ensure!(a == 0 && b == 0, "nonzero blocked utility");
                    } else {
                        let award = a + root[0] + matched;
                        ensure!(a + b == -withheld, "wrong withheld amount at cap {cap}, terminal {child}");
                        if action == "fold" {
                            ensure!(award == if *actor == 0 { 0 } else { net }, "wrong fold payoff");
                        } else {
                            ensure!([0, (net + 1) / 2, net].contains(&award), "wrong showdown or odd-chip payoff");
                        }
                    }
                }
            }
        }
        ensure!(g.terminal_gross.len() == g.nodes.iter().filter(|n| matches!(n, Node::Terminal { .. })).count(), "incomplete terminal audit");
        Ok(g)
    }

    fn score(&self, rows: &[PolicyRow]) -> Result<Score> {
        let mut rows = rows.iter();
        let mut profile = vec![Vec::new(); self.nodes.len()];
        for (id, node) in self.nodes.iter().enumerate() {
            let Node::Action { actor, children, .. } = node else { continue; };
            let r = rows.next().context("missing profile node")?;
            let hands = self.root_ranges[*actor].len();
            ensure!(r.node as usize == id && r.probabilities.len() == hands * children.len(), "profile shape mismatch");
            let p = &mut profile[id];
            p.extend_from_slice(&r.probabilities);
            for h in 0..hands {
                let sum = p[h..].iter().step_by(hands).sum::<f64>();
                ensure!((sum - 1.0).abs() <= 2e-7 && p[h..].iter().step_by(hands).all(|v| (0.0..=1.0).contains(v)), "invalid probability at node {id}");
                for v in p[h..].iter_mut().step_by(hands) { *v /= sum; }
            }
        }
        ensure!(rows.next().is_none(), "extra profile nodes");
        let value = |p: usize, best: bool| self.walk(0, p, &self.root_ranges[1-p], &profile, best).iter()
            .zip(&self.root_ranges[p]).map(|(v, w)| v * w).sum::<f64>() / (self.normalizer * self.chip_scale) + self.ev_offset_bb[p];
        Score::new([value(0, false), value(1, false)], [value(0, true), value(1, true)], self.pot_bb)
    }

    fn walk(&self, id: usize, p: usize, reach: &[f64], profile: &[Vec<f64>], best: bool) -> Vec<f64> {
        let own = self.root_ranges[p].len();
        let opp = reach.len();
        match &self.nodes[id] {
            Node::Terminal { raw_chips } => (0..own).map(|i| reach.iter().enumerate().map(|(j, &w)| {
                let idx = if p == 0 { i * opp + j } else { j * own + i };
                raw_chips[p][idx] as f64 * w
            }).sum()).collect(),
            Node::Action { actor, children, .. } => {
                let mut out = vec![if *actor == p && best { f64::NEG_INFINITY } else { 0.0 }; own];
                if *actor == p {
                    for (action, &child) in children.iter().enumerate() {
                        let branch = self.walk(child, p, reach, profile, best);
                        for (i, (total, v)) in out.iter_mut().zip(branch).enumerate() {
                            *total = if best { total.max(v) } else { *total + v * profile[id][action * own + i] };
                        }
                    }
                } else {
                    let mut child_reach = vec![0.0; opp];
                    for (action, &child) in children.iter().enumerate() {
                        for (j, w) in child_reach.iter_mut().enumerate() { *w = reach[j] * profile[id][action * opp + j]; }
                        for (total, v) in out.iter_mut().zip(self.walk(child, p, &child_reach, profile, best)) { *total += v; }
                    }
                }
                out
            }
        }
    }
}

#[derive(Serialize)]
struct Check { iteration: u64, evaluator: &'static str, score: Score }
struct Training { input: Identity, rows: Vec<PolicyRow>, current: Check, previous: Option<Check>, cost: Value }
fn train(b: Built, req: &Requests, target: f64, exact: Option<&Exact>) -> Result<Training> {
    let start = Instant::now();
    let pot = b.pot();
    let p = b.input.prepared;
    let offset = p.payoff.ev_offset().0;
    let identity = b.input.identity;
    let mut solver = Stock::new(b.game.game, run::schedule(&p.settings.solver.algorithm), Some(DEADLINE));
    solver.set_cfr_precision(CfrPrecision::F32);
    let arena_s = start.elapsed().as_secs_f64();
    let (mut cfr_s, mut check_s) = (0.0, 0.0);
    let mut previous = None;
    while solver.iteration() < DEADLINE {
        let start = Instant::now();
        solver.run(CADENCE);
        cfr_s += start.elapsed().as_secs_f64();
        let start = Instant::now();
        let mut score = Score::native(&solver, pot, offset)?;
        let mut evaluator = "stock_both_seats";
        let mut rows = None;
        // Native scoring is the stop criterion except in the prespecified
        // comparison band; the fresh donor additionally gets exact evaluation.
        if (score.half_nashconv_pct_pot - target).abs() <= STOCK_MARGIN * 100.0 / pot
            || (exact.is_some() && score.half_nashconv_pct_pot <= target) {
            let profile = policy(&solver);
            score = match exact {
                Some(model) => model.score(&profile)?,
                None => {
                    let fresh = Built::new(req.input(identity.cap_chips)?)?;
                    fresh.exact()?.score(&profile)?
                }
            };
            rows = Some(profile);
            evaluator = "chip_basis_f64_both_seats";
        }
        check_s += start.elapsed().as_secs_f64();
        let current = Check { iteration: solver.iteration(), evaluator, score };
        if score.half_nashconv_pct_pot <= target {
            return Ok(Training { input: identity, rows: rows.unwrap_or_else(|| policy(&solver)), current, previous,
                cost: json!({"arena_s": arena_s, "cfr_s": cfr_s, "checks_s": check_s}) });
        }
        previous = Some(current);
        if solver.iteration() % 100 == 0 { req.guard()?; }
    }
    bail!("failed to qualify at cap {} by iteration {DEADLINE}", identity.cap_chips)
}

#[derive(Serialize)]
struct Answer { input: Identity, policy_ref: String, certificate: Value }
#[derive(Serialize)]
struct Bundle { schema: &'static str, geometry: Value, policies: BTreeMap<String, Vec<PolicyRow>>, answers: Vec<Answer>, proof: Value }
impl Bundle {
    fn new() -> Self { Self { schema: "river-cap-answers/v1", geometry: Value::Null, policies: BTreeMap::new(), answers: Vec::new(), proof: Value::Null } }
    fn geometry(&mut self, geometry: &Value) -> Result<()> {
        if self.geometry.is_null() { self.geometry = geometry.clone(); }
        ensure!(self.geometry == *geometry, "public tree, hands or weights changed");
        Ok(())
    }
    fn direct(&mut self, input: Input, req: &Requests, kind: &str) -> Result<()> {
        let b = Built::new(input)?;
        self.geometry(&b.geometry)?;
        let pot = b.pot();
        let timings = [b.input.setup_s, b.build_s];
        let result = train(b, req, TARGET, None)?;
        let id = policy_id(&result.rows);
        self.policies.entry(id.clone()).or_insert(result.rows);
        let margin = if result.current.evaluator == "stock_both_seats" { STOCK_MARGIN } else { 0.0 };
        let upper_pct = result.current.score.half_nashconv_pct_pot + margin * 100.0 / pot;
        ensure!(upper_pct <= TARGET, "direct score not certified");
        self.answers.push(Answer { input: result.input, policy_ref: id,
            certificate: json!({"method": kind, "upper_half_nashconv_pct_pot": upper_pct,
                "score": result.current, "prior_check": result.previous, "prepare_s": timings[0], "build_s": timings[1], "training": result.cost}) });
        Ok(())
    }
}

struct Endpoint { input: Identity, exact: Exact, score: Score, wall_s: f64 }
fn endpoint(req: &Requests, bundle: &mut Bundle, cap: u32, rows: &[PolicyRow]) -> Result<Endpoint> {
    let start = Instant::now();
    let b = Built::new(req.input(cap)?)?;
    bundle.geometry(&b.geometry)?;
    let exact = b.exact()?;
    let score = exact.score(rows)?;
    Ok(Endpoint { input: b.input.identity, exact, score, wall_s: start.elapsed().as_secs_f64() })
}
fn weights(cap: u32, [lo, hi]: [u32; 2]) -> (i64, i64, i64) {
    (i64::from(hi-cap), i64::from(cap-lo), i64::from(hi-lo))
}
fn upper(cap: u32, [lo, hi]: &[Endpoint; 2]) -> [f64; 2] {
    let (a,b,n) = weights(cap, [lo.input.cap_chips, hi.input.cap_chips]);
    std::array::from_fn(|p| (lo.score.gain_bb[p] * a as f64 + hi.score.gain_bb[p] * b as f64) / n as f64 + MARGIN)
}
fn proof_panel(req: &Requests, bundle: &mut Bundle, requested: &[u32]) -> Result<Value> {
    let start = Instant::now();
    let b = Built::new(req.input(299)?)?;
    bundle.geometry(&b.geometry)?;
    let donor = json!(b.input.identity);
    let model = b.exact()?;
    ensure!(model.terminal_gross.values().all(|g| g * 5 / 100 >= 299), "donor does not have a constant capped terminal total");
    let result = train(b, req, DONOR_TARGET, Some(&model))?;
    let donor_s = start.elapsed().as_secs_f64();
    let id = policy_id(&result.rows);
    let mut evidence = Vec::with_capacity(2);
    let mut pairs = Vec::with_capacity(2);
    for (parity, ends) in ENDS.into_iter().enumerate() {
        let [lo, hi] = ends;
        let panel = [endpoint(req, bundle, lo, &result.rows)?, endpoint(req, bundle, hi, &result.rows)?];
        let start = Instant::now();
        let thresholds = model.terminal_gross.values().map(|g| g * 5 / 100).collect::<std::collections::BTreeSet<_>>();
        ensure!(panel.iter().all(|e| e.exact.terminal_gross == model.terminal_gross)
            && thresholds.iter().all(|&t| t <= i64::from(lo) || t >= i64::from(hi))
            && lo % 2 == hi % 2 && lo % 2 == parity as u32, "unproved affinity of payoff cells");
        let breakpoint_s = start.elapsed().as_secs_f64();
        let ctl_cap = [378, 317][parity];
        let control = endpoint(req, bundle, ctl_cap, &result.rows)?;
        let start = Instant::now();
        let (a, b, d) = weights(ctl_cap, ends);
        let bound = upper(ctl_cap, &panel);
        ensure!(control.exact.terminal_gross == model.terminal_gross, "control changed gross terminals");
        for (i, node) in control.exact.nodes.iter().enumerate() {
            let Node::Terminal { raw_chips: cc } = node else { continue; };
            let Node::Terminal { raw_chips: lc } = &panel[0].exact.nodes[i] else { bail!("different endpoint tree"); };
            let Node::Terminal { raw_chips: hc } = &panel[1].exact.nodes[i] else { bail!("different endpoint tree"); };
            for p in 0..2 {
                ensure!(cc[p].len() == lc[p].len() && cc[p].len() == hc[p].len() && cc[p].iter().zip(&lc[p]).zip(&hc[p])
                    .all(|((&x,&y),&z)| x * d == y * a + z * b), "non-affine stock utility cell");
            }
        }
        ensure!((0..2).all(|p| control.score.gain_bb[p] <= bound[p]), "control full BR violates its parity envelope");
        evidence.push(json!({"ends": panel.iter().map(|e| json!({"input": e.input, "score": e.score, "wall_s": e.wall_s})).collect::<Vec<_>>(),
            "control": {"input": control.input, "score": control.score, "upper_gain_bb": bound, "wall_s": control.wall_s},
            "uncapped_withhold_chips": thresholds, "breakpoint_s": breakpoint_s, "parity_control_check_s": start.elapsed().as_secs_f64()}));
        pairs.push(panel);
    }
    let targets = Instant::now();
    let (mut bound_count, mut direct_count, mut fallback_count) = (0, 0, 0);
    for &cap in requested {
        let input = req.input(cap)?;
        let pair = &pairs[(cap % 2) as usize];
        let gain = upper(cap, pair);
        let pct = gain.iter().sum::<f64>() * 50.0 / model.pot_bb;
        if pct <= TARGET {
            bound_count += 1;
            bundle.answers.push(Answer { input: input.identity, policy_ref: id.clone(), certificate: json!({
                "method": "parity_chord", "upper_half_nashconv_pct_pot": pct, "upper_gain_bb": gain,
                "endpoint_caps": ENDS[(cap % 2) as usize], "prepare_s": input.setup_s}) });
            continue;
        }
        let b = Built::new(input)?;
        bundle.geometry(&b.geometry)?;
        let score = b.exact()?.score(&result.rows)?;
        let pct = score.half_nashconv_pct_pot + MARGIN * 100.0 / model.pot_bb;
        if pct <= TARGET {
            direct_count += 1;
            bundle.answers.push(Answer { input: b.input.identity, policy_ref: id.clone(), certificate: json!({
                "method": "donor_direct_br", "upper_half_nashconv_pct_pot": pct, "score": score}) });
        } else {
            fallback_count += 1;
            bundle.direct(b.input, req, "fallback_dcfr")?;
        }
    }
    // Preserve the acquired strategy also if it certifies no requested cap.
    bundle.policies.insert(id.clone(), result.rows);
    Ok(json!({"donor": {"input": donor, "policy_ref": id, "score": result.current, "training": result.cost,
        "constant_total_chips": model.pot_chips - 299, "wall_s": donor_s},
        "gain_margin_bb": MARGIN, "parity": evidence, "counts": {"chord": bound_count, "direct": direct_count, "fallback": fallback_count},
        "target_delivery_s": targets.elapsed().as_secs_f64()}))
}

fn materialize(out: &Path, bundle: &Bundle) -> Result<Value> {
    let start = Instant::now();
    let path = out.join("answers.json");
    let file = File::options().create_new(true).write(true).open(&path)?;
    let mut writer = BufWriter::new(file);
    serde_json::to_writer(&mut writer, bundle)?;
    writer.flush()?;
    drop(writer);
    let write_s = start.elapsed().as_secs_f64();
    let start = Instant::now();
    #[derive(Deserialize)]
    struct ReceiptAnswer<'a> {
        input: Identity,
        policy_ref: &'a str,
        certificate: Value,
    }
    #[derive(Deserialize)]
    struct Readback<'a> {
        schema: &'a str,
        policies: BTreeMap<String, Vec<PolicyRow>>,
        #[serde(borrow)]
        answers: Vec<ReceiptAnswer<'a>>,
    }
    let bytes = fs::read(&path)?;
    let decoded: Readback<'_> = serde_json::from_slice(&bytes)?;
    for (id, p) in &decoded.policies { ensure!(*id == policy_id(p), "policy bytes changed on readback"); }
    ensure!(decoded.answers.len() == bundle.answers.len() && decoded.schema == bundle.schema, "incomplete bundle readback");
    for (a, expected) in decoded.answers.iter().zip(&bundle.answers) {
        ensure!(a.input.cap_chips == expected.input.cap_chips && a.input.config_sha256 == expected.input.config_sha256
            && a.input.compatibility_hash == expected.input.compatibility_hash && a.policy_ref == expected.policy_ref
            && decoded.policies.contains_key(a.policy_ref)
            && a.certificate["upper_half_nashconv_pct_pot"].as_f64().is_some_and(|v| v <= TARGET), "unusable answer readback");
    }
    Ok(json!({"file": "answers.json", "bytes": bytes.len(), "sha256": sha(&bytes), "policies": decoded.policies.len(),
        "answers": decoded.answers.len(), "write_s": write_s, "readback_s": start.elapsed().as_secs_f64()}))
}

fn workload(args: &[String], began: Instant) -> Result<Value> {
    let [mode, scope, root, out, stop] = args else { bail!("usage: direct|certificate one|family CONFIG_DIR OUT_DIR STOP_FILE"); };
    let caps = match scope.as_str() { "one" => vec![330], "family" => (300..=400).collect(), _ => bail!("unknown scope") };
    let root = PathBuf::from(root);
    let out = Path::new(out);
    let req = Requests::open(root, PathBuf::from(stop))?;
    let start = Instant::now();
    let mut bundle = Bundle::new();
    match mode.as_str() {
        "direct" => for &c in &caps { bundle.direct(req.input(c)?, &req, "dcfr")?; },
        "certificate" => bundle.proof = proof_panel(&req, &mut bundle, &caps)?,
        _ => bail!("unknown arm"),
    }
    let workload_s = start.elapsed().as_secs_f64();
    req.guard()?;
    let receipt = materialize(out, &bundle)?;
    Ok(json!({"mode": mode, "scope": scope, "receipt": receipt, "workload_s": workload_s,
        "internal_s": began.elapsed().as_secs_f64(), "process_peak_working_set_bytes": win::guard_memory()?}))
}

fn audit_cadence(args: &[String]) -> Result<Value> {
    let [_, root, cap, iteration, stop] = args else { bail!("usage: cadence CONFIG_DIR CAP ITERS STOP_FILE"); };
    let cap = cap.parse()?;
    let iteration: u64 = iteration.parse()?;
    ensure!(iteration > 0 && iteration <= DEADLINE && iteration % CADENCE == 0, "invalid audit cadence");
    let req = Requests::open(PathBuf::from(root), PathBuf::from(stop))?;
    let b = Built::new(req.input(cap)?)?;
    let pot = b.pot();
    let p = b.input.prepared;
    let mut solver = Stock::new(b.game.game, run::schedule(&p.settings.solver.algorithm), Some(DEADLINE));
    solver.set_cfr_precision(CfrPrecision::F32);
    solver.run(iteration);
    Ok(json!({"input": b.input.identity, "iteration": solver.iteration(), "policy": policy(&solver),
        "stock_score": Score::native(&solver, pot, p.payoff.ev_offset().0)?}))
}

mod win {
    use super::{LIMIT, Result, ensure};
    use std::{ffi::c_void, mem::size_of};
    #[repr(C)]
    #[derive(Default)]
    struct Counters { cb: u32, faults: u32, peak_working_set: usize, rest: [usize; 7] }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentProcess() -> *mut c_void;
        fn GetProcessAffinityMask(process: *mut c_void, mask: *mut usize, system: *mut usize) -> i32;
    }
    #[link(name = "psapi")]
    unsafe extern "system" {
        fn GetProcessMemoryInfo(process: *mut c_void, counters: *mut Counters, size: u32) -> i32;
    }
    pub(super) fn affinity() -> Result<usize> {
        let (mut mask, mut system) = (0, 0);
        ensure!(unsafe { GetProcessAffinityMask(GetCurrentProcess(), &mut mask, &mut system) } != 0 && mask == 1 << 7,
            "benchmark process is not restricted to logical CPU 7: {mask:#x}");
        Ok(mask)
    }
    pub(super) fn guard_memory() -> Result<usize> {
        let size = size_of::<Counters>() as u32;
        let mut counters = Counters { cb: size, ..Counters::default() };
        ensure!(unsafe { GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, size) } != 0, "cannot read native peak working set");
        ensure!((counters.peak_working_set as u64) <= LIMIT, "native peak working set exceeded 512 MiB");
        Ok(counters.peak_working_set)
    }
}

fn main() -> Result<()> {
    let began = Instant::now();
    win::affinity()?;
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let mode = args.first().context("missing mode")?.as_str();
    let result = if mode == "startup" {
        json!({"mode": "startup", "internal_s": began.elapsed().as_secs_f64(), "process_peak_working_set_bytes": win::guard_memory()?})
    } else {
        let pool = rayon::ThreadPoolBuilder::new().num_threads(1).build().context("single stock worker")?;
        pool.install(|| match mode {
            "export" | "score" => run_mode(&args, began),
            "cadence" => audit_cadence(&args),
            _ => workload(&args, began),
        })?
    };
    let mut out = BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &result)?;
    out.flush()?;
    Ok(())
}
