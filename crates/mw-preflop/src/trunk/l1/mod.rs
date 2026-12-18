//! Sampled public boards and bucket strategies for two-player flop leaves.
mod cards;
mod eval;
mod own;
mod pass;
#[cfg(any(test, feature = "research"))]
mod real;
mod refine;
mod solve;
mod spec;
mod state;
mod tree;

#[cfg(any(test, feature = "research"))]
pub use cards::FixedFlops;
pub use cards::{Board, BucketSource, Sampling};
pub(crate) use eval::evaluate_configured;
pub use eval::{ActionValues, Evaluation, SeatEvaluation, evaluate};
#[cfg(any(test, feature = "research"))]
pub use eval::{
    LeafDiagnostic, LeafStrategyDump, LeafStrategyNode, leaf_diagnostic,
    leaf_informed_best_response, leaf_strategy,
};
pub use own::{FlopFeatures, OWN_FLOP_GROUPS, leaf_weights, own_flop_groups};
pub use pass::{Layout, LayoutOverflow, LeafStrategy, Strategies};
#[cfg(any(test, feature = "research"))]
pub use real::{
    AverageRows, REAL_KINDS, RealEvaluation, RealOptions, RealResponse, RealSeat, RealValue,
    evaluate_real, fit_real_responses,
};
#[cfg(any(test, feature = "research"))]
pub use refine::Runout;
pub use refine::{
    FlopClass, FlopClusters, HandSplit, Relative, RelativeReach, canonical_flop, parse_streets,
};
pub use solve::{
    Checkpoint, Options, Progress, Solution, Timings, evaluation_boards, solve, solve_with_state,
};
pub(crate) use solve::{Observation, solve_observed};
#[cfg(any(test, feature = "research"))]
pub use solve::{solve_postflop_fixed, solve_postflop_fixed_with_state};
#[cfg(any(test, feature = "research"))]
pub use spec::leaf_of_line;
pub(crate) use spec::validate_product_dimensions;
pub use spec::{
    CardSpec, LeafCardSpec, LeafCards, LeafFlopGroups, LowSprLevels, RECOMMENDED_FLOP_GROUPS,
    parse_low_spr_levels,
};
#[cfg(any(test, feature = "research"))]
pub use state::FixedState;
pub use state::{State, peek_iteration, read_state};
pub use tree::{Node, Subtree};

#[cfg(test)]
mod tests;
