//! Experiment-only. Restore the exact stopping average, never advance it, and
//! enumerate one hand's compatible river matchups under fixed profiles.
use anyhow::{Context, Result, bail, ensure};
use hu_engine::{F32Storage, I16Storage, MixedStorage, ParConfig, ReachMap, Solver, Storage, TerminalEvaluator};
use hu_postflop::artifact::{Diagnostic, LoadedSol, SolProvider, StrategyProvider, load_sol};
use hu_postflop::checkpoint::{CheckpointMode, CheckpointReader};
use hu_postflop::index::{GameIndex, TreeView};
use hu_postflop::{NodeId, NodeKind, PerPlayer, Player, PostflopEvaluator, Street, input, prepare, run};
use nlh::{Card, combo_cards, rank_of};
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::path::Path;
use std::sync::Mutex;

const OOP: Player = Player::P0;
const IP: Player = Player::P1;
type Reach = PerPlayer<Vec<f64>>;
type Policy = BTreeMap<NodeId, Vec<f32>>;

fn add_policy(view: TreeView<'_>, id: NodeId, sigma: Vec<f32>, out: &mut Policy) -> Result<()> {
    let node = view.tree.node(id);
    let r = view.tree.storage_ref(node);
    let n = r.num_hands as usize;
    ensure!(sigma.len() == r.len() && n == view.hands().len(node.player));
    ensure!(sigma.iter().all(|&p| p.is_finite() && (0.0..=1.0).contains(&p)));
    for h in 0..n {
        let total: f64 = sigma[h..].iter().step_by(n).map(|&p| f64::from(p)).sum();
        ensure!((total - 1.0).abs() < 3e-7, "policy column not normalized at {id}");
    }
    ensure!(out.insert(id, sigma).is_none());
    Ok(())
}

fn path_reach(view: TreeView<'_>, path: &[NodeId], policy: &Policy) -> Result<(Reach, Vec<f64>)> {
    let mut reach = PerPlayer::new(view.root_ranges()[OOP].iter().map(|&v| f64::from(v)).collect::<Vec<_>>(),
                                   view.root_ranges()[IP].iter().map(|&v| f64::from(v)).collect::<Vec<_>>());
    let mut factors = Vec::new();
    for hop in path.windows(2) {
        let node = view.tree.node(hop[0]);
        let pos = (hop[1] - node.first_child) as usize;
        match node.kind {
            NodeKind::Action => {
                let r = &mut reach[node.player];
                let n = r.len();
                for (v, &p) in r.iter_mut().zip(&policy[&hop[0]][pos*n..(pos+1)*n]) {
                    *v *= f64::from(p);
                }
            }
            NodeKind::Chance => {
                let deal = view.tree.deal(node, pos);
                factors.push(f64::from(deal.weight));
                for p in Player::BOTH {
                    match deal.maps[p] {
                        ReachMap::Identity => {},
                        ReachMap::Mask(m) => {
                            let mask = &view.tree.masks[m as usize];
                            ensure!(mask.len() == reach[p].len() && mask.iter().all(|&x| x == 0.0 || x == 1.0));
                            for (w, &x) in reach[p].iter_mut().zip(mask) { *w *= f64::from(x); }
                        }
                        ReachMap::Transition(_) => bail!("not a fixed-support NLH path"),
                    }
                }
            }
            NodeKind::Terminal => bail!("terminal on ancestor path"),
        }
    }
    Ok((reach, factors))
}

fn subtree(view: TreeView<'_>, entry: NodeId, inner: &mut Vec<NodeId>, leaves: &mut Vec<NodeId>) -> Result<()> {
    ensure!(inner.len() + leaves.len() < 128, "selected subtree exceeds node cap");
    match view.tree.node(entry).kind {
        NodeKind::Terminal => leaves.push(entry),
        NodeKind::Chance => bail!("selected subtree has future chance"),
        NodeKind::Action => {
            ensure!(view.street(entry) == Street::River);
            inner.push(entry);
            for child in view.tree.children(entry) { subtree(view, child, inner, leaves)?; }
        }
    }
    Ok(())
}

fn cards(c: u16) -> [Card; 2] {
    let (a, b) = combo_cards(c as usize);
    [a, b]
}

fn mask(cs: impl IntoIterator<Item = Card>) -> u64 {
    cs.into_iter().fold(0, |v, c| v | (1u64 << c.index()))
}

fn payoffs(view: TreeView<'_>, evaluator: &PostflopEvaluator, leaves: &[NodeId],
           hero: Player, h: usize, foes: &[usize], scale: f64) -> Result<BTreeMap<NodeId, Vec<f64>>> {
    let mut basis = vec![0.0; view.hands().len(hero.opponent())];
    let mut out = vec![0.0; view.hands().len(hero)];
    let mut table = BTreeMap::new();
    ensure!(leaves.len() * foes.len() <= 100_000, "river pair/terminal cap exceeded");
    for &node in leaves {
        let mut row = Vec::with_capacity(foes.len());
        for &j in foes {
            basis[j] = 1.0;
            out.fill(0.0);
            evaluator.eval(view.tree.node(node).aux, hero, &basis, &mut out);
            basis[j] = 0.0;
            let value = f64::from(out[h]) * scale;
            let chips = value.round();
            ensure!(value.is_finite() && value.abs() * f64::from(f32::EPSILON) < 0.25
                    && (chips / scale) as f32 == out[h], "ambiguous stock payoff chip recovery: {value}");
            row.push(chips / scale);
        }
        table.insert(node, row);
    }
    Ok(table)
}

struct Roll<'a> {
    view: TreeView<'a>,
    hero: Player,
    h: usize,
    foes: &'a [usize],
    policy: &'a Policy,
    utilities: &'a BTreeMap<NodeId, Vec<f64>>,
    denom: f64,
    offset: f64,
    leaf_rows: Vec<Value>,
    hand_decisions: Vec<Value>,
}

impl Roll<'_> {
    /// Both numerators carry opponent path reach only; `own` is a separate
    /// audit weight for terminal accounting, never in the hero's BR maximization.
    fn visit(&mut self, id: NodeId, opp: &[f64], own: f64) -> (f64, f64) {
        let node = self.view.tree.node(id);
        let mass = opp.iter().sum::<f64>();
        if node.kind == NodeKind::Terminal {
            let raw = opp.iter().zip(&self.utilities[&id]).map(|(r, u)| r * u).sum::<f64>();
            if mass * own > 0.0 {
                self.leaf_rows.push(json!({"history": self.view.history(id),
                    "conditional_path_probability": mass * own / self.denom,
                    "contribution_to_ev_bb": (raw + mass * self.offset) * own / self.denom,
                    "mean_payoff_given_leaf_bb": raw / mass + self.offset}));
            }
            return (raw, raw);
        }
        let sigma = &self.policy[&id];
        let hands = self.view.hands().len(node.player);
        if node.player == self.hero {
            let mut value = 0.0;
            let mut br = f64::NEG_INFINITY;
            let mut rows = Vec::new();
            for ((a, child), label) in self.view.tree.children(id).enumerate().zip(self.view.actions(id)) {
                let prob = f64::from(sigma[a * hands + self.h]);
                let (c, b) = self.visit(child, opp, own * prob);
                value += prob * c;
                br = br.max(b);
                rows.push(json!({"action": label, "probability": prob,
                    "if_action_then_follow_same_policy_bb": (mass > 0.0).then(|| c / mass + self.offset),
                    "if_action_then_best_response_bb": (mass > 0.0).then(|| b / mass + self.offset)}));
            }
            self.hand_decisions.push(json!({"history": self.view.history(id), "opponent_compatible_mass": mass,
                                            "own_path_probability_after_entry": own, "actions": rows}));
            (value, br)
        } else {
            let mut value = 0.0;
            let mut br = 0.0;
            let mut next = vec![0.0; opp.len()];
            for (a, child) in self.view.tree.children(id).enumerate() {
                for ((out, &w), &j) in next.iter_mut().zip(opp).zip(self.foes) {
                    *out = w * f64::from(sigma[a * hands + j]);
                }
                let (c, b) = self.visit(child, &next, own);
                value += c;
                br += b;
            }
            (value, br)
        }
    }
}

fn score(view: TreeView<'_>, id: NodeId, hero: Player, h: usize, foes: &[usize], reach: &Reach,
         policy: &Policy, util: &BTreeMap<NodeId, Vec<f64>>, offset: f64, details: bool) -> Result<Value> {
    let opp = foes.iter().map(|&j| reach[hero.opponent()][j]).collect::<Vec<_>>();
    let denom = opp.iter().sum::<f64>();
    ensure!(denom > 0.0 && reach[hero][h] > 0.0);
    let mut roll = Roll { view, hero, h, foes, policy, utilities: util, denom, offset, leaf_rows: Vec::new(), hand_decisions: Vec::new() };
    let (cfv, cfbr) = roll.visit(id, &opp, 1.0);
    let prob: f64 = roll.leaf_rows.iter().map(|v| v["conditional_path_probability"].as_f64().unwrap()).sum();
    let total: f64 = roll.leaf_rows.iter().map(|v| v["contribution_to_ev_bb"].as_f64().unwrap()).sum();
    let ev = cfv / denom + offset;
    ensure!((prob - 1.0).abs() < 1e-6 && (total - ev).abs() < 1e-4, "leaf totals disagree with rollout");
    let br = cfbr / denom + offset;
    ensure!(br >= ev - 1e-5, "BR is worse than the fixed profile");
    let mut result = json!({"raw_cfv_bb_times_weight": cfv, "raw_cfbr_bb_times_weight": cfbr,
        "conditional_ev_bb": ev, "conditional_br_bb": br, "conditional_gain_bb": br - ev,
        "compatible_opp_mass": denom, "positive_compatible_opp_combos": opp.iter().filter(|&&w| w > 0.0).count(),
        "total_opponent_mass": reach[hero.opponent()].iter().sum::<f64>(),
        "own_weight": reach[hero][h], "total_own_mass": reach[hero].iter().sum::<f64>(),
        "joint_weight_for_hero": reach[hero][h] * denom, "terminal_probability_sum": prob});
    if details {
        result["leaf_details"] = json!(roll.leaf_rows);
        result["hand_decisions"] = json!(roll.hand_decisions);
    }
    Ok(result)
}

fn diff(a: &Policy, b: &Policy, ids: &[NodeId]) -> Value {
    let mut max = 0.0f64;
    let mut rounded_to_zero = 0;
    let mut changed = 0;
    for &id in ids {
        for (&x, &y) in a[&id].iter().zip(&b[&id]) {
            max = max.max(f64::from(x - y).abs());
            rounded_to_zero += usize::from(x > 0.0 && y == 0.0);
            changed += usize::from(x != y);
        }
    }
    json!({"max_abs_probability_change": max, "positive_to_zero_entries": rounded_to_zero,
           "changed_entries": changed, "action_nodes": ids.len()})
}

struct Target<'a> {
    history: &'a str,
    hero: Player,
    cards: [Card; 2],
}

fn audit<S: Storage>(p: &prepare::Prepared, ckpt: CheckpointReader, full: &LoadedSol, missing_path: &Path,
                     target: Target<'_>) -> Result<Value> {
    let (game, index, profile): (_, GameIndex, _) = run::build_profiled(p)?;
    ensure!(profile.is_none() && !game.zero_sum && !p.payoff.pipeline().rake.is_free());
    let mut solver = Solver::<_, S>::new(game, run::schedule(&p.settings.solver.algorithm), Some(p.settings.solver.stop.max_iterations));
    solver.set_cfr_precision(p.settings.solver.cfr_precision);
    solver.set_par(ParConfig { chance_depth: p.settings.solver.parallel.chance_depth,
                               min_children: p.settings.solver.parallel.min_children });
    let iteration = ckpt.iteration;
    ensure!(ckpt.mode == CheckpointMode::WholeTree && ckpt.config_hash == prepare::compatibility_hash(&p.effective)?);
    solver.restore_stream(iteration, |storage| ckpt.read_storage(storage))?;
    let game = solver.game();
    let view = TreeView { tree: &game.tree, index: &index };
    let offset = p.payoff.ev_offset();
    let (ev, gain) = solver.evaluate();
    let display = [ev[OOP] + offset[OOP], ev[IP] + offset[IP]];
    let gains = [gain[OOP], gain[IP]];
    let nash = gain[OOP] + gain[IP];
    ensure!(iteration == full.meta.iterations && Some(nash / 2.0) <= p.target && p.target.is_some());
    for i in 0..2 {
        ensure!((display[i] - full.meta.ev[i]).abs() < 1e-9 && (gains[i] - full.meta.expl[i]).abs() < 1e-9,
                "restored root and full artifact metadata differ");
    }
    let entry = view.node_by_history(target.history).context("live river node missing")?;
    let parent = view.index.parents[entry as usize];
    ensure!(view.street(entry) == Street::River && game.tree.node(parent).kind == NodeKind::Chance);
    let path = hu_engine::path_from_root(&view.index.parents, entry);
    let mut inner = Vec::new();
    let mut leaves = Vec::new();
    subtree(view, entry, &mut inner, &mut leaves)?;
    let hero = target.hero;
    let opp = hero.opponent();
    let hero_mask = mask(target.cards);
    let h = view.hands().combos(hero).iter().position(|&c| mask(cards(c)) == hero_mask).context("hand absent from trunk support")?;
    let scale = p.config.scale.chips_per_bb() as f64;
    // The exact board comes from the already validated opening board and chance cards of the selected history.
    let mut board = p.config.board.clone();
    for deal in target.history.split('[').skip(1) {
        board.push(deal.split(']').next().context("invalid board token")?.parse::<Card>().map_err(|e| anyhow::anyhow!("{e:?}"))?);
    }
    ensure!(board.len() == 5 && mask(board.iter().copied()) & hero_mask == 0);
    let board_mask = mask(board.iter().copied());
    let foes = view.hands().combos(opp).iter().enumerate().filter_map(|(j, &c)|
        (mask(cards(c)) & (hero_mask | board_mask) == 0).then_some(j)).collect::<Vec<_>>();
    let util = payoffs(view, &game.evaluator, &leaves, hero, h, &foes, scale)?;
    let path_actions = path[..path.len()-1].iter().copied().filter(|&id| game.tree.node(id).kind == NodeKind::Action).collect::<Vec<_>>();
    let mut original = Policy::new();
    let mut reload = Policy::new();
    for &id in path_actions.iter().chain(&inner) {
        ensure!(full.view().history(id) == view.history(id) && full.view().actions(id) == view.actions(id));
        ensure!(full.game.tree.node(id).player == game.tree.node(id).player);
        add_policy(view, id, solver.average_strategy_at(id), &mut original)?;
        add_policy(view, id, full.stored_strategy(id)?.context("full policy missing")?, &mut reload)?;
    }
    for seat in Player::BOTH {
        ensure!(view.hands().combos(seat) == full.view().hands().combos(seat));
        ensure!(view.root_ranges()[seat] == full.view().root_ranges()[seat]);
    }
    let (live, chance) = path_reach(view, &path, &original)?;
    let (stored, _) = path_reach(view, &path, &reload)?;
    // This is the same stock streaming pass the artifact writer uses. Capture
    // both reaches and raw CFVs once, without changing the original storage.
    let spot = Mutex::new(None);
    solver.visit_expected_values(|id, reach, raw, _| {
        if id == entry {
            *spot.lock().unwrap() = Some((reach.map(|v| v.to_vec()), raw.map(|v| v.to_vec())));
        }
    });
    let (native_reach, native_raw) = spot.into_inner()?.context("stock stream did not visit selected node")?;
    let hero_denom_f64: f64 = foes.iter().map(|&j| f64::from(native_reach[opp][j])).sum();
    for s in Player::BOTH {
        ensure!(native_reach[s].iter().zip(&live[s]).all(|(&a, &b)| (f64::from(a)-b).abs() <= 2e-7));
        ensure!(view.hands().combos(s).iter().zip(&live[s]).all(|(&c, &r)| mask(cards(c)) & board_mask == 0 || r == 0.0));
    }
    let hand_value = |s: Player, i: usize| {
        let hmask = mask(cards(view.hands().combos(s)[i]));
        let facing = view.hands().combos(s.opponent()).iter().zip(&native_reach[s.opponent()])
            .filter(|&(c, _)| mask(cards(*c)) & hmask == 0).map(|(_, &w)| f64::from(w)).sum::<f64>() as f32;
        if native_reach[s][i] > 0.0 && facing > 0.0 { native_raw[s][i] / facing + offset[s] as f32 } else { 0.0 }
    };
    let peak = Player::BOTH.into_iter().flat_map(|s| (0..view.hands().len(s)).map(move |i| (s,i)))
        .map(|(s,i)| hand_value(s,i).abs()).fold(0.0f32, f32::max);
    let step = peak / 32767.0;
    ensure!(step > 0.0);
    let pre_quant = hand_value(hero,h);
    let inferred_packed = (pre_quant / step).round().clamp(-32767.0, 32767.0) * step;
    let concat = h + if hero == IP { view.hands().len(OOP) } else { 0 };
    let saved_val = full.stored_values(entry)?.context("full value missing")?[concat];
    let orig_score = score(view, entry, hero, h, &foes, &live, &original, &util, offset[hero], true)?;
    let reload_score = score(view, entry, hero, h, &foes, &stored, &reload, &util, offset[hero], true)?;
    let policy_only = score(view, entry, hero, h, &foes, &live, &reload, &util, offset[hero], false)?;
    let reach_only = score(view, entry, hero, h, &foes, &stored, &original, &util, offset[hero], false)?;
    let hrank = rank_of(board.iter().copied().chain(target.cards));
    let matchup = foes.iter().fold([0.0f64; 3], |mut a, &j| {
        use std::cmp::Ordering::*;
        let other = rank_of(board.iter().copied().chain(cards(view.hands().combos(opp)[j])));
        a[match hrank.cmp(&other) { Greater => 0, Equal => 1, Less => 2 }] += live[opp][j];
        a
    });
    let weighted_root_event = orig_score["joint_weight_for_hero"].as_f64().unwrap() * chance.iter().product::<f64>() / game.normalizer;
    let mut resolved = Vec::new();
    for budget in [100, 500, 2000, 8000] {
        let artifact = load_sol(missing_path, budget, None)?;
        ensure!(!artifact.is_stored(entry) && artifact.view().node_by_history(target.history) == Some(entry));
        ensure!(artifact.view().root_ranges() == full.view().root_ranges());
        for seat in Player::BOTH {
            ensure!(artifact.view().hands().combos(seat) == view.hands().combos(seat));
        }
        ensure!(artifact.meta.iterations == full.meta.iterations && artifact.meta.ev == full.meta.ev
                && artifact.meta.expl == full.meta.expl && artifact.meta.nash_conv == full.meta.nash_conv);
        for &id in &path_actions {
            ensure!(artifact.stored_strategy(id)?.context("ancestor missing")? == reload[&id]);
        }
        let mut river_meta = None;
        let (rs, val) = {
            let mut provider = SolProvider::new(&artifact, Box::new(|evt| {
                if let Diagnostic::RiverDone { iterations, nash_conv, .. } = evt {
                    river_meta = Some((iterations, nash_conv));
                }
            }));
            let mut rs = Policy::new();
            for &id in &inner { add_policy(view, id, provider.average_strategy(id)?, &mut rs)?; }
            (rs, provider.values(entry)?[concat])
        };
        let (iters, local_nash_conv) = river_meta.context("missing resolver diagnostics")?;
        ensure!(iters == budget);
        let value = score(view, entry, hero, h, &foes, &stored, &rs, &util, offset[hero], true)?;
        resolved.push(json!({"iterations": iters, "provider_hand_value_bb": val,
                             "resolver_root_nash_conv_bb": local_nash_conv, "same_policy_audit": value}));
    }
    Ok(json!({"history": target.history, "board": board.iter().map(ToString::to_string).collect::<Vec<_>>(),
        "hero_cards": target.cards.map(|c| c.to_string()), "node": entry, "terminal_count": leaves.len(),
        "action_node_count": inner.len(), "seat_support": [view.hands().len(OOP), view.hands().len(IP)],
        "chips_per_bb": scale, "pot_bb": f64::from(view.pot(entry)) / scale, "offset_bb": offset[hero],
        "root_restored": {"iterations": iteration, "ev_bb": display, "gain_bb": gains,
            "br_bb": [display[0]+gains[0], display[1]+gains[1]], "nash_conv_bb": nash,
            "half_nash_conv_pct_pot": 50.0*nash / (f64::from(p.config.pot.0)/scale)},
        "stock_f64_terminal_kernel_f32_tree": {"hero_own_reach": native_reach[hero][h], "compatible_opp_mass_direct": hero_denom_f64,
           "hero_raw_cfv_bb_times_weight": native_raw[hero][h], "conditional_ev_before_save_bb": pre_quant,
           "node_peak_abs_bb": peak, "value_quantization_step_bb": step, "inferred_quantized_ev_bb": inferred_packed},
        "stored_hand_value_bb": saved_val, "original_fixed": orig_score, "reloaded_fixed": reload_score,
        "change_river_policy_only": policy_only, "change_trunk_reach_only": reach_only,
        "policy_quantization_by_area": {"trunk_path": diff(&original,&reload,&path_actions), "river": diff(&original,&reload,&inner)},
        "original_compatible_opp_matchup_mass_win_tie_loss": matchup,
        "root_compatible_normalizer": game.normalizer, "path_chance_weights": chance,
        "root_weight_for_this_hero_at_selected_entry": weighted_root_event,
        "resolved": resolved}))
}

fn main() -> Result<()> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    let [config, checkpoint, full, no_rivers, history, seat, combo] = args.as_slice() else {
        bail!("CONFIG CHECKPOINT FULL MISSING HISTORY oop|ip COMBO");
    };
    let hero = match seat.as_str() { "oop" => OOP, "ip" => IP, _ => bail!("invalid seat") };
    ensure!(combo.is_ascii() && combo.len() == 4);
    let card = |s: &str| s.parse::<Card>().map_err(|e| anyhow::anyhow!("{e:?}"));
    let target = Target { history, hero, cards: [card(&combo[..2])?, card(&combo[2..])?] };
    let result = rayon::ThreadPoolBuilder::new().num_threads(2).build()?.install(|| -> Result<Value> {
        let p = prepare::prepare(&std::fs::read_to_string(config)?, Path::new(config))?;
        prepare::check_memory_limit(&p)?;
        ensure!(p.limit <= 2 << 30, "configure at most 2GiB stock memory limit");
        let cp = CheckpointReader::open(Path::new(checkpoint))?;
        let full = load_sol(Path::new(full), 0, None)?;
        let no_rivers = Path::new(no_rivers);
        match p.settings.solver.storage {
            input::Storage::F32 => audit::<F32Storage>(&p, cp, &full, no_rivers, target),
            input::Storage::I16 => audit::<I16Storage>(&p, cp, &full, no_rivers, target),
            input::Storage::I16F32Avg => audit::<MixedStorage>(&p, cp, &full, no_rivers, target),
        }
    })?;
    println!("{result}");
    Ok(())
}
