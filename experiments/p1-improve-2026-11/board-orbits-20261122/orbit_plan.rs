//! Experiment-only workload planner. Link against the exact stock CLI's libraries.
use anyhow::{Context, Result, bail, ensure};
use hu_postflop::input::{self, CheckEvery, NlhPayoff, Settings, StorageChoice};
use nlh::iso::{SuitPerm, all_suit_perms, permute_card, permute_combo};
use nlh::script::Condition;
use nlh::{Card, NUM_COMBOS, Range, combo_cards};
use serde::Serialize;
use spot::{Document, TreeVar};
use std::collections::BTreeMap;
use std::fs;
use std::path::Path;
use toml_edit::{DocumentMut, Item, value};

const ID: SuitPerm = [0, 1, 2, 3];
const UNUSED: u8 = u8::MAX;

fn allow_guard(c: &Condition<TreeVar>) -> bool {
    match c {
        Condition::Const(_) => true,
        Condition::Truth(v) | Condition::Compare { var: v, .. } | Condition::Member { var: v, .. } => {
            matches!(v, TreeVar::Donk | TreeVar::Spr)
        }
        Condition::Not(a) => allow_guard(a),
        Condition::And(a, b) | Condition::Or(a, b) => allow_guard(a) && allow_guard(b),
    }
}

fn string<'a>(doc: &'a DocumentMut, table: &str, key: &str) -> Option<&'a str> {
    doc.get(table)?.as_table_like()?.get(key)?.as_str()
}

struct Input {
    raw: DocumentMut,
    len: usize,
    group: Vec<SuitPerm>,
    support: [Vec<u64>; 2],
    iterations: u64,
    check_every: u64,
    threads: u64,
}

impl Input {
    fn read(path: &Path) -> Result<Self> {
        let source = fs::read_to_string(path)?;
        let raw: DocumentMut = source.parse()?;
        ensure!(raw.get("profile").is_none(), "profiles and freeze are unsupported");
        ensure!(
            raw.get("meta")
                .and_then(Item::as_table_like)
                .and_then(|m| m.get("derived_from"))
                .is_none(),
            "derived, potentially board-specific range provenance is unsupported"
        );
        ensure!(string(&raw, "spot", "board").is_some(), "expected a singleton [spot].board");
        ensure!(string(&raw, "tree", "script").is_some(), "expected self-contained inline tree.script");
        ensure!(string(&raw, "economics", "kind") == Some("cash"), "expected explicit cash economics");
        // The stock schema rejects other keys, including dead cards or combo constraints.
        let document = Document::parse(&source, path)?;
        let spot = &document.spot;
        let settings = Settings::parse(spot, &document.solver, &document.output)?;
        let game = input::lower(spot, &settings)?;
        NlhPayoff::new(spot)?;
        ensure!(spot.profile.is_none(), "profiles and freeze are unsupported");
        ensure!(spot.run.max_time_seconds.is_none(), "time limits are unsupported");
        ensure!(settings.solver.storage == StorageChoice::F32, "expected explicit f32 storage");
        ensure!(
            settings.solver.cfr_precision == input::CfrPrecision::F32,
            "expected f32 CFR precision"
        );
        ensure!(
            settings.solver.stop.target.is_none()
                && document.solver.get("stop").and_then(|s| s.get("max_iterations")).is_some(),
            "expected explicit max_iterations and no target"
        );
        let CheckEvery::Fixed(check_every) = settings.solver.stop.check_every else {
            bail!("expected explicit fixed check_every");
        };
        ensure!(
            spot.tree.compiled.rules.iter().all(|r| allow_guard(&r.condition)),
            "unsupported tree guard: only donk and spr conditions are admitted"
        );
        let threads = spot.run.threads.context("expected explicit run.threads")?;
        let oop = spot.context.oop.as_ref().context("no OOP seat")?.seat;
        let ip = spot.context.ip.as_ref().context("no IP seat")?.seat;
        // The validated IR's `range` has ALREADY been board-blocked. Reuse the
        // stock parser on the validated retained source text, not those weights.
        let ranges: [Range; 2] = [spot.ranges[oop].text.parse()?, spot.ranges[ip].text.parse()?];
        let group = all_suit_perms().into_iter().filter(|p| {
            (0..NUM_COMBOS).all(|c| {
                let mapped = permute_combo(p, c);
                ranges.iter().all(|r| r.weight(c).to_bits() == r.weight(mapped).to_bits())
            })
        }).collect();
        let support = ranges.map(|r| {
            (0..NUM_COMBOS).filter(|&c| r.weight(c) > 0.0).map(|c| {
                let (a, b) = combo_cards(c);
                mask(a) | mask(b)
            }).collect()
        });
        Ok(Self { raw, len: game.board.len(), group, support,
            iterations: settings.solver.stop.max_iterations, check_every, threads })
    }

    fn boards(&self, spec: &str) -> Result<Vec<String>> {
        if spec != "all-flops" {
            let lines: Vec<_> = fs::read_to_string(spec)?.lines().filter(|s| !s.is_empty())
                .map(str::to_owned).collect();
            ensure!(!lines.is_empty(), "empty board list");
            return Ok(lines);
        }
        ensure!(self.len == 3, "all-flops requires a flop root");
        let mut boards = Vec::with_capacity(22_100);
        for c in 2..52 {
            for b in 1..c {
                for a in 0..b {
                    boards.push(format!("{} {} {}", Card::from_index(a), Card::from_index(b), Card::from_index(c)));
                }
            }
        }
        Ok(boards)
    }

    fn parse_board(&self, text: &str) -> Result<[u8; 5]> {
        let mut indices = [UNUSED; 5];
        let mut blocked = 0;
        let mut count = 0;
        for token in text.split(' ') {
            let card: Card = token.parse()?;
            ensure!(card.to_string() == token && blocked & mask(card) == 0, "invalid or duplicate card {token}");
            ensure!(count < self.len, "too many cards for this root");
            blocked |= mask(card);
            indices[count] = card.index() as u8;
            count += 1;
        }
        ensure!(count == self.len, "board street must match singleton config");
        // Same board-dependent legality predicate as spot's P1 range check.
        ensure!(self.support[0].iter().any(|&x| x & blocked == 0
            && self.support[1].iter().any(|&y| y & (blocked | x) == 0)),
            "no pair of non-overlapping, board-compatible combos exists");
        Ok(indices)
    }

    fn write_config(&self, board: &str, path: &Path) -> Result<()> {
        let mut raw = self.raw.clone();
        let spot = raw.get_mut("spot").and_then(Item::as_table_like_mut).context("missing spot table")?;
        spot.insert("board", value(board));
        fs::write(path, raw.to_string())?;
        Ok(())
    }
}

fn mask(card: Card) -> u64 { 1 << card.index() }

fn key(board: [u8; 5], p: &SuitPerm) -> [u8; 5] {
    let mut mapped = board.map(|c| if c == UNUSED { c } else {
        permute_card(p, Card::from_index(c)).index() as u8
    });
    // The flop is dealt together; the plies for turn and river are ordered.
    mapped[..3].sort_unstable();
    mapped
}

fn inverse(p: SuitPerm) -> SuitPerm {
    let mut q = ID;
    for (i, &s) in p.iter().enumerate() { q[s as usize] = i as u8; }
    q
}

#[derive(Serialize)]
struct Assignment {
    board: String,
    representative: usize,
    forward: SuitPerm,
    inverse: SuitPerm,
}

#[derive(Serialize)]
struct Representative {
    input_index: usize,
    multiplicity: usize,
}

#[derive(Serialize)]
struct Plan {
    suit_order: &'static str,
    group: Vec<SuitPerm>,
    iterations: u64,
    check_every: u64,
    threads: u64,
    representatives: Vec<Representative>,
    original: Vec<Assignment>,
}

fn plan(input: &Input, boards: Vec<String>, raw: bool) -> Result<Plan> {
    let mut classes = BTreeMap::new();
    let mut representatives: Vec<Representative> = Vec::new();
    let mut original = Vec::with_capacity(boards.len());
    for (i, board) in boards.into_iter().enumerate() {
        let cards = input.parse_board(&board).with_context(|| format!("board {} ({board})", i + 1))?;
        let (representative, forward) = if raw {
            (representatives.len(), ID)
        } else {
            let (canon, to_canon) = input.group.iter().map(|p| (key(cards, p), *p)).min().unwrap();
            let (r, from_canon) = *classes.entry(canon)
                .or_insert_with(|| (representatives.len(), inverse(to_canon)));
            (r, to_canon.map(|s| from_canon[s as usize]))
        };
        if representative == representatives.len() {
            representatives.push(Representative { input_index: i, multiplicity: 0 });
        }
        representatives[representative].multiplicity += 1;
        original.push(Assignment { board, representative, forward, inverse: inverse(forward) });
    }
    Ok(Plan { suit_order: "cdhs", group: input.group.clone(), iterations: input.iterations,
        check_every: input.check_every, threads: input.threads, representatives, original })
}

fn main() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    ensure!((3..=4).contains(&args.len()) && matches!(args[0].as_str(), "raw" | "plan"),
        "usage: orbit-plan (plan|raw) CONFIG (BOARD_LIST|all-flops) [NEW_CONFIG_DIR]");
    let input = Input::read(Path::new(&args[1]))?;
    let plan = plan(&input, input.boards(&args[2])?, args[0] == "raw")?;
    if let Some(configs) = args.get(3) {
        let dir = Path::new(configs);
        fs::create_dir(dir)?;
        for (i, r) in plan.representatives.iter().enumerate() {
            input.write_config(&plan.original[r.input_index].board, &dir.join(format!("{i:05}.toml")))?;
        }
    }
    serde_json::to_writer(std::io::stdout().lock(), &plan)?;
    Ok(())
}
