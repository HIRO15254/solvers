//! The v1 dialect over the shared NLH vocabulary and strict size grammar.
pub use nlh::script::TreeVar;
use nlh::script::{ActionKind, Dialect};
use nlh::{ParseSizeError, SizeSpec, SizeUnit, Street};

pub static NLH_V1: Dialect<TreeVar> = Dialect {
    vars: TreeVar::ALL,
    streets: &[
        ("preflop", Street::Preflop),
        ("flop", Street::Flop),
        ("turn", Street::Turn),
        ("river", Street::River),
    ],
    actions: &[
        ActionKind::Fold,
        ActionKind::Check,
        ActionKind::Call,
        ActionKind::Bet,
        ActionKind::Raise,
    ],
    unit: SizeUnit::Bb,
    size_parser: Some(parse_size_literal),
};

// Validate P2 conditions before lowering can simplify dead branches away.
pub(crate) const PREFLOP_VARS: &[TreeVar] = TreeVar::BOARD_INDEPENDENT;

pub(crate) fn plain_decimal(text: &str) -> bool {
    let mut parts = text.split('.');
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    digits(parts.next().unwrap_or_default())
        && parts.next().is_none_or(digits)
        && parts.next().is_none()
}

/// Parse only the v1 spellings; legacy aliases never reach `SizeSpec::parse`.
/// Whole-chip checks need the table and happen after compilation.
pub fn parse_size_literal(text: &str) -> Result<SizeSpec, ParseSizeError> {
    match text {
        "a" => return Ok(SizeSpec::AllIn),
        "e" => return Ok(SizeSpec::GeometricAllInRemaining),
        "min" => return Ok(SizeSpec::MinRaise),
        _ => {}
    }
    let (number, suffix) = ["%effective", "%stack", "bb", "%", "x", "e", "c", ""]
        .into_iter()
        .find_map(|s| text.strip_suffix(s).map(|n| (n, s)))
        .unwrap();
    let invalid = || ParseSizeError(format!("invalid v1 size literal {text:?}"));
    if !plain_decimal(number)
        || (matches!(suffix, "e" | "c") && number.contains('.'))
        || (suffix == "c" && number.len() > 1 && number.starts_with('0'))
    {
        return Err(invalid());
    }
    if suffix == "c" {
        return match number.parse::<u64>() {
            Ok(chips) if chips > 0 => Ok(SizeSpec::ToChips { value: chips }),
            _ => Err(invalid()),
        };
    }
    if suffix == "%" && number.parse::<f64>().unwrap_or(0.0) < 1.0 {
        return Err(ParseSizeError("pot percentages must be at least 1".into()));
    }
    SizeSpec::parse(text, SizeUnit::Bb)
}

pub(crate) fn parse_compiled_size_literal(text: &str) -> Result<SizeSpec, ParseSizeError> {
    if text == "0c" {
        Ok(SizeSpec::ToChips { value: 0 })
    } else {
        parse_size_literal(text)
    }
}
