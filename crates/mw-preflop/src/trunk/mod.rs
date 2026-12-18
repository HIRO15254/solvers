//! L0 hand-class tables of the trunk method.
//!
//! Opponents are independently conditioned on the hero's cards. T3 deliberately
//! permits opponent–opponent overlap, and excludes the union from the board.

pub mod classes;
pub mod l0;
pub mod tables;

pub mod l1;

mod scratch;

/// Product training showdown sample budgets for four or more active players.
pub(crate) const K4_SAMPLES: usize = 256;
pub(crate) const K4_MIN_SAMPLES: usize = 16;

// Same path limit as P1's hu_engine::MAX_TREE_DEPTH, including the root.
pub(crate) const MAX_TREE_DEPTH: usize = 512;

thread_local! {
    static TREE_STACK: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

// Windows' main stack is too small for debug recursive tree builders.
pub(crate) fn build_stack<T: Send>(
    f: impl FnOnce() -> anyhow::Result<T> + Send,
) -> anyhow::Result<T> {
    if TREE_STACK.get() {
        return f();
    }
    std::thread::scope(|scope| {
        std::thread::Builder::new()
            .name("public-tree".into())
            .stack_size(32 * 1024 * 1024)
            .spawn_scoped(scope, || {
                TREE_STACK.set(true);
                f()
            })?
            .join()
            .unwrap_or_else(|p| std::panic::resume_unwind(p))
    })
}

pub(crate) fn empty_menu(
    game: &crate::HoldemGame,
    state: &nlh::betting::BettingState,
    actor: usize,
) -> spot::SpotError {
    let position = nlh::position_name(
        nlh::SeatId(actor as u8),
        game.config().setup.button,
        game.num_players(),
    );
    spot::SpotError::new(
        spot::Code::NLH003,
        "tree",
        format!(
            "tree rules leave an empty action menu on {:?} for {position}",
            state.street
        ),
    )
}

/// Refuses a node whose path from the root, both ends included, exceeds the limit.
/// `ancestors` yields the action labels from the node up to the root.
pub(crate) fn check_depth<'a>(
    ancestors: impl Iterator<Item = &'a str> + Clone,
    street: nlh::Street,
) -> anyhow::Result<()> {
    let steps = ancestors.clone().count();
    if steps < MAX_TREE_DEPTH {
        return Ok(());
    }
    let mut line: Vec<&str> = ancestors.collect();
    line.reverse();
    let (head, tail) = (&line[..4], &line[steps - 4..]);
    Err(spot::SpotError::new(
        spot::Code::NLH003,
        "tree",
        format!(
            "action line {} / … / {} ({steps} steps) on {street:?} exceeds the maximum tree depth of {MAX_TREE_DEPTH}",
            head.join(" / "),
            tail.join(" / ")
        ),
    )
    .into())
}
