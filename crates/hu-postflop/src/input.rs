//! P1-owned sections and pure lowering of the common Spot IR.
//! Amounts in the lowered tree are chips; economics and reporting are separate.
use crate::{PerStreet, PostflopConfig, StreetTree};
pub use hu_engine::CfrPrecision;
use nlh::script::{Rule, Value, VarSource};
use nlh::{Chips, PerPlayer, Player, Street};
use serde::{Deserialize, Serialize};
use spot::{Code, PostflopPlayer, Product, ProductSections, Spot, SpotError, TreeVar};

mod payoff;
mod resources;
pub use payoff::{NlhPayoff, NlhRake, NlhUtility};
pub use resources::{MemoryLimitError, check_memory_limit};

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum Storage {
    #[default]
    F32,
    I16,
    #[serde(rename = "i16-f32avg")]
    I16F32Avg,
}

/// Input choice; automatic selection is resolved before backend dispatch.
#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum StorageChoice {
    #[default]
    Auto,
    F32,
    I16,
    #[serde(rename = "i16-f32avg")]
    I16F32Avg,
}

impl From<Storage> for StorageChoice {
    fn from(storage: Storage) -> Self {
        match storage {
            Storage::F32 => Self::F32,
            Storage::I16 => Self::I16,
            Storage::I16F32Avg => Self::I16F32Avg,
        }
    }
}

impl Storage {
    pub fn name(self) -> &'static str {
        match self {
            Self::F32 => "f32",
            Self::I16 => "i16",
            Self::I16F32Avg => "i16-f32avg",
        }
    }
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "kebab-case")]
pub enum SolutionStreets {
    #[default]
    Full,
    NoRivers,
}

/// P1 schedule parameters. Standalone defaults assume auto storage;
/// `Settings::parse` resolves omitted DCFR resets using the specified storage choice.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields, tag = "schedule", rename_all = "kebab-case")]
pub enum Algorithm {
    Vanilla,
    CfrPlus,
    Dcfr {
        #[serde(default = "alpha")]
        alpha: f64,
        #[serde(default = "beta")]
        beta: f64,
        #[serde(default = "gamma")]
        gamma: f64,
        #[serde(default)]
        pow4_reset: bool,
    },
    LinearCfr,
    HsDcfr {
        #[serde(default = "gamma0")]
        gamma0: f64,
    },
}
fn alpha() -> f64 {
    1.25
}
fn beta() -> f64 {
    0.5
}
fn gamma() -> f64 {
    4.0
}
fn gamma0() -> f64 {
    30.0
}
impl Default for Algorithm {
    fn default() -> Self {
        Self::Dcfr {
            alpha: alpha(),
            beta: beta(),
            gamma: gamma(),
            pow4_reset: false,
        }
    }
}

/// Evaluation cadence: adaptive with a target, or a fixed iteration interval.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum CheckEvery {
    #[default]
    Auto,
    Fixed(u64),
}

impl Serialize for CheckEvery {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        match self {
            Self::Auto => serializer.serialize_str("auto"),
            Self::Fixed(interval) => serializer.serialize_u64(*interval),
        }
    }
}

impl<'de> Deserialize<'de> for CheckEvery {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct Visitor;
        impl serde::de::Visitor<'_> for Visitor {
            type Value = CheckEvery;

            fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                formatter.write_str("a positive integer or the string \"auto\"")
            }

            fn visit_str<E: serde::de::Error>(self, value: &str) -> Result<Self::Value, E> {
                if value == "auto" {
                    Ok(CheckEvery::Auto)
                } else {
                    Err(E::invalid_value(serde::de::Unexpected::Str(value), &self))
                }
            }

            fn visit_u64<E: serde::de::Error>(self, value: u64) -> Result<Self::Value, E> {
                if value > 0 {
                    Ok(CheckEvery::Fixed(value))
                } else {
                    Err(E::invalid_value(
                        serde::de::Unexpected::Unsigned(value),
                        &self,
                    ))
                }
            }

            fn visit_i64<E: serde::de::Error>(self, value: i64) -> Result<Self::Value, E> {
                match u64::try_from(value) {
                    Ok(value) => self.visit_u64(value),
                    Err(_) => Err(E::invalid_value(
                        serde::de::Unexpected::Signed(value),
                        &self,
                    )),
                }
            }
        }
        deserializer.deserialize_any(Visitor)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct Stop {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub target: Option<String>,
    pub max_iterations: u64,
    pub check_every: CheckEvery,
}
impl Default for Stop {
    fn default() -> Self {
        Self {
            target: None,
            max_iterations: 1_000_000,
            check_every: CheckEvery::Auto,
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Parallel {
    pub chance_depth: u32,
    pub min_children: usize,
}
impl Default for Parallel {
    fn default() -> Self {
        Self {
            chance_depth: 2,
            min_children: 12,
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub struct Solver<S = StorageChoice> {
    pub iso_merging: bool,
    pub storage: S,
    #[serde(default = "default_cfr_precision")]
    pub cfr_precision: CfrPrecision,
    pub algorithm: Algorithm,
    pub stop: Stop,
    pub parallel: Parallel,
}
fn default_cfr_precision() -> CfrPrecision {
    CfrPrecision::F32
}
impl<S: Default> Default for Solver<S> {
    fn default() -> Self {
        Self {
            iso_merging: true,
            storage: S::default(),
            cfr_precision: default_cfr_precision(),
            algorithm: Algorithm::default(),
            stop: Stop::default(),
            parallel: Parallel::default(),
        }
    }
}
#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default, deny_unknown_fields)]
pub struct Output {
    pub solution_streets: SolutionStreets,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Settings<S = StorageChoice> {
    pub solver: Solver<S>,
    pub output: Output,
}

impl Settings<StorageChoice> {
    pub(crate) fn with_storage(self, storage: Storage) -> Settings<Storage> {
        Settings {
            solver: Solver {
                iso_merging: self.solver.iso_merging,
                storage,
                cfr_precision: self.solver.cfr_precision,
                algorithm: self.solver.algorithm,
                stop: self.solver.stop,
                parallel: self.solver.parallel,
            },
            output: self.output,
        }
    }
}

fn invalid(key: &str, message: impl Into<String>) -> SpotError {
    SpotError::new(Code::NLH003, key, message)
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
fn section<'a>(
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
fn decode<T: serde::de::DeserializeOwned>(value: toml::Value, key: &str) -> Result<T, SpotError> {
    value.try_into().map_err(|e| invalid(key, e.to_string()))
}

fn field<T: serde::de::DeserializeOwned>(
    table: &toml::Table,
    name: &str,
    path: &str,
    default: T,
    valid_type: fn(&toml::Value) -> bool,
) -> Result<T, SpotError> {
    match table.get(name) {
        None => Ok(default),
        Some(value) if valid_type(value) => decode(value.clone(), path),
        Some(_) => Err(SpotError::new(Code::NLH002, path, "wrong TOML type")),
    }
}
fn number(value: &toml::Value) -> bool {
    value.is_float() || value.is_integer()
}

fn check_every(table: &toml::Table) -> Result<CheckEvery, SpotError> {
    const PATH: &str = "solver.stop.check_every";
    match table.get("check_every") {
        None => Ok(CheckEvery::Auto),
        Some(toml::Value::String(value)) if value == "auto" => Ok(CheckEvery::Auto),
        Some(toml::Value::Integer(value)) if *value > 0 => Ok(CheckEvery::Fixed(*value as u64)),
        Some(toml::Value::Integer(_)) => Err(invalid(PATH, "must be positive")),
        Some(_) => Err(SpotError::new(
            Code::NLH002,
            PATH,
            "expected a positive integer or the string \"auto\"",
        )),
    }
}
fn parameter(table: &toml::Table, name: &str, default: f64) -> Result<f64, SpotError> {
    let path = format!("solver.algorithm.{name}");
    let value = field(table, name, &path, default, number)?;
    if value.is_finite() {
        Ok(value)
    } else {
        Err(invalid(&path, "must be finite"))
    }
}

impl Settings {
    pub fn parse(
        spot: &Spot,
        solver: &toml::Table,
        output: &toml::Table,
    ) -> Result<Self, SpotError> {
        if spot.product != Product::HuPostflop {
            return Err(SpotError::new(
                Code::NLH005,
                "spot",
                "P1 settings require a HU postflop spot",
            ));
        }
        keys(
            spot,
            solver,
            "solver",
            &[
                "iso_merging",
                "storage",
                "cfr_precision",
                "algorithm",
                "stop",
                "parallel",
            ],
            &["kind", "bunching", "leaves", "values"],
        )?;
        keys(
            spot,
            output,
            "output",
            &["solution_streets"],
            &["probability_encoding", "action_ev"],
        )?;
        if let Some(t) = section(solver, "stop", "solver.stop")? {
            keys(
                spot,
                t,
                "solver.stop",
                &["target", "max_iterations", "check_every"],
                &[],
            )?;
        }
        if let Some(t) = section(solver, "parallel", "solver.parallel")? {
            keys(
                spot,
                t,
                "solver.parallel",
                &["chance_depth", "min_children"],
                &[],
            )?;
        }
        let mut settings = Solver {
            iso_merging: field(
                solver,
                "iso_merging",
                "solver.iso_merging",
                true,
                toml::Value::is_bool,
            )?,
            storage: field(
                solver,
                "storage",
                "solver.storage",
                StorageChoice::default(),
                toml::Value::is_str,
            )?,
            cfr_precision: field(
                solver,
                "cfr_precision",
                "solver.cfr_precision",
                default_cfr_precision(),
                toml::Value::is_str,
            )?,
            ..Solver::default()
        };
        // Resolve only after storage is known, including an omitted algorithm section.
        let default_reset = settings.storage == StorageChoice::I16;
        if let Algorithm::Dcfr { pow4_reset, .. } = &mut settings.algorithm {
            *pow4_reset = default_reset;
        }
        if let Some(t) = section(solver, "algorithm", "solver.algorithm")? {
            let schedule = t
                .get("schedule")
                .map(|v| {
                    v.as_str().ok_or_else(|| {
                        SpotError::new(
                            Code::NLH002,
                            "solver.algorithm.schedule",
                            "expected a string",
                        )
                    })
                })
                .transpose()?
                .unwrap_or("dcfr");
            let allowed: &[&str] = match schedule {
                "vanilla" | "cfr-plus" | "linear-cfr" => &["schedule"],
                "dcfr" => &["schedule", "alpha", "beta", "gamma", "pow4_reset"],
                "hs-dcfr" => &["schedule", "gamma0"],
                _ => {
                    return Err(invalid(
                        "solver.algorithm.schedule",
                        "expected vanilla, cfr-plus, dcfr, linear-cfr or hs-dcfr",
                    ));
                }
            };
            keys(spot, t, "solver.algorithm", allowed, &[])?;
            settings.algorithm = match schedule {
                "vanilla" => Algorithm::Vanilla,
                "cfr-plus" => Algorithm::CfrPlus,
                "linear-cfr" => Algorithm::LinearCfr,
                "dcfr" => Algorithm::Dcfr {
                    alpha: parameter(t, "alpha", alpha())?,
                    beta: parameter(t, "beta", beta())?,
                    gamma: parameter(t, "gamma", gamma())?,
                    pow4_reset: field(
                        t,
                        "pow4_reset",
                        "solver.algorithm.pow4_reset",
                        default_reset,
                        toml::Value::is_bool,
                    )?,
                },
                "hs-dcfr" => Algorithm::HsDcfr {
                    gamma0: parameter(t, "gamma0", gamma0())?,
                },
                _ => unreachable!("validated schedule"),
            };
        }
        if let Some(t) = section(solver, "stop", "solver.stop")? {
            settings.stop = Stop {
                target: field(t, "target", "solver.stop.target", None, toml::Value::is_str)?,
                max_iterations: field(
                    t,
                    "max_iterations",
                    "solver.stop.max_iterations",
                    settings.stop.max_iterations,
                    toml::Value::is_integer,
                )?,
                check_every: check_every(t)?,
            };
        }
        if let Some(t) = section(solver, "parallel", "solver.parallel")? {
            settings.parallel = Parallel {
                chance_depth: field(
                    t,
                    "chance_depth",
                    "solver.parallel.chance_depth",
                    settings.parallel.chance_depth,
                    toml::Value::is_integer,
                )?,
                min_children: field(
                    t,
                    "min_children",
                    "solver.parallel.min_children",
                    settings.parallel.min_children,
                    toml::Value::is_integer,
                )?,
            };
        }
        let output = Output {
            solution_streets: field(
                output,
                "solution_streets",
                "output.solution_streets",
                SolutionStreets::default(),
                toml::Value::is_str,
            )?,
        };
        for (key, value) in [
            ("solver.stop.max_iterations", settings.stop.max_iterations),
            (
                "solver.parallel.min_children",
                settings.parallel.min_children as u64,
            ),
        ] {
            if value == 0 {
                return Err(invalid(key, "must be positive"));
            }
        }
        if let Some(target) = &settings.stop.target {
            resolve_target(spot, target)?;
        }
        Ok(Self {
            solver: settings,
            output,
        })
    }
}

/// Absolute exploitability (NashConv / 2) threshold, in BB or prize units.
pub fn resolve_target(spot: &Spot, target: &str) -> Result<f64, SpotError> {
    let tournament = matches!(
        spot.economics.utility,
        economics::UtilityConfig::TournamentIcm { .. }
    );
    let amount_and_basis = if tournament {
        let economics::UtilityConfig::TournamentIcm { payouts, .. } = &spot.economics.utility
        else {
            unreachable!()
        };
        target
            .strip_suffix("%prizes")
            .map(|s| (s, payouts.iter().sum::<f64>() / 100.0))
    } else {
        target
            .strip_suffix("%pot")
            .map(|s| (s, spot.table.setup.scale().to_bb(spot.context.pot) / 100.0))
            .or_else(|| target.strip_suffix("bb").map(|s| (s, 1.0)))
    };
    if let Some((s, basis)) = amount_and_basis {
        let mut parts = s.split('.');
        let digits = |s: &str| !s.is_empty() && s.bytes().all(|c| c.is_ascii_digit());
        let decimal = digits(parts.next().unwrap_or_default())
            && parts.next().is_none_or(digits)
            && parts.next().is_none();
        if decimal && let Ok(value) = s.parse::<f64>() {
            let threshold = value * basis;
            if value > 0.0 && threshold.is_finite() && threshold > 0.0 {
                return Ok(threshold);
            }
        }
    }
    Err(invalid(
        "solver.stop.target",
        "expected a positive plain-decimal target: cash N%pot or Nbb, tournament N%prizes",
    ))
}

/// Stateless normalization hook. Parsing is also available through `Settings::parse`.
pub struct P1Sections;
impl ProductSections for P1Sections {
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
        let mut solver = table(&settings.solver)?;
        for key in ["algorithm", "stop", "parallel"] {
            let item = solver.remove(key).expect("serialized solver section");
            let nested = item.into_table().expect("serialized solver table");
            solver.insert(key, toml_edit::Item::Table(nested));
        }
        Ok((solver, table(&settings.output)?))
    }
}

/// Common rules carry actor-specific constants from the original line.
#[derive(Clone, Debug)]
pub struct NlhStreetRules {
    pub rules: Vec<Rule<TreeVar>>,
    pub players: PerPlayer<PostflopPlayer>,
}

impl Default for NlhStreetRules {
    fn default() -> Self {
        let player = |seat, position: &str| PostflopPlayer {
            seat: nlh::SeatId(seat),
            position: position.into(),
            preflop: spot::PreflopFacts {
                limpers: 0,
                flats: 0,
                squeeze: false,
                open_cold_calls: 0,
                preflop_participant: false,
                in_position_to_last_aggressor: false,
                last_preflop_aggressor_position: String::new(),
            },
        };
        Self {
            rules: Vec::new(),
            players: PerPlayer::new(player(0, "BB"), player(1, "BTN")),
        }
    }
}

/// Lower the validated IR without I/O or allocating a game tree.
/// The u32 builder boundary is checked for the largest possible terminal pot.
pub fn lower<S>(spot: &Spot, settings: &Settings<S>) -> Result<PostflopConfig, SpotError> {
    if spot.product != Product::HuPostflop {
        return Err(SpotError::new(
            Code::NLH005,
            "spot",
            "P1 requires a HU postflop spot",
        ));
    }
    let oop = spot
        .context
        .oop
        .as_ref()
        .ok_or_else(|| invalid("spot", "missing OOP"))?;
    let ip = spot
        .context
        .ip
        .as_ref()
        .ok_or_else(|| invalid("spot", "missing IP"))?;
    let stack = spot
        .context
        .effective_stack
        .ok_or_else(|| invalid("spot", "missing effective stack"))?
        .0;
    let pot = spot.context.pot.0;
    if stack
        .checked_mul(2)
        .and_then(|s| s.checked_add(pot))
        .is_none_or(|s| s > u32::MAX as u64)
    {
        return Err(invalid(
            "spot",
            "pot plus twice the effective stack exceeds the P1 u32 chip limit",
        ));
    }
    let street = |street| -> Result<StreetTree, SpotError> {
        Ok(StreetTree {
            nlh_rules: Box::new(NlhStreetRules {
                rules: spot
                    .tree
                    .compiled
                    .rules
                    .iter()
                    .filter(|r| r.street == street && street >= spot.context.street)
                    .cloned()
                    .collect(),
                players: PerPlayer::new(oop.clone(), ip.clone()),
            }),
        })
    };
    Ok(PostflopConfig {
        board: spot.context.board.clone(),
        ranges: PerPlayer::new(
            spot.ranges[oop.seat].range.clone(),
            spot.ranges[ip.seat].range.clone(),
        ),
        pot: Chips(pot as u32),
        effective_stack: Chips(stack as u32),
        streets: PerStreet {
            flop: street(Street::Flop)?,
            turn: street(Street::Turn)?,
            river: street(Street::River)?,
        },
        min_bet: Chips(spot.table.setup.nominal_big_blind.0 as u32),
        chip_rounding: spot.table.setup.chip_rounding,
        scale: spot.table.setup.scale(),
        iso_merging: settings.solver.iso_merging,
        profile_suit_perms: None,
        track_node_info: true,
        preflop_aggressor: spot.context.previous_street_aggressor.and_then(|s| {
            if s == oop.seat {
                Some(Player::P0)
            } else if s == ip.seat {
                Some(Player::P1)
            } else {
                None
            }
        }),
    })
}

pub(crate) struct NlhContext<'a> {
    pub common: nlh::script::RuleContext,
    pub player: &'a PostflopPlayer,
}
impl VarSource<TreeVar> for NlhContext<'_> {
    fn value(&self, var: TreeVar) -> Value {
        use TreeVar::*;
        let facts = &self.player.preflop;
        match var {
            Position => Value::Text(position_text(&self.player.position)),
            Limpers => Value::Number(facts.limpers.into()),
            Flats => Value::Number(facts.flats.into()),
            Squeeze => Value::Bool(facts.squeeze),
            OpenColdCalls => Value::Number(facts.open_cold_calls.into()),
            PreflopParticipant => Value::Bool(facts.preflop_participant),
            InPositionToLastAggressor => Value::Bool(facts.in_position_to_last_aggressor),
            LastPreflopAggressorPosition => {
                Value::Text(position_text(&facts.last_preflop_aggressor_position))
            }
            _ => {
                use nlh::script::PostflopVar as P;
                let old = match var {
                    Aggressions => P::Aggressions,
                    Raises => P::Raises,
                    Unopened => P::Unopened,
                    Players => P::Players,
                    FlopPlayers => P::FlopPlayers,
                    InPosition => P::InPosition,
                    Spr => P::Spr,
                    Pot => P::Pot,
                    ToCall => P::ToCall,
                    FacingPct => P::FacingPct,
                    Cbet => P::Cbet,
                    Donk => P::Donk,
                    BoardCards => P::BoardCards,
                    BoardSuits => P::BoardSuits,
                    BoardRanks => P::BoardRanks,
                    StraightRanks => P::StraightRanks,
                    Paired => P::Paired,
                    Monotone => P::Monotone,
                    TwoTone => P::TwoTone,
                    Rainbow => P::Rainbow,
                    FlushPossible => P::FlushPossible,
                    StraightPossible => P::StraightPossible,
                    HighCard => P::HighCard,
                    LowCard => P::LowCard,
                    _ => unreachable!("handled above"),
                };
                self.common.value(old)
            }
        }
    }
}
fn position_text(text: &str) -> &'static str {
    match text {
        "BTN" => "BTN",
        "SB" => "SB",
        "BB" => "BB",
        "CO" => "CO",
        "HJ" => "HJ",
        "LJ" => "LJ",
        "UTG" => "UTG",
        "UTG1" => "UTG1",
        "UTG2" => "UTG2",
        "" => "",
        _ => unreachable!("Spot IR has a canonical position"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    #[test]
    fn preflop_only_keys_get_the_other_product_error() {
        let base = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 2\nstack = 100\n[spot]\nline = 'BTN r2.5, BB c'\nboard = 'Ks 7h 2d'\n[ranges]\nBTN = 'AA'\nBB = 'QQ'\n";
        for (section, key) in [
            ("[solver]\nbunching = false", "solver.bunching"),
            ("[solver.leaves]", "solver.leaves"),
            ("[solver.values]", "solver.values"),
            ("[output]\naction_ev = false", "output.action_ev"),
        ] {
            let raw = format!("{base}{section}");
            let doc = spot::Document::parse(&raw, Path::new("input.toml")).unwrap();
            let error = Settings::parse(&doc.spot, &doc.solver, &doc.output).unwrap_err();
            assert_eq!(
                error,
                SpotError::new(
                    Code::NLH002,
                    key,
                    "this spot is solved by P1 (HU Postflop); this key belongs to the other product",
                )
            );
        }
    }
}
