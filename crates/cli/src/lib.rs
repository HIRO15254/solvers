//! `solvers` command-line interface, as a library.
//!
//! Input is parsed by `spot::Document`; each product owns its typed lowering.
//! Checkpoints retain the effective common input for self-contained resume.

pub static CLI_CANCEL: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
pub static CLI_EXIT_CODE: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(0);
static CLI_INTERRUPT_COUNT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);

#[cfg(unix)]
extern "C" fn handle_sigint(_signal: libc::c_int) {
    use std::sync::atomic::Ordering;
    if CLI_INTERRUPT_COUNT.fetch_add(1, Ordering::SeqCst) == 0 {
        CLI_CANCEL.store(true, Ordering::SeqCst);
    } else {
        unsafe { libc::_exit(130) }
    }
}

#[cfg(windows)]
unsafe extern "system" fn handle_console_interrupt(control_type: u32) -> i32 {
    use std::sync::atomic::Ordering;
    use windows_sys::Win32::System::Console::{CTRL_BREAK_EVENT, CTRL_C_EVENT};
    if control_type != CTRL_C_EVENT && control_type != CTRL_BREAK_EVENT {
        return 0;
    }
    if CLI_INTERRUPT_COUNT.fetch_add(1, Ordering::SeqCst) == 0 {
        CLI_CANCEL.store(true, Ordering::SeqCst);
    } else {
        std::process::exit(130);
    }
    1
}

pub fn install_signal_handler() -> anyhow::Result<()> {
    CLI_CANCEL.store(false, std::sync::atomic::Ordering::SeqCst);
    CLI_EXIT_CODE.store(0, std::sync::atomic::Ordering::SeqCst);
    CLI_INTERRUPT_COUNT.store(0, std::sync::atomic::Ordering::SeqCst);
    #[cfg(unix)]
    unsafe {
        if libc::signal(
            libc::SIGINT,
            handle_sigint as *const () as libc::sighandler_t,
        ) == libc::SIG_ERR
        {
            return Err(anyhow::anyhow!("installing SIGINT handler failed"));
        }
    }
    #[cfg(windows)]
    unsafe {
        if windows_sys::Win32::System::Console::SetConsoleCtrlHandler(
            Some(handle_console_interrupt),
            1,
        ) == 0
        {
            return Err(anyhow::anyhow!(
                "installing console interrupt handler failed"
            ));
        }
    }
    Ok(())
}

pub fn error_exit_code(error: &anyhow::Error) -> i32 {
    #[cfg(feature = "p2")]
    if error.is::<resume::ConfigMismatch>() {
        return 3;
    }
    #[cfg(feature = "p2")]
    if matches!(
        error.downcast_ref::<mw_preflop::checkpoint::CheckpointError>(),
        Some(mw_preflop::checkpoint::CheckpointError::WriteIo { .. })
    ) {
        return 1;
    }
    if error
        .chain()
        .any(|cause| cause.is::<runfiles::RunLockError>())
    {
        return 1;
    }
    if error
        .chain()
        .any(|cause| cause.is::<hu_postflop::views::NodeSelectionError>())
    {
        return 2;
    }
    if error
        .chain()
        .any(|cause| cause.is::<hu_postflop::input::MemoryLimitError>())
    {
        return 75;
    }
    #[cfg(feature = "p2")]
    if error
        .chain()
        .any(|cause| cause.is::<mw_preflop::trunk_run::ResourceLimit>())
    {
        return 75;
    }
    if error.chain().any(|cause| cause.is::<relock::InputError>()) {
        return 2;
    }
    if error.chain().any(|cause| {
        cause.is::<spot::SpotError>() || cause.is::<hu_postflop::profile::ProfileResolveError>()
    }) {
        return 2;
    }
    #[cfg(feature = "p2")]
    if error
        .chain()
        .any(|cause| cause.is::<mw_preflop::views::InputError>())
    {
        return 2;
    }
    #[cfg(feature = "p2")]
    if let Some(error) = error.downcast_ref::<mw_preflop::derive::DeriveError>() {
        return match error {
            mw_preflop::derive::DeriveError::Artifact(_) => 3,
            _ => 2,
        };
    }
    #[cfg(feature = "p2")]
    if error.is::<derive::ArtifactError>() {
        return 3;
    }
    #[cfg(feature = "p2")]
    if error.chain().any(|cause| {
        cause.is::<mw_preflop::mwsol::MwSolError>()
            || cause.is::<mw_preflop::checkpoint::CheckpointError>()
    }) {
        return 3;
    }
    #[cfg(not(feature = "p2"))]
    if error
        .chain()
        .any(|cause| cause.is::<product_support::ArtifactError>())
    {
        return 3;
    }
    if error.chain().any(|cause| {
        cause.is::<hu_postflop::sol::SolError>()
            || cause.is::<hu_postflop::checkpoint::CheckpointError>()
    }) {
        return 3;
    }
    let message = format!("{error:#}").to_ascii_lowercase();
    if message.contains("removed config family")
        || message.contains("unsupported .mw")
        || message.contains("bad magic")
        || message.contains("fingerprint mismatch")
        || message.contains("belongs to a different")
        || message.contains("config hash") && message.contains("checkpoint")
    {
        3
    } else if message.contains("resource limit")
        || message.contains("memory budget")
        || message.contains("exceeds memory")
        || message.contains("memory limit")
        || message.contains("node limit")
    {
        75
    } else if message.contains("parsing config")
        || message.contains("nlh00")
        || message.contains("validating")
        || message.contains("unknown field")
        || message.contains("schema")
        || message.contains("must be")
        || message.contains("requires --out")
    {
        2
    } else {
        1
    }
}
pub mod artifact_args;
#[cfg(feature = "p2")]
pub mod browse;
pub mod cache;
pub mod config_new;
#[cfg(feature = "p2")]
pub mod derive;
pub mod inspect;
pub mod line;
#[cfg(feature = "p2")]
pub mod multiway_artifact;
pub mod nlh_v1;
mod postflop_artifact;
#[cfg(not(feature = "p2"))]
mod product_support;
mod relock;
pub mod report;
pub mod resume;
pub mod run_dir;
pub mod runs;
pub mod solve;
mod tree;
pub mod validate;

use anyhow::Result;
use clap::{CommandFactory, FromArgMatches, Parser, Subcommand, parser::ValueSource};

#[derive(Parser)]
#[command(
    name = "solvers",
    version = if cfg!(feature = "p2") {
        concat!(env!("CARGO_PKG_VERSION"), " (", env!("SOLVERS_GIT_HASH"), ")")
    } else {
        concat!(env!("CARGO_PKG_VERSION"), " (", env!("SOLVERS_GIT_HASH"), "), heads-up postflop only")
    }
)]
#[command(about = "Poker solver")]
#[cfg_attr(
    not(feature = "p2"),
    command(
        long_about = "Poker solver\n\nThis build supports heads-up postflop. Preflop solving is not included."
    )
)]
struct Cli {
    /// Directory for machine-scoped caches (abstraction tables). Defaults to
    /// `SOLVERS_CACHE_DIR`, then the platform's per-user cache directory.
    /// Never write this into a config: a config naming a local path cannot
    /// be sent to another host.
    #[cfg_attr(not(feature = "p2"), arg(hide = true))]
    #[arg(long, global = true)]
    cache_dir: Option<std::path::PathBuf>,
    #[command(subcommand)]
    command: Command,
}

fn parse_poll_secs(value: &str) -> Result<f64, String> {
    let seconds: f64 = value.parse().map_err(|_| "expected a number of seconds")?;
    if !seconds.is_finite() || std::time::Duration::try_from_secs_f64(seconds.max(0.05)).is_err() {
        return Err("poll interval is not representable as a duration".into());
    }
    Ok(seconds)
}

#[derive(Subcommand)]
enum Command {
    /// Generate a heads-up postflop input from a saved preflop average strategy.
    #[cfg(feature = "p2")]
    Derive {
        /// Preflop run directory containing solution.mwsol.
        run: std::path::PathBuf,
        /// Preflop-only line in common-input notation (implicit folds included).
        #[arg(long)]
        line: String,
        /// Three distinct flop cards, for example "Ks 7h 2d".
        #[arg(long)]
        board: String,
        /// Heads-up postflop tree, solver, output and run settings (solvers.nlh/v1 TOML).
        #[arg(long)]
        base: Option<std::path::PathBuf>,
        /// Write effective input here; defaults to stdout. Warnings go to stderr.
        #[arg(long)]
        out: Option<std::path::PathBuf>,
    },
    /// Create a configuration template.
    Config {
        #[command(subcommand)]
        command: ConfigCommand,
    },
    /// Validate a solvers.nlh/v1 config without starting a solve.
    Validate {
        config: std::path::PathBuf,
        #[arg(long, value_enum, default_value = "human")]
        format: validate::ValidationFormat,
        /// Print the normalized, default-expanded effective configuration.
        #[arg(long)]
        show_effective: bool,
        /// Write the reparsable effective TOML configuration to this path.
        #[arg(long)]
        write_effective: Option<std::path::PathBuf>,
        /// Also estimate the tree size and memory required for a solve.
        #[arg(long)]
        resources: bool,
    },
    /// Build and inspect a heads-up postflop config's public tree without solving; preflop configs are rejected.
    Tree {
        config: std::path::PathBuf,
        /// Node history or slash-separated action labels; repeat for multiple nodes.
        /// `all` selects every action node.
        #[arg(long = "node", default_value = "root")]
        nodes: Vec<String>,
        /// Follow each selected node with the action nodes after it on its
        /// street, in tree order, stopping at chance and terminal nodes.
        #[arg(long)]
        rest_of_street: bool,
        #[arg(long, value_enum, default_value = "human")]
        format: validate::ValidationFormat,
    },
    /// Inspect or build an action line using only the config's table settings.
    Line {
        config: std::path::PathBuf,
        /// Explicit moves in action order, separated by commas (for example f,r2.5,c).
        /// An empty list inspects the root; omitted replays the config's spot.line.
        #[arg(long)]
        moves: Option<String>,
        #[arg(long, value_enum, default_value = "human")]
        format: validate::ValidationFormat,
    },
    /// Report what a run directory currently says about itself.
    Status {
        run: std::path::PathBuf,
        #[arg(long, value_enum, default_value = "human")]
        format: runs::ReportFormat,
    },
    /// Follow a run directory's event log until the run stops.
    Watch {
        run: std::path::PathBuf,
        /// Byte offset into `events.jsonl` to resume from. `solvers status`
        /// reports the offset to use.
        #[arg(long, default_value_t = 0)]
        from: u64,
        /// Seconds between polls while the run is still going.
        #[arg(long = "poll-secs", default_value_t = 1.0, value_parser = parse_poll_secs)]
        poll_secs: f64,
        #[arg(long, value_enum, default_value = "human")]
        format: runs::ReportFormat,
    },
    /// List the run directories under a runs root.
    Runs {
        #[command(subcommand)]
        command: RunsCommand,
    },
    /// Merge profile edits into a solved heads-up postflop input and optionally solve it.
    Relock {
        /// Heads-up postflop run directory or .sol artifact.
        source: std::path::PathBuf,
        /// New run directory.
        #[arg(
            long,
            conflicts_with = "print_config",
            required_unless_present = "print_config"
        )]
        out: Option<std::path::PathBuf>,
        /// Print the merged config without solving.
        #[arg(long)]
        print_config: bool,
        /// Profile TOML fragment; '-' reads stdin. Repeatable.
        #[arg(long)]
        add: Vec<std::path::PathBuf>,
        /// Node selector for a quick lock.
        #[arg(long, requires = "strategy")]
        node: Option<String>,
        /// Hand range for a quick lock.
        #[arg(long, requires = "node", conflicts_with = "category")]
        hands: Option<String>,
        /// Category expression for a quick lock.
        #[arg(long, requires = "node")]
        category: Option<String>,
        /// Comma-separated action=probability pairs.
        #[arg(long, requires = "node")]
        strategy: Option<String>,
        /// Lock confidence.
        #[arg(long, requires = "node")]
        confidence: Option<f64>,
        /// Replace entries of the same kind at the same node.
        #[arg(long)]
        replace: bool,
        /// Remove the existing profile before applying edits.
        #[arg(long)]
        clear_profile: bool,
        /// Freeze upstream actions to the source solution.
        #[arg(long)]
        freeze_upstream: bool,
        /// Re-solve only the line below a lock that gives every hand one action:
        /// stop on that line's exploitability, with %pot relative to the pot at
        /// the line node. The result assumes every hand arriving at the locked
        /// node takes the locked action.
        #[arg(long, requires = "freeze_upstream")]
        line: bool,
    },
    /// Solve the game described by a TOML config file.
    Solve {
        /// Path to the config file (see examples/).
        config: std::path::PathBuf,
        /// Run directory to create. Every artifact of the run lands here.
        #[arg(long)]
        out: std::path::PathBuf,
        /// Override worker threads.
        #[arg(long)]
        threads: Option<usize>,
        /// Override memory (auto: 80% physical RAM).
        #[arg(long)]
        memory: Option<String>,
        /// Override the v1 cumulative solve-time limit.
        #[arg(long)]
        max_time: Option<String>,
    },
    /// Continue heads-up postflop to its configured limits or preflop with new limits.
    /// Heads-up postflop updates solution.sol and run.json and keeps the cumulative time budget.
    /// Active in-place runs are rejected (exit 1); --out can fork an active source.
    #[cfg_attr(
        not(feature = "p2"),
        command(
            about = "Continue heads-up postflop to its configured limits. Updates solution.sol and run.json and keeps the cumulative time budget. Active in-place runs are rejected (exit 1); --out can fork an active source."
        )
    )]
    Resume {
        /// Run directory from `solve --out`, or a bare heads-up postflop `.ckpt`.
        #[cfg_attr(
            feature = "p2",
            arg(
                help = "Run directory from `solve --out`, a bare heads-up postflop `.ckpt`, or a self-contained preflop `.mwckpt`."
            )
        )]
        run: std::path::PathBuf,
        /// Fork the resumed run into a new, empty directory.
        #[arg(long)]
        out: Option<std::path::PathBuf>,
        /// Override worker threads.
        #[arg(long)]
        threads: Option<usize>,
        /// Override the memory budget for this resume segment.
        #[arg(long)]
        memory: Option<String>,
        /// Override the cumulative solve-time limit.
        #[arg(long)]
        max_time: Option<String>,
        /// Override the preflop final-pass iteration limit (preflop runs only).
        #[cfg(feature = "p2")]
        #[arg(long)]
        max_iterations: Option<u64>,
        /// Override the stop target for preflop runs only (for example, 0.05bb or 0.01%prizes).
        #[cfg(feature = "p2")]
        #[arg(long)]
        stop_target: Option<String>,

        /// Override periodic checkpoint cadence (for example, 15m).
        #[arg(long)]
        checkpoint_interval: Option<String>,
    },
    #[cfg(feature = "p2")]
    /// Browse a saved P2 .mwsol or experimental class-profile JSON interactively.
    Browse {
        file: std::path::PathBuf,
        /// Matching preflop TOML for class-profile JSON only.
        #[arg(long)]
        config: Option<std::path::PathBuf>,
        #[arg(long, value_enum, default_value = "auto")]
        color: browse::Color,
        /// root, a history (`r2.5c`), slash-separated action labels/indices, or a 32-digit history key (.mwsol).
        #[arg(long, default_value = "root")]
        node: String,
    },
    /// Open the heads-up postflop explorer.
    #[cfg_attr(
        feature = "p2",
        command(about = "Open the heads-up postflop explorer or inspect a preflop artifact.")
    )]
    Inspect {
        /// Path to a heads-up postflop config.
        #[cfg_attr(
            feature = "p2",
            arg(
                help = "Path to a heads-up postflop config, a preflop run directory, or a preflop .mwsol artifact."
            )
        )]
        #[arg(conflicts_with = "sol")]
        config: Option<std::path::PathBuf>,
        #[cfg(feature = "p2")]
        /// Preflop node views: root, a history (`r2.5c`), slash-separated action labels/indices, or a 32-digit history key.
        #[arg(long, default_value = "root")]
        node: String,
        #[cfg(feature = "p2")]
        /// Preflop artifact view to render.
        #[arg(long, value_enum, default_value = "node")]
        view: artifact_args::InspectView,
        #[cfg(feature = "p2")]
        /// Preflop `node` and `strategy` views: override the grid seat by name or index.
        #[arg(long)]
        actor: Option<String>,

        #[cfg(feature = "p2")]
        /// Evaluation boards for `--view ev` at the root of a preflop run directory.
        #[arg(long)]
        eval_boards: Option<usize>,
        #[cfg(feature = "p2")]
        /// Evaluation seed for `--view ev` at the root of a preflop run directory.
        #[arg(long)]
        seed: Option<u64>,
        /// Override the iteration limit for a heads-up postflop config.
        #[arg(long)]
        iterations: Option<u64>,
        /// Override the NashConv limit in a heads-up postflop config's utility unit.
        #[arg(long)]
        target_nash_conv: Option<f64>,
        /// Load a pre-solved `.sol` viewer artifact instead of solving a
        /// live config. Mutually exclusive with `config`.
        #[arg(long, conflicts_with = "config")]
        sol: Option<std::path::PathBuf>,
        /// Planned iteration budget for a river subgame's lazy re-solve
        /// (`--sol` only).
        #[arg(long = "river-iterations", default_value_t = 500)]
        river_iterations: u64,
        /// Stop a river re-solve early once its subgame's `nash_conv` drops
        /// below this (`--sol` only).
        #[arg(long = "river-target")]
        river_target: Option<f64>,
    },
    #[cfg(feature = "p2")]
    /// Re-evaluate a saved preflop average profile.
    Evaluate {
        solution: std::path::PathBuf,
        /// Evaluation boards for a preflop run directory or .mwckpt.
        #[arg(long)]
        eval_boards: Option<usize>,
        /// Evaluation seed for a preflop run directory or .mwckpt.
        #[arg(long)]
        seed: Option<u64>,
    },
    /// Export a JSON/CSV view, or a heads-up postflop lock TOML fragment, from an artifact.
    Export {
        solution: std::path::PathBuf,
        /// The view. `decision` (postflop, JSON only) holds `actions`,
        /// `strategy` and `ev` of the selected nodes from one load, so a
        /// `--resolve-rivers` re-solve serves all three.
        /// `lock` (postflop only) emits a TOML profile for one action node.
        #[arg(value_enum)]
        view: artifact_args::ExportView,
        #[arg(long, value_enum, default_value = "json")]
        format: artifact_args::ExportFormat,
        /// Postflop only: which node the per-node views cover. `root`, a
        /// betting-line history (`xr10c`; wager amounts are street raise-to targets),
        /// slash-separated action/chance labels (`check/check/Th`), or `all`
        /// for every stored action node. Tree
        /// accepts any node kind; other node views require action nodes.
        /// Repeat to export nodes from one load in the given order.
        #[cfg_attr(
            feature = "p2",
            arg(
                help = "Which node the per-node views cover: `root`, a betting-line history (`xr10c`; wager amounts are street raise-to targets), slash-separated action labels or indices (`check/check/Th`, `raise to 2.5/0`), or (postflop) `all` for every stored action node; a preflop .mwsol also takes its 32-digit history keys. Tree accepts any node kind; other node views require action nodes. Repeat to export nodes from one load in the given order."
            )
        )]
        #[arg(long, default_value = "root")]
        node: Vec<String>,
        /// Postflop only: follow each selected node with the action nodes
        /// after it on its street, in preorder, stopping at chance and
        /// terminal nodes (as `solvers tree --rest-of-street`).
        #[arg(long = "rest-of-street")]
        rest_of_street: bool,
        #[arg(long)]
        output: Option<std::path::PathBuf>,
        /// Postflop only: answer `actions` / `strategy` / `ev` / `decision` / `lock`
        /// at river nodes a `no-rivers` artifact does not store by
        /// re-solving their river subgame from the stored reach (recomputed
        /// values, not the solve's own). River profiles and frozen strategies
        /// are applied; frequency incentives use the run's final multipliers.
        /// Other views ignore it.
        #[arg(long = "resolve-rivers")]
        resolve_rivers: bool,
        /// Iteration budget of each postflop river re-solve (`--resolve-rivers`).
        #[arg(
            long = "river-iterations",
            default_value_t = 500,
            requires = "resolve_rivers"
        )]
        river_iterations: u64,
        /// Stop a postflop river re-solve early once its subgame's
        /// `nash_conv` drops below this (`--resolve-rivers`).
        #[arg(long = "river-target", requires = "resolve_rivers")]
        river_target: Option<f64>,
    },
    /// Compare two solutions from the same solver.
    Compare {
        left: std::path::PathBuf,
        right: std::path::PathBuf,
        /// Allow heads-up postflop spot and sized-action differences; topology,
        /// stored nodes, hand lists and utility units must still match.
        #[cfg_attr(
            feature = "p2",
            arg(
                long_help = "Allow heads-up postflop spot and sized-action differences; topology, stored nodes, hand lists and utility units must still match. Preflop retains seat/unit checks."
            )
        )]
        #[arg(long)]
        cross_game: bool,
    },
    /// Solve the same postflop config across multiple boards and write a
    /// CSV report (one row per board). Uses the configured storage, threads,
    /// and parallel settings; max_time applies separately to each board.
    Report {
        /// Heads-up postflop config; replaces its board with --boards/--boards-file.
        /// For solvers.nlh/v1, each replacement must fit the spot line.
        config: std::path::PathBuf,
        /// Comma-separated boards, each 3/4/5 cards (e.g.
        /// "Ks7h2d,Ks7h2c" or "Ks 7h 2d,Ks 7h 2c").
        #[arg(long)]
        boards: Option<String>,
        /// Path to a file with one board per line (blank lines and lines
        /// starting with `#` are skipped).
        #[arg(long = "boards-file")]
        boards_file: Option<std::path::PathBuf>,
        /// Write the CSV report to this path instead of stdout.
        #[arg(long)]
        output: Option<std::path::PathBuf>,
    },
}

#[derive(Subcommand)]
enum RunsCommand {
    /// List run directories directly under `root`.
    Ls {
        root: std::path::PathBuf,
        #[arg(long, value_enum, default_value = "human")]
        format: runs::ReportFormat,
    },
}

#[derive(Subcommand)]
enum ConfigCommand {
    /// Print or write a valid configuration template.
    New {
        /// Product to template (heads-up postflop DCFR: alpha=1.25, beta=0.5, gamma=4; pow4_reset defaults true only for i16).
        #[cfg_attr(
            feature = "p2",
            arg(
                long,
                value_enum,
                default_value = "p2",
                hide_possible_values = true,
                hide_default_value = true
            )
        )]
        #[cfg_attr(
            not(feature = "p2"),
            arg(long, value_enum, default_value = "p1", hide = true)
        )]
        product: config_new::ConfigProduct,
        #[arg(long, value_enum, default_value = "minimal")]
        template: config_new::ConfigTemplate,
        #[arg(long)]
        out: Option<std::path::PathBuf>,
    },
}
/// Parses `std::env::args()` and dispatches to the requested subcommand.
/// The `solvers` binary's `main` is just `cli::main_impl()`.
pub fn main_impl() -> Result<()> {
    let mut matches = Cli::command().get_matches();
    let written = |command, id| {
        matches
            .subcommand_matches(command)
            .is_some_and(|args| args.value_source(id) == Some(ValueSource::CommandLine))
    };
    #[cfg(feature = "p2")]
    let inspect_node_written = written("inspect", "node");
    #[cfg(feature = "p2")]
    let inspect_view_written = written("inspect", "view");
    let inspect_river_iterations_written = written("inspect", "river_iterations");
    let export_river_iterations_written = written("export", "river_iterations");
    let cli = Cli::from_arg_matches_mut(&mut matches).unwrap_or_else(|error| error.exit());
    if let Some(root) = cli.cache_dir.as_deref() {
        cache::set_root_override(root);
    }
    match cli.command {
        #[cfg(feature = "p2")]
        Command::Derive {
            run,
            line,
            board,
            base,
            out,
        } => derive::run(&run, &line, &board, base.as_deref(), out.as_deref()),
        Command::Config { command } => match command {
            ConfigCommand::New {
                product,
                template,
                out,
            } => config_new::run(product, template, out.as_deref()),
        },
        Command::Status { run, format } => runs::status(&run, format),
        Command::Watch {
            run,
            from,
            poll_secs,
            format,
        } => runs::watch(
            &run,
            from,
            std::time::Duration::from_secs_f64(poll_secs.max(0.05)),
            format,
            &CLI_CANCEL,
        ),
        Command::Runs { command } => match command {
            RunsCommand::Ls { root, format } => runs::list(&root, format),
        },
        Command::Validate {
            config,
            format,
            show_effective,
            write_effective,
            resources,
        } => validate::run(
            &config,
            format,
            show_effective,
            write_effective.as_deref(),
            resources,
        ),
        Command::Tree {
            config,
            nodes,
            rest_of_street,
            format,
        } => tree::run(&config, &nodes, rest_of_street, format),
        Command::Line {
            config,
            moves,
            format,
        } => line::run(&config, moves.as_deref(), format),
        Command::Relock {
            source,
            out,
            print_config,
            add,
            node,
            hands,
            category,
            strategy,
            confidence,
            replace,
            clear_profile,
            freeze_upstream,
            line,
        } => relock::run(relock::Args {
            source,
            out,
            print_config,
            add,
            node,
            hands,
            category,
            strategy,
            confidence,
            replace,
            clear_profile,
            freeze_upstream,
            line,
        }),
        Command::Solve {
            config,
            out,
            threads,
            memory,
            max_time,
        } => solve::run_cli(
            &config,
            &out,
            threads,
            memory.as_deref(),
            max_time.as_deref(),
        ),
        Command::Resume {
            run,
            out,
            threads,
            memory,
            max_time,
            #[cfg(feature = "p2")]
            max_iterations,
            #[cfg(feature = "p2")]
            stop_target,
            checkpoint_interval,
        } => resume::run(
            &run,
            out.as_deref(),
            threads,
            memory.as_deref(),
            max_time.as_deref(),
            {
                #[cfg(feature = "p2")]
                {
                    max_iterations
                }
                #[cfg(not(feature = "p2"))]
                {
                    None
                }
            },
            {
                #[cfg(feature = "p2")]
                {
                    stop_target.as_deref()
                }
                #[cfg(not(feature = "p2"))]
                {
                    None
                }
            },
            checkpoint_interval.as_deref(),
        ),
        #[cfg(feature = "p2")]
        Command::Browse {
            file,
            config,
            color,
            node,
        } => browse::run(&file, config.as_deref(), color, &node),
        Command::Inspect {
            config,
            #[cfg(feature = "p2")]
            node,
            #[cfg(feature = "p2")]
            view,
            #[cfg(feature = "p2")]
            actor,
            #[cfg(feature = "p2")]
            eval_boards,
            #[cfg(feature = "p2")]
            seed,
            iterations,
            target_nash_conv,
            sol,
            river_iterations,
            river_target,
        } => {
            #[cfg(feature = "p2")]
            let preflop_flags = [
                ("--node", inspect_node_written),
                ("--view", inspect_view_written),
                ("--actor", actor.is_some()),
                ("--eval-boards", eval_boards.is_some()),
                ("--seed", seed.is_some()),
            ];
            let config_flags = [
                ("--iterations", iterations.is_some()),
                ("--target-nash-conv", target_nash_conv.is_some()),
            ];
            let sol_flags = [
                ("--river-iterations", inspect_river_iterations_written),
                ("--river-target", river_target.is_some()),
            ];
            let config_input = "a heads-up postflop config";
            let sol_input = "a heads-up postflop --sol artifact";
            let preflop_input = "a preflop artifact";
            match (config, sol) {
                (Some(config), None)
                    if config.is_dir()
                        || config.extension().is_some_and(|value| value == "mwsol") =>
                {
                    reject_flags(&config_flags, config_input, preflop_input)?;
                    reject_flags(&sol_flags, sol_input, preflop_input)?;
                    #[cfg(feature = "p2")]
                    {
                        multiway_artifact::inspect(
                            &config,
                            inspect_node_written.then_some(node.as_str()),
                            view,
                            actor.as_deref(),
                            seed,
                            eval_boards,
                        )
                    }
                    #[cfg(not(feature = "p2"))]
                    {
                        nlh_v1::require_current_artifact(&config)?;
                        Err(product_support::artifact_error())
                    }
                }
                (Some(config), None) => {
                    #[cfg(feature = "p2")]
                    reject_flags(&preflop_flags, preflop_input, config_input)?;
                    reject_flags(&sol_flags, sol_input, config_input)?;
                    nlh_v1::require_current_artifact(&config)?;
                    inspect::run(&config, iterations, target_nash_conv)
                }
                (None, Some(sol)) => {
                    reject_flags(&config_flags, config_input, sol_input)?;
                    #[cfg(feature = "p2")]
                    reject_flags(&preflop_flags, preflop_input, sol_input)?;
                    nlh_v1::require_current_artifact(&sol)?;
                    inspect::run_sol(&sol, river_iterations, river_target)
                }
                (None, None) => Err(inspect_missing_input()),
                (Some(_), Some(_)) => {
                    unreachable!("clap's conflicts_with prevents both being set")
                }
            }
        }
        #[cfg(feature = "p2")]
        Command::Evaluate {
            solution,
            eval_boards,
            seed,
        } => multiway_artifact::evaluate(&solution, seed, eval_boards),
        Command::Export {
            solution,
            view,
            format,
            node,
            rest_of_street,
            output,
            resolve_rivers,
            river_iterations,
            river_target,
        } => {
            use artifact_args::ExportView;
            if solution.extension().is_some_and(|value| value == "mwsol") {
                let postflop = "a heads-up postflop .sol artifact";
                let preflop = "a preflop artifact";
                reject_flags(
                    &[
                        ("--river-iterations", export_river_iterations_written),
                        ("--river-target", river_target.is_some()),
                        ("--resolve-rivers", resolve_rivers),
                        ("--rest-of-street", rest_of_street),
                    ],
                    postflop,
                    preflop,
                )?;
                match view {
                    ExportView::Lock => reject_flags(&[("lock", true)], postflop, preflop)?,
                    ExportView::Decision => reject_flags(&[("decision", true)], postflop, preflop)?,
                    _ => {}
                }
                nlh_v1::require_current_artifact(&solution)?;
                #[cfg(feature = "p2")]
                {
                    multiway_artifact::export(&solution, view, format, &node, output.as_deref())
                }
                #[cfg(not(feature = "p2"))]
                Err(product_support::artifact_error())
            } else {
                nlh_v1::require_current_artifact(&solution)?;
                let rivers = resolve_rivers.then_some(hu_postflop::views::RiverResolve {
                    iterations: river_iterations,
                    target: river_target,
                });
                postflop_artifact::export(
                    &solution,
                    view,
                    format,
                    &node,
                    rest_of_street,
                    rivers,
                    output.as_deref(),
                )
            }
        }
        Command::Compare {
            left,
            right,
            cross_game,
        } => {
            #[cfg(not(feature = "p2"))]
            {
                product_support::require_artifact(&left)?;
                product_support::require_artifact(&right)?;
            }
            nlh_v1::require_current_artifact(&left)?;
            nlh_v1::require_current_artifact(&right)?;
            if left.extension().is_some_and(|value| value == "mwsol") {
                #[cfg(feature = "p2")]
                {
                    multiway_artifact::compare(&left, &right, cross_game)
                }
                #[cfg(not(feature = "p2"))]
                Err(product_support::artifact_error())
            } else {
                postflop_artifact::compare(&left, &right, cross_game)
            }
        }
        Command::Report {
            config,
            boards,
            boards_file,
            output,
        } => report::run(
            &config,
            boards.as_deref(),
            boards_file.as_deref(),
            output.as_deref(),
        ),
    }
}

fn reject_flags(flags: &[(&str, bool)], applies_to: &str, input: &str) -> Result<()> {
    if let Some(&(flag, _)) = flags.iter().find(|(_, written)| *written) {
        return Err(spot::SpotError::new(
            spot::Code::NLH003,
            flag,
            format!("applies to {applies_to}, not to {input}"),
        )
        .into());
    }
    Ok(())
}

fn inspect_missing_input() -> anyhow::Error {
    anyhow::anyhow!("either <config> or --sol must be specified for inspect")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_command_surface_has_no_experiment_namespace() {
        assert!(Cli::try_parse_from(["solvers", "experiment", "profile"]).is_err());
    }

    #[test]
    fn inspect_missing_input_is_an_input_error() {
        assert_eq!(error_exit_code(&inspect_missing_input()), 2);
    }

    #[test]
    fn watch_rejects_unrepresentable_poll_intervals() {
        for seconds in ["inf", "NaN", "1e100"] {
            assert!(
                Cli::try_parse_from(["solvers", "watch", "run", "--poll-secs", seconds]).is_err()
            );
        }
        assert!(Cli::try_parse_from(["solvers", "watch", "run", "--poll-secs", "0"]).is_ok());
    }

    #[test]
    fn typed_diagnostics_override_untrusted_context_text() {
        for text in ["resource limit", "memory limit", "node limit", "bad magic"] {
            let error = anyhow::Error::new(spot::SpotError::new(
                spot::Code::NLH003,
                "solver.storage",
                text,
            ))
            .context("resource limit in config path");
            assert_eq!(error_exit_code(&error), 2);
        }
        let error = anyhow::Error::new(hu_postflop::input::MemoryLimitError {
            required: 2,
            limit: 1,
            auto_f32_required: None,
        })
        .context("NLH003: validating user config");
        assert_eq!(error_exit_code(&error), 75);
        #[cfg(feature = "p2")]
        {
            let error = anyhow::Error::new(mw_preflop::trunk_run::ResourceLimit {
                required: 2,
                limit: 1,
            })
            .context("validating config");
            assert_eq!(error_exit_code(&error), 75);
        }
    }
}
