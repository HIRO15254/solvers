use crate::HoldemGame;
use anyhow::{Result, ensure};
use nlh::{
    SeatVec, Street,
    betting::{BettingState, HandPhase},
};

#[derive(Clone, Copy, Default, PartialEq, Eq)]
pub(super) enum StreetProvider {
    #[default]
    Joint,
    #[cfg(test)]
    Checkdown,
}

impl StreetProvider {
    pub(super) fn identity(self) -> &'static [u8] {
        match self {
            Self::Joint => b"joint.v1",
            #[cfg(test)]
            Self::Checkdown => b"checkdown.v1",
        }
    }

    #[cfg(test)]
    fn boundary(
        self,
        tree: &Subtree,
        z: usize,
        entered: BettingState,
    ) -> Result<Option<StreetBoundary>> {
        match self {
            Self::Joint => Ok(None),
            Self::Checkdown => {
                let mut terminal = z;
                while tree.nodes[terminal].actor.is_some() {
                    let node = &tree.nodes[terminal];
                    let check = node.labels.iter().position(|a| a == "check").ok_or_else(|| {
                        anyhow::anyhow!(
                            "{:?} checkdown boundary at node {z} requires a check at {:?} node {terminal}",
                            entered.street, node.street
                        )
                    })?;
                    terminal = node.children[check];
                }
                Ok(Some(StreetBoundary {
                    entered,
                    terminal,
                    values: super::pass::checkdown_boundary_values,
                }))
            }
        }
    }
}

pub(super) struct StreetBoundary {
    entered: BettingState,
    pub(super) terminal: usize,
    values: super::pass::StreetValues,
}

impl StreetBoundary {
    pub(super) fn value(
        &self,
        tree: &Subtree,
        board: &super::Board,
        reach: (Option<&[f64]>, &[f64]),
        seats: [usize; 2],
        values: &mut [f64],
        best: Option<&mut [f64]>,
    ) {
        let public = &board.cards[..self.entered.street.index() + 1];
        (self.values)(
            tree,
            self,
            (&self.entered, public, board),
            reach,
            seats,
            values,
            best,
        );
    }
}

pub struct Subtree {
    pub active: [usize; 2],
    /// Effective remaining stack divided by the pot before flop betting.
    pub flop_spr: f64,
    pub nodes: Vec<Node>,
    pub(super) street_providers: [StreetProvider; 2],
    // Empty for Joint. Otherwise indexed by the decision being entered.
    boundaries: Vec<Option<Box<StreetBoundary>>>,
}

pub struct Node {
    pub parent: Option<(usize, usize)>,
    pub actor: Option<usize>,
    pub street: Street,
    pub labels: Vec<String>,
    pub children: Vec<usize>,
    /// Whole-table chip utilities: one fold vector or win/tie/loss vectors.
    pub payoffs: Vec<Vec<f64>>,
}

impl Subtree {
    #[inline]
    pub(super) fn boundary(&self, child: usize) -> Option<&StreetBoundary> {
        self.boundaries.get(child).and_then(Option::as_deref)
    }

    pub(super) fn plays_street(&self, street: Street) -> bool {
        let [turn, river] = self.street_providers;
        (street < Street::Turn || turn == StreetProvider::Joint)
            && (street < Street::River || river == StreetProvider::Joint)
    }

    pub(crate) fn build(game: &HoldemGame, root: BettingState, active: [usize; 2]) -> Result<Self> {
        Self::build_with_streets(game, root, active, [StreetProvider::Joint; 2])
    }

    pub(super) fn build_with_streets(
        game: &HoldemGame,
        root: BettingState,
        active: [usize; 2],
        street_providers: [StreetProvider; 2],
    ) -> Result<Self> {
        crate::trunk::build_stack(|| {
            let mut tree = Self {
                active,
                flop_spr: active
                    .iter()
                    .map(|&s| root.seats[nlh::SeatId(s as u8)].remaining.raw())
                    .min()
                    .unwrap() as f64
                    / root.pot_size().raw() as f64,
                nodes: Vec::new(),
                street_providers,
                boundaries: Vec::new(),
            };
            tree.visit(game, root, None)?;
            if !tree.boundaries.is_empty() {
                tree.boundaries.resize_with(tree.nodes.len(), || None);
            }
            if game.is_chip_ev() {
                let reference = &tree
                    .nodes
                    .iter()
                    .find(|n| n.actor.is_none())
                    .unwrap()
                    .payoffs[0];
                for node in &tree.nodes {
                    for u in &node.payoffs {
                        for s in 0..game.num_players() {
                            if !active.contains(&s) {
                                ensure!(
                                    u[s].to_bits() == reference[s].to_bits(),
                                    "folded payoff changes in L1 subtree"
                                );
                            }
                        }
                    }
                }
            }
            Ok(tree)
        })
    }

    fn visit(
        &mut self,
        game: &HoldemGame,
        state: BettingState,
        parent: Option<(usize, usize)>,
    ) -> Result<usize> {
        crate::trunk::check_depth(
            std::iter::successors(parent, |&(p, _)| self.nodes[p].parent)
                .map(|(p, a)| self.nodes[p].labels[a].as_str()),
            state.street,
        )?;
        let z = self.nodes.len();
        let actor = if state.phase == HandPhase::Betting {
            let seat = game
                .actor(&state)
                .ok_or_else(|| anyhow::anyhow!("postflop decision without actor"))?;
            Some(
                self.active
                    .iter()
                    .position(|&s| s == seat)
                    .ok_or_else(|| anyhow::anyhow!("postflop actor outside active pair"))?,
            )
        } else {
            None
        };
        let actions = if actor.is_some() {
            game.legal_actions(&state)
        } else {
            Vec::new()
        };
        if let Some(actor) = actor
            && actions.is_empty()
        {
            return Err(crate::trunk::empty_menu(game, &state, self.active[actor]).into());
        }
        let payoffs = if actor.is_some() {
            Vec::new()
        } else if matches!(state.phase, HandPhase::Uncontested { .. }) {
            vec![game.l0_uncontested_utilities(&state)?]
        } else {
            [[2, 1], [1, 1], [1, 2]]
                .iter()
                .map(|r| {
                    let ranks = SeatVec::try_new(
                        (0..game.num_players())
                            .map(|s| self.active.iter().position(|&p| p == s).map(|i| r[i]))
                            .collect(),
                    )?;
                    game.l0_ranked_utilities(&state, &ranks)
                })
                .collect::<Result<_>>()?
        };
        self.nodes.push(Node {
            parent,
            actor,
            street: state.street,
            labels: actions.iter().map(HoldemGame::action_label).collect(),
            children: Vec::new(),
            payoffs,
        });
        for a in 0..actions.len() {
            let child = self.visit(
                game,
                game.next_state_with(&state, &actions, a),
                Some((z, a)),
            )?;
            self.nodes[z].children.push(child);
        }
        #[cfg(test)]
        if actor.is_some()
            && let Some((p, _)) = parent
            && self.nodes[p].street < state.street
        {
            let provider = match state.street {
                Street::Turn => self.street_providers[0],
                Street::River => self.street_providers[1],
                _ => unreachable!("later postflop street"),
            };
            if let Some(boundary) = provider.boundary(self, z, state)? {
                if self.boundaries.len() <= z {
                    self.boundaries.resize_with(z + 1, || None);
                }
                self.boundaries[z] = Some(Box::new(boundary));
            }
        }
        Ok(z)
    }
}
