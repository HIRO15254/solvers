//! Solver and output keys that released builds no longer accept as input.
//!
//! Saved runs written before 1.0.0 spell these keys out, so
//! [`Document::parse_saved`](crate::Document::parse_saved) still reads them.
//! Normalized text omits a key at its fixed value ([`omit_fixed`]).
use crate::{Code, SpotError};
use toml::Value;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    /// Accepted as input only by builds with the `research` feature.
    Research,
    /// Had a single possible value; accepted as input by no build.
    Deleted,
}
use Kind::{Deleted, Research};

const REMOVED: &[(&str, Kind)] = &[
    ("solver.kind", Deleted),
    ("solver.iso_merging", Research),
    ("solver.cfr_precision", Research),
    ("solver.algorithm", Research),
    ("solver.parallel", Research),
    ("solver.leaves.low_spr_levels", Research),
    ("solver.leaves.prior", Research),
    ("solver.leaves.reach", Research),
    ("solver.leaves.flop_groups", Research),
    ("solver.leaves.hand", Research),
    ("solver.leaves.opponent_levels", Research),
    ("solver.leaves.leaf_groups", Research),
    ("solver.values.two_way", Deleted),
    ("solver.values.four_plus", Deleted),
    ("solver.values.solve", Research),
    ("output.probability_encoding", Research),
];

fn rejected(kind: Kind) -> bool {
    kind == Deleted || cfg!(not(feature = "research"))
}

/// Report every removed key of a user's input at once.
pub(crate) fn reject(document: &Value) -> Result<(), SpotError> {
    let mut found = REMOVED.iter().filter(|(path, kind)| {
        rejected(*kind)
            && path
                .split('.')
                .try_fold(document, |v, key| v.get(key))
                .is_some()
    });
    if let Some((first, _)) = found.next() {
        let mut message = String::from(
            "removed in 1.0.0; the solver always uses its fixed value, so delete this key",
        );
        let others: Vec<_> = found.map(|(path, _)| *path).collect();
        if !others.is_empty() {
            message.push_str(" (also delete ");
            message.push_str(&others.join(", "));
            message.push(')');
        }
        return Err(SpotError::new(Code::NLH002, *first, message));
    }
    if rejected(Research)
        && document
            .get("solver")
            .and_then(|solver| solver.get("bunching"))
            .and_then(Value::as_str)
            == Some("ordered")
    {
        return Err(SpotError::new(
            Code::NLH003,
            "solver.bunching",
            "\"ordered\" was removed in 1.0.0; use true or false",
        ));
    }
    Ok(())
}

/// Drop removed keys whose value equals the fixed one from a normalized
/// `[solver]` or `[output]` table, so normalized text is valid input.
pub fn omit_fixed(section: &str, table: &mut toml_edit::Table, fixed: &toml_edit::Table) {
    for (path, _) in REMOVED {
        let Some(path) = path
            .strip_prefix(section)
            .and_then(|path| path.strip_prefix('.'))
        else {
            continue;
        };
        let (parent, key) = match path.split_once('.') {
            Some((parent, key)) => (Some(parent), key),
            None => (None, path),
        };
        let (table, fixed) = match parent {
            None => (&mut *table, Some(fixed)),
            Some(parent) => match table
                .get_mut(parent)
                .and_then(toml_edit::Item::as_table_mut)
            {
                Some(table) => (table, fixed.get(parent).and_then(toml_edit::Item::as_table)),
                None => continue,
            },
        };
        let same = match (table.get(key), fixed.and_then(|fixed| fixed.get(key))) {
            (Some(value), Some(fixed)) => value.to_string() == fixed.to_string(),
            _ => false,
        };
        if same {
            table.remove(key);
        }
    }
}
