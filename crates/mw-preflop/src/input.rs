//! P2-owned common-input settings and typed lowering. No method choices live in `spot`.
use crate::config::MultiwayConfig;
use economics::{CompiledRake, UtilityConfig};
use serde::{Deserialize, Serialize};
use spot::{Code, Product, ProductSections, Spot, SpotError};
use std::sync::Arc;

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
enum Kind {
    #[default]
    Trunk,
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

const DEFAULT_MAX_ITERATIONS: u64 = 6_000;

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
                #[cfg(any(test, feature = "research"))]
                own: 0,
                #[cfg(any(test, feature = "research"))]
                dealt_flops: false,
                #[cfg(any(test, feature = "research"))]
                responses: 0,
                #[cfg(any(test, feature = "research"))]
                exploit: 0,
            },
            #[cfg(any(test, feature = "research"))]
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

/// The legacy boolean and named choices for modeling folded cards.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(untagged)]
pub enum Bunching {
    Boolean(bool),
    Mode(BunchingMode),
}

impl Default for Bunching {
    fn default() -> Self {
        Self::Boolean(true)
    }
}

impl Bunching {
    pub(crate) fn enabled(self) -> bool {
        self != Self::Boolean(false)
    }

    pub(crate) fn ordered(self) -> bool {
        self == Self::Mode(BunchingMode::Ordered)
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum BunchingMode {
    Ordered,
}

#[derive(Clone, Debug)]
pub struct TrunkSettings {
    pub stop: TrunkStopResolved,
    pub leaves: Leaves,
    pub values: Values,
    pub bunching: Bunching,
}

#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
struct TrunkSolver {
    kind: Kind,
    bunching: Bunching,
    leaves: Leaves,
    values: Values,
    stop: spot::stop::Stop<DEFAULT_MAX_ITERATIONS>,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum ProbabilityEncoding {
    #[default]
    U16,
    F32,
}
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Output {
    pub probability_encoding: ProbabilityEncoding,
    pub action_ev: bool,
}

impl Default for Output {
    fn default() -> Self {
        Self {
            probability_encoding: ProbabilityEncoding::default(),
            action_ev: true,
        }
    }
}
#[derive(Clone, Debug, PartialEq)]
pub struct Settings {
    pub output: Output,
    trunk: TrunkSolver,
}

pub(crate) fn invalid(key: &str, message: impl Into<String>) -> SpotError {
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
    if !l.eval_boards.is_multiple_of(2) {
        return Err(invalid("solver.leaves.eval_boards", "must be even"));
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
            "solver.leaves.levels",
            format!("must be a multiple of {}", low.levels),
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
    let streets = parse_streets(&l.opponent_levels)
        .map_err(|e| invalid("solver.leaves.opponent_levels", e.to_string()))?;
    if low.is_some() && streets != [true; 3] {
        return Err(invalid(
            "solver.leaves.opponent_levels",
            "low_spr_levels needs flop,turn,river; set solver.leaves.low_spr_levels = \"none\" to use fewer streets",
        ));
    }
    crate::trunk::l1::validate_product_dimensions(l, low)?;
    if let Some(target) = &trunk.stop.target {
        spot::stop::resolve_target(spot, target)?;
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
        if let Some(kind) = solver.get("kind").and_then(toml::Value::as_str)
            && kind != "trunk"
        {
            return Err(invalid("solver.kind", "expected trunk"));
        }
        keys(
            spot,
            solver,
            "solver",
            &["kind", "bunching", "leaves", "values", "stop"],
            &[
                "iso_merging",
                "storage",
                "cfr_precision",
                "algorithm",
                "parallel",
            ],
        )?;
        keys(
            spot,
            output,
            "output",
            &["probability_encoding", "action_ev"],
            &["solution_streets"],
        )?;
        if let Some(value) = solver.get("bunching")
            && !value.is_bool()
            && value.as_str() != Some("ordered")
        {
            let key = "solver.bunching";
            let expected = "expected true, false, or \"ordered\"";
            return Err(if value.is_str() {
                invalid(key, expected)
            } else {
                SpotError::new(Code::NLH002, key, expected)
            });
        }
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
            spot::stop::check_every(t)?;
            spot::stop::max_iterations(t, DEFAULT_MAX_ITERATIONS)?;
            spot::stop::target(t)?;
        }
        let trunk: TrunkSolver = toml::Value::Table(solver.clone())
            .try_into()
            .map_err(|e: toml::de::Error| decode_error("solver", e))?;
        validate_trunk(spot, &trunk)?;
        Ok(Self {
            output: toml::Value::Table(output.clone())
                .try_into()
                .map_err(|e: toml::de::Error| decode_error("output", e))?,
            trunk,
        })
    }
}

fn require_p2(spot: &Spot) -> Result<(), SpotError> {
    if spot.product != Product::MultiwayPreflop {
        return Err(SpotError::new(
            Code::NLH005,
            "spot",
            "the Preflop solver requires a preflop root",
        ));
    }
    Ok(())
}

pub struct P2Sections;
impl ProductSections for P2Sections {
    fn normalize(
        &self,
        spot: &Spot,
        solver: &toml::Table,
        output: &toml::Table,
    ) -> Result<(toml_edit::Table, toml_edit::Table), SpotError> {
        Settings::parse(spot, solver, output)?.normalize(spot, solver, output)
    }
}

impl ProductSections for Settings {
    fn normalize(
        &self,
        spot: &Spot,
        _: &toml::Table,
        _: &toml::Table,
    ) -> Result<(toml_edit::Table, toml_edit::Table), SpotError> {
        require_p2(spot)?;
        fn table(value: &impl Serialize) -> Result<toml_edit::Table, SpotError> {
            toml_edit::ser::to_document(value)
                .map(|doc| doc.as_table().clone())
                .map_err(|e| invalid("solver", e.to_string()))
        }
        fn solver_table(solver: &TrunkSolver) -> Result<toml_edit::Table, SpotError> {
            let mut solver = table(solver)?;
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
            Ok(solver)
        }
        let mut solver = solver_table(&self.trunk)?;
        spot::omit_fixed(
            "solver",
            &mut solver,
            &solver_table(&TrunkSolver::default())?,
        );
        let mut output = table(&self.output)?;
        spot::omit_fixed("output", &mut output, &table(&Output::default())?);
        Ok((solver, output))
    }
}

#[derive(Clone, Debug)]
pub struct Run {
    pub threads: usize,
    pub memory_bytes: u64,
    pub max_time_seconds: Option<f64>,
    pub checkpoint_interval_seconds: f64,
    pub final_checkpoint: bool,
}

#[derive(Clone, Debug)]
pub struct Lowered {
    pub game: Arc<MultiwayConfig>,
    pub utility: UtilityConfig,
    pub rake: CompiledRake,
    pub run: Run,
    pub output: Output,
    pub trunk: TrunkSettings,
}

/// Pure lowering; session construction accepts this typed result directly.
pub fn lower(spot: &Spot, settings: &Settings) -> Result<Lowered, SpotError> {
    require_p2(spot)?;
    let threads = match spot.run.threads {
        Some(n) => usize::try_from(n).map_err(|_| invalid("run.threads", "exceeds usize"))?,
        None => std::thread::available_parallelism()
            .map(usize::from)
            .unwrap_or(1),
    };
    let memory_bytes = match spot.run.memory_bytes {
        Some(bytes) => bytes,
        None => {
            let physical = runfiles::physical_memory_bytes()
                .map_err(|e| invalid("run.memory", e.to_string()))?;
            runfiles::resolve_memory_limit(None, physical)
        }
    };
    let t = &settings.trunk;
    Ok(Lowered {
        game: Arc::new(MultiwayConfig::from_spot(spot)),
        utility: spot.economics.utility.clone(),
        rake: spot.economics.compiled_rake,
        run: Run {
            threads,
            memory_bytes,
            max_time_seconds: spot.run.max_time_seconds,
            checkpoint_interval_seconds: spot.run.checkpoint_interval_seconds,
            final_checkpoint: spot.run.final_checkpoint,
        },
        output: settings.output.clone(),
        trunk: TrunkSettings {
            stop: TrunkStopResolved {
                target: t
                    .stop
                    .target
                    .as_deref()
                    .map(|value| spot::stop::resolve_target(spot, value))
                    .transpose()?,
                max_iterations: t.stop.max_iterations,
                check_every: match t.stop.check_every {
                    spot::stop::CheckEvery::Auto => 100,
                    spot::stop::CheckEvery::Fixed(n) => n,
                },
            },
            leaves: t.leaves.clone(),
            values: t.values.clone(),
            bunching: t.bunching,
        },
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    fn parse(sections: &str) -> Result<Settings, SpotError> {
        let raw = format!("schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 2\n{sections}");
        let doc = spot::Document::parse_saved(&raw, Path::new("input.toml")).unwrap();
        Settings::parse(&doc.spot, &doc.solver, &doc.output)
    }

    #[test]
    fn evaluation_boards_must_be_positive_and_even() {
        for (count, message) in [
            (0, "must be positive"),
            (1, "must be even"),
            (3, "must be even"),
        ] {
            let error = parse(&format!("[solver.leaves]\neval_boards = {count}")).unwrap_err();
            assert_eq!(
                error,
                invalid("solver.leaves.eval_boards", message),
                "eval_boards = {count}"
            );
        }
        assert_eq!(
            parse("[solver.leaves]\neval_boards = 2")
                .unwrap()
                .trunk
                .leaves
                .eval_boards,
            2
        );
    }

    #[test]
    fn fewer_opponent_streets_require_disabling_low_spr_levels() {
        for streets in ["none", "flop"] {
            let sections = format!("[solver.leaves]\nopponent_levels = '{streets}'\n");
            let error = parse(&sections).unwrap_err();
            assert_eq!(
                error,
                invalid(
                    "solver.leaves.opponent_levels",
                    "low_spr_levels needs flop,turn,river; set solver.leaves.low_spr_levels = \"none\" to use fewer streets",
                )
            );
            let settings = parse(&format!("{sections}low_spr_levels = 'none'")).unwrap();
            assert_eq!(settings.trunk.leaves.opponent_levels, streets);
        }
    }

    #[test]
    fn opponent_levels_rejects_none_in_a_street_list() {
        let error =
            parse("[solver.leaves]\nopponent_levels = 'none,flop'\nlow_spr_levels = 'none'")
                .unwrap_err();
        assert_eq!(
            error,
            invalid(
                "solver.leaves.opponent_levels",
                "none cannot be combined with streets",
            )
        );
    }

    #[test]
    fn cfr_precision_is_a_postflop_key() {
        let error = parse("[solver]\ncfr_precision = 'f32'").unwrap_err();
        assert_eq!(
            error,
            SpotError::new(
                Code::NLH002,
                "solver.cfr_precision",
                "this spot is solved by the Preflop solver; this key belongs to the other product",
            )
        );
    }
}
