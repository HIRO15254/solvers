//! Product trunk progress and the solution schema identifier.
use serde::{Deserialize, Serialize};

pub const MULTIWAY_SCHEMA_VERSION: u16 = 3;

/// Progress for the trunk method. NashConv is the sum of the seat gains;
/// held and auxiliary values are separate diagnostics, not exploitability.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrunkMetricsRow {
    pub schema_version: u16,
    pub phase: crate::checkpoint::TrunkCheckpointPhase,
    pub iteration: u64,
    pub phase_iteration: u64,
    pub elapsed_secs: f64,
    pub nash_conv: f64,
    pub held_nash_conv: f64,
    pub auxiliary_nash_conv: f64,
    pub auxiliary_held_nash_conv: f64,
    pub seats: Vec<crate::trunk::l1::SeatEvaluation>,
}

impl TrunkMetricsRow {
    pub fn from_evaluation(
        phase: crate::checkpoint::TrunkCheckpointPhase,
        iteration: u64,
        phase_iteration: u64,
        elapsed_secs: f64,
        evaluation: &crate::trunk::l1::Evaluation,
    ) -> Self {
        Self {
            schema_version: 1,
            phase,
            iteration,
            phase_iteration,
            elapsed_secs,
            nash_conv: evaluation.nash_conv,
            held_nash_conv: evaluation.held_nash_conv,
            auxiliary_nash_conv: evaluation.auxiliary_nash_conv,
            auxiliary_held_nash_conv: evaluation.auxiliary_held_nash_conv,
            seats: evaluation.seats.clone(),
        }
    }
}
