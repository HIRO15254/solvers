//! Indexed, read-only strategy artifacts for multiway preflop solves.
//!
//! The fixed-width strategy index is bounded at 2 GiB, metadata at 4 GiB
//! uncompressed, and the complete uncompressed payload at 64 GiB. Writers
//! stream metadata and the index to an atomic temporary file; readers page
//! strategies in groups of at most [`MWSOL_MAX_PAGE_LIMIT`].

use std::collections::BTreeSet;
use std::fs::File;
use std::io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::ops::Range;
use std::path::Path;

use serde::{Deserialize, Serialize};
use zstd::stream::raw::Operation;

use crate::metrics::MULTIWAY_SCHEMA_VERSION;
use runfiles::{config_hash, config_hash_hex};

pub const MWSOL_HEADER_LEN: usize = 8 + 2 + 32 + 32 + 8 + 8 + 8 + 8 + 8 + 32 + 32;
pub const MWSOL_FORMAT_VERSION: u16 = 10;
pub const MWSOL_MAX_PAGE_LIMIT: usize = 4096;
const MWSOL_U16_DENOMINATOR: u16 = u16::MAX;
const MWSOL_INDEX_ENTRY_LEN: usize = 16 + 1 + 1 + 1 + 4 * 4 + 8 + 8 + 8 + 32 + 1;
/// An index entry is fixed-width and readers validate it without retaining
/// the complete index. Keep the accepted index itself within a documented
/// byte budget instead of imposing an unrelated round-number block count.
const MAX_STRATEGY_INDEX_BYTES: u64 = 2 * 1024 * 1024 * 1024;
/// Bound the amount of index data retained while writing.  The index remains
/// in its on-disk position before the frames, so a completed chunk is flushed
/// with one seek and the payload writer resumes at its append position.
const MWSOL_INDEX_CHUNK_BYTES: usize = 64 * 1024;
const MAGIC: &[u8; 8] = b"SLVRMWSL";
const MAX_METADATA_UNCOMPRESSED_BYTES: u64 = 4 * 1024 * 1024 * 1024;
const MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES: u64 = 16 * 1024 * 1024;
const MAX_TOTAL_UNCOMPRESSED_BYTES: u64 = 64 * 1024 * 1024 * 1024;
const MAX_STRATEGY_BLOCKS: u64 = MAX_STRATEGY_INDEX_BYTES / MWSOL_INDEX_ENTRY_LEN as u64;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
pub struct MultiwayStrategyKey {
    pub history: [u8; 16],
    pub actor: u8,
    pub street: u8,
    pub active_opponents: u8,
    /// Full private recall. Entries after the current street hold the
    /// solver's unreached-bucket sentinel (`u32::MAX`), never zero.
    pub bucket_path: [u32; 4],
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct MultiwayHistoryAction {
    pub actor: u8,
    pub action_index: u32,
    pub action: String,
}

/// One edge in the compact public action-history trie. The root is implicit.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct MultiwayHistoryNode {
    pub key: [u8; 16],
    pub parent: [u8; 16],
    pub actor: u8,
    pub action_index: u32,
    pub action: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum MultiwayPublicAction {
    Fold,
    Check,
    Call {
        amount_chips: u64,
        all_in: bool,
    },
    BetTo {
        amount_chips: u64,
        all_in: bool,
        full_raise: bool,
    },
    RaiseTo {
        amount_chips: u64,
        all_in: bool,
        full_raise: bool,
    },
}

impl MultiwayPublicAction {
    pub fn label(&self) -> String {
        match self {
            Self::Fold => "fold".into(),
            Self::Check => "check".into(),
            Self::Call {
                amount_chips,
                all_in,
            } => format!(
                "call:{amount_chips}{}",
                if *all_in { ":all-in" } else { "" }
            ),
            Self::BetTo {
                amount_chips,
                all_in,
                ..
            } => format!(
                "bet-to:{amount_chips}{}",
                if *all_in { ":all-in" } else { "" }
            ),
            Self::RaiseTo {
                amount_chips,
                all_in,
                ..
            } => format!(
                "raise-to:{amount_chips}{}",
                if *all_in { ":all-in" } else { "" }
            ),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct MultiwayPublicState {
    pub history: [u8; 16],
    pub street: u8,
    pub actor: Option<u8>,
    pub pot_chips: u64,
    pub remaining_stacks_chips: Vec<u64>,
    pub legal_actions: Vec<MultiwayPublicAction>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct MultiwayStrategyBlock {
    pub key: MultiwayStrategyKey,
    /// Structured labels such as `fold`, `call`, and `raise-to:2500`.
    pub actions: Vec<String>,
    pub probabilities: Vec<f32>,
    /// Acting seat's values in action order, or empty if undefined.
    pub action_ev: Vec<f32>,
}

impl MultiwayStrategyBlock {
    /// Value of the class under its saved (possibly quantized) probabilities.
    pub fn ev(&self) -> Option<f64> {
        (!self.action_ev.is_empty()).then(|| {
            self.probabilities
                .iter()
                .zip(&self.action_ev)
                .map(|(&p, &v)| f64::from(p) * f64::from(v))
                .sum()
        })
    }
}

/// Per-frame representation used by [`write_trunk_mwsol_with`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MwsolStorage {
    F32,
    /// Quantize probabilities to unsigned 16-bit fixed point.
    U16,
}

#[derive(Serialize, Deserialize)]
enum FrameBlock<P = Vec<f32>> {
    F32 {
        key: MultiwayStrategyKey,
        probabilities: P,
        action_ev: P,
    },
    U16 {
        key: MultiwayStrategyKey,
        quantized: Vec<u16>,
        action_ev: P,
    },
}

impl<'a> FrameBlock<&'a [f32]> {
    fn from_block(block: &'a MultiwayStrategyBlock, storage: MwsolStorage) -> Self {
        match storage {
            MwsolStorage::F32 => Self::F32 {
                key: block.key,
                probabilities: &block.probabilities,
                action_ev: &block.action_ev,
            },
            MwsolStorage::U16 => Self::U16 {
                key: block.key,
                quantized: quantize_u16(&block.probabilities),
                action_ev: &block.action_ev,
            },
        }
    }
}

impl FrameBlock {
    fn into_block(self, actions: Vec<String>) -> Result<MultiwayStrategyBlock, MwSolError> {
        let (key, probabilities, action_ev) = match self {
            Self::F32 {
                key,
                probabilities,
                action_ev,
            } => {
                validate_f32_probabilities(key, &probabilities)?;
                (key, probabilities, action_ev)
            }
            Self::U16 {
                key,
                quantized,
                action_ev,
            } => {
                let sum: u64 = quantized.iter().map(|&value| u64::from(value)).sum();
                if sum != u64::from(MWSOL_U16_DENOMINATOR) {
                    return Err(MwSolError::InvalidStrategy(key));
                }
                let probabilities = quantized
                    .into_iter()
                    .map(|value| f32::from(value) / f32::from(MWSOL_U16_DENOMINATOR))
                    .collect();
                (key, probabilities, action_ev)
            }
        };
        Ok(MultiwayStrategyBlock {
            key,
            actions,
            probabilities,
            action_ev,
        })
    }
}

/// Largest-remainder quantization with stable index tie-breaking.
fn quantize_largest_remainder(probabilities: &[f32], denominator: u64) -> Vec<u64> {
    let sum: f64 = probabilities.iter().map(|&p| f64::from(p)).sum();
    if probabilities.is_empty() || sum <= 0.0 || !sum.is_finite() {
        return vec![0; probabilities.len()];
    }

    let denominator_f64 = denominator as f64;
    let mut quantized = Vec::with_capacity(probabilities.len());
    let mut fractions = Vec::with_capacity(probabilities.len());
    let mut floor_sum = 0u64;
    for (index, &probability) in probabilities.iter().enumerate() {
        let scaled = f64::from(probability) / sum * denominator_f64;
        let floor = scaled.floor() as u64;
        floor_sum = floor_sum.saturating_add(floor);
        quantized.push(floor);
        fractions.push((index, scaled - floor as f64));
    }

    let remainder = denominator
        .saturating_sub(floor_sum)
        .min(quantized.len() as u64);
    fractions.sort_by(|&(index_a, fraction_a), &(index_b, fraction_b)| {
        fraction_b
            .partial_cmp(&fraction_a)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| index_a.cmp(&index_b))
    });
    for &(index, _) in fractions.iter().take(remainder as usize) {
        quantized[index] += 1;
    }
    quantized
}

/// Quantizes a distribution to unsigned fixed point with denominator 65,535.
fn quantize_u16(probabilities: &[f32]) -> Vec<u16> {
    quantize_largest_remainder(probabilities, u64::from(MWSOL_U16_DENOMINATOR))
        .into_iter()
        .map(|value| value.min(u64::from(MWSOL_U16_DENOMINATOR)) as u16)
        .collect()
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TrunkEvaluation {
    pub nash_conv: f64,
    pub held_nash_conv: f64,
    pub auxiliary_nash_conv: f64,
    pub auxiliary_held_nash_conv: f64,
    pub seats: Vec<crate::trunk::l1::SeatEvaluation>,
    pub seconds: f64,
}

impl From<&crate::trunk::l1::Evaluation> for TrunkEvaluation {
    fn from(value: &crate::trunk::l1::Evaluation) -> Self {
        Self {
            nash_conv: value.nash_conv,
            held_nash_conv: value.held_nash_conv,
            auxiliary_nash_conv: value.auxiliary_nash_conv,
            auxiliary_held_nash_conv: value.auxiliary_held_nash_conv,
            seats: value.seats.clone(),
            seconds: value.seconds,
        }
    }
}

/// Providers used at the flop, turn and river boundaries of a trunk solution.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct ValueProviders {
    pub flop: crate::trunk::l0::FlopValues,
    pub turn: crate::trunk::l0::FlopProvider,
    pub river: crate::trunk::l0::FlopProvider,
}

impl ValueProviders {
    pub(crate) fn new(flop: crate::trunk::l0::FlopValues) -> Self {
        use crate::trunk::l0::FlopProvider::Joint;
        Self {
            flop,
            turn: Joint,
            river: Joint,
        }
    }
}

impl Default for ValueProviders {
    /// Default required by Serde for the skipped field in the metadata tuple's first element.
    fn default() -> Self {
        Self::new(crate::trunk::l0::FlopValues::JOINT)
    }
}

/// Identity and measurements specific to a preflop trunk solution.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct TrunkSolutionMetadata {
    pub iterations: u64,
    pub pass1_iterations: u64,
    pub evaluation: Option<TrunkEvaluation>,
    pub wall_secs: f64,
    pub evaluation_boards: usize,
    pub evaluation_seed: u64,
    pub card_spec: String,
    pub leaf_groups: String,
    pub pass1_profile_hash: Option<[u8; 32]>,
    pub flop_groups_id: String,
    pub ehs2_hash: Option<[u8; 32]>,
    pub source_identity: [u8; 32],
    pub t2_hash: [u8; 32],
    pub t3_hash: [u8; 32],
    pub t3_samples: u64,
    pub t3_seed: u64,
    pub k4_samples: usize,
    pub k4_min_samples: usize,
    pub alpha: f64,
    pub beta: f64,
    pub gamma: f64,
    pub eval_every: u64,
    pub action_ev: bool,
    /// Stored separately as the second element of the trunk metadata tuple.
    #[serde(skip)]
    pub value_providers: ValueProviders,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct MultiwaySolutionMetadata {
    pub schema_version: u16,
    pub config_toml: String,
    pub config_fingerprint: [u8; 32],
    pub game_fingerprint: [u8; 32],
    pub algorithm_fingerprint: [u8; 32],
    pub abstraction_fingerprint: [u8; 32],
    pub configuration_fingerprint: [u8; 32],
    pub stop_status: String,
    pub bb_chips: u64,
    /// Strictly key-sorted compact trie; shared by all preflop classes.
    pub histories: Vec<MultiwayHistoryNode>,
    pub public_states: Vec<MultiwayPublicState>,
    pub trunk: TrunkSolutionMetadata,
}

// The v8 wire layout includes the method tag before the public metadata.
#[derive(Serialize)]
struct TrunkMetadataRef<'a> {
    method: &'static str,
    schema_version: u16,
    config_toml: &'a str,
    config_fingerprint: [u8; 32],
    game_fingerprint: [u8; 32],
    algorithm_fingerprint: [u8; 32],
    abstraction_fingerprint: [u8; 32],
    configuration_fingerprint: [u8; 32],
    stop_status: &'a str,
    bb_chips: u64,
    histories: &'a [MultiwayHistoryNode],
    public_states: &'a [MultiwayPublicState],
    trunk: &'a TrunkSolutionMetadata,
}

impl<'a> TrunkMetadataRef<'a> {
    fn new(solution: &'a MultiwaySolution, trunk: &'a TrunkSolutionMetadata) -> Self {
        Self {
            method: "trunk-dcfr",
            schema_version: solution.schema_version,
            config_toml: &solution.config_toml,
            config_fingerprint: solution.config_fingerprint,
            game_fingerprint: solution.game_fingerprint,
            algorithm_fingerprint: solution.algorithm_fingerprint,
            abstraction_fingerprint: solution.abstraction_fingerprint,
            configuration_fingerprint: solution.configuration_fingerprint,
            stop_status: &solution.stop_status,
            bb_chips: solution.bb_chips,
            histories: &solution.histories,
            public_states: &solution.public_states,
            trunk,
        }
    }
}

#[derive(Deserialize)]
struct TrunkMetadataWire {
    method: String,
    schema_version: u16,
    config_toml: String,
    config_fingerprint: [u8; 32],
    game_fingerprint: [u8; 32],
    algorithm_fingerprint: [u8; 32],
    abstraction_fingerprint: [u8; 32],
    configuration_fingerprint: [u8; 32],
    stop_status: String,
    bb_chips: u64,
    histories: Vec<MultiwayHistoryNode>,
    public_states: Vec<MultiwayPublicState>,
    trunk: TrunkSolutionMetadata,
}

impl TryFrom<TrunkMetadataWire> for MultiwaySolutionMetadata {
    type Error = MwSolError;

    fn try_from(wire: TrunkMetadataWire) -> Result<Self, Self::Error> {
        if wire.method != "trunk-dcfr" {
            return Err(MwSolError::InvalidSolutionMetadata);
        }
        Ok(Self {
            schema_version: wire.schema_version,
            config_toml: wire.config_toml,
            config_fingerprint: wire.config_fingerprint,
            game_fingerprint: wire.game_fingerprint,
            algorithm_fingerprint: wire.algorithm_fingerprint,
            abstraction_fingerprint: wire.abstraction_fingerprint,
            configuration_fingerprint: wire.configuration_fingerprint,
            stop_status: wire.stop_status,
            bb_chips: wire.bb_chips,
            histories: wire.histories,
            public_states: wire.public_states,
            trunk: wire.trunk,
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct MultiwaySolution {
    pub schema_version: u16,
    pub config_toml: String,
    pub config_fingerprint: [u8; 32],
    pub game_fingerprint: [u8; 32],
    pub algorithm_fingerprint: [u8; 32],
    pub abstraction_fingerprint: [u8; 32],
    pub configuration_fingerprint: [u8; 32],
    pub stop_status: String,
    pub bb_chips: u64,
    /// Strictly key-sorted compact trie; shared by all preflop classes.
    pub histories: Vec<MultiwayHistoryNode>,
    pub public_states: Vec<MultiwayPublicState>,
    /// Must be strictly sorted by `key`.
    pub strategies: Vec<MultiwayStrategyBlock>,
}

impl MultiwaySolutionMetadata {
    pub fn state(&self, key: [u8; 16]) -> Option<&MultiwayPublicState> {
        self.public_states
            .binary_search_by_key(&key, |s| s.history)
            .ok()
            .map(|i| &self.public_states[i])
    }

    pub fn edge(&self, key: [u8; 16]) -> Option<&MultiwayHistoryNode> {
        self.histories
            .binary_search_by_key(&key, |edge| edge.key)
            .ok()
            .map(|i| &self.histories[i])
    }

    pub fn child(&self, parent: [u8; 16], actor: u8, action: u32) -> Option<&MultiwayHistoryNode> {
        self.edge(history_child(parent, actor, action))
    }

    pub fn resolve_history(&self, key: [u8; 16]) -> Option<Vec<MultiwayHistoryAction>> {
        resolve_history(&self.histories, key)
    }

    fn actions_for_strategy(&self, key: MultiwayStrategyKey) -> Result<Vec<String>, MwSolError> {
        Ok(public_state_for_strategy(&self.public_states, key)?
            .legal_actions
            .iter()
            .map(MultiwayPublicAction::label)
            .collect())
    }

    fn validate(&self) -> Result<(), MwSolError> {
        if self.trunk.action_ev && self.trunk.evaluation.is_none() {
            return Err(MwSolError::InvalidSolutionMetadata);
        }
        validate_metadata_fields(self.schema_version, &self.histories)?;
        validate_identity(
            SolutionIdentity {
                config_toml: &self.config_toml,
                config_fingerprint: self.config_fingerprint,
                game_fingerprint: self.game_fingerprint,
                algorithm_fingerprint: self.algorithm_fingerprint,
                configuration_fingerprint: self.configuration_fingerprint,
                stop_status: &self.stop_status,
                bb_chips: self.bb_chips,
            },
            !self.public_states.is_empty(),
        )?;
        validate_public_states(&self.histories, &self.public_states)
    }
}

fn public_state_for_strategy(
    public_states: &[MultiwayPublicState],
    key: MultiwayStrategyKey,
) -> Result<&MultiwayPublicState, MwSolError> {
    public_states
        .binary_search_by_key(&key.history, |state| state.history)
        .ok()
        .map(|index| &public_states[index])
        .filter(|state| state.actor == Some(key.actor))
        .ok_or(MwSolError::InvalidPublicStates)
}
impl MultiwaySolution {
    pub fn strategy(&self, key: MultiwayStrategyKey) -> Option<&MultiwayStrategyBlock> {
        self.strategies
            .binary_search_by_key(&key, |block| block.key)
            .ok()
            .map(|index| &self.strategies[index])
    }

    pub fn resolve_history(&self, key: [u8; 16]) -> Option<Vec<MultiwayHistoryAction>> {
        resolve_history(&self.histories, key)
    }

    fn validate(&self, trunk: &TrunkSolutionMetadata) -> Result<(), MwSolError> {
        validate_metadata_fields(self.schema_version, &self.histories)?;
        validate_identity(
            SolutionIdentity {
                config_toml: &self.config_toml,
                config_fingerprint: self.config_fingerprint,
                game_fingerprint: self.game_fingerprint,
                algorithm_fingerprint: self.algorithm_fingerprint,
                configuration_fingerprint: self.configuration_fingerprint,
                stop_status: &self.stop_status,
                bb_chips: self.bb_chips,
            },
            !self.public_states.is_empty(),
        )?;
        validate_public_states(&self.histories, &self.public_states)?;
        let mut previous_key = None;
        let mut cached_public_node = None;
        let mut expected_actions = Vec::new();
        let mut has_action_ev = false;
        for block in &self.strategies {
            if !is_preflop_key(block.key) {
                return Err(MwSolError::InvalidSolutionMetadata);
            }
            validate_strategy_order(previous_key, block.key)?;
            validate_strategy_key(block.key, &self.histories)?;
            validate_strategy_block(block)?;
            validate_f32_probabilities(block.key, &block.probabilities)?;
            let public_node = (block.key.history, block.key.actor);
            if cached_public_node != Some(public_node) {
                expected_actions.clear();
                expected_actions.extend(
                    public_state_for_strategy(&self.public_states, block.key)?
                        .legal_actions
                        .iter()
                        .map(MultiwayPublicAction::label),
                );
                cached_public_node = Some(public_node);
            }
            if block.actions != expected_actions {
                return Err(MwSolError::InvalidStrategy(block.key));
            }
            previous_key = Some(block.key);
            has_action_ev |= !block.action_ev.is_empty();
        }
        if trunk.action_ev != has_action_ev || (has_action_ev && trunk.evaluation.is_none()) {
            return Err(MwSolError::InvalidSolutionMetadata);
        }
        Ok(())
    }
}
struct SolutionIdentity<'a> {
    config_toml: &'a str,
    config_fingerprint: [u8; 32],
    game_fingerprint: [u8; 32],
    algorithm_fingerprint: [u8; 32],
    configuration_fingerprint: [u8; 32],
    stop_status: &'a str,
    bb_chips: u64,
}

fn validate_identity(
    identity: SolutionIdentity<'_>,
    has_public_states: bool,
) -> Result<(), MwSolError> {
    if nlh::ChipScale::new(identity.bb_chips).is_none()
        || !spot::stop::StopReason::is_known(identity.stop_status)
    {
        return Err(MwSolError::InvalidSolutionMetadata);
    }
    if !has_public_states {
        return Ok(());
    }
    if identity.config_fingerprint != config_hash(identity.config_toml.as_bytes())
        || identity.game_fingerprint == [0; 32]
        || identity.algorithm_fingerprint == [0; 32]
        || identity.configuration_fingerprint == [0; 32]
    {
        return Err(MwSolError::InvalidSolutionMetadata);
    }
    Ok(())
}

fn validate_public_states(
    histories: &[MultiwayHistoryNode],
    public_states: &[MultiwayPublicState],
) -> Result<(), MwSolError> {
    if public_states
        .windows(2)
        .any(|pair| pair[0].history >= pair[1].history)
        || public_states.iter().any(|state| {
            (state.history != [0; 16]
                && histories
                    .binary_search_by_key(&state.history, |entry| entry.key)
                    .is_err())
                || state.remaining_stacks_chips.is_empty()
                || state.remaining_stacks_chips.len()
                    != public_states[0].remaining_stacks_chips.len()
                || state.actor.is_some_and(|actor| {
                    usize::from(actor) >= state.remaining_stacks_chips.len()
                        || state.legal_actions.is_empty()
                })
        })
    {
        return Err(MwSolError::InvalidPublicStates);
    }
    Ok(())
}

fn resolve_history(
    histories: &[MultiwayHistoryNode],
    mut key: [u8; 16],
) -> Option<Vec<MultiwayHistoryAction>> {
    let mut path = Vec::new();
    while key != [0; 16] {
        let index = histories.binary_search_by_key(&key, |node| node.key).ok()?;
        let node = &histories[index];
        path.push(MultiwayHistoryAction {
            actor: node.actor,
            action_index: node.action_index,
            action: node.action.clone(),
        });
        key = node.parent;
    }
    path.reverse();
    Some(path)
}

fn validate_metadata_fields(
    schema_version: u16,
    histories: &[MultiwayHistoryNode],
) -> Result<(), MwSolError> {
    if schema_version != MULTIWAY_SCHEMA_VERSION {
        return Err(MwSolError::SchemaVersion {
            found: schema_version,
            expected: MULTIWAY_SCHEMA_VERSION,
        });
    }
    validate_histories(histories)
}

fn validate_histories(histories: &[MultiwayHistoryNode]) -> Result<(), MwSolError> {
    if histories.windows(2).any(|pair| pair[0].key >= pair[1].key) {
        return Err(MwSolError::InvalidHistoryTrie);
    }

    // Resolve every parent once. The previous per-node walk back to the root
    // repeated the same ancestry scans and became quadratic on deep trees.
    let mut parents = Vec::with_capacity(histories.len());
    for node in histories {
        if node.key == [0; 16]
            || node.key != history_child(node.parent, node.actor, node.action_index)
            || node.action.is_empty()
        {
            return Err(MwSolError::InvalidHistoryTrie);
        }
        let parent = if node.parent == [0; 16] {
            None
        } else {
            Some(
                histories
                    .binary_search_by_key(&node.parent, |entry| entry.key)
                    .map_err(|_| MwSolError::InvalidHistoryTrie)?,
            )
        };
        parents.push(parent);
    }

    // Each node has at most one parent, so a three-color walk detects cycles
    // in linear time after the parent lookup pass.
    let mut state = vec![0u8; histories.len()];
    let mut path = Vec::new();
    for start in 0..histories.len() {
        if state[start] == 2 {
            continue;
        }
        path.clear();
        let mut current = Some(start);
        while let Some(index) = current {
            match state[index] {
                0 => {
                    state[index] = 1;
                    path.push(index);
                    current = parents[index];
                }
                1 => return Err(MwSolError::InvalidHistoryTrie),
                2 => break,
                _ => unreachable!(),
            }
        }
        for &index in &path {
            state[index] = 2;
        }
    }
    Ok(())
}

fn validate_strategy_key(
    key: MultiwayStrategyKey,
    histories: &[MultiwayHistoryNode],
) -> Result<(), MwSolError> {
    if key.history != [0; 16]
        && histories
            .binary_search_by_key(&key.history, |node| node.key)
            .is_err()
    {
        return Err(MwSolError::InvalidHistoryTrie);
    }
    Ok(())
}

fn validate_strategy_order(
    previous: Option<MultiwayStrategyKey>,
    key: MultiwayStrategyKey,
) -> Result<(), MwSolError> {
    if let Some(previous) = previous {
        if previous >= key {
            return Err(MwSolError::UnsortedIndex);
        }
        // History is the first sort field, so a count change within a history
        // is adjacent even if duplicate classes in different count groups are not.
        if previous.history == key.history && previous.active_opponents != key.active_opponents {
            return Err(MwSolError::InvalidStrategy(key));
        }
    }
    Ok(())
}

fn validate_strategy_block(block: &MultiwayStrategyBlock) -> Result<(), MwSolError> {
    if block.actions.is_empty()
        || block.actions.len() != block.probabilities.len()
        || (!block.action_ev.is_empty() && block.action_ev.len() != block.actions.len())
        || block.action_ev.iter().any(|value| !value.is_finite())
    {
        return Err(MwSolError::InvalidStrategy(block.key));
    }
    Ok(())
}

fn validate_f32_probabilities(
    key: MultiwayStrategyKey,
    probabilities: &[f32],
) -> Result<(), MwSolError> {
    if probabilities
        .iter()
        .any(|probability| !probability.is_finite() || *probability < 0.0)
    {
        return Err(MwSolError::InvalidStrategy(key));
    }
    let sum: f32 = probabilities.iter().sum();
    if (sum - 1.0).abs() > 1e-4 {
        return Err(MwSolError::InvalidStrategy(key));
    }
    Ok(())
}

fn history_child(parent: [u8; 16], actor: u8, action_index: u32) -> [u8; 16] {
    crate::history::HistoryKey(parent)
        .child(actor as usize, action_index as usize)
        .0
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct MwSolHeader {
    pub config_hash: [u8; 32],
    pub abstraction_fingerprint: [u8; 32],
    pub iterations: u64,
    pub metadata_compressed_len: u64,
    pub metadata_uncompressed_len: u64,
    pub strategy_count: u64,
    pub strategy_payload_len: u64,
    pub metadata_checksum: [u8; 32],
    pub index_checksum: [u8; 32],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct MwSolStrategyIndexEntry {
    key: MultiwayStrategyKey,
    action_ev: u8,
    offset: u64,
    compressed_len: u64,
    uncompressed_len: u64,
    checksum: [u8; 32],
}

#[derive(Clone, Debug, PartialEq)]
pub struct MwSolStrategyPage {
    pub cursor: usize,
    pub next_cursor: Option<usize>,
    pub total: usize,
    pub strategies: Vec<MultiwayStrategyBlock>,
}

#[derive(Debug)]
pub struct MwSolReader {
    file: BufReader<File>,
    metadata: MultiwaySolutionMetadata,
    index_start: u64,
    frames_start: u64,
    strategy_count: usize,
    // One cursor per stored public decision, not per private hand.
    decisions: Vec<([u8; 16], usize)>,
}

#[derive(Default)]
struct StrategyReadBuffers {
    index: Vec<u8>,
    compressed: Vec<u8>,
    raw: Vec<u8>,
    context: zstd::zstd_safe::DCtx<'static>,
}

struct CountingHashWriter<W> {
    inner: W,
    written: u64,
    hasher: blake3::Hasher,
}

impl<W> CountingHashWriter<W> {
    fn new(inner: W) -> Self {
        Self {
            inner,
            written: 0,
            hasher: blake3::Hasher::new(),
        }
    }

    fn finish(self) -> (W, u64, [u8; 32]) {
        (self.inner, self.written, *self.hasher.finalize().as_bytes())
    }
}

impl<W: Write> Write for CountingHashWriter<W> {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        let written = self.inner.write(bytes)?;
        self.written = self
            .written
            .checked_add(written as u64)
            .ok_or_else(|| std::io::Error::other("compressed metadata length overflow"))?;
        self.hasher.update(&bytes[..written]);
        Ok(written)
    }

    fn flush(&mut self) -> std::io::Result<()> {
        self.inner.flush()
    }
}

fn checked_strategy_index_len(strategy_count: u64) -> Result<u64, MwSolError> {
    if strategy_count > MAX_STRATEGY_BLOCKS {
        return Err(MwSolError::StrategyCountTooLarge {
            declared: strategy_count,
            limit: MAX_STRATEGY_BLOCKS,
        });
    }
    strategy_count
        .checked_mul(MWSOL_INDEX_ENTRY_LEN as u64)
        .filter(|bytes| *bytes <= MAX_STRATEGY_INDEX_BYTES)
        .ok_or(MwSolError::LengthOverflow)
}

/// Write a preflop trunk artifact with value-provider metadata.
pub fn write_trunk_mwsol_with(
    path: &Path,
    solution: &MultiwaySolution,
    metadata: &TrunkSolutionMetadata,
    storage: MwsolStorage,
) -> Result<(), MwSolError> {
    let strategy_count =
        u64::try_from(solution.strategies.len()).map_err(|_| MwSolError::LengthOverflow)?;
    let index_len = checked_strategy_index_len(strategy_count)?;
    solution.validate(metadata)?;

    let directory = path
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    let mut temporary = tempfile::NamedTempFile::new_in(directory)?;
    temporary.write_all(&[0; MWSOL_HEADER_LEN])?;

    let wire = (
        TrunkMetadataRef::new(solution, metadata),
        metadata.value_providers,
    );
    let metadata_uncompressed_len = u64::try_from(postcard::experimental::serialized_size(&wire)?)
        .map_err(|_| MwSolError::LengthOverflow)?;
    if metadata_uncompressed_len == 0 || metadata_uncompressed_len > MAX_METADATA_UNCOMPRESSED_BYTES
    {
        return Err(MwSolError::MetadataTooLarge {
            declared: metadata_uncompressed_len,
            limit: MAX_METADATA_UNCOMPRESSED_BYTES,
        });
    }
    let counting = CountingHashWriter::new(&mut temporary);
    let encoder = zstd::stream::write::Encoder::new(counting, 3)?;
    // Postcard emits many small writes for a metadata table. Buffer them
    // before crossing into zstd so millions of fields do not each enter
    // the compressor separately.
    let buffered = BufWriter::with_capacity(MWSOL_INDEX_CHUNK_BYTES, encoder);
    let encoder = postcard::to_io(&wire, buffered)?
        .into_inner()
        .map_err(|error| MwSolError::Io(error.into_error()))?;
    let counting = encoder.finish()?;
    let (_, metadata_compressed_len, metadata_checksum) = counting.finish();
    let compressed_limit = compression_bound(metadata_uncompressed_len)?;
    if metadata_compressed_len == 0 || metadata_compressed_len > compressed_limit {
        return Err(MwSolError::MetadataCompressedLengthInvalid {
            declared: metadata_compressed_len,
            limit: compressed_limit,
        });
    }
    let index_start = (MWSOL_HEADER_LEN as u64)
        .checked_add(metadata_compressed_len)
        .ok_or(MwSolError::LengthOverflow)?;
    let frames_start = index_start
        .checked_add(index_len)
        .ok_or(MwSolError::LengthOverflow)?;

    temporary.seek(SeekFrom::Start(frames_start))?;

    let mut strategy_payload_len = 0u64;
    let mut total_uncompressed_len = metadata_uncompressed_len;
    let mut index_hasher = blake3::Hasher::new();
    // Each frame is an independent zstd stream, but reusing the compressor
    // context avoids allocating and initializing one for every strategy.
    let mut compressor = zstd::bulk::Compressor::new(3)?;
    let mut payload_writer = BufWriter::with_capacity(MWSOL_INDEX_CHUNK_BYTES, &mut temporary);
    let mut index_chunk = Vec::with_capacity(MWSOL_INDEX_CHUNK_BYTES);
    let mut index_chunk_start = index_start;
    for (index, block) in solution.strategies.iter().enumerate() {
        let raw = postcard::to_allocvec(&FrameBlock::from_block(block, storage))?;
        let uncompressed_len = u64::try_from(raw.len()).map_err(|_| MwSolError::LengthOverflow)?;
        if uncompressed_len > MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES {
            return Err(MwSolError::StrategyBlockTooLarge {
                index,
                declared: uncompressed_len,
                limit: MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES,
            });
        }
        total_uncompressed_len = total_uncompressed_len
            .checked_add(uncompressed_len)
            .ok_or(MwSolError::LengthOverflow)?;
        if total_uncompressed_len > MAX_TOTAL_UNCOMPRESSED_BYTES {
            return Err(MwSolError::TotalUncompressedTooLarge {
                declared: total_uncompressed_len,
                limit: MAX_TOTAL_UNCOMPRESSED_BYTES,
            });
        }

        let compressed = compressor.compress(raw.as_slice())?;
        let compressed_len =
            u64::try_from(compressed.len()).map_err(|_| MwSolError::LengthOverflow)?;
        let compressed_limit = compression_bound(uncompressed_len)?;
        if compressed_len == 0 || compressed_len > compressed_limit {
            return Err(MwSolError::StrategyCompressedLengthInvalid {
                index,
                declared: compressed_len,
                limit: compressed_limit,
            });
        }

        let entry = MwSolStrategyIndexEntry {
            key: block.key,
            action_ev: u8::from(!block.action_ev.is_empty()),
            offset: strategy_payload_len,
            compressed_len,
            uncompressed_len,
            checksum: *blake3::hash(&compressed).as_bytes(),
        };
        let encoded_entry = encode_index_entry(entry);
        if encoded_entry.len() > MWSOL_INDEX_CHUNK_BYTES {
            return Err(MwSolError::LengthOverflow);
        }
        if !index_chunk.is_empty()
            && index_chunk.len() + encoded_entry.len() > MWSOL_INDEX_CHUNK_BYTES
        {
            payload_writer.flush()?;
            drop(payload_writer);
            temporary.seek(SeekFrom::Start(index_chunk_start))?;
            temporary.write_all(&index_chunk)?;
            index_chunk_start = index_chunk_start
                .checked_add(
                    u64::try_from(index_chunk.len()).map_err(|_| MwSolError::LengthOverflow)?,
                )
                .ok_or(MwSolError::LengthOverflow)?;
            index_chunk.clear();
            let payload_end = frames_start
                .checked_add(strategy_payload_len)
                .ok_or(MwSolError::LengthOverflow)?;
            temporary.seek(SeekFrom::Start(payload_end))?;
            payload_writer = BufWriter::with_capacity(MWSOL_INDEX_CHUNK_BYTES, &mut temporary);
        }
        payload_writer.write_all(&compressed)?;
        index_hasher.update(&encoded_entry);
        index_chunk.extend_from_slice(&encoded_entry);
        strategy_payload_len = strategy_payload_len
            .checked_add(compressed_len)
            .ok_or(MwSolError::LengthOverflow)?;
    }
    payload_writer.flush()?;
    drop(payload_writer);
    if !index_chunk.is_empty() {
        temporary.seek(SeekFrom::Start(index_chunk_start))?;
        temporary.write_all(&index_chunk)?;
    }

    let header = MwSolHeader {
        config_hash: config_hash(solution.config_toml.as_bytes()),
        abstraction_fingerprint: solution.abstraction_fingerprint,
        iterations: metadata.iterations,
        metadata_compressed_len,
        metadata_uncompressed_len,
        strategy_count,
        strategy_payload_len,
        metadata_checksum,
        index_checksum: *index_hasher.finalize().as_bytes(),
    };
    temporary.seek(SeekFrom::Start(0))?;
    temporary.write_all(&encode_header(header))?;
    temporary.flush()?;
    temporary.as_file().sync_all()?;
    temporary
        .persist(path)
        .map_err(|error| MwSolError::Io(error.error))?;
    Ok(())
}

fn is_preflop_key(key: MultiwayStrategyKey) -> bool {
    key.street == 0 && key.bucket_path[0] < 169 && key.bucket_path[1..] == [u32::MAX; 3]
}

impl MwSolReader {
    pub fn open(path: &Path) -> Result<Self, MwSolError> {
        Self::from_file(File::open(path)?)
    }

    pub(crate) fn from_file(mut file: File) -> Result<Self, MwSolError> {
        let file_len = file.metadata()?.len();
        if file_len < 10 {
            return Err(MwSolError::Truncated);
        }

        let mut encoded_header = [0u8; MWSOL_HEADER_LEN];
        file.read_exact(&mut encoded_header[..10])?;
        validate_header_prefix(&encoded_header[..10])?;
        if file_len < MWSOL_HEADER_LEN as u64 {
            return Err(MwSolError::Truncated);
        }
        file.read_exact(&mut encoded_header[10..])?;
        let header = decode_header(&encoded_header);
        if header.metadata_uncompressed_len == 0
            || header.metadata_uncompressed_len > MAX_METADATA_UNCOMPRESSED_BYTES
        {
            return Err(MwSolError::MetadataTooLarge {
                declared: header.metadata_uncompressed_len,
                limit: MAX_METADATA_UNCOMPRESSED_BYTES,
            });
        }
        let metadata_compressed_limit = compression_bound(header.metadata_uncompressed_len)?;
        if header.metadata_compressed_len == 0
            || header.metadata_compressed_len > metadata_compressed_limit
        {
            return Err(MwSolError::MetadataCompressedLengthInvalid {
                declared: header.metadata_compressed_len,
                limit: metadata_compressed_limit,
            });
        }
        let index_len = checked_strategy_index_len(header.strategy_count)?;
        let strategy_count =
            usize::try_from(header.strategy_count).map_err(|_| MwSolError::LengthOverflow)?;
        let index_start = (MWSOL_HEADER_LEN as u64)
            .checked_add(header.metadata_compressed_len)
            .ok_or(MwSolError::LengthOverflow)?;
        let frames_start = index_start
            .checked_add(index_len)
            .ok_or(MwSolError::LengthOverflow)?;
        let expected_file_len = frames_start
            .checked_add(header.strategy_payload_len)
            .ok_or(MwSolError::LengthOverflow)?;
        if file_len < expected_file_len {
            return Err(MwSolError::Truncated);
        }
        if file_len > expected_file_len {
            return Err(MwSolError::LengthMismatch);
        }

        let metadata_compressed_len = usize::try_from(header.metadata_compressed_len)
            .map_err(|_| MwSolError::LengthOverflow)?;
        let mut metadata_compressed = vec![0u8; metadata_compressed_len];
        file.read_exact(&mut metadata_compressed)?;
        if *blake3::hash(&metadata_compressed).as_bytes() != header.metadata_checksum {
            return Err(MwSolError::MetadataChecksumMismatch);
        }
        let metadata_raw = decompress_exact(
            &metadata_compressed,
            header.metadata_uncompressed_len,
            MAX_METADATA_UNCOMPRESSED_BYTES,
        )?;
        let (mut wire, providers): (TrunkMetadataWire, ValueProviders) =
            postcard::from_bytes(&metadata_raw)?;
        wire.trunk.value_providers = providers;
        let metadata = MultiwaySolutionMetadata::try_from(wire)?;
        metadata.validate()?;
        if strategy_count > 0 && metadata.public_states.is_empty() {
            return Err(MwSolError::InvalidPublicStates);
        }

        let computed = config_hash(metadata.config_toml.as_bytes());
        if computed != header.config_hash {
            return Err(MwSolError::ConfigHashMismatch {
                header: config_hash_hex(&header.config_hash),
                computed: config_hash_hex(&computed),
            });
        }
        if metadata.abstraction_fingerprint != header.abstraction_fingerprint
            || metadata.trunk.iterations != header.iterations
        {
            return Err(MwSolError::HeaderMismatch);
        }

        let actual_index_checksum = hash_file_region(&mut file, index_start, index_len)?;
        if actual_index_checksum != header.index_checksum {
            return Err(MwSolError::IndexChecksumMismatch);
        }

        file.seek(SeekFrom::Start(index_start))?;
        let mut previous_key = None;
        let mut indexed_payload_len = 0u64;
        let mut decisions = Vec::new();
        let mut has_action_ev = false;
        let mut index_reader = BufReader::with_capacity(MWSOL_INDEX_CHUNK_BYTES, file);
        let mut total_uncompressed_len = header.metadata_uncompressed_len;
        for index in 0..strategy_count {
            let mut encoded_entry = [0u8; MWSOL_INDEX_ENTRY_LEN];
            index_reader.read_exact(&mut encoded_entry)?;
            let entry = decode_index_entry(&encoded_entry);
            validate_strategy_order(previous_key, entry.key)?;
            if entry.action_ev > 1 {
                return Err(MwSolError::InvalidSolutionMetadata);
            }
            has_action_ev |= entry.action_ev == 1;
            if previous_key.is_none_or(|k| k.history != entry.key.history) {
                decisions.push((entry.key.history, index));
            }
            validate_strategy_key(entry.key, &metadata.histories)?;
            if !is_preflop_key(entry.key) {
                return Err(MwSolError::InvalidStrategy(entry.key));
            }
            public_state_for_strategy(&metadata.public_states, entry.key)?;
            if entry.offset != indexed_payload_len {
                return Err(MwSolError::StrategyOffsetMismatch {
                    index,
                    declared: entry.offset,
                    expected: indexed_payload_len,
                });
            }
            if entry.uncompressed_len == 0
                || entry.uncompressed_len > MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES
            {
                return Err(MwSolError::StrategyBlockTooLarge {
                    index,
                    declared: entry.uncompressed_len,
                    limit: MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES,
                });
            }
            let compressed_limit = compression_bound(entry.uncompressed_len)?;
            if entry.compressed_len == 0 || entry.compressed_len > compressed_limit {
                return Err(MwSolError::StrategyCompressedLengthInvalid {
                    index,
                    declared: entry.compressed_len,
                    limit: compressed_limit,
                });
            }
            indexed_payload_len = indexed_payload_len
                .checked_add(entry.compressed_len)
                .ok_or(MwSolError::LengthOverflow)?;
            total_uncompressed_len = total_uncompressed_len
                .checked_add(entry.uncompressed_len)
                .ok_or(MwSolError::LengthOverflow)?;
            if total_uncompressed_len > MAX_TOTAL_UNCOMPRESSED_BYTES {
                return Err(MwSolError::TotalUncompressedTooLarge {
                    declared: total_uncompressed_len,
                    limit: MAX_TOTAL_UNCOMPRESSED_BYTES,
                });
            }
            previous_key = Some(entry.key);
        }
        if has_action_ev != metadata.trunk.action_ev {
            return Err(MwSolError::InvalidSolutionMetadata);
        }
        if indexed_payload_len != header.strategy_payload_len {
            return Err(MwSolError::StrategyPayloadLengthMismatch {
                declared: header.strategy_payload_len,
                indexed: indexed_payload_len,
            });
        }

        Ok(Self {
            file: index_reader,
            metadata,
            index_start,
            frames_start,
            strategy_count,
            decisions,
        })
    }

    /// The on-disk format version of this file.
    pub fn format_version(&self) -> u16 {
        MWSOL_FORMAT_VERSION
    }

    pub fn metadata(&self) -> &MultiwaySolutionMetadata {
        &self.metadata
    }

    pub fn strategy_count(&self) -> usize {
        self.strategy_count
    }

    pub fn stored_nodes(&self) -> usize {
        self.decisions.len()
    }

    pub fn is_stored(&self, history: [u8; 16]) -> bool {
        self.decisions
            .binary_search_by_key(&history, |&(k, _)| k)
            .is_ok()
    }

    /// Read just the class rows needed for a particular history and its reach.
    pub(crate) fn read_path(
        &mut self,
        key: [u8; 16],
    ) -> Result<Vec<MultiwayStrategyBlock>, MwSolError> {
        self.read_paths(&[key])
    }

    /// Read the union of selected histories and their ancestors in index order.
    pub(crate) fn read_paths(
        &mut self,
        keys: &[[u8; 16]],
    ) -> Result<Vec<MultiwayStrategyBlock>, MwSolError> {
        let mut visited = BTreeSet::new();
        let mut spans = Vec::new();
        for &key in keys {
            let mut key = key;
            while visited.insert(key) {
                if let Ok(i) = self.decisions.binary_search_by_key(&key, |&(k, _)| k) {
                    let start = self.decisions[i].1;
                    let end = self
                        .decisions
                        .get(i + 1)
                        .map_or(self.strategy_count, |&(_, cursor)| cursor);
                    spans.push(start..end);
                }
                if key == [0; 16] {
                    break;
                }
                key = self
                    .metadata
                    .edge(key)
                    .ok_or(MwSolError::InvalidPublicStates)?
                    .parent;
            }
        }
        spans.sort_unstable_by_key(|span| span.start);
        self.read_strategy_ranges(&spans)
    }

    pub(crate) fn read_all_strategies(&mut self) -> Result<Vec<MultiwayStrategyBlock>, MwSolError> {
        self.read_strategy_ranges(std::slice::from_ref(&(0..self.strategy_count)))
    }

    pub(crate) fn solution_hash(&mut self) -> Result<blake3::Hash, MwSolError> {
        self.file.rewind()?;
        Ok(blake3::Hasher::new()
            .update_reader(&mut self.file)?
            .finalize())
    }

    pub(crate) fn into_metadata(self) -> MultiwaySolutionMetadata {
        self.metadata
    }

    pub fn read_strategy_page(
        &mut self,
        cursor: usize,
        limit: usize,
    ) -> Result<MwSolStrategyPage, MwSolError> {
        if limit == 0 || limit > MWSOL_MAX_PAGE_LIMIT {
            return Err(MwSolError::InvalidPageLimit {
                limit,
                max: MWSOL_MAX_PAGE_LIMIT,
            });
        }
        if cursor > self.strategy_count {
            return Err(MwSolError::InvalidCursor {
                cursor,
                total: self.strategy_count,
            });
        }
        let end = cursor.saturating_add(limit).min(self.strategy_count);
        let strategies = self.read_strategy_ranges(std::slice::from_ref(&(cursor..end)))?;
        Ok(MwSolStrategyPage {
            cursor,
            next_cursor: (end < self.strategy_count).then_some(end),
            total: self.strategy_count,
            strategies,
        })
    }

    fn read_strategy_ranges(
        &mut self,
        spans: &[Range<usize>],
    ) -> Result<Vec<MultiwayStrategyBlock>, MwSolError> {
        let count = spans.iter().map(Range::len).sum();
        if count == 0 {
            return Ok(Vec::new());
        }
        let mut strategies = Vec::with_capacity(count);
        let mut buffers = StrategyReadBuffers::default();
        for span in spans {
            for cursor in (span.start..span.end).step_by(MWSOL_MAX_PAGE_LIMIT) {
                let end = cursor.saturating_add(MWSOL_MAX_PAGE_LIMIT).min(span.end);
                self.read_strategy_range(cursor, end - cursor, &mut buffers, &mut strategies)?;
            }
        }
        Ok(strategies)
    }

    fn read_strategy_range(
        &mut self,
        cursor: usize,
        len: usize,
        buffers: &mut StrategyReadBuffers,
        strategies: &mut Vec<MultiwayStrategyBlock>,
    ) -> Result<(), MwSolError> {
        let cursor_on_disk = u64::try_from(cursor).map_err(|_| MwSolError::LengthOverflow)?;
        let index_position = self
            .index_start
            .checked_add(
                cursor_on_disk
                    .checked_mul(MWSOL_INDEX_ENTRY_LEN as u64)
                    .ok_or(MwSolError::LengthOverflow)?,
            )
            .ok_or(MwSolError::LengthOverflow)?;
        self.file.seek(SeekFrom::Start(index_position))?;
        buffers.index.resize(len * MWSOL_INDEX_ENTRY_LEN, 0);
        self.file.read_exact(&mut buffers.index)?;

        // The directory was validated at open: consecutive entries have
        // consecutive frames, so a page needs only one seek into the payload.
        let (entries, _) = buffers.index.as_chunks::<MWSOL_INDEX_ENTRY_LEN>();
        let start = decode_index_entry(&entries[0]);
        let frame_position = self
            .frames_start
            .checked_add(start.offset)
            .ok_or(MwSolError::LengthOverflow)?;
        self.file.seek(SeekFrom::Start(frame_position))?;
        for (offset, encoded) in entries.iter().enumerate() {
            let index = cursor + offset;
            let entry = decode_index_entry(encoded);
            let compressed_len =
                usize::try_from(entry.compressed_len).map_err(|_| MwSolError::LengthOverflow)?;
            buffers.compressed.resize(compressed_len, 0);
            self.file.read_exact(&mut buffers.compressed)?;
            if *blake3::hash(&buffers.compressed).as_bytes() != entry.checksum {
                return Err(MwSolError::StrategyChecksumMismatch { index });
            }

            zstd::stream::raw::Decoder::with_context(&mut buffers.context).reinit()?;
            let decoder = zstd::stream::read::Decoder::with_context(
                buffers.compressed.as_slice(),
                &mut buffers.context,
            );
            decompress_exact_into(
                decoder,
                entry.uncompressed_len,
                MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES,
                &mut buffers.raw,
            )?;
            let frame: FrameBlock = postcard::from_bytes(&buffers.raw)?;
            let block = frame.into_block(self.metadata.actions_for_strategy(entry.key)?)?;
            if block.key != entry.key {
                return Err(MwSolError::StrategyKeyMismatch {
                    index,
                    indexed: entry.key,
                    decoded: block.key,
                });
            }
            validate_strategy_block(&block)?;
            if entry.action_ev != u8::from(!block.action_ev.is_empty()) {
                return Err(MwSolError::InvalidSolutionMetadata);
            }
            strategies.push(block);
        }
        Ok(())
    }
}

fn encode_header(header: MwSolHeader) -> [u8; MWSOL_HEADER_LEN] {
    let mut bytes = [0; MWSOL_HEADER_LEN];
    bytes[..8].copy_from_slice(MAGIC);
    bytes[8..10].copy_from_slice(&MWSOL_FORMAT_VERSION.to_le_bytes());
    bytes[10..42].copy_from_slice(&header.config_hash);
    bytes[42..74].copy_from_slice(&header.abstraction_fingerprint);
    bytes[74..82].copy_from_slice(&header.iterations.to_le_bytes());
    bytes[82..90].copy_from_slice(&header.metadata_compressed_len.to_le_bytes());
    bytes[90..98].copy_from_slice(&header.metadata_uncompressed_len.to_le_bytes());
    bytes[98..106].copy_from_slice(&header.strategy_count.to_le_bytes());
    bytes[106..114].copy_from_slice(&header.strategy_payload_len.to_le_bytes());
    bytes[114..146].copy_from_slice(&header.metadata_checksum);
    bytes[146..178].copy_from_slice(&header.index_checksum);
    bytes
}

fn validate_header_prefix(bytes: &[u8]) -> Result<(), MwSolError> {
    if &bytes[..8] != MAGIC {
        return Err(MwSolError::BadMagic);
    }
    let version = u16::from_le_bytes([bytes[8], bytes[9]]);
    if (2..MWSOL_FORMAT_VERSION).contains(&version) {
        return Err(MwSolError::RetiredVersion { found: version });
    }
    if version != MWSOL_FORMAT_VERSION {
        return Err(MwSolError::BadVersion {
            found: version,
            min: MWSOL_FORMAT_VERSION,
            max: MWSOL_FORMAT_VERSION,
        });
    }
    Ok(())
}

fn decode_header(bytes: &[u8; MWSOL_HEADER_LEN]) -> MwSolHeader {
    MwSolHeader {
        config_hash: bytes[10..42].try_into().expect("32 bytes"),
        abstraction_fingerprint: bytes[42..74].try_into().expect("32 bytes"),
        iterations: u64::from_le_bytes(bytes[74..82].try_into().expect("eight bytes")),
        metadata_compressed_len: u64::from_le_bytes(bytes[82..90].try_into().expect("eight bytes")),
        metadata_uncompressed_len: u64::from_le_bytes(
            bytes[90..98].try_into().expect("eight bytes"),
        ),
        strategy_count: u64::from_le_bytes(bytes[98..106].try_into().expect("eight bytes")),
        strategy_payload_len: u64::from_le_bytes(bytes[106..114].try_into().expect("eight bytes")),
        metadata_checksum: bytes[114..146].try_into().expect("32 bytes"),
        index_checksum: bytes[146..178].try_into().expect("32 bytes"),
    }
}

fn encode_index_entry(entry: MwSolStrategyIndexEntry) -> [u8; MWSOL_INDEX_ENTRY_LEN] {
    let mut bytes = [0u8; MWSOL_INDEX_ENTRY_LEN];
    bytes[..16].copy_from_slice(&entry.key.history);
    bytes[16] = entry.key.actor;
    bytes[17] = entry.key.street;
    bytes[18] = entry.key.active_opponents;
    for (index, bucket) in entry.key.bucket_path.iter().enumerate() {
        let start = 19 + index * 4;
        bytes[start..start + 4].copy_from_slice(&bucket.to_le_bytes());
    }
    bytes[35..43].copy_from_slice(&entry.offset.to_le_bytes());
    bytes[43..51].copy_from_slice(&entry.compressed_len.to_le_bytes());
    bytes[51..59].copy_from_slice(&entry.uncompressed_len.to_le_bytes());
    bytes[59..91].copy_from_slice(&entry.checksum);
    bytes[91] = entry.action_ev;
    bytes
}

fn decode_index_entry(bytes: &[u8; MWSOL_INDEX_ENTRY_LEN]) -> MwSolStrategyIndexEntry {
    let mut bucket_path = [0u32; 4];
    for (index, bucket) in bucket_path.iter_mut().enumerate() {
        let start = 19 + index * 4;
        *bucket = u32::from_le_bytes(bytes[start..start + 4].try_into().expect("four bytes"));
    }
    MwSolStrategyIndexEntry {
        key: MultiwayStrategyKey {
            history: bytes[..16].try_into().expect("16 bytes"),
            actor: bytes[16],
            street: bytes[17],
            active_opponents: bytes[18],
            bucket_path,
        },
        offset: u64::from_le_bytes(bytes[35..43].try_into().expect("eight bytes")),
        compressed_len: u64::from_le_bytes(bytes[43..51].try_into().expect("eight bytes")),
        uncompressed_len: u64::from_le_bytes(bytes[51..59].try_into().expect("eight bytes")),
        checksum: bytes[59..91].try_into().expect("32 bytes"),
        action_ev: bytes[91],
    }
}

fn compression_bound(uncompressed_len: u64) -> Result<u64, MwSolError> {
    let uncompressed_len =
        usize::try_from(uncompressed_len).map_err(|_| MwSolError::LengthOverflow)?;
    Ok(zstd::zstd_safe::compress_bound(uncompressed_len) as u64)
}

fn decompress_exact(
    compressed: &[u8],
    uncompressed_len: u64,
    limit: u64,
) -> Result<Vec<u8>, MwSolError> {
    let mut raw = Vec::new();
    let decoder = zstd::stream::read::Decoder::with_buffer(compressed)?;
    decompress_exact_into(decoder, uncompressed_len, limit, &mut raw)?;
    Ok(raw)
}

fn decompress_exact_into(
    decoder: impl Read,
    uncompressed_len: u64,
    limit: u64,
    raw: &mut Vec<u8>,
) -> Result<(), MwSolError> {
    if uncompressed_len > limit {
        return Err(MwSolError::UncompressedTooLarge {
            declared: uncompressed_len,
            limit,
        });
    }
    let read_limit = uncompressed_len
        .checked_add(1)
        .ok_or(MwSolError::LengthOverflow)?;
    let capacity = usize::try_from(read_limit).map_err(|_| MwSolError::LengthOverflow)?;
    raw.clear();
    raw.reserve(capacity);
    decoder.take(read_limit).read_to_end(raw)?;
    if raw.len() as u64 != uncompressed_len {
        return Err(MwSolError::UncompressedLengthMismatch {
            declared: uncompressed_len,
            actual: raw.len() as u64,
        });
    }
    Ok(())
}

fn hash_file_region(file: &mut File, start: u64, len: u64) -> Result<[u8; 32], MwSolError> {
    file.seek(SeekFrom::Start(start))?;
    let mut remaining = len;
    let mut buffer = vec![0u8; 64 * 1024];
    let mut hasher = blake3::Hasher::new();
    while remaining > 0 {
        let take = usize::try_from(remaining.min(buffer.len() as u64))
            .map_err(|_| MwSolError::LengthOverflow)?;
        file.read_exact(&mut buffer[..take])?;
        hasher.update(&buffer[..take]);
        remaining -= take as u64;
    }
    Ok(*hasher.finalize().as_bytes())
}

#[derive(Debug, thiserror::Error)]
pub enum MwSolError {
    #[error("not a multiway solution (bad magic)")]
    BadMagic,
    #[error("unsupported .mwsol version {found} (expected {min}..={max})")]
    BadVersion { found: u16, min: u16, max: u16 },
    #[error(
        ".mwsol version {found} is no longer supported; re-solve from the current configuration"
    )]
    RetiredVersion { found: u16 },
    #[error("truncated .mwsol file")]
    Truncated,
    #[error(".mwsol length arithmetic overflow")]
    LengthOverflow,
    #[error(".mwsol length does not match its header")]
    LengthMismatch,
    #[error(".mwsol metadata checksum mismatch")]
    MetadataChecksumMismatch,
    #[error(".mwsol strategy index checksum mismatch")]
    IndexChecksumMismatch,
    #[error(".mwsol strategy frame {index} checksum mismatch")]
    StrategyChecksumMismatch { index: usize },
    #[error(".mwsol metadata uncompressed length {declared} is outside 1..={limit}")]
    MetadataTooLarge { declared: u64, limit: u64 },
    #[error(".mwsol metadata compressed length {declared} is outside 1..={limit}")]
    MetadataCompressedLengthInvalid { declared: u64, limit: u64 },
    #[error(".mwsol strategy count {declared} exceeds limit {limit}")]
    StrategyCountTooLarge { declared: u64, limit: u64 },
    #[error(".mwsol strategy block {index} uncompressed length {declared} is outside 1..={limit}")]
    StrategyBlockTooLarge {
        index: usize,
        declared: u64,
        limit: u64,
    },
    #[error(".mwsol strategy block {index} compressed length {declared} is outside 1..={limit}")]
    StrategyCompressedLengthInvalid {
        index: usize,
        declared: u64,
        limit: u64,
    },
    #[error(".mwsol total uncompressed length {declared} exceeds limit {limit}")]
    TotalUncompressedTooLarge { declared: u64, limit: u64 },
    #[error(".mwsol strategy {index} offset differs: declared {declared}, expected {expected}")]
    StrategyOffsetMismatch {
        index: usize,
        declared: u64,
        expected: u64,
    },
    #[error(".mwsol strategy payload length differs: declared {declared}, indexed {indexed}")]
    StrategyPayloadLengthMismatch { declared: u64, indexed: u64 },
    #[error(".mwsol uncompressed length {declared} exceeds limit {limit}")]
    UncompressedTooLarge { declared: u64, limit: u64 },
    #[error(".mwsol decoded length differs: declared {declared}, actual {actual}")]
    UncompressedLengthMismatch { declared: u64, actual: u64 },
    #[error(".mwsol config hash {header} does not match embedded config {computed}")]
    ConfigHashMismatch { header: String, computed: String },
    #[error(".mwsol header does not match metadata")]
    HeaderMismatch,
    #[error("multiway schema version {found} is unsupported (expected {expected})")]
    SchemaVersion { found: u16, expected: u16 },
    #[error("multiway strategy index is not strictly sorted")]
    UnsortedIndex,
    #[error("multiway public-history trie is invalid")]
    InvalidHistoryTrie,
    #[error("multiway public-state table is invalid")]
    InvalidPublicStates,
    #[error(
        "fingerprint mismatch: the solution's preflop tree is not the tree this version builds from its config; re-solve the config"
    )]
    TreeMismatch,
    #[error("multiway solution identity/quality metadata is invalid")]
    InvalidSolutionMetadata,
    #[error("invalid strategy block for {0:?}")]
    InvalidStrategy(MultiwayStrategyKey),
    #[error(".mwsol cursor {cursor} is past strategy count {total}")]
    InvalidCursor { cursor: usize, total: usize },
    #[error(".mwsol page limit {limit} is outside 1..={max}")]
    InvalidPageLimit { limit: usize, max: usize },
    #[error(
        ".mwsol strategy {index} key differs between index ({indexed:?}) and frame ({decoded:?})"
    )]
    StrategyKeyMismatch {
        index: usize,
        indexed: MultiwayStrategyKey,
        decoded: MultiwayStrategyKey,
    },
    #[error(".mwsol I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error(".mwsol codec error: {0}")]
    Codec(#[from] postcard::Error),
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::fs::OpenOptions;

    /// Fully decodes an `.mwsol` file through the paged reader API (the
    /// same steps the now-removed `read_mwsol` convenience wrapper used to
    /// perform), for tests that want to assert on a complete
    /// [`MultiwaySolution`] rather than paging through it themselves.
    fn decode_via_reader(path: &Path) -> Result<MultiwaySolution, MwSolError> {
        let mut reader = MwSolReader::open(path)?;
        let total = reader.strategy_count();
        let mut cursor = 0;
        let mut strategies = Vec::with_capacity(total);
        while cursor < total {
            let page = reader.read_strategy_page(cursor, MWSOL_MAX_PAGE_LIMIT)?;
            strategies.extend(page.strategies);
            cursor = page.next_cursor.unwrap_or(total);
        }
        let metadata = reader.metadata().clone();
        Ok(MultiwaySolution {
            schema_version: metadata.schema_version,
            config_toml: metadata.config_toml,
            config_fingerprint: metadata.config_fingerprint,
            game_fingerprint: metadata.game_fingerprint,
            algorithm_fingerprint: metadata.algorithm_fingerprint,
            abstraction_fingerprint: metadata.abstraction_fingerprint,
            configuration_fingerprint: metadata.configuration_fingerprint,
            stop_status: metadata.stop_status,
            bb_chips: metadata.bb_chips,
            histories: metadata.histories,
            public_states: metadata.public_states,
            strategies,
        })
    }

    /// Reads and decodes just the fixed header (the same steps the
    /// now-removed `peek_mwsol_header` convenience wrapper used to
    /// perform), for tests that corrupt specific byte regions and need the
    /// header's declared offsets/lengths to find them.
    fn peek_header(path: &Path) -> Result<MwSolHeader, MwSolError> {
        let mut file = std::fs::File::open(path)?;
        let mut bytes = [0u8; MWSOL_HEADER_LEN];
        file.read_exact(&mut bytes).map_err(|error| {
            if error.kind() == std::io::ErrorKind::UnexpectedEof {
                MwSolError::Truncated
            } else {
                MwSolError::Io(error)
            }
        })?;
        validate_header_prefix(&bytes[..10])?;
        Ok(decode_header(&bytes))
    }

    fn solution() -> MultiwaySolution {
        let key = |index| MultiwayStrategyKey {
            history: [0; 16],
            actor: 0,
            street: 0,
            active_opponents: 2,
            bucket_path: [12 + index as u32, u32::MAX, u32::MAX, u32::MAX],
        };
        let config_toml =
            include_str!("../tests/fixtures/preflop_multiway_v1_3max_smoke.toml").to_owned();
        MultiwaySolution {
            schema_version: MULTIWAY_SCHEMA_VERSION,
            config_fingerprint: config_hash(config_toml.as_bytes()),
            config_toml,
            game_fingerprint: [5; 32],
            algorithm_fingerprint: [6; 32],
            abstraction_fingerprint: [7; 32],
            configuration_fingerprint: [8; 32],
            stop_status: "max-iterations".into(),
            bb_chips: 1000,
            histories: Vec::new(),
            public_states: vec![MultiwayPublicState {
                history: [0; 16],
                street: 0,
                actor: Some(0),
                pot_chips: 1_500,
                remaining_stacks_chips: vec![99_500, 99_000],
                legal_actions: vec![
                    MultiwayPublicAction::Fold,
                    MultiwayPublicAction::Call {
                        amount_chips: 500,
                        all_in: false,
                    },
                ],
            }],
            strategies: (0..5)
                .map(|index| MultiwayStrategyBlock {
                    key: key(index),
                    actions: vec!["fold".into(), "call:500".into()],
                    probabilities: vec![0.25, 0.75],
                    action_ev: Vec::new(),
                })
                .collect(),
        }
    }

    /// Produces enough small frames to exercise both a completed index chunk
    /// and a non-full tail chunk without making the test artifact large.
    fn multi_chunk_solution() -> MultiwaySolution {
        let mut expected = solution();
        let count = MWSOL_INDEX_CHUNK_BYTES / MWSOL_INDEX_ENTRY_LEN + 2;
        for action_index in 0..(count.div_ceil(169) - 1) as u32 {
            let key = history_child([0; 16], 0, action_index);
            expected.histories.push(MultiwayHistoryNode {
                key,
                parent: [0; 16],
                actor: 0,
                action_index,
                action: format!("raise-to:{}", 2000 + action_index * 1000),
            });
            let mut state = expected.public_states[0].clone();
            state.history = key;
            expected.public_states.push(state);
        }
        expected.histories.sort_unstable_by_key(|node| node.key);
        expected
            .public_states
            .sort_unstable_by_key(|state| state.history);
        expected.strategies = (0..count)
            .map(|index| {
                let mut block = expected.strategies[0].clone();
                block.key.history = expected.public_states[index / 169].history;
                block.key.active_opponents = (index / 169 % 2) as u8 + 1;
                block.key.bucket_path[0] = (index % 169) as u32;
                block
            })
            .collect();
        expected
    }

    pub(crate) fn test_trunk_metadata(iterations: u64) -> TrunkSolutionMetadata {
        TrunkSolutionMetadata {
            iterations,
            pass1_iterations: 0,
            evaluation: None,
            wall_secs: 1.0,
            evaluation_boards: 8,
            evaluation_seed: 9,
            card_spec: "test".into(),
            leaf_groups: "none".into(),
            pass1_profile_hash: None,
            flop_groups_id: "none".into(),
            ehs2_hash: None,
            source_identity: [4; 32],
            t2_hash: [5; 32],
            t3_hash: [6; 32],
            t3_samples: 4096,
            t3_seed: 0,
            k4_samples: crate::trunk::K4_SAMPLES,
            k4_min_samples: crate::trunk::K4_MIN_SAMPLES,
            alpha: 1.5,
            beta: 1.0,
            gamma: 2.0,
            eval_every: 10,
            action_ev: false,
            value_providers: Default::default(),
        }
    }

    fn test_evaluation() -> TrunkEvaluation {
        TrunkEvaluation {
            nash_conv: 0.0,
            held_nash_conv: 0.0,
            auxiliary_nash_conv: 0.0,
            auxiliary_held_nash_conv: 0.0,
            seats: Vec::new(),
            seconds: 0.0,
        }
    }

    fn write_fixture(
        path: &Path,
        solution: &MultiwaySolution,
        storage: MwsolStorage,
    ) -> Result<(), MwSolError> {
        write_trunk_mwsol_with(path, solution, &test_trunk_metadata(99), storage)
    }

    fn index_start(header: MwSolHeader) -> u64 {
        MWSOL_HEADER_LEN as u64 + header.metadata_compressed_len
    }

    fn frames_start(header: MwSolHeader) -> u64 {
        index_start(header) + header.strategy_count * MWSOL_INDEX_ENTRY_LEN as u64
    }

    fn read_index_entry(path: &Path, header: MwSolHeader, index: usize) -> MwSolStrategyIndexEntry {
        let mut file = File::open(path).unwrap();
        let position = index_start(header) + index as u64 * MWSOL_INDEX_ENTRY_LEN as u64;
        file.seek(SeekFrom::Start(position)).unwrap();
        let mut encoded = [0u8; MWSOL_INDEX_ENTRY_LEN];
        file.read_exact(&mut encoded).unwrap();
        decode_index_entry(&encoded)
    }

    fn rewrite_index_entry(
        path: &Path,
        mut header: MwSolHeader,
        index: usize,
        entry: MwSolStrategyIndexEntry,
    ) {
        let mut file = OpenOptions::new()
            .read(true)
            .write(true)
            .open(path)
            .unwrap();
        let position = index_start(header) + index as u64 * MWSOL_INDEX_ENTRY_LEN as u64;
        file.seek(SeekFrom::Start(position)).unwrap();
        file.write_all(&encode_index_entry(entry)).unwrap();
        let index_len = header.strategy_count * MWSOL_INDEX_ENTRY_LEN as u64;
        header.index_checksum =
            hash_file_region(&mut file, index_start(header), index_len).unwrap();
        file.seek(SeekFrom::Start(0)).unwrap();
        file.write_all(&encode_header(header)).unwrap();
        file.sync_all().unwrap();
    }

    fn rewrite_metadata(
        path: &Path,
        solution: &MultiwaySolution,
        metadata: &TrunkSolutionMetadata,
    ) {
        let mut header = peek_header(path).unwrap();
        let original = std::fs::read(path).unwrap();
        let index_and_frames = &original[index_start(header) as usize..];
        let wire = (
            TrunkMetadataRef::new(solution, metadata),
            metadata.value_providers,
        );
        let raw = postcard::to_allocvec(&wire).unwrap();
        let compressed = zstd::bulk::compress(&raw, 3).unwrap();
        header.metadata_uncompressed_len = raw.len() as u64;
        header.metadata_compressed_len = compressed.len() as u64;
        header.metadata_checksum = *blake3::hash(&compressed).as_bytes();
        let mut file = File::create(path).unwrap();
        file.write_all(&encode_header(header)).unwrap();
        file.write_all(&compressed).unwrap();
        file.write_all(index_and_frames).unwrap();
    }

    fn rewrite_only_frame(path: &Path, key: MultiwayStrategyKey, raw: &[u8]) {
        let compressed = zstd::bulk::compress(raw, 3).unwrap();
        let mut header = peek_header(path).unwrap();
        assert_eq!(header.strategy_count, 1);
        let action_ev = read_index_entry(path, header, 0).action_ev;
        header.strategy_payload_len = compressed.len() as u64;
        let mut file = OpenOptions::new().write(true).open(path).unwrap();
        file.seek(SeekFrom::Start(frames_start(header))).unwrap();
        file.write_all(&compressed).unwrap();
        file.set_len(frames_start(header) + header.strategy_payload_len)
            .unwrap();
        drop(file);
        rewrite_index_entry(
            path,
            header,
            0,
            MwSolStrategyIndexEntry {
                key,
                action_ev,
                offset: 0,
                compressed_len: compressed.len() as u64,
                uncompressed_len: raw.len() as u64,
                checksum: *blake3::hash(&compressed).as_bytes(),
            },
        );
    }

    fn flip_byte(path: &Path, offset: u64) {
        let mut file = OpenOptions::new()
            .read(true)
            .write(true)
            .open(path)
            .unwrap();
        file.seek(SeekFrom::Start(offset)).unwrap();
        let mut byte = [0u8; 1];
        file.read_exact(&mut byte).unwrap();
        file.seek(SeekFrom::Start(offset)).unwrap();
        file.write_all(&[byte[0] ^ 0x80]).unwrap();
        file.sync_all().unwrap();
    }

    #[test]
    fn action_ev_round_trips_independently_of_probability_encoding() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("values.mwsol");
        for storage in [MwsolStorage::F32, MwsolStorage::U16] {
            for enabled in [false, true] {
                let mut expected = solution();
                if enabled {
                    expected.strategies[0].action_ev = vec![-0.5, 1.234_567];
                }
                let mut metadata = test_trunk_metadata(99);
                metadata.action_ev = enabled;
                metadata.evaluation = enabled.then(test_evaluation);
                write_trunk_mwsol_with(&path, &expected, &metadata, storage).unwrap();
                let mut reader = MwSolReader::open(&path).unwrap();
                assert_eq!(reader.metadata().trunk.action_ev, enabled);
                let page = reader.read_strategy_page(0, 5).unwrap();
                for (expected, actual) in expected.strategies.iter().zip(page.strategies) {
                    assert_eq!(actual.action_ev, expected.action_ev);
                    if enabled && !actual.action_ev.is_empty() {
                        assert_eq!(
                            actual.ev(),
                            Some(
                                actual
                                    .probabilities
                                    .iter()
                                    .zip([-0.5f32, 1.234_567])
                                    .map(|(&p, v)| f64::from(p) * f64::from(v))
                                    .sum()
                            )
                        );
                    } else {
                        assert_eq!(actual.ev(), None);
                    }
                }
            }
        }
    }

    #[test]
    fn writer_rejects_inconsistent_action_ev_metadata() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("values.mwsol");
        let mut solution = solution();
        let mut metadata = test_trunk_metadata(99);
        for (flag, values, evaluation) in [
            (true, false, true),
            (false, true, true),
            (true, true, false),
        ] {
            metadata.action_ev = flag;
            metadata.evaluation = evaluation.then(test_evaluation);
            solution.strategies[0].action_ev = if values { vec![1.0, 2.0] } else { Vec::new() };
            assert!(matches!(
                write_trunk_mwsol_with(&path, &solution, &metadata, MwsolStorage::F32),
                Err(MwSolError::InvalidSolutionMetadata)
            ));
        }
    }

    #[test]
    fn reader_rejects_action_ev_flag_without_stored_evaluation_at_open() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("values.mwsol");
        let solution = solution();
        write_fixture(&path, &solution, MwsolStorage::F32).unwrap();
        let mut metadata = test_trunk_metadata(99);
        metadata.action_ev = true;
        rewrite_metadata(&path, &solution, &metadata);

        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::InvalidSolutionMetadata)
        ));
    }

    #[test]
    fn reader_rejects_an_ev_declaration_without_any_indexed_values() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("values.mwsol");
        let solution = solution();
        write_fixture(&path, &solution, MwsolStorage::F32).unwrap();
        let mut metadata = test_trunk_metadata(99);
        metadata.action_ev = true;
        metadata.evaluation = Some(test_evaluation());
        rewrite_metadata(&path, &solution, &metadata);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::InvalidSolutionMetadata)
        ));
    }

    #[test]
    fn reader_checks_ev_presence_against_index_and_frames() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("values.mwsol");
        let mut solution = solution();
        solution.strategies[1].action_ev = vec![1.0, 2.0];
        let mut metadata = test_trunk_metadata(99);
        metadata.action_ev = true;
        metadata.evaluation = Some(test_evaluation());
        write_trunk_mwsol_with(&path, &solution, &metadata, MwsolStorage::F32).unwrap();
        metadata.action_ev = false;
        rewrite_metadata(&path, &solution, &metadata);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::InvalidSolutionMetadata)
        ));
        let header = peek_header(&path).unwrap();
        let mut entry = read_index_entry(&path, header, 1);
        entry.action_ev = 0;
        rewrite_index_entry(&path, header, 1, entry);
        let mut reader = MwSolReader::open(&path).unwrap();
        assert_eq!(
            reader.read_strategy_page(0, 1).unwrap().strategies,
            solution.strategies[..1]
        );
        assert!(matches!(
            reader.read_strategy_page(1, 1),
            Err(MwSolError::InvalidSolutionMetadata)
        ));
    }

    #[test]
    fn invalid_action_ev_frames_are_rejected_by_writer_and_reader() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("bad-values.mwsol");
        for storage in [MwsolStorage::F32, MwsolStorage::U16] {
            for invalid in [vec![1.0], vec![1.0, f32::NAN]] {
                let mut solution = solution();
                solution.strategies.truncate(1);
                let mut metadata = test_trunk_metadata(99);
                metadata.action_ev = true;
                metadata.evaluation = Some(test_evaluation());
                solution.strategies[0].action_ev = vec![1.0, 2.0];
                write_trunk_mwsol_with(&path, &solution, &metadata, storage).unwrap();
                let block = &mut solution.strategies[0];
                block.action_ev = invalid;
                let key = block.key;
                let raw = postcard::to_allocvec(&FrameBlock::from_block(block, storage)).unwrap();
                rewrite_only_frame(&path, key, &raw);
                let mut reader = MwSolReader::open(&path).unwrap();
                assert!(
                    matches!(reader.read_strategy_page(0, 1), Err(MwSolError::InvalidStrategy(found)) if found == key)
                );
                drop(reader);
                assert!(
                    matches!(write_trunk_mwsol_with(&path, &solution, &metadata, storage), Err(MwSolError::InvalidStrategy(found)) if found == key)
                );
            }
        }
    }

    #[test]
    fn nondefault_chip_scale_round_trips() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("chips.mwsol");
        let mut expected = solution();
        expected.bb_chips = 3;
        write_fixture(&path, &expected, MwsolStorage::F32).unwrap();
        assert_eq!(decode_via_reader(&path).unwrap(), expected);
    }

    #[test]
    fn counting_hash_writer_handles_short_writes_and_io_errors() {
        struct ShortWriter {
            bytes: Vec<u8>,
            max_write: usize,
            fail_after: Option<usize>,
        }

        impl Write for ShortWriter {
            fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
                if self
                    .fail_after
                    .is_some_and(|limit| self.bytes.len() >= limit)
                {
                    return Err(std::io::Error::other("injected write failure"));
                }
                let remaining = self
                    .fail_after
                    .map_or(usize::MAX, |limit| limit.saturating_sub(self.bytes.len()));
                let take = bytes.len().min(self.max_write).min(remaining);
                self.bytes.extend_from_slice(&bytes[..take]);
                Ok(take)
            }

            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }

        let payload = b"metadata-stream-payload";
        let mut writer = CountingHashWriter::new(ShortWriter {
            bytes: Vec::new(),
            max_write: 3,
            fail_after: None,
        });
        writer.write_all(payload).unwrap();
        let (inner, written, checksum) = writer.finish();
        assert_eq!(inner.bytes, payload);
        assert_eq!(written, payload.len() as u64);
        assert_eq!(checksum, *blake3::hash(payload).as_bytes());

        let mut failing = CountingHashWriter::new(ShortWriter {
            bytes: Vec::new(),
            max_write: 3,
            fail_after: Some(6),
        });
        assert!(failing.write_all(payload).is_err());
    }

    #[test]
    fn strategy_limit_is_derived_from_two_gibibyte_index_budget() {
        let maximum_bytes = checked_strategy_index_len(MAX_STRATEGY_BLOCKS).unwrap();
        assert!(maximum_bytes <= 2 * 1024 * 1024 * 1024);
        assert!(maximum_bytes + MWSOL_INDEX_ENTRY_LEN as u64 > 2 * 1024 * 1024 * 1024);
        assert!(matches!(
            checked_strategy_index_len(MAX_STRATEGY_BLOCKS + 1),
            Err(MwSolError::StrategyCountTooLarge { declared, limit })
                if declared == MAX_STRATEGY_BLOCKS + 1 && limit == MAX_STRATEGY_BLOCKS
        ));
    }

    #[test]
    fn oversized_header_count_is_rejected_before_index_access() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("oversized-count.mwsol");
        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let mut header = peek_header(&path).unwrap();
        header.strategy_count = MAX_STRATEGY_BLOCKS + 1;
        let mut file = OpenOptions::new().write(true).open(&path).unwrap();
        file.seek(SeekFrom::Start(0)).unwrap();
        file.write_all(&encode_header(header)).unwrap();
        file.sync_all().unwrap();
        drop(file);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::StrategyCountTooLarge { declared, limit })
                if declared == MAX_STRATEGY_BLOCKS + 1 && limit == MAX_STRATEGY_BLOCKS
        ));
    }

    #[test]
    fn failed_write_preserves_existing_artifact() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("atomic.mwsol");
        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let before = std::fs::read(&path).unwrap();
        let mut invalid = solution();
        invalid.strategies[0].probabilities[0] = f32::NAN;
        assert!(matches!(
            write_fixture(&path, &invalid, MwsolStorage::F32),
            Err(MwSolError::InvalidStrategy(_))
        ));
        assert_eq!(std::fs::read(&path).unwrap(), before);
    }

    #[test]
    fn indexed_artifact_round_trips_and_pages_selected_frames() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("profile.mwsol");
        let expected = solution();
        write_fixture(&path, &expected, MwsolStorage::F32).unwrap();
        write_fixture(&path, &expected, MwsolStorage::F32).unwrap();

        let header = peek_header(&path).unwrap();
        assert_eq!(header.iterations, 99);
        assert_eq!(header.strategy_count, expected.strategies.len() as u64);
        assert!(header.metadata_compressed_len > 0);
        assert!(header.metadata_uncompressed_len > 0);

        let mut reader = MwSolReader::open(&path).unwrap();
        assert_eq!(peek_header(&path).unwrap(), header);
        assert_eq!(reader.format_version(), MWSOL_FORMAT_VERSION);
        assert_eq!(reader.strategy_count(), expected.strategies.len());
        assert_eq!(reader.metadata().trunk.iterations, 99);
        let page = reader.read_strategy_page(1, 2).unwrap();
        assert_eq!(page.cursor, 1);
        assert_eq!(page.next_cursor, Some(3));
        assert_eq!(page.total, expected.strategies.len());
        assert_eq!(page.strategies.as_slice(), &expected.strategies[1..3]);
        assert!(matches!(
            reader.read_strategy_page(expected.strategies.len() + 1, 1),
            Err(MwSolError::InvalidCursor { .. })
        ));
        assert!(matches!(
            reader.read_strategy_page(0, 0),
            Err(MwSolError::InvalidPageLimit { .. })
        ));
        assert!(matches!(
            reader.read_strategy_page(0, MWSOL_MAX_PAGE_LIMIT + 1),
            Err(MwSolError::InvalidPageLimit { .. })
        ));

        let decoded = decode_via_reader(&path).unwrap();
        assert_eq!(decoded, expected);
        assert!(decoded.strategy(expected.strategies[0].key).is_some());
    }

    #[test]
    fn index_chunks_have_bounded_tail_and_f32_u16_decode_same_profiles() {
        let directory = tempfile::tempdir().unwrap();
        let f32_path = directory.path().join("f32.mwsol");
        let u16_path = directory.path().join("u16.mwsol");
        let expected = multi_chunk_solution();
        assert!(expected.strategies.len() * MWSOL_INDEX_ENTRY_LEN > MWSOL_INDEX_CHUNK_BYTES);

        write_fixture(&f32_path, &expected, MwsolStorage::F32).unwrap();
        write_fixture(&u16_path, &expected, MwsolStorage::U16).unwrap();

        let f32_decoded = decode_via_reader(&f32_path).unwrap();
        let u16_decoded = decode_via_reader(&u16_path).unwrap();
        assert_eq!(f32_decoded, expected);
        assert_eq!(u16_decoded.config_toml, expected.config_toml);
        assert_eq!(u16_decoded.strategies.len(), expected.strategies.len());
        for ((f32_block, u16_block), expected_block) in f32_decoded
            .strategies
            .iter()
            .zip(&u16_decoded.strategies)
            .zip(&expected.strategies)
        {
            assert_eq!(f32_block.key, u16_block.key);
            assert_eq!(f32_block.actions, u16_block.actions);
            assert_eq!(f32_block.key, expected_block.key);
            assert!(
                u16_block
                    .probabilities
                    .iter()
                    .zip(&expected_block.probabilities)
                    .all(|(got, want)| (got - want).abs() <= 1.0 / f32::from(u16::MAX))
            );
        }
        // Reading the last two entries confirms the non-full tail chunk was
        // written at the correct index offset after a completed chunk.
        let mut reader = MwSolReader::open(&u16_path).unwrap();
        let tail = reader
            .read_strategy_page(expected.strategies.len() - 2, 2)
            .unwrap();
        assert_eq!(tail.strategies.len(), 2);
        assert_eq!(
            tail.strategies[0].key,
            expected.strategies[expected.strategies.len() - 2].key
        );
        assert_eq!(tail.next_cursor, None);
    }

    #[test]
    fn an_unselected_corrupt_frame_does_not_expand_but_fails_when_selected() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("selective.mwsol");
        let expected = solution();
        write_fixture(&path, &expected, MwsolStorage::F32).unwrap();
        let header = peek_header(&path).unwrap();
        let corrupt_index = expected.strategies.len() - 1;
        let entry = read_index_entry(&path, header, corrupt_index);
        flip_byte(
            &path,
            frames_start(header) + entry.offset + entry.compressed_len / 2,
        );

        let mut reader = MwSolReader::open(&path).unwrap();
        let first_page = reader.read_strategy_page(0, 2).unwrap();
        assert_eq!(first_page.strategies.as_slice(), &expected.strategies[..2]);
        assert!(matches!(
            reader.read_strategy_page(corrupt_index, 1),
            Err(MwSolError::StrategyChecksumMismatch { index })
                if index == corrupt_index
        ));
        assert!(matches!(
            decode_via_reader(&path),
            Err(MwSolError::StrategyChecksumMismatch { index })
                if index == corrupt_index
        ));
    }

    #[test]
    fn selected_paths_skip_unrelated_frames_and_deduplicate_ancestors() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("paths.mwsol");
        let expected = multi_chunk_solution();
        write_fixture(&path, &expected, MwsolStorage::F32).unwrap();
        let [root, left, unrelated, right, ..] = expected.public_states.as_slice() else {
            panic!("fixture must have at least three child decisions");
        };
        let header = peek_header(&path).unwrap();
        let corrupt_index = expected
            .strategies
            .partition_point(|block| block.key.history < unrelated.history);
        let entry = read_index_entry(&path, header, corrupt_index);
        flip_byte(&path, frames_start(header) + entry.offset);

        let mut reader = MwSolReader::open(&path).unwrap();
        let blocks = reader
            .read_paths(&[right.history, left.history, right.history])
            .unwrap();
        let wanted: Vec<_> = expected
            .strategies
            .into_iter()
            .filter(|block| {
                [root.history, left.history, right.history].contains(&block.key.history)
            })
            .collect();
        assert_eq!(blocks, wanted);
        assert!(matches!(
            reader.read_all_strategies(),
            Err(MwSolError::StrategyChecksumMismatch { index }) if index == corrupt_index
        ));
    }

    #[test]
    fn metadata_and_index_corruption_are_detected_before_strategy_reads() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("regions.mwsol");
        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let header = peek_header(&path).unwrap();
        flip_byte(
            &path,
            MWSOL_HEADER_LEN as u64 + header.metadata_compressed_len / 2,
        );
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::MetadataChecksumMismatch)
        ));

        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let header = peek_header(&path).unwrap();
        flip_byte(&path, index_start(header) + 1);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::IndexChecksumMismatch)
        ));
    }

    #[test]
    fn truncation_and_trailing_bytes_are_rejected_by_exact_file_length() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("length.mwsol");
        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let file = OpenOptions::new().write(true).open(&path).unwrap();
        let original_len = file.metadata().unwrap().len();
        file.set_len(original_len - 1).unwrap();
        file.sync_all().unwrap();
        drop(file);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::Truncated)
        ));

        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let mut file = OpenOptions::new().append(true).open(&path).unwrap();
        file.write_all(&[0]).unwrap();
        file.sync_all().unwrap();
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::LengthMismatch)
        ));
    }

    #[test]
    fn declared_decompression_lengths_and_limits_are_enforced() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("limits.mwsol");
        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();

        let mut header = peek_header(&path).unwrap();
        header.metadata_uncompressed_len = MAX_METADATA_UNCOMPRESSED_BYTES + 1;
        let mut file = OpenOptions::new().write(true).open(&path).unwrap();
        file.seek(SeekFrom::Start(0)).unwrap();
        file.write_all(&encode_header(header)).unwrap();
        file.sync_all().unwrap();
        drop(file);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::MetadataTooLarge { declared, .. })
                if declared == MAX_METADATA_UNCOMPRESSED_BYTES + 1
        ));

        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let header = peek_header(&path).unwrap();
        let mut entry = read_index_entry(&path, header, 0);
        entry.uncompressed_len += 1;
        rewrite_index_entry(&path, header, 0, entry);
        let mut reader = MwSolReader::open(&path).unwrap();
        assert!(matches!(
            reader.read_strategy_page(0, 1),
            Err(MwSolError::UncompressedLengthMismatch { .. })
        ));
        drop(reader);

        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let header = peek_header(&path).unwrap();
        let mut entry = read_index_entry(&path, header, 0);
        entry.uncompressed_len = MAX_STRATEGY_BLOCK_UNCOMPRESSED_BYTES + 1;
        rewrite_index_entry(&path, header, 0, entry);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::StrategyBlockTooLarge { index: 0, .. })
        ));
    }

    #[test]
    fn index_offsets_are_checked_even_with_a_valid_index_checksum() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("offset.mwsol");
        write_fixture(&path, &solution(), MwsolStorage::F32).unwrap();
        let header = peek_header(&path).unwrap();
        let mut entry = read_index_entry(&path, header, 0);
        entry.offset = 1;
        rewrite_index_entry(&path, header, 0, entry);
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::StrategyOffsetMismatch {
                index: 0,
                declared: 1,
                expected: 0
            })
        ));
    }

    #[test]
    fn unknown_solution_versions_are_explicitly_unsupported() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("unknown.mwsol");
        let mut prefix = [0u8; 10];
        prefix[..8].copy_from_slice(MAGIC);
        for version in [1u16, MWSOL_FORMAT_VERSION + 1] {
            prefix[8..10].copy_from_slice(&version.to_le_bytes());
            std::fs::write(&path, prefix).unwrap();
            assert!(matches!(
                MwSolReader::open(&path),
                Err(MwSolError::BadVersion { found, .. }) if found == version
            ));
        }
    }

    #[test]
    fn retired_solution_versions_require_resolving() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("trunk.mwsol");
        let mut prefix = [0u8; 10];
        prefix[..8].copy_from_slice(MAGIC);
        for version in [2u16, 5, 6, 7, 8, 9] {
            prefix[8..10].copy_from_slice(&version.to_le_bytes());
            std::fs::write(&path, prefix).unwrap();
            let error = MwSolReader::open(&path).unwrap_err();
            assert!(matches!(error, MwSolError::RetiredVersion { found } if found == version));
            assert_eq!(
                error.to_string(),
                format!(
                    ".mwsol version {version} is no longer supported; re-solve from the current configuration"
                )
            );
        }
    }

    #[test]
    fn rejects_unsorted_profiles() {
        let mut value = solution();
        value.strategies.swap(0, 1);
        assert!(matches!(
            value.validate(&test_trunk_metadata(99)),
            Err(MwSolError::UnsortedIndex)
        ));
    }

    #[test]
    fn inconsistent_opponent_counts_are_rejected_by_writer_and_reader() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("opponents.mwsol");
        for duplicate_class in [true, false] {
            let mut solution = solution();
            write_fixture(&path, &solution, MwsolStorage::F32).unwrap();
            let last = solution.strategies.len() - 1;
            let first_class = solution.strategies[0].key.bucket_path[0];
            let key = &mut solution.strategies[last].key;
            key.active_opponents += 1;
            if duplicate_class {
                key.bucket_path[0] = first_class;
            }
            let key = *key;
            assert!(
                matches!(write_fixture(&path, &solution, MwsolStorage::F32), Err(MwSolError::InvalidStrategy(found)) if found == key)
            );

            let header = peek_header(&path).unwrap();
            let mut entry = read_index_entry(&path, header, last);
            entry.key = key;
            rewrite_index_entry(&path, header, last, entry);
            assert!(
                matches!(MwSolReader::open(&path), Err(MwSolError::InvalidStrategy(found)) if found == key)
            );
        }
    }

    #[test]
    fn public_state_actor_must_index_a_stack() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("actor.mwsol");
        let mut solution = solution();
        solution.strategies.clear();
        write_fixture(&path, &solution, MwsolStorage::F32).unwrap();
        let state = &mut solution.public_states[0];
        state.actor = Some(state.remaining_stacks_chips.len() as u8);
        assert!(matches!(
            write_fixture(&path, &solution, MwsolStorage::F32),
            Err(MwSolError::InvalidPublicStates)
        ));

        rewrite_metadata(&path, &solution, &test_trunk_metadata(99));
        assert!(matches!(
            MwSolReader::open(&path),
            Err(MwSolError::InvalidPublicStates)
        ));
    }

    #[test]
    fn removed_stop_statuses_are_rejected_by_writer_and_reader() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("status.mwsol");
        let valid = solution();
        write_fixture(&path, &valid, MwsolStorage::F32).unwrap();
        let mut solution = valid;
        for status in ["completed", "sweep-limit", "converged"] {
            solution.stop_status = status.into();
            assert!(matches!(
                write_fixture(&path, &solution, MwsolStorage::F32),
                Err(MwSolError::InvalidSolutionMetadata)
            ));

            rewrite_metadata(&path, &solution, &test_trunk_metadata(99));
            assert!(matches!(
                MwSolReader::open(&path),
                Err(MwSolError::InvalidSolutionMetadata)
            ));
        }
    }

    #[test]
    fn compact_history_trie_resolves_and_is_integrity_checked() {
        let mut value = solution();
        let key = history_child([0; 16], 2, 1);
        value.histories.push(MultiwayHistoryNode {
            key,
            parent: [0; 16],
            actor: 2,
            action_index: 1,
            action: "raise-to:2500".into(),
        });
        value.public_states[0].history = key;
        for strategy in &mut value.strategies {
            strategy.key.history = key;
        }
        let expected = vec![MultiwayHistoryAction {
            actor: 2,
            action_index: 1,
            action: "raise-to:2500".into(),
        }];
        assert_eq!(value.resolve_history(key).unwrap(), expected);
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("history.mwsol");
        write_fixture(&file, &value, MwsolStorage::F32).unwrap();
        let reader = MwSolReader::open(&file).unwrap();
        assert_eq!(reader.metadata().resolve_history(key).unwrap(), expected);
        let metadata = test_trunk_metadata(99);
        value.validate(&metadata).unwrap();
        value.histories[0].action_index = 0;
        assert!(matches!(
            value.validate(&metadata),
            Err(MwSolError::InvalidHistoryTrie)
        ));
    }

    #[test]
    fn deep_history_trie_validation_is_stack_safe_and_linear_after_sorting() {
        let mut histories = Vec::with_capacity(4_096);
        let mut parent = [0; 16];
        for action_index in 0..4_096u32 {
            let actor = (action_index % 9) as u8;
            let key = history_child(parent, actor, action_index);
            histories.push(MultiwayHistoryNode {
                key,
                parent,
                actor,
                action_index,
                action: "check".into(),
            });
            parent = key;
        }
        histories.sort_unstable_by_key(|node| node.key);
        validate_histories(&histories).unwrap();
    }
    #[test]
    fn shared_quantizer_matches_the_previous_wire_algorithm() {
        let reference = |probabilities: &[f32], denominator: u64| {
            let sum: f64 = probabilities.iter().map(|&p| f64::from(p)).sum();
            let scaled: Vec<f64> = probabilities
                .iter()
                .map(|&p| f64::from(p) / sum * denominator as f64)
                .collect();
            let mut floors: Vec<u64> = scaled.iter().map(|&value| value.floor() as u64).collect();
            let floor_sum: u64 = floors.iter().sum();
            let remainder = denominator
                .saturating_sub(floor_sum)
                .min(floors.len() as u64);
            let mut order: Vec<usize> = (0..probabilities.len()).collect();
            order.sort_by(|&a, &b| {
                let fraction_a = scaled[a] - floors[a] as f64;
                let fraction_b = scaled[b] - floors[b] as f64;
                fraction_b
                    .partial_cmp(&fraction_a)
                    .unwrap_or(std::cmp::Ordering::Equal)
                    .then_with(|| a.cmp(&b))
            });
            for &index in order.iter().take(remainder as usize) {
                floors[index] += 1;
            }
            floors
        };

        let mut random = 0x9e37_79b9_7f4a_7c15u64;
        for len in 1..=32 {
            let mut probabilities = Vec::with_capacity(len);
            for _ in 0..len {
                random = random
                    .wrapping_mul(6_364_136_223_846_793_005)
                    .wrapping_add(1);
                probabilities.push(((random >> 32) as u32 % 10_000 + 1) as f32);
            }
            let denominator = u64::from(MWSOL_U16_DENOMINATOR);
            assert_eq!(
                quantize_largest_remainder(&probabilities, denominator),
                reference(&probabilities, denominator)
            );
        }
    }
    #[test]
    fn quantize_u16_sums_exactly_with_stable_ties() {
        assert_eq!(quantize_u16(&[0.5, 0.5]), vec![32_768, 32_767]);
        assert_eq!(quantize_u16(&[1.0 / 3.0; 3]), vec![21_845; 3]);

        let cases: &[&[f32]] = &[
            &[1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0],
            &[0.9999, 0.0001],
            &[1.0],
            &[0.5, 0.5],
            &[0.999_999_9, 0.000_000_1],
            &[0.1, 0.2, 0.3, 0.4],
            // Does not sum to 1.0; quantization must normalize by its own
            // sum rather than assume a pre-normalized input.
            &[2.0, 1.0, 1.0],
        ];
        for probabilities in cases {
            let quantized = quantize_u16(probabilities);
            assert_eq!(quantized.len(), probabilities.len());
            let sum: i64 = quantized.iter().map(|&q| i64::from(q)).sum();
            assert_eq!(
                sum,
                i64::from(u16::MAX),
                "quantized {quantized:?} for input {probabilities:?} summed to {sum}, expected {}",
                u16::MAX
            );
        }
    }

    #[test]
    fn u16_rows_require_the_exact_integer_denominator() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("unsigned.mwsol");
        let mut solution = solution();
        solution.strategies.truncate(1);
        write_fixture(&path, &solution, MwsolStorage::U16).unwrap();
        let key = solution.strategies[0].key;
        let raw = postcard::to_allocvec(&FrameBlock::U16 {
            key,
            quantized: vec![32_767, 32_767],
            action_ev: Vec::<f32>::new(),
        })
        .unwrap();
        rewrite_only_frame(&path, key, &raw);

        let mut reader = MwSolReader::open(&path).unwrap();
        assert!(
            matches!(reader.read_strategy_page(0, 1), Err(MwSolError::InvalidStrategy(found)) if found == key)
        );
    }

    #[test]
    fn u16_storage_round_trips_and_uses_the_full_denominator() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("unsigned.mwsol");
        let expected = solution();
        write_fixture(&path, &expected, MwsolStorage::U16).unwrap();

        let reader = MwSolReader::open(&path).unwrap();
        assert_eq!(reader.format_version(), MWSOL_FORMAT_VERSION);
        let decoded = decode_via_reader(&path).unwrap();
        for (got, want) in decoded.strategies.iter().zip(&expected.strategies) {
            assert_eq!(got.actions, want.actions);
            let max_error = got
                .probabilities
                .iter()
                .zip(&want.probabilities)
                .map(|(a, b)| (a - b).abs())
                .fold(0.0_f32, f32::max);
            assert!(max_error <= 1.0 / f32::from(u16::MAX));
        }
        let quantized = quantize_u16(&[1.0 / 3.0; 3]);
        assert_eq!(quantized.iter().map(|&q| u64::from(q)).sum::<u64>(), 65_535);
    }
}
