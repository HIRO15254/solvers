//! Card, chip, range, table betting and settlement rules shared by the NLH products.
//!
//! This crate has no dependency on the engine or any game variant. Card
//! encoding follows `index = 4 * rank + suit` with rank `0 = Two .. 12 = Ace`
//! and suit `0 = clubs, 1 = diamonds, 2 = hearts, 3 = spades`, which is the
//! same encoding as the `aya_poker` evaluator we wrap.

mod board;
mod card;
mod eval;
mod range;
mod rounding;
mod scale;
mod set;
mod sizing;
mod types;

pub mod category;
pub mod decimal;
pub mod iso;
pub mod selector;

/// Tree-script front end: `.tree` source in, compiled rules out. Kept a
/// module rather than re-exported flat, because `Rule`, `Effect`, `Var` and
/// `Literal` are generic enough names to want the `script::` qualifier at
/// every use site.
pub mod script;

pub use board::BoardFacts;
pub use card::{ALL_CARDS, Card, NUM_CARDS, ParseCardError, Rank, Suit, rank_name};
pub use eval::{HandRank, rank_of};
pub use range::{
    NUM_CLASSES, NUM_COMBOS, ParseRangeError, Range, class_combos, class_index, class_label,
    class_of_combo, combo_cards, combo_index,
};
pub use rounding::{PotSplit, Rounding, split_pot};
pub use scale::ChipScale;
pub use selector::{
    history_token, history_token_matches, resolve_scaled_action, selector_history_steps,
};
pub use set::CardSet;
pub use sizing::{
    ParseSizeError, SizeContext, SizeSpec, SizeUnit, geometric_allin_target, merge_targets,
};
pub use types::{Chips, PerPlayer, Player, Street};

pub mod betting;
pub mod settlement;
pub mod table;
pub use betting::{NoStreetPolicy, StreetPolicy, TableSetup};
pub use settlement::PotRake;
pub use table::{
    ChipAmountError, MAX_SEATS, MIN_SEATS, MwChips, SeatError, SeatId, SeatMask, SeatVec,
    position_name, validate_seat_count,
};
