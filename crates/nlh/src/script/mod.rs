//! Postflop tree-script front end: `.tree` source text in, a compiled
//! [`Script`] (a `param` schema plus a flat [`Rule`] list) out.
//!
//! The frontend handles tokenizing, substitution, the condition
//! and block grammar, type-checking, and lowering to rules. Menu editing via
//! [`apply_rules`] and evaluation against a chip-based [`RuleContext`]
//! are shared by both products.
//!
//! ```text
//! .tree source ──tokenize──► tokens ──substitute──► tokens ──parse──► AST ──lower──► Vec<Rule>
//! ```
//!
//! Public syntax and vocabulary are defined in `docs/nlh-input-v1.jp.md`
//! section 9. `spot` owns the common-input dialect; product tree builders
//! evaluate its compiled conditions. An independent internal dialect exists
//! only in frontend unit tests.
//! Parsing produces a typed [`Condition`] tree once; [`Condition::eval`]
//! never re-parses or fails.

mod ast;
mod cond;
mod context;
mod lower;
mod menu;
mod parse;
mod token;

pub use ast::{ActionKind, Effect, JamBound, ParamKind, ParamSchema, Rule, Script};
pub use cond::{CmpOp, Condition, Dialect, Literal, SizeParser, Value, VarKind, VarSource, Vars};
pub use context::{PreviousAggressor, RuleContext, RulePlayer, TreeVar};
pub use menu::{BettingMenuState, apply_rules};

/// An error compiling a tree script. The line is 1-based when associated
/// with script source, or 0 for an override with no declaration.
#[derive(Debug, Clone, PartialEq, thiserror::Error)]
#[error("line {line}: {message}")]
pub struct ScriptError {
    pub line: usize,
    pub message: String,
}
