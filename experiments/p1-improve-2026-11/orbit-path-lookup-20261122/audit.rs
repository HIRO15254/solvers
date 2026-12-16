//! Separate full-tree oracle and a zero-iteration replay of the queried rows.
use super::*;

pub(super) fn run(member: &Path, artifact: &Path) -> Result<Value> {
    let (lookup, source_raw, member_raw) = PackedQuery::open(member, artifact)?;
    let pa = prepare::prepare(&source_raw, Path::new("embedded.toml"))?;
    let pb = prepare::prepare(&member_raw, member)?;
    let (_, root) = input_witness(&pa.document, &pb.document)?;
    let mut quotient = Side::build(&pa, pa.config.iso_merging)?;
    let mut source = Side::build(&pa, false)?;
    let mut literal = Side::build(&pb, false)?;
    let slots = literal.tree().storage_len;
    ensure!(slots <= 10_000_000, "exhaustive audit requires a bounded small fixture, got {slots} strategy slots");
    for s in [&mut quotient, &mut source, &mut literal] { s.visit(s.root, 0)?; }

    // This path does not call direct lookup. Rebuild and verify the entire
    // indexed source, lift to a full stock physical source and transfer between
    // independently built unmerged trees. Compare terminal payoffs too.
    let raw_pack = decode(&lookup.sol, &quotient)?;
    let lift = Walk::run(&quotient, &source, ID, false)?;
    let expanded = lift.copy(&raw_pack);
    let mut source_routes = vec![None; source.tree().nodes.len()];
    for &d in &lift.decisions { source_routes[d.target as usize] = Some(d); }
    let lift_stats = lift.stats();
    drop(lift);
    let physical = Walk::run(&source, &literal, root, true)?;
    let reference_profile = physical.copy(&expanded);
    let mut routes = vec![None; literal.tree().nodes.len()];
    for d in &physical.decisions {
        let source = source_routes[d.source as usize].context("missing physical source route")?;
        routes[d.target as usize] = Some((source.source, compose(d.perm, source.perm), d.board));
    }
    let physical_stats = physical.stats();
    drop(physical);
    let idx = index(&literal, &pb);
    let mut reference = stock(literal, &pb);
    inject(&mut reference, &reference_profile)?;
    let reference_score = score(&reference, &pb);

    // Only now use the new route and fetch each live column. Populate a
    // second, fresh unlocked solver from the *returned probabilities*, not
    // from the oracle or raw packed policy. Blocked columns stay zero.
    let t = &reference.game().tree;
    let view = hu_postflop::index::TreeView { tree: t, index: &idx };
    let mut queried_profile = vec![0.; t.storage_len];
    let mut decisions = [0usize; 3];
    let mut rows = [0usize; 3];
    let mut values = [0usize; 3];
    let mut changed_gauge_nodes = 0;
    let mut distinct_gauges = HashSet::new();
    for (id, route) in routes.into_iter().enumerate() {
        let Some((source_id, path_perm, board)) = route else { continue; };
        let id = id as NodeId;
        let info = t.node(id);
        let seat = info.player;
        let history = view.history(id);
        let d = lookup.decision(&history)?;
        let stored = lookup.sol.view();
        ensure!(d.id == source_id && d.member == board && d.perm == path_perm
            && d.literal_history == history && stored.actions(d.id) == view.actions(id)
            && stored.street(d.id) == view.street(id) && stored.pot(d.id) == view.pot(id),
            "literal decision provenance differs at {history}");
        let chance_count = board.len - lookup.member.len;
        decisions[chance_count] += 1;
        changed_gauge_nodes += usize::from(d.perm != root);
        distinct_gauges.insert(d.perm);
        let block = lookup.block(d.id)?;
        let shape = t.storage_ref(info);
        let stock_probs = reference.average_strategy_at(id);
        for (j, &hand) in view.hands().combos(seat).iter().enumerate() {
            let cards = holes(hand);
            if cards.iter().any(|&c| mask(c) & board.mask() != 0) { continue; }
            let (_, _, local) = lookup.private(&d, cards, Some(seat.index()))?;
            for (a, p) in block.row(local).enumerate() {
                let slot = a * shape.num_hands as usize + j;
                ensure!(p.to_bits() == stock_probs[slot].to_bits(),
                    "physical probability mismatch at {history}, combo {hand}, action {a}");
                queried_profile[shape.offset + slot] = p;
                values[chance_count] += 1;
            }
            rows[chance_count] += 1;
        }
    }
    ensure!(rows[1] > 0 && rows[2] > 0, "expected live turns and rivers");
    ensure!(pa.config.iso_merging == (changed_gauge_nodes > 0), "fixture did not exercise its intended gauge domain");
    drop(reference);
    let queried_score = solve_frozen(Side::build(&pb, false)?, &pb, &queried_profile)?;
    let mut drift = 0.0f64;
    for key in ["ev_bb", "br_bb", "gain_bb", "fused_ev_bb", "fused_gain_bb"] {
        for seat in 0..2 {
            let a = reference_score[key][seat].as_f64().context("invalid reference score")?;
            let b = queried_score[key][seat].as_f64().context("invalid replay score")?;
            drift = drift.max((a-b).abs());
        }
    }
    ensure!(reference_score["iterations"] == 0 && queried_score["iterations"] == 0 && drift <= 2e-6,
        "zero-iteration queried policy replay disagrees with the independent stock oracle: {drift} BB");
    let mut gauges: Vec<_> = distinct_gauges.into_iter().collect();
    gauges.sort_unstable();
    Ok(json!({"source_board":quotient.root.strings(),"member_board":lookup.member.strings(),
        "source_to_member_root_cdhs":root,"source_iterations":lookup.sol.meta.iterations,"stock_iso":pa.config.iso_merging,
        "source_quotient_to_physical":lift_stats,"physical_source_to_member":physical_stats,
        "literal_decisions_by_deal_count":decisions,"live_rows_by_deal_count":rows,"probabilities_bit_exact_by_deal_count":values,
        "changed_gauge_decisions":changed_gauge_nodes,"distinct_path_gauges_cdhs":gauges,
        "independent_physical_stock_score":reference_score,"queried_rows_stock_score":queried_score,
        "max_ev_br_or_gain_abs_delta_bb":drift}))
}
