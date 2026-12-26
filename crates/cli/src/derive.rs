//! Derive I/O and rendering; poker computation remains in product crates.
use anyhow::{Context, Result};
use mw_preflop::views::InputError;
use std::collections::BTreeMap;
use std::path::Path;

pub fn run(
    run: &Path,
    line: &str,
    board: &str,
    base: Option<&Path>,
    out: Option<&Path>,
) -> Result<()> {
    let solution = run.join(runfiles::RUN_SOLUTION_FILE);
    let derived = mw_preflop::derive::derive(&solution, line, board)
        .with_context(|| format!("deriving from {}", solution.display()))?;
    let manifest = runfiles::RunManifest::read(run).map_err(|e| {
        crate::nlh_v1::InvalidArtifact(format!("reading Preflop run manifest: {e}"))
    })?;
    let base_text = base
        .map(std::fs::read_to_string)
        .transpose()
        .context("reading derive base")?;
    let ranges: BTreeMap<_, _> = derived
        .seats
        .iter()
        .map(|seat| (seat.position.clone(), seat.range.clone()))
        .collect();
    let (document, mut warnings) = spot::derive::assemble(
        &derived.config_toml,
        base_text.as_deref().zip(base),
        line,
        board,
        &ranges,
        spot::DerivedFrom {
            run_id: Some(manifest.run_id),
            solution_hash: Some(derived.solution_hash.to_hex().to_string()),
            line: Some(line.into()),
            board: Some(board.into()),
        },
    )?;
    let prepared = hu_postflop::prepare::prepare_document(document)
        .context("validating derived Postflop input")
        .map_err(|error| {
            if error.chain().any(|cause| {
                cause.is::<spot::SpotError>()
                    || cause.is::<hu_postflop::profile::ProfileResolveError>()
                    || cause.is::<hu_postflop::input::MemoryLimitError>()
            }) {
                error
            } else {
                InputError(error).into()
            }
        })?;
    warnings.extend(hu_postflop::prepare::warnings(&prepared));
    if manifest.state != runfiles::RunState::Completed {
        warnings.push(format!(
            "Preflop run state is {}, not completed; using saved solution",
            manifest.state.as_str()
        ));
    }
    for seat in &derived.seats {
        if !seat.unvisited_classes.is_empty() {
            warnings.push(format!(
                "{}: unvisited classes dropped ({}): {}",
                seat.position,
                seat.unvisited_classes.len(),
                seat.unvisited_classes.join(", ")
            ));
        }
    }
    // All preparation must succeed before opening the requested output.
    if let Some(path) = out {
        std::fs::write(path, prepared.normalized())
            .with_context(|| format!("writing {}", path.display()))?;
    } else {
        use std::io::Write;
        std::io::stdout()
            .lock()
            .write_all(prepared.normalized().as_bytes())?;
    }
    for warning in warnings {
        eprintln!("warning: {warning}");
    }
    for seat in &derived.seats {
        eprintln!(
            "derive {}: {} combos with positive weight, {} unvisited classes",
            seat.position,
            seat.weights.iter().filter(|&&w| w > 0.0).count(),
            seat.unvisited_classes.len()
        );
    }
    Ok(())
}
