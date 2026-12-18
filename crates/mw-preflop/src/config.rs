//! Preflop game data from the validated common input.
use economics::{CompiledRake, UtilityConfig};
use nlh::script::{Rule, TreeVar};
use nlh::{SeatVec, TableSetup};
use spot::{SeatRange, Spot};

/// The same table, ranges and rules are shared by planning and solving.
pub struct MultiwayConfig {
    pub setup: TableSetup,
    pub ranges: SeatVec<SeatRange>,
    pub betting: BettingConfig,
}

#[derive(Debug, Default)]
pub struct BettingConfig {
    /// Compiled by Spot in source order; no condition text is reparsed by P2.
    pub nlh_rules: Vec<Rule<TreeVar>>,
}

impl std::fmt::Debug for MultiwayConfig {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("MultiwayConfig")
            .field("setup", &self.setup)
            .field("betting", &self.betting)
            .finish_non_exhaustive()
    }
}

impl MultiwayConfig {
    pub(crate) fn from_spot(spot: &Spot) -> Self {
        Self {
            setup: spot.table.setup.clone(),
            ranges: spot.ranges.clone(),
            betting: BettingConfig {
                nlh_rules: spot.tree.compiled.rules.clone(),
            },
        }
    }

    /// v4 identifies the actual table, range weights, ordered rules and payouts.
    /// Delimit variable-length data structurally, not by joining display strings.
    pub(crate) fn game_fingerprint(
        &self,
        utility: &UtilityConfig,
        rake: &CompiledRake,
    ) -> Result<[u8; 32], serde_json::Error> {
        let mut hash = blake3::Hasher::new();
        hash.update(b"solvers.multiway.holdem.v4");
        let TableSetup {
            button,
            starting_stacks,
            forced_antes,
            common_ante,
            forced_blinds,
            straddles,
            nominal_big_blind,
            preflop_first_to_act,
            chip_rounding,
        } = &self.setup;
        serde_json::to_writer(
            &mut hash,
            &(
                button,
                starting_stacks,
                forced_antes,
                common_ante,
                forced_blinds,
                straddles,
                nominal_big_blind,
                preflop_first_to_act,
                chip_rounding,
                utility,
                rake,
            ),
        )?;
        // One fixed-length vector per seat, in table and combo order.
        for seat in &self.ranges {
            for weight in seat.range.weights() {
                hash.update(&weight.to_le_bytes());
            }
        }
        for rule in &self.betting.nlh_rules {
            serde_json::to_writer(
                &mut hash,
                &(
                    rule.street,
                    rule.condition.to_string(),
                    rule.effect,
                    rule.action,
                    &rule.sizes,
                ),
            )?;
        }
        Ok(*hash.finalize().as_bytes())
    }
}

#[cfg(test)]
mod tests {
    use crate::trunk::l0::game_from_config;
    use std::path::Path;

    #[test]
    fn identity_distinguishes_posts_ranges_conditions_and_rake() {
        let raw = "schema = 'solvers.nlh/v1'\n[table]\nplayers = 3\nstack = 20\nante = 0.1\n\
                   [ranges]\nBTN = 'AA:0.25'\n[tree]\nscript = 'preflop when position == BTN { remove call }'\n\
                   [economics.rake]\nrate = 0.05\nwhen = 'showdown'\n";
        let identity = |raw: &str| {
            game_from_config(raw, Path::new("test.toml"))
                .unwrap()
                .game_fingerprint()
        };
        let base = identity(raw);
        for (before, after) in [
            ("ante = 0.1", "bb_ante = 0.3"),
            ("ante = 0.1", "ante = 0.1\nstraddles = [2]"),
            ("AA:0.25", "AA:0.5"),
            ("position == BTN", "position == SB"),
            ("showdown", "won_without_showdown"),
        ] {
            assert_ne!(base, identity(&raw.replace(before, after)), "{after}");
        }
    }
}
