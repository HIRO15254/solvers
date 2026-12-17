//! Production adapter joining the betting, deal, settlement, and
//! utility layers into one generative no-limit Hold'em game.

use crate::betting::BettingMenu;
#[cfg(test)]
use crate::{betting::HandPhase, settlement::settle_showdown};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

#[cfg(test)]
use nlh::combo_cards;
use rustc_hash::FxHashMap;

use crate::betting::{Action, BettingState};
use crate::config::{MultiwayConfig, ValidatedMultiwayConfig};
#[cfg(test)]
use crate::sampler::SampledWorld;
use crate::sampler::{DealSampler, SampleError};
use crate::settlement::{
    Settlement, SettlementError, build_rated_pots, settle_ranked, settle_uncontested,
};
use crate::types::{MAX_SEATS, MwChips, SeatId, SeatVec};
use economics::icm::PreparedIcm;
use economics::{CompiledRake, RakeConfig, UtilityConfig};

const ICM_TERMINAL_CACHE_ENTRIES: usize = 65_536;

#[derive(Default)]
struct IcmCacheCounters {
    hits: AtomicU64,
    misses: AtomicU64,
    entries: AtomicU64,
}

#[derive(Clone)]
enum UtilityRuntime {
    ChipEv,
    TournamentIcm {
        calculator: Arc<PreparedIcm>,
        terminal_cache: Arc<Mutex<FxHashMap<[u64; MAX_SEATS], SeatVec<f64>>>>,
        counters: Arc<IcmCacheCounters>,
    },
}

/// A lazy public game. No betting tree is expanded up front; every child is
/// generated from a cloned [`BettingState`] when requested.
pub struct HoldemGame {
    config: ValidatedMultiwayConfig,
    root: BettingState,
    utility: UtilityRuntime,
    rake: CompiledRake,
    game_fingerprint: [u8; 32],
}

impl HoldemGame {
    pub fn new(
        config: &MultiwayConfig,
        utility: &UtilityConfig,
        rake: &RakeConfig,
    ) -> Result<Self, HoldemGameError> {
        config.validate_economics(utility, rake)?;
        let validated = config.validated()?;
        let root = BettingState::from_config(&validated)?;
        let scale = nlh::ChipScale::new(config.bb_chips).expect("validated chip scale");
        let compiled_rake = rake
            .compile(scale)
            .map_err(crate::config::ConfigError::from)?;
        let utility_runtime = match utility {
            UtilityConfig::ChipEv => UtilityRuntime::ChipEv,
            UtilityConfig::TournamentIcm {
                outside_field,
                payouts,
            } => {
                let outside_field = outside_field
                    .iter()
                    .map(|player| MwChips(player.stack_chips))
                    .collect();
                let starting = SeatVec::try_new(
                    validated
                        .seats
                        .iter()
                        .map(|seat| seat.starting_stack)
                        .collect(),
                )
                .expect("validated seat count is supported");
                let calculator = PreparedIcm::new(starting, outside_field, payouts.clone())?;
                UtilityRuntime::TournamentIcm {
                    calculator: Arc::new(calculator),
                    terminal_cache: Arc::new(Mutex::new(FxHashMap::default())),
                    counters: Arc::new(IcmCacheCounters::default()),
                }
            }
        };

        let mut hasher = blake3::Hasher::new();
        // v3 identifies chip-denominated game configuration.
        hasher.update(b"solvers.multiway.holdem.v3");
        hasher.update(&config.game_identity_bytes()?);

        hasher.update(&serde_json::to_vec(utility)?);
        hasher.update(&serde_json::to_vec(rake)?);
        let game_fingerprint = *hasher.finalize().as_bytes();
        Ok(Self {
            config: validated,
            root,
            utility: utility_runtime,
            rake: compiled_rake,
            game_fingerprint,
        })
    }

    pub fn config(&self) -> &ValidatedMultiwayConfig {
        &self.config
    }

    pub fn deal_sampler(&self) -> Result<DealSampler, SampleError> {
        DealSampler::new(
            self.config
                .seats
                .iter()
                .map(|seat| seat.range.clone())
                .collect(),
        )
    }

    pub fn legal_actions(&self, state: &BettingState) -> Vec<Action> {
        state
            .legal_actions(self.betting_for_state(state))
            .expect("a game-created state must preserve betting invariants")
    }

    fn betting_for_state(&self, state: &BettingState) -> &crate::config::BettingConfig {
        state
            .to_act
            .and_then(|seat| self.config.seats[seat].betting.as_ref())
            .unwrap_or(&self.config.betting)
    }

    pub fn action_label(action: &Action) -> String {
        let mut label = String::new();
        Self::write_label(action, &mut label);
        label
    }

    /// Appends `action`'s label to `out` instead of allocating a fresh
    /// `String`, so hot-path callers can reuse one scratch buffer across an
    /// entire node's action list.
    fn write_label(action: &Action, out: &mut String) {
        use std::fmt::Write as _;
        match action {
            Action::Fold => out.push_str("fold"),
            Action::Check => out.push_str("check"),
            Action::Call { amount, all_in } => {
                let _ = write!(out, "call:{}", amount.raw());
                if *all_in {
                    out.push_str(":all-in");
                }
            }
            Action::BetTo { to, all_in, .. } => {
                let _ = write!(out, "bet-to:{}", to.raw());
                if *all_in {
                    out.push_str(":all-in");
                }
            }
            Action::RaiseTo { to, all_in, .. } => {
                let _ = write!(out, "raise-to:{}", to.raw());
                if *all_in {
                    out.push_str(":all-in");
                }
            }
        }
    }

    #[cfg(test)]
    pub(crate) fn settle_terminal(
        &self,
        state: &BettingState,
        world: &SampledWorld,
    ) -> Result<Settlement, SettlementError> {
        match state.phase {
            HandPhase::Uncontested { .. } => settle_uncontested(state, self.rake),
            HandPhase::Runout | HandPhase::Showdown => {
                let holes = SeatVec::try_new(
                    (0..self.config.seats.len())
                        .map(|seat| {
                            let (first, second) = combo_cards(world.hole_combo(seat));
                            Some([first, second])
                        })
                        .collect(),
                )
                .expect("configured seat count is valid");
                settle_showdown(state, *world.runout(), &holes, self.rake)
            }
            HandPhase::Betting => Err(SettlementError::WrongPhase),
        }
    }

    /// Whether terminal utility is measured in chips rather than tournament prizes.
    pub fn is_chip_ev(&self) -> bool {
        matches!(self.utility, UtilityRuntime::ChipEv)
    }

    /// ICM terminal cache hits, misses and current entries; absent for chip EV.
    pub fn icm_cache_stats(&self) -> Option<(u64, u64, u64)> {
        match &self.utility {
            UtilityRuntime::ChipEv => None,
            UtilityRuntime::TournamentIcm { counters, .. } => Some((
                counters.hits.load(Ordering::Relaxed),
                counters.misses.load(Ordering::Relaxed),
                counters.entries.load(Ordering::Relaxed),
            )),
        }
    }

    /// Bake an ordering through the same settlement and utility path as solving.
    pub(crate) fn l0_ranked_utilities(
        &self,
        state: &BettingState,
        ranks: &SeatVec<Option<u16>>,
    ) -> anyhow::Result<Vec<f64>> {
        let settlement = settle_ranked(state, ranks.clone(), self.rake)?;
        Ok(self.utilities(&settlement)?.iter().copied().collect())
    }

    pub(crate) fn l0_uncontested_utilities(
        &self,
        state: &BettingState,
    ) -> anyhow::Result<Vec<f64>> {
        let settlement = settle_uncontested(state, self.rake)?;
        Ok(self.utilities(&settlement)?.iter().copied().collect())
    }

    /// Card-independent showdown structure for allocation-free physical deals.
    pub(crate) fn l0_rated_pots(
        &self,
        state: &BettingState,
    ) -> Result<crate::settlement::PotConstruction, SettlementError> {
        build_rated_pots(state, self.rake)
    }

    #[cfg(test)]
    pub(crate) fn real_reference_utilities(&self, settlement: &Settlement) -> Vec<f64> {
        self.utilities(settlement)
            .unwrap()
            .iter()
            .copied()
            .collect()
    }

    fn utilities(&self, settlement: &Settlement) -> Result<SeatVec<f64>, HoldemGameError> {
        self.stack_utilities(&settlement.final_stacks)
    }

    /// The seats' utilities with `final_stacks`, as a settlement that leaves them gives.
    pub(crate) fn l0_stack_utilities(&self, final_stacks: &[u64]) -> anyhow::Result<Vec<f64>> {
        let stacks = SeatVec::try_new(final_stacks.iter().map(|&raw| MwChips(raw)).collect())?;
        Ok(self.stack_utilities(&stacks)?.iter().copied().collect())
    }

    fn stack_utilities(
        &self,
        final_stacks: &SeatVec<MwChips>,
    ) -> Result<SeatVec<f64>, HoldemGameError> {
        match &self.utility {
            UtilityRuntime::ChipEv => Ok(SeatVec::try_new(
                self.config
                    .seats
                    .seats()
                    .map(|seat| {
                        (final_stacks[seat].raw() as f64
                            - self.config.seats[seat].starting_stack.raw() as f64)
                            / self.config.nominal_big_blind.raw() as f64
                    })
                    .collect(),
            )
            .expect("configured seat count is valid")),
            UtilityRuntime::TournamentIcm {
                calculator,
                terminal_cache,
                counters,
            } => {
                let mut key = [0u64; MAX_SEATS];
                for (slot, stack) in key.iter_mut().zip(final_stacks) {
                    *slot = stack.raw();
                }
                let cached = {
                    let cache = terminal_cache
                        .lock()
                        .map_err(|_| HoldemGameError::IcmCachePoisoned)?;
                    cache.get(&key).cloned()
                };
                if let Some(cached) = cached {
                    counters.hits.fetch_add(1, Ordering::Relaxed);
                    return Ok(cached);
                }
                counters.misses.fetch_add(1, Ordering::Relaxed);
                let deltas = calculator.terminal_delta(final_stacks)?;
                let mut cache = terminal_cache
                    .lock()
                    .map_err(|_| HoldemGameError::IcmCachePoisoned)?;
                if cache.len() < ICM_TERMINAL_CACHE_ENTRIES
                    && let std::collections::hash_map::Entry::Vacant(entry) = cache.entry(key)
                {
                    entry.insert(deltas.clone());
                    counters.entries.fetch_add(1, Ordering::Relaxed);
                }
                drop(cache);
                Ok(deltas)
            }
        }
    }

    pub fn num_players(&self) -> usize {
        self.config.seats.len()
    }

    pub fn root_state(&self) -> BettingState {
        self.root.clone()
    }

    pub fn actor(&self, state: &BettingState) -> Option<usize> {
        state.to_act.map(SeatId::index)
    }

    pub fn next_state_with(
        &self,
        state: &BettingState,
        actions: &[Action],
        action_index: usize,
    ) -> BettingState {
        let action = actions
            .get(action_index)
            .unwrap_or_else(|| {
                panic!(
                    "action index {action_index} outside {} actions",
                    actions.len()
                )
            })
            .clone();
        let mut next = state.clone();
        let betting = self.betting_for_state(state);
        next.apply_from_actions(action, actions, betting)
            .expect("legal action must apply");
        next
    }

    pub fn game_fingerprint(&self) -> [u8; 32] {
        self.game_fingerprint
    }
}

#[derive(Debug, thiserror::Error)]
pub enum HoldemGameError {
    #[error(transparent)]
    Config(#[from] crate::config::ConfigError),
    #[error(transparent)]
    Chips(#[from] crate::types::ChipAmountError),
    #[error(transparent)]
    Betting(#[from] crate::betting::BettingError),
    #[error(transparent)]
    Settlement(#[from] SettlementError),
    #[error(transparent)]
    Icm(#[from] economics::icm::IcmError),
    #[error("ICM terminal utility cache lock was poisoned")]
    IcmCachePoisoned,
    #[error(transparent)]
    Json(#[from] serde_json::Error),
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::betting::SeatStatus;
    use crate::config::{AnteConfig, BettingConfig, BlindConfig, SeatConfig};
    use crate::types::Street;
    use nlh::combo_index;

    fn betting(script: &str) -> BettingConfig {
        let raw = format!(
            "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 10\n[tree]\nscript = '''{script}'''\n"
        );
        crate::prepare::prepare(&raw, std::path::Path::new("unit.toml"))
            .unwrap()
            .lowered
            .game
            .betting
    }

    fn config() -> MultiwayConfig {
        MultiwayConfig {
            seats: (0..3)
                .map(|_| SeatConfig {
                    name: None,
                    stack_chips: MwChips(10_000),
                    range: String::new(),
                    betting: None,
                })
                .collect(),
            button: SeatId(0),
            blinds: BlindConfig::default(),
            ante: AnteConfig::None,
            betting: betting("preflop { replace raise [2.5bb, a] }"),
            forced_bets: None,
            bb_chips: 1000,
            chip_rounding: nlh::Rounding::Nearest,
        }
    }

    #[test]
    fn adapter_generates_three_seat_root_and_structured_actions() {
        let game = HoldemGame::new(&config(), &UtilityConfig::ChipEv, &RakeConfig::None).unwrap();
        let root = game.root_state();
        assert_eq!(game.actor(&root), Some(0));
        let labels: Vec<_> = game
            .legal_actions(&root)
            .iter()
            .map(HoldemGame::action_label)
            .collect();
        assert!(labels.iter().any(|label| label == "fold"));
        assert!(labels.iter().any(|label| label.starts_with("raise-to:")));

        let mut unique = labels.clone();
        unique.sort_unstable();
        unique.dedup();
        assert_eq!(unique.len(), labels.len());
    }

    #[test]
    fn actor_specific_betting_profile_overrides_global_sizes() {
        let mut config = config();
        let seat_profile = betting("preflop { replace raise [7bb] }");
        config.seats[0].betting = Some(seat_profile);
        let game = HoldemGame::new(&config, &UtilityConfig::ChipEv, &RakeConfig::None).unwrap();
        let root = game.root_state();
        let labels: Vec<_> = game
            .legal_actions(&root)
            .iter()
            .map(HoldemGame::action_label)
            .collect();
        assert!(labels.iter().any(|label| label == "raise-to:7000"));
        assert!(!labels.iter().any(|label| label == "raise-to:2500"));
    }

    /// Manually built 3-seat all-in showdown, mirroring
    /// `settlement::tests::manual` (individual commits 5000/3000/1000 chips
    /// -- i.e. 5/3/1 bb -- with no common pot, all-in): pot layers are a
    /// 3000-chip main pot (all three seats eligible), a 4000-chip side pot
    /// (only seats 0 and 1 eligible), and a 2000-chip refund to seat 0.
    fn manual_three_way_allin() -> BettingState {
        use crate::betting::SeatState;
        use crate::types::SeatMask;
        let individual = [5_000u64, 3_000, 1_000];
        let seats = individual
            .iter()
            .map(|&amount| SeatState {
                starting_stack: MwChips(amount),
                remaining: MwChips::ZERO,
                status: SeatStatus::AllIn,
                dead_committed: MwChips::ZERO,
                common_committed: MwChips::ZERO,
                street_committed: [MwChips(amount), MwChips::ZERO, MwChips::ZERO, MwChips::ZERO],
                raise_reopen_at: None,
            })
            .collect();
        BettingState {
            seats: SeatVec::try_new(seats).unwrap(),
            button: SeatId(0),
            small_blind_seat: SeatId(1),
            big_blind_seat: SeatId(2),
            big_blind: MwChips(1_000),
            street: Street::River,
            street_active_players: [3; 4],
            flop_players: 3,
            to_act: None,
            bet_to_match: MwChips::ZERO,
            last_full_raise: MwChips(1_000),
            full_wager_established: false,
            pending: SeatMask::EMPTY,
            aggressive_actions: 0,
            flop_dealt: true,
            phase: HandPhase::Showdown,
            preflop_voluntary_call_seen: false,
            preflop_limpers: 0,
            preflop_flats: 0,
            last_preflop_aggressor: None,
            last_street_aggressor: None,
            previous_street_aggressor: None,
            preflop_participants: SeatMask::EMPTY,
            preflop_open_cold_calls: 0,
            chip_rounding: nlh::Rounding::Nearest,
        }
    }

    #[test]
    fn p2_settlement_uses_the_common_rake_rounding_unit() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 5\n[economics.rake]\nrate = 0.1\n";
        let settle = |raw: &str| {
            let prepared = crate::prepare::prepare(raw, std::path::Path::new("unit.toml")).unwrap();
            let game = HoldemGame::new(
                &prepared.lowered.game,
                &prepared.lowered.utility,
                &prepared.lowered.rake,
            )
            .unwrap();
            let world = SampledWorld::new(
                [("As", "Ah"), ("Ks", "Kh"), ("Qs", "Qh")]
                    .map(|(a, b)| combo_index(a.parse().unwrap(), b.parse().unwrap()))
                    .to_vec(),
                ["2c", "3d", "4h", "7s", "9c"].map(|c| c.parse().unwrap()),
            )
            .unwrap();
            game.settle_terminal(&manual_three_way_allin(), &world)
                .unwrap()
        };
        let fine = settle(raw);
        let coarse = settle(&(raw.to_owned() + "rounding_unit = 0.5\n"));
        assert_eq!(fine.total_rake, MwChips(700));
        assert_eq!(coarse.total_rake, MwChips(500));
        assert_eq!(
            coarse.final_stacks[SeatId(0)] - fine.final_stacks[SeatId(0)],
            MwChips(200)
        );
    }
}
