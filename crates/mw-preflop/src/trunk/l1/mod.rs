//! Sampled public boards and bucket strategies for two-player flop leaves.
mod cards;
mod eval;
mod own;
mod pass;
mod real;
mod refine;
mod solve;
mod spec;
mod state;
mod tree;

pub use cards::{Board, BucketSource, FixedFlops, Sampling};
pub use eval::{
    ActionValues, Evaluation, LeafDiagnostic, LeafStrategyDump, LeafStrategyNode, SeatEvaluation,
    evaluate, leaf_diagnostic, leaf_informed_best_response, leaf_strategy,
};
pub use own::{FlopFeatures, OWN_FLOP_GROUPS, leaf_weights, own_flop_groups};
pub use pass::{Layout, LeafStrategy, Strategies};
pub use real::{
    AverageRows, REAL_KINDS, RealEvaluation, RealOptions, RealResponse, RealSeat, RealValue,
    evaluate_real, fit_real_responses,
};
pub use refine::{
    FlopClass, FlopClusters, HandSplit, Relative, RelativeReach, Runout, canonical_flop,
    parse_streets,
};
pub use solve::{
    Checkpoint, Options, Progress, Solution, Timings, evaluation_boards, solve,
    solve_postflop_fixed, solve_postflop_fixed_with_state, solve_with_state,
};
pub(crate) use solve::{Observation, solve_observed};
pub use spec::{
    CardSpec, LeafCardSpec, LeafCards, LeafFlopGroups, LowSprLevels, RECOMMENDED_FLOP_GROUPS,
    leaf_of_line, parse_low_spr_levels,
};
pub use state::{FixedState, State, peek_iteration, read_state};
pub use tree::{Node, Subtree};

#[cfg(test)]
mod tests;
