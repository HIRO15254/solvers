//! L0 hand-class tables of the trunk method.
//!
//! Opponents are independently conditioned on the hero's cards. T3 deliberately
//! permits opponent–opponent overlap, and excludes the union from the board.

pub mod classes;
pub mod l0;
pub mod tables;

pub mod l1;

mod scratch;

/// Product training showdown sample budgets for four or more active players.
pub(crate) const K4_SAMPLES: usize = 256;
pub(crate) const K4_MIN_SAMPLES: usize = 16;
