//! Full-width best response in the hero-conditioned L0 model.
//!
//! The tree, class profile, model and evaluation are independent values. Core
//! evaluation performs no I/O. Fold conditioning and disjoint deals depend on
//! EvaluationOptions; sampled showdowns retain their sampling uncertainty.

pub(crate) mod eval;
pub(crate) mod fold_cards;
pub(crate) mod joint;
pub(crate) mod leaves;
pub(crate) mod ordered;
mod profile;
#[cfg(any(test, feature = "research"))]
pub(crate) mod real;
pub(crate) mod solve;
pub mod three;
mod tree;
pub mod values;

pub use eval::{
    Evaluation, EvaluationOptions, LocalGain, Model, Reach, SeatEvaluation, Tables,
    best_response_values, evaluate, profile_values, reaches,
};
pub use profile::{ClassProfileDocument, Profile, ProfileNode};
#[cfg(any(test, feature = "research"))]
pub use real::{
    Estimate, FOLLOW, FittedResponses, FittedSeat, GatedResponse, GatedSeat, RealEvaluation,
    RealOptions, RealSeat, ResponseEstimate, evaluate_real, fit_real_responses,
};
pub use solve::{
    Checkpoint, CheckpointSeat, Progress, Solution, SolveOptions, SolveTimings, solve,
};
pub use tree::{DecisionExport, Node, Terminal, Tree, TreeExport};
pub use values::{FlopProvider, FlopValues, SolveValueOptions};

pub fn game_from_config(raw: &str, path: &std::path::Path) -> anyhow::Result<crate::HoldemGame> {
    let p = crate::prepare::prepare(raw, path)?;
    let game = crate::HoldemGame::new(&p.lowered.game, &p.lowered.utility, &p.lowered.rake)?;
    Ok(game)
}

#[cfg(test)]
mod tests;
