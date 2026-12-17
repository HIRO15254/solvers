use anyhow::{Result, ensure};
use rustc_hash::FxHashMap;
use serde::Serialize;
use std::sync::RwLock;

use super::values::{FlopProvider, FlopValues, SolveValueOptions, SolveValues};
use crate::trunk::classes::Ordering3;
use crate::{BettingState, HistoryKey, HoldemGame};
use crate::{SeatId, SeatStatus, SeatVec, Street, betting::HandPhase};

/// DFS arena; every parent precedes its children. Ordering slots use ascending
/// active seats, independently of the hero evaluating the terminal.
pub struct Tree {
    flop_values: Option<FlopValues>,
    solve_values: Option<SolveValues>,
    pub nodes: Vec<Node>,
    pub seats: usize,
    pub flop_leaves: usize,
    pub game_fingerprint: [u8; 32],
}

pub struct Node {
    pub parent: Option<(usize, usize)>,
    pub history: HistoryKey,
    pub actor: Option<usize>,
    pub labels: Vec<String>,
    pub children: Vec<usize>,
    pub terminal: Option<Terminal>,
}

pub struct Terminal {
    pub provider: Option<FlopProvider>,
    pub active: Vec<usize>,
    l1: Option<crate::trunk::l1::Subtree>,
    pub state: BettingState,
    /// First scripted decision for a three-player flop, before the trunk checks it down.
    pub(crate) three_root: Option<Box<BettingState>>,
    /// One uncontested vector, three two-way vectors, or thirteen three-way
    /// vectors. Larger showdowns use the lazily filled ordering cache.
    pub payoffs: Vec<Vec<f64>>,
    pub(crate) cache: RwLock<FxHashMap<u64, [f64; 9]>>,
}

impl Terminal {
    pub fn joint(&self) -> Option<&crate::trunk::l1::Subtree> {
        (self.provider == Some(FlopProvider::Joint)).then(|| self.l1.as_ref().unwrap())
    }

    #[cfg(test)]
    pub(crate) fn joint_mut(&mut self) -> Option<&mut crate::trunk::l1::Subtree> {
        (self.provider == Some(FlopProvider::Joint)).then(|| self.l1.as_mut().unwrap())
    }

    pub(crate) fn ranked(&self, game: &HoldemGame, ranks: &[u16]) -> Result<Vec<f64>> {
        let ranks = SeatVec::try_new(
            (0..self.state.seats.len())
                .map(|i| self.active.iter().position(|&a| a == i).map(|a| ranks[a]))
                .collect(),
        )?;
        game.l0_ranked_utilities(&self.state, &ranks)
    }

    /// Translate hero-oriented T2/T3 ranks to the stored ascending-seat order.
    pub fn hero_payoffs(&self, hero: usize) -> Vec<f64> {
        let others: Vec<_> = self.active.iter().copied().filter(|&s| s != hero).collect();
        if self.active.len() == 2 {
            [[2, 1], [1, 1], [1, 2]]
                .iter()
                .map(|r| {
                    let stored: Vec<_> = self
                        .active
                        .iter()
                        .map(|&s| r[usize::from(s != hero)])
                        .collect();
                    let slot = if stored[0] > stored[1] {
                        0
                    } else if stored[0] == stored[1] {
                        1
                    } else {
                        2
                    };
                    self.payoffs[slot][hero]
                })
                .collect()
        } else {
            Ordering3::ALL
                .iter()
                .map(|o| {
                    let r = o.ranks();
                    let stored: Vec<_> = self
                        .active
                        .iter()
                        .map(|&s| {
                            r[if s == hero {
                                0
                            } else if s == others[0] {
                                1
                            } else {
                                2
                            }]
                        })
                        .collect();
                    self.payoffs[Ordering3::from_ranks(stored[0], stored[1], stored[2]).index()]
                        [hero]
                })
                .collect()
        }
    }
}

impl Tree {
    pub fn build(game: &HoldemGame) -> Result<Self> {
        Self::build_mode(game, game.root_state(), None)
    }

    pub fn build_with(game: &HoldemGame, values: FlopValues) -> Result<Self> {
        Self::build_with_options(game, values, SolveValueOptions::default())
    }

    pub fn build_with_options(
        game: &HoldemGame,
        values: FlopValues,
        options: SolveValueOptions,
    ) -> Result<Self> {
        values.validate()?;
        let mut tree = Self::build_mode(game, game.root_state(), Some(values))?;
        if values.three_way == FlopProvider::Solve {
            tree.solve_values = Some(SolveValues::build(&tree, options)?);
        }
        Ok(tree)
    }

    pub fn flop_values(&self) -> Option<FlopValues> {
        self.flop_values
    }

    pub fn solve_values(&self) -> Option<&SolveValues> {
        self.solve_values.as_ref()
    }

    #[cfg(test)]
    pub(super) fn build_root(game: &HoldemGame, root: BettingState) -> Result<Self> {
        Self::build_mode(game, root, None)
    }

    fn build_mode(
        game: &HoldemGame,
        root: BettingState,
        flop_values: Option<FlopValues>,
    ) -> Result<Self> {
        crate::trunk::build_stack(|| {
            let mut tree = Self {
                flop_values,
                solve_values: None,
                nodes: Vec::new(),
                flop_leaves: 0,
                seats: game.num_players(),
                game_fingerprint: game.game_fingerprint(),
            };
            tree.visit(game, root, HistoryKey::ROOT, None)?;
            Ok(tree)
        })
    }

    fn visit(
        &mut self,
        game: &HoldemGame,
        mut state: BettingState,
        history: HistoryKey,
        parent: Option<(usize, usize)>,
    ) -> Result<usize> {
        crate::trunk::check_depth(
            std::iter::successors(parent, |&(p, _)| self.nodes[p].parent)
                .map(|(p, a)| self.nodes[p].labels[a].as_str()),
            state.street,
        )?;
        let index = self.nodes.len();
        let mut l1 = None;
        let mut three_root = None;
        let mut provider = None;
        if state.phase == HandPhase::Betting
            && state.street != Street::Preflop
            && let Some(values) = self.flop_values
        {
            self.flop_leaves += 1;
            let active: Vec<_> = (0..self.seats)
                .filter(|&i| state.seats[SeatId(i as u8)].status != SeatStatus::Folded)
                .collect();
            let selected = values.select(active.len());
            let selected = if selected == FlopProvider::Joint
                && active
                    .iter()
                    .any(|&i| state.seats[SeatId(i as u8)].status != SeatStatus::Active)
            {
                FlopProvider::Checkdown
            } else {
                selected
            };
            provider = Some(selected);
            if selected == FlopProvider::Joint {
                l1 = Some(crate::trunk::l1::Subtree::build(
                    game,
                    state.clone(),
                    [active[0], active[1]],
                )?);
            }
            if active.len() == 3 {
                three_root = Some(Box::new(state.clone()));
            }
            while state.phase == HandPhase::Betting {
                let actions = game.legal_actions(&state);
                if actions.is_empty()
                    && let Some(actor) = game.actor(&state)
                {
                    return Err(crate::trunk::empty_menu(game, &state, actor).into());
                }
                let check = actions
                    .iter()
                    .position(|a| matches!(a, crate::betting::Action::Check))
                    .ok_or_else(|| anyhow::anyhow!("checkdown requires a legal check"))?;
                state = game.next_state_with(&state, &actions, check);
            }
        }
        let is_terminal = state.phase != HandPhase::Betting;
        let actor = if is_terminal {
            None
        } else {
            game.actor(&state)
        };
        ensure!(
            is_terminal || actor.is_some(),
            "non-terminal state without an actor at {history:?}"
        );
        ensure!(
            actor.is_none() || state.street == Street::Preflop,
            "reachable postflop decision on {:?} at {history:?}",
            state.street
        );
        let actions = if actor.is_some() {
            game.legal_actions(&state)
        } else {
            Vec::new()
        };
        if let Some(actor) = actor
            && actions.is_empty()
        {
            return Err(crate::trunk::empty_menu(game, &state, actor).into());
        }
        let terminal = if is_terminal {
            let active: Vec<_> = (0..self.seats)
                .filter(|&i| state.seats[SeatId(i as u8)].status != SeatStatus::Folded)
                .collect();
            let mut t = Terminal {
                provider,
                active,
                l1,
                state: state.clone(),
                three_root,
                payoffs: Vec::new(),
                cache: RwLock::new(FxHashMap::default()),
            };
            if matches!(state.phase, HandPhase::Uncontested { .. }) {
                t.payoffs.push(game.l0_uncontested_utilities(&state)?);
            } else {
                t.payoffs = match t.active.len() {
                    2 => [[2, 1], [1, 1], [1, 2]]
                        .iter()
                        .map(|r| t.ranked(game, r))
                        .collect::<Result<_>>()?,
                    3 => Ordering3::ALL
                        .iter()
                        .map(|o| t.ranked(game, &o.ranks()))
                        .collect::<Result<_>>()?,
                    k => vec![t.ranked(game, &vec![1; k])?],
                };
                // Chip EV of a folded player is independent of every showdown ordering.
                for i in 0..self.seats {
                    if game.is_chip_ev() && !t.active.contains(&i) {
                        ensure!(
                            t.payoffs.iter().all(|u| u[i] == t.payoffs[0][i]),
                            "folded payoff depends on ordering"
                        );
                    }
                }
                if game.is_chip_ev() && t.active.len() >= 4 {
                    // Check folded utilities before sampling, covering every
                    // possible sole winner and opposite strict rank orders.
                    let mut orders: Vec<Vec<u16>> = (0..t.active.len())
                        .map(|winner| {
                            (0..t.active.len())
                                .map(|i| if i == winner { 2 } else { 1 })
                                .collect()
                        })
                        .collect();
                    orders.push((1..=t.active.len() as u16).collect());
                    orders.push((1..=t.active.len() as u16).rev().collect());
                    for order in orders {
                        let u = t.ranked(game, &order)?;
                        for (i, &utility) in u.iter().enumerate() {
                            if !t.active.contains(&i) {
                                ensure!(
                                    utility == t.payoffs[0][i],
                                    "folded payoff depends on ordering"
                                );
                            }
                        }
                    }
                }
            }
            Some(t)
        } else {
            None
        };
        self.nodes.push(Node {
            parent,
            history,
            actor,
            labels: actions.iter().map(HoldemGame::action_label).collect(),
            children: Vec::new(),
            terminal,
        });
        if let Some(actor) = actor {
            for a in 0..actions.len() {
                let child = self.visit(
                    game,
                    game.next_state_with(&state, &actions, a),
                    history.child(actor, a),
                    Some((index, a)),
                )?;
                self.nodes[index].children.push(child);
            }
        }
        Ok(index)
    }

    pub fn path(&self, mut node: usize) -> Vec<String> {
        let mut path = Vec::new();
        while let Some((parent, action)) = self.nodes[node].parent {
            path.push(self.nodes[parent].labels[action].clone());
            node = parent;
        }
        path.reverse();
        path
    }

    pub fn export(&self) -> TreeExport {
        TreeExport {
            format: "p2-l0-tree",
            version: 1,
            nodes: self
                .nodes
                .iter()
                .enumerate()
                .filter_map(|(i, n)| {
                    n.actor.map(|actor| DecisionExport {
                        path: self.path(i),
                        actor,
                        actions: n.labels.clone(),
                    })
                })
                .collect(),
        }
    }

    pub fn l1_leaf_count(&self) -> usize {
        self.nodes
            .iter()
            .filter(|n| {
                n.terminal
                    .as_ref()
                    .is_some_and(|t| t.provider == Some(FlopProvider::Joint))
            })
            .count()
    }

    pub fn terminal_counts(&self) -> Vec<usize> {
        let mut counts = vec![0; self.seats + 1];
        for t in self.nodes.iter().filter_map(|n| n.terminal.as_ref()) {
            counts[t.active.len()] += 1;
        }
        counts
    }
}

#[derive(Serialize)]
pub struct TreeExport {
    pub format: &'static str,
    pub version: u32,
    pub nodes: Vec<DecisionExport>,
}

#[derive(Serialize)]
pub struct DecisionExport {
    pub path: Vec<String>,
    pub actor: usize,
    pub actions: Vec<String>,
}
