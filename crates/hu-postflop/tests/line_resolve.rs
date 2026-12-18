//! `profile.freeze_upstream.line` (NL8): re-solving the line below a complete
//! single-action lock, stopping on that line's own exploitability.
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

use hu_postflop::index::TreeView;
use hu_postflop::subtree::LineReport;
use hu_postflop::{artifact, checkpoint, prepare, run, views};
use nlh::{Card, PerPlayer, Player};

const RIVER: &str = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 21
[spot]
line = "BTN c, BB x / BB x, BTN x / BB x, BTN x"
board = "2s 7s Ks 4h 3d"
[ranges]
BB = "AA,AK,QQ,JJ,T9s,65s"
BTN = "KQ,KJ,TT,99,A5s,QJs"
[tree]
script = "river { replace bet [50%] } river when aggressions >= 1 { remove raise }"
[solver]
storage = "f32"
[run]
memory = "1GiB"
threads = 1
"#;

const TURN: &str = r#"
schema = "solvers.nlh/v1"
[table]
players = 2
stack = 21
[spot]
line = "BTN c, BB x / BB x, BTN x"
board = "2s 7s Ks 4h"
[ranges]
BB = "AA,AK,QQ,JJ,T9s,65s"
BTN = "KQ,KJ,TT,99,A5s,QJs"
[tree]
script = "turn { replace bet [50%] } river { replace bet [50%] } turn when aggressions >= 1 { remove raise } river when aggressions >= 1 { remove raise }"
[solver]
storage = "f32"
[output]
solution_streets = "full"
[run]
memory = "1GiB"
threads = 1
"#;

fn with_stop(config: &str, stop: &str) -> String {
    format!("{config}\n[solver.stop]\n{stop}\n")
}

fn frozen(config: &str, base: &Path, line: bool, stop: &str, entries: &str) -> String {
    let path = base.to_string_lossy().replace('\\', "/");
    let line = if line { ", line = true" } else { "" };
    format!(
        "{}\n[profile]\nfreeze_upstream = {{ solution = '{path}'{line} }}\n{entries}\n",
        with_stop(config, stop)
    )
}

fn request<'a>(
    p: &'a prepare::Prepared,
    cancel: &'a AtomicBool,
    ckpt: &'a Path,
    sol: &'a Path,
    state: Option<checkpoint::CheckpointReader>,
) -> run::RunRequest<'a> {
    run::RunRequest {
        prepared: p,
        checkpoint: ckpt,
        solution: sol,
        state,
        evaluation_history: vec![],
        elapsed_before: Duration::ZERO,
        cancel,
    }
}

struct Solved {
    summary: run::RunSummary,
    /// Every LineProgress observation, in order.
    lines: Vec<(u64, Vec<LineReport>)>,
    /// Iterations of the whole-tree progress rows.
    progress: Vec<u64>,
    reason: Option<&'static str>,
}

fn solve(p: &prepare::Prepared, dir: &Path, name: &str) -> Solved {
    let cancel = AtomicBool::new(false);
    let mut lines = Vec::new();
    let mut progress = Vec::new();
    let mut reason = None;
    let summary = run::run(
        request(
            p,
            &cancel,
            &dir.join(format!("{name}.ckpt")),
            &dir.join(format!("{name}.sol")),
            None,
        ),
        &mut |event| {
            match event {
                run::Observation::LineProgress {
                    iteration,
                    lines: values,
                } => lines.push((iteration, values)),
                run::Observation::Progress(row) => progress.push(row.iteration),
                run::Observation::Stop { reason: why } => reason = Some(why),
                _ => {}
            }
            Ok(())
        },
        &mut |_| {},
    )
    .unwrap();
    Solved {
        summary,
        lines,
        progress,
        reason,
    }
}

/// Solve `config` as the base solution and return its path.
fn base(config: &str, dir: &Path, iterations: u64) -> std::path::PathBuf {
    let p = prepare::prepare(
        &with_stop(
            config,
            &format!("max_iterations = {iterations}\ncheck_every = {iterations}"),
        ),
        &dir.join("spot.toml"),
    )
    .unwrap();
    solve(&p, dir, "base");
    dir.join("base.sol")
}

/// Total weight of the hand pairs that share no card with each other or `dead`.
fn pair_mass(view: TreeView<'_>, dead: &[Card], w: PerPlayer<&[f32]>) -> f64 {
    let cards = |p: Player| -> Vec<(Card, Card)> {
        view.hands()
            .combos(p)
            .iter()
            .map(|&combo| nlh::combo_cards(combo as usize))
            .collect()
    };
    let (oop, ip) = (cards(Player::P0), cards(Player::P1));
    let mut total = 0.0;
    for (i, a) in oop.iter().enumerate() {
        for (j, b) in ip.iter().enumerate() {
            let all = [a.0, a.1, b.0, b.1];
            let clash = a.0 == b.0
                || a.0 == b.1
                || a.1 == b.0
                || a.1 == b.1
                || all.iter().any(|card| dead.contains(card));
            if !clash {
                total += f64::from(w[Player::P0][i]) * f64::from(w[Player::P1][j]);
            }
        }
    }
    total
}

/// `reach` times the stored probability of `action` at `history`, per hand of the node's actor.
fn through(sol: &artifact::LoadedSol, history: &str, action: &str, reach: &[f32]) -> Vec<f32> {
    let view = sol.view();
    let node = view.node_by_history(history).unwrap();
    let a = view.resolve_action(node, action).unwrap();
    let strategy = sol.stored_strategy(node).unwrap().unwrap();
    let hands = reach.len();
    (0..hands)
        .map(|h| reach[h] * strategy[a * hands + h])
        .collect()
}

fn strategy_at(sol: &artifact::LoadedSol, history: &str) -> Vec<f32> {
    let node = sol.view().node_by_history(history).unwrap();
    sol.stored_strategy(node).unwrap().unwrap()
}

#[test]
fn root_line_solves_only_the_subtree_below_the_locked_action() {
    let dir = tempfile::tempdir().unwrap();
    let base_path = base(RIVER, dir.path(), 200);
    let stop = "max_iterations = 60\ncheck_every = 20";
    let lock = "[[profile.lock]]\nnode = 'root'\nstrategy = { check = 1.0 }";
    let path = dir.path().join("spot.toml");

    let p = prepare::prepare(&frozen(RIVER, &base_path, true, stop, lock), &path).unwrap();
    assert!(p.effective.contains("line = true"));
    let line = solve(&p, dir.path(), "line");
    let scope = line.summary.solve_scope.as_ref().unwrap();
    assert_eq!(
        (scope.scope, scope.subtree_roots, scope.fallback_reason),
        ("subtree", 1, None)
    );
    assert_eq!(line.summary.iterations, 60);
    assert_eq!(line.progress, [20, 40, 60]);
    assert_eq!(line.lines.len(), 3);
    let [report] = line.summary.lines.as_slice() else {
        panic!("one line expected");
    };
    assert_eq!(
        (
            report.parent.as_str(),
            report.action.as_str(),
            report.node.as_str()
        ),
        ("", "check", "x")
    );
    assert_eq!(report.pot_bb, 2.0);
    assert_eq!(report.target, None);
    // Every deal reaches the line of a root lock, so its exploitability is the
    // whole tree's, which the summary evaluates independently.
    assert!((report.reach - 1.0).abs() < 1e-6, "{}", report.reach);
    assert!(
        (report.exploitability - line.summary.nash_conv / 2.0).abs() < 1e-6,
        "{} vs {}",
        report.exploitability,
        line.summary.nash_conv / 2.0
    );

    // The same lock without `line` keeps today's behavior: a whole-tree solve.
    let q = prepare::prepare(&frozen(RIVER, &base_path, false, stop, lock), &path).unwrap();
    assert!(!q.effective.contains("line = true"));
    let whole = solve(&q, dir.path(), "whole");
    let scope = whole.summary.solve_scope.as_ref().unwrap();
    assert_eq!(
        (scope.scope, scope.fallback_reason),
        ("whole-tree", Some("root-target"))
    );
    assert!(whole.summary.lines.is_empty() && whole.lines.is_empty());

    let base_sol = artifact::load_sol(&base_path, 0, None).unwrap();
    let line_sol = artifact::load_sol(&dir.path().join("line.sol"), 0, None).unwrap();
    let whole_sol = artifact::load_sol(&dir.path().join("whole.sol"), 0, None).unwrap();
    // Below the locked action both solves run the same CFR.
    for history in ["x", "xr1"] {
        let (a, b) = (
            strategy_at(&line_sol, history),
            strategy_at(&whole_sol, history),
        );
        assert_eq!(a, b, "{history}");
    }
    // The locked node shows the lock; the unreached sibling keeps the base strategy.
    let root = strategy_at(&line_sol, "");
    let hands = root.len() / 2;
    assert!(root[..hands].iter().all(|&v| v == 1.0) && root[hands..].iter().all(|&v| v == 0.0));
    assert_eq!(strategy_at(&line_sol, "r1"), strategy_at(&base_sol, "r1"));

    // The saved solution carries the condition.
    let label = |sol: &artifact::LoadedSol| {
        views::conditional_lines(
            &sol.profile_toml
                .as_ref()
                .unwrap()
                .parse::<toml::Value>()
                .unwrap(),
            sol.profile.as_ref().unwrap(),
        )
    };
    assert_eq!(
        label(&line_sol),
        Some(vec![views::ConditionalLine {
            parent: String::new(),
            action: Some("check".into()),
        }])
    );
    assert_eq!(label(&whole_sol), None);
}

#[test]
fn line_stop_is_measured_against_the_pot_at_the_line_node() {
    let dir = tempfile::tempdir().unwrap();
    let base_path = base(TURN, dir.path(), 100);
    let path = dir.path().join("spot.toml");
    let lock = "[[profile.lock]]\nnode = 'x'\nstrategy = { 'bet 1' = 1.0 }";
    let stop = "target = '0.1%pot'\nmax_iterations = 5000\ncheck_every = 5";

    let p = prepare::prepare(&frozen(TURN, &base_path, true, stop, lock), &path).unwrap();
    let root_target = p.target.unwrap();
    assert!((root_target - 0.001 * 2.0).abs() < 1e-12);
    let line = solve(&p, dir.path(), "line");
    assert_eq!(line.reason, Some("target-reached"));
    let [report] = line.summary.lines.as_slice() else {
        panic!("one line expected");
    };
    assert_eq!(
        (
            report.parent.as_str(),
            report.action.as_str(),
            report.node.as_str()
        ),
        ("x", "bet 1", "xr1")
    );
    // 0.1% of the 3 BB pot at the line node, not of the 2 BB pot at the root.
    assert_eq!(report.pot_bb, 3.0);
    let target = report.target.unwrap();
    assert!((target - 0.001 * 3.0).abs() < 1e-12, "{target}");
    assert!(report.exploitability <= target);

    // It stops at the first evaluation where the line meets its own threshold.
    let (last, earlier) = line.lines.split_last().unwrap();
    assert_eq!(last.0, line.summary.iterations);
    assert!((last.1[0].exploitability - report.exploitability).abs() < 1e-9);
    assert!(earlier.len() >= 2, "the stop must take several evaluations");
    for (iteration, values) in earlier {
        assert!(
            values[0].exploitability > target,
            "iteration {iteration} already met the threshold"
        );
    }
    assert_eq!(
        line.progress,
        line.lines
            .iter()
            .map(|(iteration, _)| *iteration)
            .collect::<Vec<_>>()
    );

    // The line's deal share is the chance that the base solution reaches the
    // locked node: OOP checks at the root, by explicit pair enumeration.
    let base_sol = artifact::load_sol(&base_path, 0, None).unwrap();
    let view = base_sol.view();
    let ranges = view.root_ranges();
    let oop = through(&base_sol, "", "check", &ranges[Player::P0]);
    let expected = pair_mass(view, &[], PerPlayer::new(&oop, &ranges[Player::P1]))
        / pair_mass(
            view,
            &[],
            PerPlayer::new(&ranges[Player::P0], &ranges[Player::P1]),
        );
    assert!(expected > 0.01 && expected < 0.99, "{expected}");
    assert!(
        (report.reach / expected - 1.0).abs() < 1e-4,
        "{} vs {expected}",
        report.reach
    );

    // Without `line` the same lock stops on the whole tree against the root
    // pot, as before, and reports no line.
    let q = prepare::prepare(&frozen(TURN, &base_path, false, stop, lock), &path).unwrap();
    let whole = solve(&q, dir.path(), "whole");
    assert!(whole.summary.lines.is_empty() && whole.lines.is_empty());
    assert_eq!(whole.reason, Some("target-reached"));
    assert!(whole.summary.nash_conv / 2.0 <= root_target);

    // `bb` targets are absolute and are not scaled by the pot.
    let stop = "target = '0.001bb'\nmax_iterations = 5000\ncheck_every = 5";
    let p = prepare::prepare(&frozen(TURN, &base_path, true, stop, lock), &path).unwrap();
    let absolute = solve(&p, dir.path(), "absolute");
    assert_eq!(absolute.summary.lines[0].target, Some(0.001));
    assert!(absolute.summary.lines[0].exploitability <= 0.001);
}

#[test]
fn line_behind_a_chance_node() {
    let dir = tempfile::tempdir().unwrap();
    let base_path = base(TURN, dir.path(), 100);
    let path = dir.path().join("spot.toml");
    let lock = "[[profile.lock]]\nnode = 'xx[5c]'\nstrategy = { 'bet 1' = 1.0 }";
    let stop = "target = '0.05%pot'\nmax_iterations = 3000\ncheck_every = 10";
    let p = prepare::prepare(&frozen(TURN, &base_path, true, stop, lock), &path).unwrap();
    let line = solve(&p, dir.path(), "line");
    assert_eq!(line.reason, Some("target-reached"));
    let scope = line.summary.solve_scope.as_ref().unwrap();
    assert_eq!((scope.scope, scope.subtree_roots), ("subtree", 1));
    let [report] = line.summary.lines.as_slice() else {
        panic!("one line expected");
    };
    assert_eq!(
        (
            report.parent.as_str(),
            report.action.as_str(),
            report.node.as_str()
        ),
        ("xx[5c]", "bet 1", "xx[5c]r1")
    );
    assert_eq!(report.pot_bb, 3.0);
    assert!(report.exploitability <= report.target.unwrap());

    // A wildcard lock is one line per river card, all in one solve; it stops
    // when every line has met its threshold.
    let lock = "[[profile.lock]]
node = 'xx[?]'
strategy = { 'bet 1' = 1.0 }";
    let p = prepare::prepare(&frozen(TURN, &base_path, true, stop, lock), &path).unwrap();
    let all = solve(&p, dir.path(), "all");
    assert_eq!(all.reason, Some("target-reached"));
    assert!(all.summary.lines.len() > 10);
    assert_eq!(
        all.summary.solve_scope.as_ref().unwrap().subtree_roots,
        all.summary.lines.len()
    );
    for line in &all.summary.lines {
        assert!(line.exploitability <= line.target.unwrap(), "{}", line.node);
    }
    let (_, earlier) = all.lines.split_last().unwrap();
    for (iteration, values) in earlier {
        assert!(
            values
                .iter()
                .any(|line| line.exploitability > line.target.unwrap()),
            "iteration {iteration} already met every threshold"
        );
    }

    // Deal share: both seats check the turn, and the river is the 5c, one of
    // the 44 cards left for a pair of hands that holds none of them.
    let base_sol = artifact::load_sol(&base_path, 0, None).unwrap();
    let view = base_sol.view();
    let ranges = view.root_ranges();
    let oop = through(&base_sol, "", "check", &ranges[Player::P0]);
    let ip = through(&base_sol, "x", "check", &ranges[Player::P1]);
    let river: Card = "5c".parse().unwrap();
    let expected = pair_mass(view, &[river], PerPlayer::new(&oop, &ip))
        / 44.0
        / pair_mass(
            view,
            &[],
            PerPlayer::new(&ranges[Player::P0], &ranges[Player::P1]),
        );
    assert!(expected > 0.0);
    assert!(
        (report.reach / expected - 1.0).abs() < 1e-4,
        "{} vs {expected}",
        report.reach
    );
}

#[test]
fn line_requires_complete_single_action_locks_of_separate_lines() {
    let dir = tempfile::tempdir().unwrap();
    let base_path = base(RIVER, dir.path(), 50);
    let path = dir.path().join("spot.toml");
    let stop = "max_iterations = 20\ncheck_every = 20";
    let error = |entries: &str| {
        let p = prepare::prepare(&frozen(RIVER, &base_path, true, stop, entries), &path).unwrap();
        run::validate_profile(&p)
            .expect_err("the profile must be rejected")
            .to_string()
    };
    let single = "requires one lock at";
    for (entries, expected) in [
        ("", "requires a lock"),
        (
            "[[profile.lock]]\nnode = 'x'\nhands = 'KQ'\nstrategy = { 'bet 1' = 1.0 }",
            single,
        ),
        (
            "[[profile.lock]]\nnode = 'x'\nstrategy = { check = 0.5, 'bet 1' = 0.5 }",
            single,
        ),
        (
            "[[profile.lock]]\nnode = 'x'\nstrategy = { check = 0.0, 'bet 1' = 1.0 }\nconfidence = 0.5",
            single,
        ),
        (
            "[[profile.lock]]\nnode = 'x'\nstrategy = { 'bet 1' = 1.0 }\n[[profile.incentive]]\nnode = 'x'\naction = 'check'\nbb = 0.1",
            single,
        ),
        (
            "[[profile.lock]]\nnode = 'x'\nstrategy = { check = 1.0 }",
            "lead to an action node",
        ),
        (
            "[[profile.lock]]\nnode = 'root'\nstrategy = { check = 1.0 }\n[[profile.lock]]\nnode = 'x'\nstrategy = { 'bet 1' = 1.0 }",
            "lies below another entry",
        ),
    ] {
        let message = error(entries);
        assert!(
            message.starts_with("NLH003: profile: freeze_upstream.line")
                && message.contains(expected),
            "{entries:?}: {message}"
        );
    }
    // Two locks of separate lines are one solve with two entry roots.
    let entries = "[[profile.lock]]\nnode = 'r1'\nstrategy = { call = 1.0 }";
    assert!(error(entries).contains("lead to an action node"));
}

#[test]
fn line_run_cannot_be_resumed() {
    let dir = tempfile::tempdir().unwrap();
    let base_path = base(RIVER, dir.path(), 50);
    let path = dir.path().join("spot.toml");
    let lock = "[[profile.lock]]\nnode = 'root'\nstrategy = { check = 1.0 }";
    let stop = "max_iterations = 40\ncheck_every = 20";
    let p = prepare::prepare(&frozen(RIVER, &base_path, true, stop, lock), &path).unwrap();
    let cancel = AtomicBool::new(false);
    let ckpt = dir.path().join("line.ckpt");
    let sol = dir.path().join("line.sol");
    let partial = run::run(
        request(&p, &cancel, &ckpt, &sol, None),
        &mut |event| {
            if let run::Observation::Progress(_) = event {
                cancel.store(true, Ordering::SeqCst);
            }
            Ok(())
        },
        &mut |_| {},
    )
    .unwrap();
    assert_eq!(partial.stop_reason, Some(spot::stop::StopReason::Cancelled));
    assert_eq!(partial.lines.len(), 1);
    cancel.store(false, Ordering::SeqCst);
    let state = checkpoint::CheckpointReader::open(&ckpt).unwrap();
    let error = run::run(
        request(&p, &cancel, &ckpt, &sol, Some(state)),
        &mut |_| Ok(()),
        &mut |_| {},
    )
    .err()
    .expect("a line run must refuse to resume");
    assert!(error.to_string().contains("cannot be resumed"), "{error}");
}

#[test]
fn line_is_rejected_by_live_queries() {
    let dir = tempfile::tempdir().unwrap();
    let base_path = base(RIVER, dir.path(), 50);
    let lock = "[[profile.lock]]\nnode = 'root'\nstrategy = { check = 1.0 }";
    let stop = "max_iterations = 20\ncheck_every = 20";
    let p = prepare::prepare(
        &frozen(RIVER, &base_path, true, stop, lock),
        &dir.path().join("spot.toml"),
    )
    .unwrap();
    let cancel = AtomicBool::new(false);
    let error = hu_postflop::queries::with_live(&p, None, None, &cancel, |_| Ok(()))
        .expect_err("a live query must reject a line profile");
    assert!(
        error.to_string().contains("not supported by live queries"),
        "{error}"
    );
}
