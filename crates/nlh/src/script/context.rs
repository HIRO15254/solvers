//! One vocabulary and evaluator over a decision's chip amounts and public facts.
//! `spot` selects the vocabulary, actions and literal grammar for each input dialect.
use super::{Value, VarKind, VarSource, Vars};
use crate::betting::{BettingState, SeatStatus};
use crate::{BoardFacts, ChipScale, MwChips, SeatId, Street, position_name, rank_name};

macro_rules! variables {
    (
        common { $( $common:ident => ($cname:literal, $ckind:ident), )* }
        history { $( $history:ident => ($hname:literal, $hkind:ident), )* }
        board { $( $board:ident => ($bname:literal, $bkind:ident), )* }
    ) => {
        #[derive(Clone, Copy, Debug, PartialEq, Eq)]
        pub enum TreeVar { $( $common, )* $( $history, )* $( $board, )* }

        impl Vars for TreeVar {
            fn name(self) -> &'static str {
                match self {
                    $( Self::$common => $cname, )*
                    $( Self::$history => $hname, )*
                    $( Self::$board => $bname, )*
                }
            }
            fn kind(self) -> VarKind {
                match self {
                    $( Self::$common => VarKind::$ckind, )*
                    $( Self::$history => VarKind::$hkind, )*
                    $( Self::$board => VarKind::$bkind, )*
                }
            }
        }
        impl TreeVar {
            pub const ALL: &'static [Self] = &[$( Self::$common, )* $( Self::$history, )* $( Self::$board, )*];
            pub const BOARD_INDEPENDENT: &'static [Self] = &[$( Self::$common, )* $( Self::$history, )*];
            #[cfg(test)]
            pub(super) const TEST_VARS: &'static [Self] = &[$( Self::$common, )* $( Self::$board, )*];
            pub fn is_board_var(self) -> bool { matches!(self, $( Self::$board )|*) }
        }
    };
}

variables! {
    common {
        Aggressions => ("aggressions", Number),
        Raises => ("raises", Number),
        Unopened => ("unopened", Bool),
        Players => ("players", Number),
        FlopPlayers => ("flop_players", Number),
        Position => ("position", Text),
        InPosition => ("in_position", Bool),
        Spr => ("spr", Number),
        Pot => ("pot", Number),
        ToCall => ("to_call", Number),
        FacingPct => ("facing_pct", Number),
        Cbet => ("cbet", Bool),
        Donk => ("donk", Bool),
    }
    history {
        Limpers => ("limpers", Number),
        Flats => ("flats", Number),
        Squeeze => ("squeeze", Bool),
        OpenColdCalls => ("open_cold_calls", Number),
        PreflopParticipant => ("preflop_participant", Bool),
        InPositionToLastAggressor => ("in_position_to_last_aggressor", Bool),
        LastPreflopAggressorPosition => ("last_preflop_aggressor_position", Text),
    }
    board {
        BoardCards => ("board_cards", Number),
        BoardSuits => ("board_suits", Number),
        BoardRanks => ("board_ranks", Number),
        StraightRanks => ("straight_ranks", Number),
        Paired => ("paired", Bool),
        Monotone => ("monotone", Bool),
        TwoTone => ("two_tone", Bool),
        Rainbow => ("rainbow", Bool),
        FlushPossible => ("flush_possible", Bool),
        StraightPossible => ("straight_possible", Bool),
        HighCard => ("high_card", Text),
        LowCard => ("low_card", Text),
    }
}

/// Seat-specific facts that are constant throughout a postflop subgame.
#[derive(Clone, Copy, Debug, Default)]
pub struct RulePlayer {
    pub position: &'static str,
    pub limpers: u8,
    pub flats: u8,
    pub squeeze: bool,
    pub open_cold_calls: u8,
    pub preflop_participant: bool,
    pub in_position_to_last_aggressor: bool,
    pub last_preflop_aggressor_position: &'static str,
}

impl RulePlayer {
    pub fn from_state(state: &BettingState, actor: SeatId) -> Self {
        let seats = state.num_seats();
        let position = |seat| position_name(seat, state.button, seats);
        let preflop = state.street == Street::Preflop;
        let rank = |seat: SeatId| (seat.index() + seats - state.button.next(seats).index()) % seats;
        Self {
            position: position(actor),
            limpers: state.preflop_limpers,
            flats: state.preflop_flats,
            squeeze: preflop && state.aggressive_actions > 0 && state.preflop_flats > 0,
            open_cold_calls: state.preflop_open_cold_calls,
            preflop_participant: state.preflop_participants.contains(actor),
            in_position_to_last_aggressor: preflop
                && state
                    .last_preflop_aggressor
                    .is_some_and(|seat| rank(actor) > rank(seat)),
            last_preflop_aggressor_position: state
                .last_preflop_aggressor
                .map(position)
                .unwrap_or(""),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PreviousAggressor {
    None,
    Actor,
    Opponent,
}

impl PreviousAggressor {
    pub fn relative_to<T: Eq>(aggressor: Option<T>, actor: T) -> Self {
        match aggressor {
            None => Self::None,
            Some(seat) if seat == actor => Self::Actor,
            Some(_) => Self::Opponent,
        }
    }
}

/// Monetary inputs stay in chips. Only absolute amount variables are in BB.
#[derive(Clone, Copy, Debug)]
pub struct RuleContext {
    pub player: RulePlayer,
    pub players: u8,
    pub flop_players: u8,
    pub aggressions: u32,
    pub in_position: bool,
    pub scale: ChipScale,
    pub pot: MwChips,
    pub to_call: MwChips,
    pub effective_remaining: MwChips,
    pub previous_aggressor: PreviousAggressor,
    pub board: BoardFacts,
}

impl RuleContext {
    /// Public betting trees do not deal individual boards. Their dialect
    /// rejects board predicates before conditions are lowered.
    pub fn from_state(state: &BettingState, actor: SeatId) -> Self {
        let player = RulePlayer::from_state(state, actor);
        let in_position = if state.street == Street::Preflop {
            actor == state.button
        } else {
            let seats = state.num_seats();
            (0..seats)
                .map(|step| state.button.advance(seats - step, seats))
                .find(|seat| state.seats[*seat].status != SeatStatus::Folded)
                == Some(actor)
        };
        let opponent = state
            .opponents(actor)
            .map(|seat| state.seats[seat].remaining)
            .max()
            .unwrap_or(MwChips::ZERO);
        Self {
            player,
            players: state.players_on_street(state.street),
            flop_players: state.flop_players,
            aggressions: state.aggressive_actions,
            in_position,
            scale: state.scale(),
            pot: state.pot_size(),
            to_call: state.amount_to_call(actor),
            effective_remaining: state.seats[actor].remaining.min(opponent),
            previous_aggressor: PreviousAggressor::relative_to(
                state.previous_street_aggressor,
                actor,
            ),
            board: BoardFacts::default(),
        }
    }

    #[cfg(test)]
    pub(super) fn fixture() -> Self {
        Self {
            player: RulePlayer {
                position: "IP",
                ..Default::default()
            },
            players: 2,
            flop_players: 2,
            aggressions: 0,
            in_position: true,
            scale: ChipScale::new(1).unwrap(),
            pot: MwChips(100),
            to_call: MwChips::ZERO,
            effective_remaining: MwChips(500),
            previous_aggressor: PreviousAggressor::None,
            board: BoardFacts::default(),
        }
    }
}

impl VarSource<TreeVar> for RuleContext {
    fn value(&self, var: TreeVar) -> Value {
        use TreeVar::*;
        let player = &self.player;
        let board = &self.board;
        match var {
            Aggressions | Raises => Value::Number(f64::from(self.aggressions)),
            Unopened => Value::Bool(self.aggressions == 0),
            Players => Value::Number(self.players.into()),
            FlopPlayers => Value::Number(self.flop_players.into()),
            Position => Value::Text(player.position),
            InPosition => Value::Bool(self.in_position),
            Spr => Value::Number(if self.pot == MwChips::ZERO {
                f64::INFINITY
            } else {
                self.effective_remaining.raw() as f64 / self.pot.raw() as f64
            }),
            Pot => Value::Number(self.scale.to_bb(self.pot)),
            ToCall => Value::Number(self.scale.to_bb(self.to_call)),
            FacingPct => Value::Number(if self.pot == MwChips::ZERO {
                0.0
            } else {
                self.to_call.raw() as f64 * 100.0 / self.pot.raw() as f64
            }),
            Cbet => Value::Bool(
                self.aggressions == 0 && self.previous_aggressor == PreviousAggressor::Actor,
            ),
            Donk => Value::Bool(
                self.aggressions == 0 && self.previous_aggressor == PreviousAggressor::Opponent,
            ),
            Limpers => Value::Number(player.limpers.into()),
            Flats => Value::Number(player.flats.into()),
            Squeeze => Value::Bool(player.squeeze),
            OpenColdCalls => Value::Number(player.open_cold_calls.into()),
            PreflopParticipant => Value::Bool(player.preflop_participant),
            InPositionToLastAggressor => Value::Bool(player.in_position_to_last_aggressor),
            LastPreflopAggressorPosition => Value::Text(player.last_preflop_aggressor_position),
            BoardCards => Value::Number(f64::from(board.cards)),
            BoardSuits => Value::Number(f64::from(board.suits)),
            BoardRanks => Value::Number(f64::from(board.ranks)),
            StraightRanks => Value::Number(f64::from(board.straight_ranks)),
            Paired => Value::Bool(board.paired()),
            Monotone => Value::Bool(board.monotone()),
            TwoTone => Value::Bool(board.two_tone()),
            Rainbow => Value::Bool(board.rainbow()),
            FlushPossible => Value::Bool(board.flush_possible()),
            StraightPossible => Value::Bool(board.straight_possible()),
            HighCard => Value::Text(rank_name(board.high_rank)),
            LowCard => Value::Text(rank_name(board.low_rank)),
        }
    }
}
