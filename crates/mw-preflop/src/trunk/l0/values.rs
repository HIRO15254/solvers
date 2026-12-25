//! Provider selection and stateless values at the preflop-to-flop boundary.
use super::three::{ThreeBoards, ThreeOptions, ThreeTable};
use super::{Model, Profile, Reach, Terminal, Tree, eval::solver_reaches, solve::average_profile};
use crate::HoldemGame;
use crate::checkpoint::CheckpointError;
use crate::input::invalid;
use crate::trunk::classes::Classes;
use anyhow::{Context, Result, ensure};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
#[cfg(any(test, feature = "research"))]
use std::{
    io::Write,
    path::{Path, PathBuf},
};
use std::{
    sync::{
        Mutex,
        atomic::{AtomicUsize, Ordering},
    },
    time::Instant,
};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FlopProvider {
    Joint,
    Solve,
    Checkdown,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct FlopValues {
    pub two_way: FlopProvider,
    pub three_way: FlopProvider,
    pub four_plus: FlopProvider,
}

impl FlopValues {
    pub const CHECKDOWN: Self = Self {
        two_way: FlopProvider::Checkdown,
        three_way: FlopProvider::Checkdown,
        four_plus: FlopProvider::Checkdown,
    };
    pub const JOINT: Self = Self {
        two_way: FlopProvider::Joint,
        ..Self::CHECKDOWN
    };

    pub(super) fn validate(self) -> Result<()> {
        use FlopProvider::*;
        ensure!(
            matches!(self.two_way, Joint | Checkdown),
            invalid(
                "solver.values.two_way",
                "flop provider must be Joint or Checkdown"
            )
        );
        ensure!(
            matches!(self.three_way, Solve | Checkdown),
            invalid(
                "solver.values.three_way",
                "flop provider must be Solve or Checkdown"
            )
        );
        ensure!(
            self.four_plus == Checkdown,
            invalid("solver.values.four_plus", "flop provider must be Checkdown")
        );
        Ok(())
    }

    pub(super) fn select(self, active: usize) -> FlopProvider {
        match active {
            2 => self.two_way,
            3 => self.three_way,
            _ => self.four_plus,
        }
    }
}

/// Per-hand utilities in the game's settlement unit, in the leaf's active seat order.
/// A missing class keeps the checkdown value. Folded values are keyed by seat.
pub trait FlopTable {
    fn active(&self) -> &[Vec<Option<f64>>];
    fn folded(&self) -> &[(usize, f64)];
}

pub trait StatelessFlopProvider {
    type Table: FlopTable;

    /// `ranges[i]` gives the 169 class weights for `leaf.active[i]`.
    /// `None` keeps checkdown values for the entire leaf.
    fn value(
        &self,
        game: &HoldemGame,
        leaf: &Terminal,
        node: usize,
        ranges: &[[f64; 169]],
    ) -> Result<Option<Self::Table>>;
}

#[derive(Clone, Debug, Serialize)]
pub struct SolveValueOptions {
    pub every: u64,
    pub until: Option<u64>,
    pub solver: ThreeOptions,
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub log: Option<PathBuf>,
}

impl Default for SolveValueOptions {
    fn default() -> Self {
        Self {
            every: 100,
            until: None,
            solver: ThreeOptions::default(),
            #[cfg(any(test, feature = "research"))]
            log: None,
        }
    }
}

#[cfg(any(test, feature = "research"))]
#[derive(Serialize, Deserialize)]
struct Sidecar<T> {
    three: Vec<T>,
}

#[derive(Debug, Clone, Copy, Serialize)]
pub struct ValueRefresh {
    pub iteration: u64,
    pub solved_leaves: usize,
    pub fallback_leaves: usize,
    pub seconds: f64,
    pub interrupted: bool,
}

#[derive(Debug, thiserror::Error)]
#[error("three-player flop value refresh interrupted")]
struct RefreshInterrupted;

pub struct SolveValues {
    leaves: Vec<usize>,
    options: SolveValueOptions,
    tables: Mutex<Vec<Option<ThreeTable>>>,
    boards: Mutex<Option<ThreeBoards>>,
}

impl SolveValues {
    pub(super) fn build(tree: &Tree, options: SolveValueOptions) -> Result<Self> {
        ensure!(
            options.every > 0,
            invalid(
                "solver.values.solve.refresh_every",
                "leaf3 refresh interval must be positive"
            )
        );
        let leaves: Vec<_> = tree
            .nodes
            .iter()
            .enumerate()
            .filter_map(|(z, n)| {
                (n.terminal.as_ref()?.provider == Some(FlopProvider::Solve)).then_some(z)
            })
            .collect();
        Ok(Self {
            tables: Mutex::new(vec![None; leaves.len()]),
            leaves,
            options,
            boards: Mutex::new(None),
        })
    }

    pub(crate) fn options(&self) -> &SolveValueOptions {
        &self.options
    }

    #[cfg(test)]
    pub(crate) fn leaves(&self) -> &[usize] {
        &self.leaves
    }

    pub(crate) fn reset(&self) {
        self.tables.lock().unwrap().fill(None);
    }

    pub(crate) fn refresh_if_due(
        &self,
        tree: &Tree,
        model: &Model<'_>,
        sums: &Profile,
        reach: &[Reach],
        iteration: u64,
        stop: impl Fn() -> bool + Sync,
    ) -> Result<Option<ValueRefresh>> {
        if self.leaves.is_empty()
            || (iteration != 1 && !iteration.is_multiple_of(self.options.every))
            || self.options.until.is_some_and(|until| iteration > until)
        {
            return Ok(None);
        }
        let started = Instant::now();
        let solved = AtomicUsize::new(0);
        let fallback = AtomicUsize::new(0);
        let compute = || -> Result<Vec<_>> {
            if stop() {
                return Err(RefreshInterrupted.into());
            }
            let mut boards = self.boards.lock().unwrap();
            if boards.is_none() {
                *boards = Some(ThreeBoards::new(&self.options.solver)?);
            }
            let provider = super::three::ThreeProvider {
                boards: boards.as_ref().unwrap(),
                options: &self.options.solver,
            };
            let average_reach = (!sums.rows.iter().flatten().all(|&x| x == 0.0))
                .then(|| solver_reaches(tree, &average_profile(tree, sums, model), model));
            let reach = average_reach.as_deref().unwrap_or(reach);
            self.leaves
                .par_iter()
                .map(|&z| {
                    if stop() {
                        return Err(RefreshInterrupted.into());
                    }
                    let leaf = tree.nodes[z].terminal.as_ref().unwrap();
                    let ranges: Vec<_> = leaf
                        .active
                        .iter()
                        .map(|&seat| {
                            std::array::from_fn(|c| model.weights[seat][c] * reach[z].pi(seat, c))
                        })
                        .collect();
                    let table = if let Some(ordered) = reach[z].ordered() {
                        // The prior already integrates the folded seats on the full deal.
                        // Keep the active ranges raw rather than applying the folded-card fit.
                        provider.value_with_folds(model.game(), leaf, z, &ranges, Some(ordered))?
                    } else {
                        provider.value(model.game(), leaf, z, &ranges)?
                    };
                    if table.is_some() { &solved } else { &fallback }
                        .fetch_add(1, Ordering::Relaxed);
                    Ok(table)
                })
                .collect()
        };
        // An interrupted refresh cannot replace the last complete tables.
        // Resume will retry it from the same completed iteration.
        let interrupted = match compute() {
            Ok(tables) if !stop() => {
                #[cfg(any(test, feature = "research"))]
                self.log_refresh(tree, iteration, &tables)?;
                *self.tables.lock().unwrap() = tables;
                false
            }
            Ok(_) => true,
            Err(e) if e.is::<RefreshInterrupted>() => true,
            Err(e) => return Err(e),
        };
        Ok(Some(ValueRefresh {
            iteration,
            solved_leaves: solved.into_inner(),
            fallback_leaves: fallback.into_inner(),
            seconds: started.elapsed().as_secs_f64(),
            interrupted,
        }))
    }

    #[cfg(any(test, feature = "research"))]
    fn log_refresh(
        &self,
        tree: &Tree,
        iteration: u64,
        tables: &[Option<ThreeTable>],
    ) -> Result<()> {
        let Some(path) = &self.options.log else {
            return Ok(());
        };
        let mut file = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(path)?;
        for (&z, table) in self.leaves.iter().zip(tables) {
            if let Some(table) = table {
                let terminal = tree.nodes[z].terminal.as_ref().unwrap();
                serde_json::to_writer(
                    &mut file,
                    &serde_json::json!({
                        "refresh_iteration": iteration,
                        "terminal": z,
                        "path": tree.path(z).join("/"),
                        "active": terminal.active,
                        "table": table,
                    }),
                )?;
                file.write_all(b"\n")?;
            }
        }
        Ok(())
    }

    pub(crate) fn encode_state(&self) -> Result<Vec<u8>> {
        Ok(postcard::to_allocvec(&*self.tables.lock().unwrap())?)
    }

    pub(crate) fn decode_state(&self, bytes: &[u8]) -> Result<Vec<Option<ThreeTable>>> {
        let tables: Vec<_> = postcard::from_bytes(bytes)
            .context("invalid leaf3 state cache")
            .map_err(CheckpointError::TrunkState)?;
        self.validate_tables(&tables)?;
        Ok(tables)
    }

    pub(crate) fn set_tables(&self, tables: Vec<Option<ThreeTable>>) -> Result<()> {
        self.validate_tables(&tables)?;
        *self.tables.lock().unwrap() = tables;
        Ok(())
    }

    fn validate_tables(&self, tables: &[Option<ThreeTable>]) -> Result<()> {
        ensure!(
            tables.len() == self.leaves.len(),
            CheckpointError::InvalidSnapshot("leaf3 frozen cache does not match tree")
        );
        ensure!(
            tables.iter().flatten().all(|table| {
                table.active().len() == 3 && table.active().iter().all(|row| row.len() == 169)
            }),
            CheckpointError::InvalidSnapshot("invalid leaf3 table shape")
        );
        Ok(())
    }

    // The experimental sidecar includes null slots for 4+ player checkdowns in DFS order.
    #[cfg(any(test, feature = "research"))]
    fn sidecar_slots(tree: &Tree) -> impl Iterator<Item = FlopProvider> + '_ {
        tree.nodes.iter().filter_map(|node| {
            let t = node.terminal.as_ref()?;
            t.provider.filter(|_| t.active.len() >= 3)
        })
    }

    #[cfg(any(test, feature = "research"))]
    pub fn write_json(&self, tree: &Tree, path: &Path) -> Result<()> {
        let tables = self.tables.lock().unwrap();
        let mut next = tables.iter();
        let three = Self::sidecar_slots(tree)
            .map(|provider| {
                if provider == FlopProvider::Solve {
                    next.next().unwrap().as_ref()
                } else {
                    None
                }
            })
            .collect();
        std::fs::write(path, serde_json::to_vec_pretty(&Sidecar { three })?)?;
        Ok(())
    }

    #[cfg(any(test, feature = "research"))]
    pub fn read_json(&self, tree: &Tree, path: &Path) -> Result<()> {
        let Sidecar { three }: Sidecar<Option<ThreeTable>> =
            serde_json::from_slice(&std::fs::read(path)?)?;
        ensure!(
            three.len() == Self::sidecar_slots(tree).count(),
            "leaf3 frozen cache does not match tree"
        );
        self.set_tables(
            Self::sidecar_slots(tree)
                .zip(three)
                .filter_map(|(provider, table)| (provider == FlopProvider::Solve).then_some(table))
                .collect(),
        )
    }

    /// Seats for which `apply` replaces the entire checkdown row. A single
    /// missing class keeps the fallback for that seat, not for its opponents.
    pub(crate) fn mark_complete(&self, tree: &Tree, covered: &mut Vec<u16>) {
        covered.resize(tree.nodes.len(), 0);
        let tables = self.tables.lock().unwrap();
        for (&z, table) in self.leaves.iter().zip(tables.iter()) {
            covered[z] = 0;
            if let Some(table) = table {
                let terminal = tree.nodes[z].terminal.as_ref().unwrap();
                for (&s, row) in terminal.active.iter().zip(table.active()) {
                    if row.iter().all(Option::is_some) {
                        covered[z] |= 1 << s;
                    }
                }
            }
        }
    }

    pub(crate) fn apply<const N: usize>(
        &self,
        tree: &Tree,
        model: &Model<'_>,
        reach: &[Reach],
        seat: usize,
        mut values: [&mut [[f64; 169]]; N],
    ) {
        let tables = self.tables.lock().unwrap();
        for (&z, table) in self.leaves.iter().zip(tables.iter()) {
            let Some(table) = table else { continue };
            let terminal = tree.nodes[z].terminal.as_ref().unwrap();
            let r = &reach[z];
            let mut replace = |c: usize, value| {
                for slab in &mut values {
                    slab[z][c] = value;
                }
            };
            if let Some(pos) = terminal.active.iter().position(|&s| s == seat) {
                if r.ordered().is_some() {
                    for &c in &model.support[seat] {
                        if let Some(value) = table.active()[pos][c] {
                            replace(c, r.others(tree.seats, seat, c) * value);
                        }
                    }
                    continue;
                }
                let weighted = r.cards.as_ref().map(|_| {
                    let [a, b] = [
                        terminal.active[(pos + 1) % 3],
                        terminal.active[(pos + 2) % 3],
                    ];
                    // Match the opponent order used by the three-way contraction.
                    let others = [a.min(b), a.max(b)];
                    let weights = others.map(|s| std::array::from_fn(|d| r.range(model, s, d)));
                    (others, ThreeMass::new(weights, model.joint.is_some()))
                });
                for &c in &model.support[seat] {
                    if let Some(value) = table.active()[pos][c] {
                        let m = weighted.as_ref().map_or_else(
                            || {
                                (0..tree.seats)
                                    .filter(|&j| j != seat)
                                    .map(|j| r.mass(j, c))
                                    .product()
                            },
                            |(others, weights)| {
                                let folded = r.folded(tree.seats, &terminal.active, seat, c);
                                folded * model.joint_scale(c, others) * weights.deals(c)
                            },
                        );
                        replace(c, m * value);
                    }
                }
            } else if !model.game().is_chip_ev()
                && let Some(&(_, expected)) = table.folded().iter().find(|&&(s, _)| s == seat)
            {
                // The table holds the mean over the hands of the three left, so the reach
                // of a folded prize hero covers every other seat, the three included.
                for &c in &model.support[seat] {
                    replace(c, r.others(tree.seats, seat, c) * expected);
                }
            }
        }
    }
}

/// Constant-payoff contraction of the two active opponents' weighted ranges.
struct ThreeMass {
    ranges: [[f64; 169]; 2],
    disjoint: Option<[super::joint::Sums; 3]>,
}

impl ThreeMass {
    fn new(ranges: [[f64; 169]; 2], disjoint: bool) -> Self {
        use super::joint::Sums;
        Self {
            disjoint: disjoint.then(|| {
                [
                    Sums::new(ranges[0]),
                    Sums::new(ranges[1]),
                    Sums::new(std::array::from_fn(|d| ranges[0][d] * ranges[1][d])),
                ]
            }),
            ranges,
        }
    }

    fn deals(&self, c: usize) -> f64 {
        if let Some([a, b, both]) = &self.disjoint {
            return super::joint::disjoint(a, b, both, c);
        }
        let catalog = Classes::get();
        self.ranges
            .iter()
            .map(|r| {
                r.iter()
                    .enumerate()
                    .map(|(d, w)| f64::from(catalog.k(c, d)) * w)
                    .sum::<f64>()
            })
            .product()
    }
}
