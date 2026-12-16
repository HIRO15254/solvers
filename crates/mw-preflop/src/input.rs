//! P2-owned common-input settings and typed lowering. No method choices live in `spot`.
use crate::config::{
    AbstractionConfig, AbstractionKind, AnteConfig, BettingConfig, BlindConfig, ForcedBetConfig,
    MultiwayConfig, RecallMode, SeatConfig,
};
use crate::solver::{DEFAULT_PRUNE_SKIP_PROBABILITY, DEFAULT_PRUNE_THRESHOLD, SolverConfig};
use economics::{RakeConfig, UtilityConfig};
use serde::{Deserialize, Serialize};
use spot::{Code, Product, ProductSections, Spot, SpotError};

pub mod session;
pub use session::{Session, build_session};

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum Kind {
    #[default]
    Trunk,
    RangeVector,
    SingleHand,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum AbstractionKindSetting {
    #[default]
    Ehs2Percentile,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Buckets {
    pub flop: u16,
    pub turn: u16,
    pub river: u16,
}
impl Default for Buckets {
    fn default() -> Self {
        Self {
            flop: 128,
            turn: 128,
            river: 128,
        }
    }
}
#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Abstraction {
    pub kind: AbstractionKindSetting,
    pub buckets: Buckets,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "kebab-case", deny_unknown_fields)]
pub enum Discount {
    Periodic {
        #[serde(default = "discount_every")]
        every_sweeps: u64,
        #[serde(default = "discount_until")]
        until_sweeps: u64,
    },
    None,
}
fn discount_every() -> u64 {
    10_000
}
fn discount_until() -> u64 {
    10_000_000
}
impl Default for Discount {
    fn default() -> Self {
        Self::Periodic {
            every_sweeps: discount_every(),
            until_sweeps: discount_until(),
        }
    }
}
#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "kebab-case", deny_unknown_fields)]
pub enum Pruning {
    #[default]
    RegretBased,
    None,
}

/// Numeric targets preserve the legacy semantics: BB in cash, fraction of prizes in ICM.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(untagged)]
pub enum Target {
    Name(String),
    Value(f64),
}
impl Default for Target {
    fn default() -> Self {
        Self::Name("default".into())
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct Stop {
    pub target: Target,
    pub max_sweeps: u64,
    pub check_every_sweeps: u64,
    pub confirmations: u32,
    pub evaluation_samples: u64,
    pub deviator_traversals: u64,
}
impl Default for Stop {
    fn default() -> Self {
        Self {
            target: Target::default(),
            max_sweeps: 5_000_000,
            check_every_sweeps: 10_000,
            confirmations: 3,
            evaluation_samples: 4096,
            deviator_traversals: 20_000,
        }
    }
}
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct Leaves {
    pub buckets: u16,
    pub levels: u16,
    pub low_spr_levels: String,
    pub prior: f64,
    pub reach: String,
    pub flop_groups: String,
    pub hand: String,
    pub opponent_levels: String,
    pub boards: u32,
    pub eval_boards: u32,
    pub leaf_groups: String,
    pub first_pass_iterations: u64,
}
impl Default for Leaves {
    fn default() -> Self {
        Self {
            buckets: 16,
            levels: 4,
            low_spr_levels: "2.5:2".into(),
            prior: 10.0,
            reach: "current".into(),
            flop_groups: "recommended".into(),
            hand: "draws,pairs".into(),
            opponent_levels: "flop,turn,river".into(),
            boards: 32,
            eval_boards: 1024,
            leaf_groups: "own".into(),
            first_pass_iterations: 1000,
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(untagged)]
pub enum CheckEvery {
    Auto(String),
    Fixed(u64),
}
impl Default for CheckEvery {
    fn default() -> Self {
        Self::Auto("auto".into())
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct TrunkStop {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target: Option<String>,
    pub max_iterations: u64,
    pub check_every: CheckEvery,
}
impl Default for TrunkStop {
    fn default() -> Self {
        Self {
            target: None,
            max_iterations: 6000,
            check_every: CheckEvery::default(),
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Values {
    pub two_way: crate::trunk::l0::FlopProvider,
    pub three_way: crate::trunk::l0::FlopProvider,
    pub four_plus: crate::trunk::l0::FlopProvider,
    pub solve: ValueSolve,
}

impl Default for Values {
    fn default() -> Self {
        use crate::trunk::l0::FlopProvider::*;
        Self {
            two_way: Joint,
            three_way: Solve,
            four_plus: Checkdown,
            solve: ValueSolve::default(),
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct ValueSolve {
    pub flops: usize,
    pub training_deals: usize,
    pub value_deals: usize,
    pub refresh_every: u64,
    pub refresh_until: u64,
    pub seed: u64,
}

impl Default for ValueSolve {
    fn default() -> Self {
        Self {
            flops: 128,
            training_deals: 2_000_000,
            value_deals: 4_000,
            refresh_every: 100,
            refresh_until: 1000,
            seed: 0,
        }
    }
}

impl Values {
    pub(crate) fn flop(&self) -> crate::trunk::l0::FlopValues {
        crate::trunk::l0::FlopValues {
            two_way: self.two_way,
            three_way: self.three_way,
            four_plus: self.four_plus,
        }
    }

    pub(crate) fn solve_options(&self, buckets: u16) -> crate::trunk::l0::SolveValueOptions {
        use crate::trunk::l0::{SolveValueOptions, three::ThreeOptions};
        let s = &self.solve;
        SolveValueOptions {
            every: s.refresh_every,
            until: Some(s.refresh_until),
            solver: ThreeOptions {
                flops: s.flops,
                buckets: buckets as usize,
                iterations: s.training_deals,
                samples: s.value_deals,
                seed: s.seed,
                ..Default::default()
            },
            log: None,
        }
    }
}

#[derive(Clone, Debug)]
pub struct TrunkStopResolved {
    pub target: Option<f64>,
    pub max_iterations: u64,
    pub check_every: u64,
}

#[derive(Clone, Debug)]
pub struct TrunkSettings {
    pub stop: TrunkStopResolved,
    pub leaves: Leaves,
    pub values: Values,
    /// The trunk model accounts for the cards that folded seats hold.
    pub bunching: bool,
}

#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
struct TrunkSolver {
    kind: Kind,
    /// Omitted: on; `Settings::parse` writes the resolved value.
    #[serde(skip_serializing_if = "Option::is_none")]
    bunching: Option<bool>,
    leaves: Leaves,
    values: Values,
    stop: TrunkStop,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct Solver {
    pub kind: Kind,
    pub seed: u64,
    pub opponent_exploration: f64,
    pub batch_sweeps: u64,
    pub abstraction: Abstraction,
    pub discount: Discount,
    pub pruning: Pruning,
    pub stop: Stop,
}
impl Default for Solver {
    fn default() -> Self {
        Self {
            kind: Kind::default(),
            seed: 0,
            opponent_exploration: 0.0,
            batch_sweeps: 1,
            abstraction: Abstraction::default(),
            discount: Discount::default(),
            pruning: Pruning::default(),
            stop: Stop::default(),
        }
    }
}
#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum ProbabilityEncoding {
    #[default]
    U16,
    F32,
}
#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Output {
    pub probability_encoding: ProbabilityEncoding,
}
#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub solver: Solver,
    pub output: Output,
    trunk: Option<TrunkSolver>,
}

fn invalid(key: &str, message: impl Into<String>) -> SpotError {
    SpotError::new(Code::NLH003, key, message)
}
fn decode_error(section: &str, error: toml::de::Error) -> SpotError {
    let message = error.to_string();
    let key = message
        .split("in `")
        .nth(1)
        .and_then(|s| s.split('`').next());
    let path = key.map_or_else(|| section.to_owned(), |key| format!("{section}.{key}"));
    let code = if message.contains("invalid type") || message.contains("did not match any variant")
    {
        Code::NLH002
    } else {
        Code::NLH003
    };
    SpotError::new(code, path, message)
}
fn keys(
    spot: &Spot,
    table: &toml::Table,
    path: &str,
    allowed: &[&str],
    other: &[&str],
) -> Result<(), SpotError> {
    for key in table.keys() {
        if !allowed.contains(&key.as_str()) {
            let path = format!("{path}.{key}");
            return Err(if other.contains(&key.as_str()) {
                spot::other_product_key(spot, path)
            } else {
                SpotError::new(Code::NLH002, path, "unknown key")
            });
        }
    }
    Ok(())
}
fn nested<'a>(
    table: &'a toml::Table,
    key: &str,
    path: &str,
) -> Result<Option<&'a toml::Table>, SpotError> {
    table
        .get(key)
        .map(|v| {
            v.as_table()
                .ok_or_else(|| SpotError::new(Code::NLH002, path, "expected a table"))
        })
        .transpose()
}

/// Resolve the P2 target to BB or prize units; P2 compares it with NashConv/2.
pub fn resolve_trunk_target(utility: &UtilityConfig, text: &str) -> Result<f64, SpotError> {
    let (number, scale) = match utility {
        UtilityConfig::ChipEv => (text.strip_suffix("bb"), 1.0),
        UtilityConfig::TournamentIcm { payouts, .. } => (
            text.strip_suffix("%prizes"),
            payouts.iter().sum::<f64>() / 100.0,
        ),
    };
    let value = number.and_then(|n| n.parse::<f64>().ok()).ok_or_else(|| {
        invalid(
            "solver.stop.target",
            "expected bb for chip EV or %prizes for ICM",
        )
    })?;
    let resolved = value * scale;
    if !resolved.is_finite() || resolved <= 0.0 {
        return Err(invalid("solver.stop.target", "must be finite and positive"));
    }
    Ok(resolved)
}

fn check_value_keys(spot: &Spot, solver: &toml::Table) -> Result<(), SpotError> {
    let Some(values) = nested(solver, "values", "solver.values")? else {
        return Ok(());
    };
    keys(
        spot,
        values,
        "solver.values",
        &["two_way", "three_way", "four_plus", "solve"],
        &[],
    )?;
    for (key, allowed) in [
        ("two_way", &["joint"][..]),
        ("three_way", &["solve", "checkdown"][..]),
        ("four_plus", &["checkdown"][..]),
    ] {
        if let Some(value) = values.get(key)
            && value.as_str().is_none_or(|name| !allowed.contains(&name))
        {
            let path = format!("solver.values.{key}");
            let expected = format!("expected {}", allowed.join(" or "));
            return Err(if value.is_str() {
                invalid(&path, expected)
            } else {
                SpotError::new(Code::NLH002, path, expected)
            });
        }
    }
    let path = "solver.values.solve";
    if let Some(solve) = nested(values, "solve", path)? {
        keys(
            spot,
            solve,
            path,
            &[
                "flops",
                "training_deals",
                "value_deals",
                "refresh_every",
                "refresh_until",
                "seed",
            ],
            &[],
        )?;
        for (key, value) in solve {
            let path = format!("{path}.{key}");
            let n = value
                .as_integer()
                .ok_or_else(|| SpotError::new(Code::NLH002, &path, "expected an integer"))?;
            if key == "seed" {
                if n < 0 {
                    return Err(invalid(&path, "must be nonnegative"));
                }
            } else if n <= 0 {
                return Err(invalid(&path, "must be positive"));
            }
        }
    }
    Ok(())
}

fn validate_trunk(spot: &Spot, trunk: &TrunkSolver) -> Result<(), SpotError> {
    use crate::trunk::l1::{parse_low_spr_levels, parse_streets};
    let l = &trunk.leaves;
    for (key, n) in [
        ("buckets", u64::from(l.buckets)),
        ("levels", u64::from(l.levels)),
        ("boards", u64::from(l.boards)),
        ("eval_boards", u64::from(l.eval_boards)),
        ("first_pass_iterations", l.first_pass_iterations),
    ] {
        if n == 0 {
            return Err(invalid(&format!("solver.leaves.{key}"), "must be positive"));
        }
    }
    if !l.prior.is_finite() || l.prior < 0.0 {
        return Err(invalid(
            "solver.leaves.prior",
            "must be finite and nonnegative",
        ));
    }
    if !matches!(l.reach.as_str(), "current" | "average") {
        return Err(invalid(
            "solver.leaves.reach",
            "expected current or average",
        ));
    }
    if !matches!(
        l.flop_groups.as_str(),
        "none" | "recommended" | "recommended:flop"
    ) {
        return Err(invalid(
            "solver.leaves.flop_groups",
            "expected none, recommended, or recommended:flop",
        ));
    }
    if !matches!(l.leaf_groups.as_str(), "none" | "own") {
        return Err(invalid("solver.leaves.leaf_groups", "expected none or own"));
    }
    let low = parse_low_spr_levels(&l.low_spr_levels)
        .map_err(|e| invalid("solver.leaves.low_spr_levels", e.to_string()))?;
    if let Some(low) = low
        && usize::from(l.levels) % low.levels != 0
    {
        return Err(invalid(
            "solver.leaves.low_spr_levels",
            "levels must divide the base levels",
        ));
    }
    if !matches!(
        l.hand.as_str(),
        "none" | "draws" | "pairs" | "draws,pairs" | "pairs,draws"
    ) {
        return Err(invalid(
            "solver.leaves.hand",
            "expected none, or a comma list of draws and pairs",
        ));
    }
    parse_streets(&l.opponent_levels)
        .map_err(|e| invalid("solver.leaves.opponent_levels", e.to_string()))?;
    if trunk.stop.max_iterations == 0 {
        return Err(invalid("solver.stop.max_iterations", "must be positive"));
    }
    match &trunk.stop.check_every {
        CheckEvery::Auto(s) if s == "auto" => {}
        CheckEvery::Fixed(n) if *n > 0 => {}
        _ => {
            return Err(invalid(
                "solver.stop.check_every",
                "expected auto or a positive integer",
            ));
        }
    }
    if let Some(target) = &trunk.stop.target {
        resolve_trunk_target(&spot.economics.utility, target)?;
    }
    Ok(())
}

impl Settings {
    pub fn parse(
        spot: &Spot,
        solver: &toml::Table,
        output: &toml::Table,
    ) -> Result<Self, SpotError> {
        require_p2(spot)?;
        if solver
            .get("kind")
            .and_then(toml::Value::as_str)
            .unwrap_or("trunk")
            == "trunk"
        {
            keys(
                spot,
                solver,
                "solver",
                &["kind", "bunching", "leaves", "values", "stop"],
                &["iso_merging", "storage", "algorithm", "parallel"],
            )?;
            keys(
                spot,
                output,
                "output",
                &["probability_encoding"],
                &["solution_streets"],
            )?;
            check_value_keys(spot, solver)?;
            if let Some(t) = nested(solver, "leaves", "solver.leaves")? {
                keys(
                    spot,
                    t,
                    "solver.leaves",
                    &[
                        "buckets",
                        "levels",
                        "low_spr_levels",
                        "prior",
                        "reach",
                        "flop_groups",
                        "hand",
                        "opponent_levels",
                        "boards",
                        "eval_boards",
                        "leaf_groups",
                        "first_pass_iterations",
                    ],
                    &[],
                )?;
            }
            if let Some(t) = nested(solver, "stop", "solver.stop")? {
                keys(
                    spot,
                    t,
                    "solver.stop",
                    &["target", "max_iterations", "check_every"],
                    &[],
                )?;
            }
            let mut trunk: TrunkSolver = toml::Value::Table(solver.clone())
                .try_into()
                .map_err(|e: toml::de::Error| decode_error("solver", e))?;
            validate_trunk(spot, &trunk)?;
            trunk.bunching.get_or_insert(true);
            return Ok(Self {
                solver: Solver::default(),
                output: toml::Value::Table(output.clone())
                    .try_into()
                    .map_err(|e: toml::de::Error| decode_error("output", e))?,
                trunk: Some(trunk),
            });
        }
        keys(
            spot,
            solver,
            "solver",
            &[
                "kind",
                "seed",
                "opponent_exploration",
                "batch_sweeps",
                "abstraction",
                "discount",
                "pruning",
                "stop",
            ],
            &["iso_merging", "storage", "algorithm", "parallel"],
        )?;
        keys(
            spot,
            output,
            "output",
            &["probability_encoding"],
            &["solution_streets"],
        )?;
        for (name, allowed, other) in [
            ("abstraction", &["kind", "buckets"][..], &[][..]),
            (
                "discount",
                &["kind", "every_sweeps", "until_sweeps"][..],
                &[][..],
            ),
            ("pruning", &["kind"][..], &[][..]),
            (
                "stop",
                &[
                    "target",
                    "max_sweeps",
                    "check_every_sweeps",
                    "confirmations",
                    "evaluation_samples",
                    "deviator_traversals",
                ][..],
                &[][..],
            ),
        ] {
            if let Some(t) = nested(solver, name, &format!("solver.{name}"))? {
                if name == "stop" {
                    for key in ["max_iterations", "check_every"] {
                        if t.contains_key(key) {
                            return Err(invalid(
                                &format!("solver.stop.{key}"),
                                "requires solver.kind = \"trunk\"",
                            ));
                        }
                    }
                }
                keys(spot, t, &format!("solver.{name}"), allowed, other)?;
            }
        }
        if let Some(t) = nested(solver, "abstraction", "solver.abstraction")?
            && let Some(b) = nested(t, "buckets", "solver.abstraction.buckets")?
        {
            keys(
                spot,
                b,
                "solver.abstraction.buckets",
                &["flop", "turn", "river"],
                &[],
            )?;
        }
        // Check each leaf before serde decoding so type diagnostics retain its full path.
        fn types(table: &toml::Table, path: &str) -> Result<(), SpotError> {
            for (key, value) in table {
                let path = format!("{path}.{key}");
                let correct = match key.as_str() {
                    "abstraction" | "buckets" | "discount" | "pruning" | "stop" => value.is_table(),
                    "kind" | "probability_encoding" => value.is_str(),
                    "opponent_exploration" => value.is_float() || value.is_integer(),
                    "target" => value.is_str() || value.is_float() || value.is_integer(),
                    _ => value.is_integer(),
                };
                if !correct {
                    return Err(SpotError::new(Code::NLH002, path, "wrong TOML type"));
                }
                if let Some(table) = value.as_table() {
                    types(table, &path)?;
                }
            }
            Ok(())
        }
        types(solver, "solver")?;
        types(output, "output")?;
        // An empty enum table means its documented default, like an omitted table.
        let mut values = solver.clone();
        for (name, kind) in [("discount", "periodic"), ("pruning", "regret-based")] {
            if let Some(toml::Value::Table(t)) = values.get_mut(name) {
                t.entry("kind".to_owned())
                    .or_insert_with(|| toml::Value::String(kind.into()));
                if t.get("kind").and_then(toml::Value::as_str) == Some("none") {
                    keys(spot, t, &format!("solver.{name}"), &["kind"], &[])?;
                }
            }
        }
        let settings = Self {
            solver: toml::Value::Table(values)
                .try_into()
                .map_err(|e: toml::de::Error| decode_error("solver", e))?,
            output: toml::Value::Table(output.clone())
                .try_into()
                .map_err(|e: toml::de::Error| decode_error("output", e))?,
            trunk: None,
        };
        settings.validate(spot)?;
        Ok(settings)
    }

    fn validate(&self, spot: &Spot) -> Result<(), SpotError> {
        require_p2(spot)?;
        if let Some(trunk) = &self.trunk {
            return validate_trunk(spot, trunk);
        }
        let s = &self.solver;
        if !s.opponent_exploration.is_finite() || !(0.0..=1.0).contains(&s.opponent_exploration) {
            return Err(invalid(
                "solver.opponent_exploration",
                "must be finite and in [0, 1]",
            ));
        }
        if s.kind == Kind::SingleHand && s.pruning == Pruning::RegretBased {
            return Err(invalid(
                "solver.pruning.kind",
                "regret-based pruning requires range-vector",
            ));
        }
        for (key, value) in [
            ("solver.batch_sweeps", s.batch_sweeps),
            ("solver.stop.max_sweeps", s.stop.max_sweeps),
            ("solver.stop.check_every_sweeps", s.stop.check_every_sweeps),
            ("solver.stop.confirmations", u64::from(s.stop.confirmations)),
            ("solver.stop.evaluation_samples", s.stop.evaluation_samples),
            (
                "solver.stop.deviator_traversals",
                s.stop.deviator_traversals,
            ),
            (
                "solver.abstraction.buckets.flop",
                u64::from(s.abstraction.buckets.flop),
            ),
            (
                "solver.abstraction.buckets.turn",
                u64::from(s.abstraction.buckets.turn),
            ),
            (
                "solver.abstraction.buckets.river",
                u64::from(s.abstraction.buckets.river),
            ),
        ] {
            if value == 0 {
                return Err(invalid(key, "must be positive"));
            }
        }
        if let Discount::Periodic { every_sweeps, .. } = s.discount
            && every_sweeps == 0
        {
            return Err(invalid("solver.discount.every_sweeps", "must be positive"));
        }
        resolve_target(&spot.economics.utility, &s.stop.target)?;
        Ok(())
    }
}

fn require_p2(spot: &Spot) -> Result<(), SpotError> {
    if spot.product != Product::MultiwayPreflop {
        return Err(SpotError::new(
            Code::NLH005,
            "spot",
            "P2 requires a preflop root",
        ));
    }
    Ok(())
}

pub fn resolve_target(utility: &UtilityConfig, target: &Target) -> Result<f64, SpotError> {
    let scale = match utility {
        UtilityConfig::ChipEv => 1.0,
        UtilityConfig::TournamentIcm { payouts, .. } => payouts.iter().sum(),
    };
    let value = match target {
        Target::Name(name) if name == "default" => match utility {
            UtilityConfig::ChipEv => 0.05,
            UtilityConfig::TournamentIcm { .. } => 0.0001,
        },
        Target::Name(name) if name.parse::<f64>().is_ok() => {
            return Err(SpotError::new(
                Code::NLH002,
                "solver.stop.target",
                "expected a number, not a numeric string",
            ));
        }
        Target::Name(_) => {
            return Err(invalid(
                "solver.stop.target",
                "expected default or a positive number",
            ));
        }
        Target::Value(value) => *value,
    };
    let target = value * scale;
    if value.is_finite() && value > 0.0 && target.is_finite() && target > 0.0 {
        Ok(target)
    } else {
        Err(invalid("solver.stop.target", "must be finite and positive"))
    }
}

pub struct P2Sections;
impl ProductSections for P2Sections {
    fn normalize(
        &self,
        spot: &Spot,
        solver: &toml::Table,
        output: &toml::Table,
    ) -> Result<(toml_edit::Table, toml_edit::Table), SpotError> {
        let settings = Settings::parse(spot, solver, output)?;
        fn table(value: &impl Serialize) -> Result<toml_edit::Table, SpotError> {
            toml_edit::ser::to_document(value)
                .map(|doc| doc.as_table().clone())
                .map_err(|e| invalid("solver", e.to_string()))
        }
        if let Some(trunk) = &settings.trunk {
            let mut solver = table(trunk)?;
            for key in ["leaves", "values", "stop"] {
                let item = solver.remove(key).expect("serialized trunk section");
                solver.insert(
                    key,
                    toml_edit::Item::Table(item.into_table().expect("serialized table")),
                );
            }
            let values = solver["values"]
                .as_table_mut()
                .expect("serialized values table");
            let solve = values.remove("solve").expect("serialized solve section");
            values.insert(
                "solve",
                toml_edit::Item::Table(solve.into_table().expect("serialized table")),
            );
            return Ok((solver, table(&settings.output)?));
        }
        let mut solver = table(&settings.solver)?;
        for key in ["abstraction", "discount", "pruning", "stop"] {
            let item = solver.remove(key).expect("serialized P2 section");
            solver.insert(
                key,
                toml_edit::Item::Table(item.into_table().expect("serialized table")),
            );
        }
        Ok((solver, table(&settings.output)?))
    }
}

#[derive(Clone, Debug)]
pub struct Run {
    pub threads: usize,
    pub memory_bytes: u64,
    pub max_time_seconds: Option<f64>,
    pub checkpoint_interval_seconds: f64,
    pub stop: Stop,
    pub dev_gain_threshold: f64,
    pub evaluation_seed: u64,
}

#[derive(Clone, Debug)]
pub struct Lowered {
    pub game: MultiwayConfig,
    pub utility: UtilityConfig,
    pub rake: RakeConfig,
    pub solver: SolverConfig,
    pub run: Run,
    pub output: Output,
    pub trunk: Option<TrunkSettings>,
}

/// Pure lowering; session construction accepts this typed result directly.
pub fn lower(spot: &Spot, settings: &Settings) -> Result<Lowered, SpotError> {
    settings.validate(spot)?;
    let betting = BettingConfig {
        nlh_rules: spot
            .tree
            .compiled
            .rules
            .iter()
            .cloned()
            .map(crate::tree_rules::NlhTreeRule::from_compiled)
            .collect(),
    };
    let buckets = &settings.solver.abstraction.buckets;
    let setup = &spot.table.setup;
    let game = MultiwayConfig {
        seats: spot
            .table
            .positions
            .seats()
            .map(|seat| SeatConfig {
                name: None,
                stack_chips: spot.table.stacks[seat],
                range: if spot.ranges[seat].text == "random" {
                    String::new()
                } else {
                    spot.ranges[seat].text.clone()
                },
                betting: None,
            })
            .collect(),
        // The forced-bet vector is authoritative, as in the old-family adapter.
        button: setup.button,
        blinds: BlindConfig {
            small_chips: spot.table.sb,
            big_chips: setup.scale().bb(),
        },
        ante: AnteConfig::None,
        betting,
        forced_bets: Some(ForcedBetConfig {
            blinds_chips: setup.forced_blinds.iter().copied().collect(),
            antes_chips: setup.forced_antes.iter().copied().collect(),
            common_ante_chips: setup.common_ante,
            nominal_big_blind_chips: setup.scale().bb(),
            first_to_act: setup.preflop_first_to_act,
            straddles: setup.straddles.clone(),
        }),
        abstraction: AbstractionConfig {
            flop_buckets: buckets.flop,
            turn_buckets: buckets.turn,
            river_buckets: buckets.river,
            kind: AbstractionKind::Ehs2Table,
            recall: RecallMode::Street,
            rollout_samples: 512,
            points_per_bucket: 8,
            kmeans_iterations: 20,
            seed: 0,
            active_opponent_buckets: Vec::new(),
            artifact_cache: None,
        },
        bb_chips: setup.scale().chips_per_bb(),
        chip_rounding: setup.chip_rounding,
    };
    game.validate_economics(&spot.economics.utility, &spot.economics.rake)
        .map_err(|e| {
            use crate::config::ConfigError;
            let key = match &e {
                ConfigError::Economics(_) | ConfigError::IcmWithRake => "economics",
                ConfigError::TreeRule(_) | ConfigError::RaiseFactor => "tree",
                ConfigError::Buckets
                | ConfigError::RolloutSamples
                | ConfigError::TrainingPointsPerBucket
                | ConfigError::KMeansIterations
                | ConfigError::Ehs2TableTraining
                | ConfigError::OpponentBucketProfile(_)
                | ConfigError::Ehs2TableOpponentBuckets => "solver",
                _ => "spot",
            };
            invalid(key, e.to_string())
        })?;
    let s = &settings.solver;
    let threads = match spot.run.threads {
        Some(n) => usize::try_from(n).map_err(|_| invalid("run.threads", "exceeds usize"))?,
        None => {
            let cpus = std::thread::available_parallelism()
                .map(usize::from)
                .unwrap_or(1);
            if settings.trunk.is_some() {
                cpus
            } else {
                cpus.min(
                    game.seats
                        .len()
                        .saturating_mul(usize::try_from(s.batch_sweeps).unwrap_or(usize::MAX)),
                )
            }
        }
    };
    let memory_bytes = if settings.trunk.is_some() {
        match spot.run.memory_bytes {
            Some(bytes) => bytes,
            None => {
                let physical = runfiles::physical_memory_bytes()
                    .map_err(|e| invalid("run.memory", e.to_string()))?;
                runfiles::resolve_memory_limit(None, physical)
            }
        }
    } else {
        spot.run.memory_bytes.unwrap_or(6 * 1024 * 1024 * 1024)
    };
    let (discount_every, discount_until) = match s.discount {
        Discount::Periodic {
            every_sweeps,
            until_sweeps,
        } => (every_sweeps, until_sweeps),
        Discount::None => (u64::MAX, 0),
    };
    let prune = s.pruning == Pruning::RegretBased;
    let stakes: f64 = match &spot.economics.utility {
        UtilityConfig::ChipEv => game
            .seats
            .iter()
            .map(|s| setup.scale().to_bb(s.stack_chips))
            .sum(),
        UtilityConfig::TournamentIcm { payouts, .. } => payouts.iter().sum(),
    };
    let solver = SolverConfig {
        seed: s.seed,
        max_memory_bytes: memory_bytes,
        max_traversal_depth: hu_engine::MAX_TREE_DEPTH as u32,
        exploration_epsilon: s.opponent_exploration,
        discount_every,
        discount_until,
        sweep_batch: s.batch_sweeps,
        traverser_vector: s.kind == Kind::RangeVector,
        prune,
        prune_threshold: if prune {
            -10.0 * stakes
        } else {
            DEFAULT_PRUNE_THRESHOLD
        },
        prune_skip_probability: DEFAULT_PRUNE_SKIP_PROBABILITY,
    };
    if prune && (!solver.prune_threshold.is_finite() || solver.prune_threshold >= 0.0) {
        return Err(invalid(
            "solver.pruning",
            "derived regret threshold must be finite and negative",
        ));
    }
    Ok(Lowered {
        game,
        utility: spot.economics.utility.clone(),
        rake: spot.economics.rake.clone(),
        solver,
        run: Run {
            threads,
            memory_bytes,
            max_time_seconds: spot.run.max_time_seconds,
            checkpoint_interval_seconds: spot.run.checkpoint_interval_seconds,
            stop: s.stop.clone(),
            dev_gain_threshold: resolve_target(&spot.economics.utility, &s.stop.target)?,
            evaluation_seed: solver.seed ^ 0x6576_616c_7561_7465,
        },
        output: settings.output.clone(),
        trunk: settings
            .trunk
            .as_ref()
            .map(|t| -> Result<_, SpotError> {
                Ok(TrunkSettings {
                    stop: TrunkStopResolved {
                        target: t
                            .stop
                            .target
                            .as_deref()
                            .map(|value| resolve_trunk_target(&spot.economics.utility, value))
                            .transpose()?,
                        max_iterations: t.stop.max_iterations,
                        check_every: match &t.stop.check_every {
                            CheckEvery::Auto(_) => 100,
                            CheckEvery::Fixed(n) => *n,
                        },
                    },
                    leaves: t.leaves.clone(),
                    values: t.values.clone(),
                    bunching: t.bunching.unwrap_or(true),
                })
            })
            .transpose()?,
    })
}
