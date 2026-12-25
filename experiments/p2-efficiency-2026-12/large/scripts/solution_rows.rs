//! Copy into the scratch solver's mw-preflop/examples and build as solution_rows.
use anyhow::{Result, ensure};
use mw_preflop::mwsol::MwSolReader;
use serde_json::json;
use std::io::{BufWriter, Write};
use std::path::PathBuf;

fn main() -> Result<()> {
    let path = PathBuf::from(std::env::args_os().nth(1).expect("solution.mwsol"));
    let mut reader = MwSolReader::open(&path)?;
    let mut out = BufWriter::new(std::io::stdout().lock());
    let m = reader.metadata();
    let fingerprint: String = m
        .config_fingerprint
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let count = m.public_states.iter().filter(|s| s.actor.is_some()).count();
    ensure!(count * 169 == reader.strategy_count());
    ensure!(m.trunk.action_ev, "the solution has no action values");
    writeln!(
        out,
        "{}",
        json!({"hash":fingerprint,"bb":m.bb_chips,"count":count,
        "iterations":m.trunk.iterations,"first":m.trunk.pass1_iterations,
        "boards":m.trunk.evaluation_boards,"stop":m.stop_status})
    )?;
    let mut start = 0;
    while start < reader.strategy_count() {
        let page = reader.read_strategy_page(start, 169 * 24)?;
        ensure!(!page.strategies.is_empty() && page.strategies.len().is_multiple_of(169));
        let m = reader.metadata();
        for rows in page.strategies.chunks_exact(169) {
            let first = &rows[0];
            let key = &first.key;
            let mut history = key.history;
            let state = &m.public_states[m
                .public_states
                .binary_search_by_key(&history, |s| s.history)
                .unwrap()];
            ensure!(state.actor == Some(key.actor) && key.street == 0);
            let mut path = Vec::new();
            while let Ok(i) = m.histories.binary_search_by_key(&history, |h| h.key) {
                let edge = &m.histories[i];
                path.push(edge.action.as_str());
                history = edge.parent;
            }
            path.reverse();
            for (class, row) in rows.iter().enumerate() {
                ensure!(row.key.history == key.history && row.key.actor == key.actor);
                ensure!(row.key.bucket_path[0] as usize == class && row.actions == first.actions);
                ensure!(row.probabilities.len() == row.actions.len());
                ensure!(row.action_ev.is_empty() || row.action_ev.len() == row.actions.len());
            }
            let p: Vec<_> = rows.iter().map(|s| &s.probabilities).collect();
            let ev: Vec<_> = rows.iter().map(|s| &s.action_ev).collect();
            serde_json::to_writer(
                &mut out,
                &(&path, key.actor, &first.actions, state.pot_chips, p, ev),
            )?;
            writeln!(out)?;
        }
        start += page.strategies.len();
    }
    out.flush()?;
    Ok(())
}
