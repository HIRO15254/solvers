//! Finished-iteration state. All floats are stored as raw little-endian bits.
//! Board/K4 streams depend only on seeds and t. Scratch pools are reset before
//! use; terminal ordering caches memoize pure settlement results, not learning.
use super::{ActionValues, BucketSource, Checkpoint, Options, Strategies, Timings, solve::Moments};
use crate::checkpoint::CheckpointError;
use crate::trunk::l0::{Model, Profile, Tree, eval::Reach};
use anyhow::{Context, Result, ensure};
use serde::{Serialize, Serializer, ser::SerializeSeq};
use std::io::{BufReader, BufWriter, Read, Write};

// Public JSON structs use flatten, which postcard cannot decode. Encode fixed
// tuples instead, borrowing the evaluations rather than cloning checkpoints.
struct Checkpoints<'a>(&'a [Checkpoint]);
impl Serialize for Checkpoints<'_> {
    fn serialize<S: Serializer>(&self, serializer: S) -> std::result::Result<S::Ok, S::Error> {
        let mut seq = serializer.serialize_seq(Some(self.0.len()))?;
        for c in self.0 {
            seq.serialize_element(&(c.iteration, &c.evaluation, c.seconds))?;
        }
        seq.end()
    }
}

type Metadata = (
    crate::trunk::l0::SolveTimings,
    [f64; 3],
    Vec<(u64, super::Evaluation, f64)>,
);

pub struct State {
    pub(super) iteration: u64,
    pub(super) elapsed: f64,
    pub(super) identity: [u8; 32],
    pub(super) profile: Profile,
    pub(super) regrets: Profile,
    pub(super) sums: Profile,
    pub(super) reach: Vec<Reach>,
    pub(super) postflop: Strategies,
    pub(super) regression: Vec<Moments>,
    pub(super) timings: Timings,
    pub(super) checkpoints: Vec<Checkpoint>,
    pub(super) action_values: Option<ActionValues>,
    pub(super) flop_tables: Option<Vec<Option<crate::trunk::l0::three::ThreeTable>>>,
}

impl State {
    pub fn iteration(&self) -> u64 {
        self.iteration
    }

    /// Reconstruct the same average profile used at a solve checkpoint.
    pub fn average(&self, tree: &Tree, model: &Model<'_>) -> Profile {
        if self.iteration == 0 {
            self.profile.clone()
        } else {
            crate::trunk::l0::solve::average_profile(tree, &self.sums, model)
        }
    }

    /// Install the frozen flop tables without running the provider.
    pub(crate) fn restore_flop_tables(&mut self, tree: &Tree) -> Result<()> {
        if let Some(tables) = self.flop_tables.take() {
            tree.solve_values().unwrap().set_tables(tables)?;
        }
        Ok(())
    }

    /// Borrow the saved postflop strategy accumulators.
    pub fn postflop(&self) -> &Strategies {
        &self.postflop
    }
}

pub(super) struct StateRef<'a> {
    pub iteration: u64,
    pub elapsed: f64,
    pub identity: &'a [u8; 32],
    pub tree: &'a Tree,
    pub profile: &'a Profile,
    pub regrets: &'a Profile,
    pub sums: &'a Profile,
    pub reach: &'a [Reach],
    pub postflop: &'a Strategies,
    pub regression: &'a [Moments],
    pub timings: &'a Timings,
    pub checkpoints: &'a [Checkpoint],
    pub action_values: Option<&'a ActionValues>,
}

pub(super) fn identity(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    mut options: Options,
    storage: &Strategies,
) -> Result<[u8; 32]> {
    // Stop bounds may be extended without changing the iteration sequence.
    options.trunk.iterations = 0;
    options.trunk.target_nash_conv = None;
    options.max_seconds = None;
    #[cfg(any(test, feature = "research"))]
    {
        options.stop_file = None;
    }
    let mut hash = blake3::Hasher::new();
    use super::tree::StreetProvider::Joint;
    hash.update(b"flop-values.v1;turn=");
    hash.update(Joint.identity());
    hash.update(b";river=");
    hash.update(Joint.identity());
    hash.update(&serde_json::to_vec(&tree.flop_values())?);
    if let Some(solve) = tree.solve_values() {
        hash.update(&serde_json::to_vec(solve.options())?);
    }
    hash.update(&tree.game_fingerprint);
    hash.update(&serde_json::to_vec(&options)?);
    hash.update(&source.state_identity());
    hash.update(&model.tables().state_identity());
    let m = model.evaluation_options();
    hash.update(&postcard::to_allocvec(&(
        m.k4_samples,
        m.seed,
        m.top_infosets,
    ))?);
    if model.sample_three_way() {
        hash.update(b"sample_three_way");
    }
    if m.fold_cards {
        hash.update(b"fold_cards");
    }
    if m.disjoint_hands {
        hash.update(b"disjoint_hands");
    }
    if m.board_cards {
        hash.update(b"board_cards");
    }
    if m.ordered {
        hash.update(b"bunching.ordered.v1");
    }
    for w in model.weights() {
        for x in w {
            hash.update(&x.to_le_bytes());
        }
    }
    for street in [nlh::Street::Flop, nlh::Street::Turn, nlh::Street::River] {
        hash.update(&(source.count(street) as u64).to_le_bytes());
        hash.update(&(source.classes(street) as u64).to_le_bytes());
    }
    hash.update(&[u8::from(source.relative())]);
    hash.update(&postcard::to_allocvec(&(
        tree.seats,
        tree.nodes.len(),
        storage.nodes,
        storage.slots,
    ))?);
    for n in &tree.nodes {
        hash.update(&postcard::to_allocvec(&(n.actor, &n.children, &n.labels))?);
    }
    for l in &storage.leaves {
        hash.update(&postcard::to_allocvec(&(
            l.terminal,
            &l.offsets,
            l.sums.len(),
        ))?);
        let subtree = tree.nodes[l.terminal]
            .terminal
            .as_ref()
            .unwrap()
            .joint()
            .unwrap();
        let [turn, river] = subtree.street_providers;
        if [turn, river] != [Joint; 2] {
            hash.update(b";street-providers.v1;turn=");
            hash.update(turn.identity());
            hash.update(b";river=");
            hash.update(river.identity());
        }
    }
    Ok(*hash.finalize().as_bytes())
}

const NUMERIC_BLOCK_BYTES: usize = 64 * 1024;

fn write_numbers<T: Copy, const N: usize>(
    numbers: &[T],
    scratch: &mut [u8],
    encode: impl Fn(T) -> [u8; N],
    put: &mut impl FnMut(&[u8]) -> Result<()>,
) -> Result<()> {
    let scratch = scratch.as_chunks_mut::<N>().0;
    for block in numbers.chunks(scratch.len()) {
        for (bytes, &value) in scratch.iter_mut().zip(block) {
            *bytes = encode(value);
        }
        put(scratch[..block.len()].as_flattened())?;
    }
    Ok(())
}

fn read_numbers<T, const N: usize>(
    numbers: &mut [T],
    scratch: &mut [u8],
    decode: impl Fn([u8; N]) -> T,
    input: &mut impl Read,
    hash: &mut blake3::Hasher,
) -> Result<()> {
    let scratch = scratch.as_chunks_mut::<N>().0;
    for block in numbers.chunks_mut(scratch.len()) {
        let bytes = &mut scratch[..block.len()];
        read_exact(input, bytes.as_flattened_mut(), "truncated L1 state")?;
        hash.update(bytes.as_flattened());
        for (target, &value) in block.iter_mut().zip(bytes.iter()) {
            *target = decode(value);
        }
    }
    Ok(())
}

impl StateRef<'_> {
    pub fn write(&self, out: &mut impl Write) -> Result<()> {
        let mut out = BufWriter::new(out);
        let mut hash = blake3::Hasher::new();
        let mut put = |b: &[u8]| -> Result<()> {
            out.write_all(b)?;
            hash.update(b);
            Ok(())
        };
        put(b"P2L1STA1")?;
        let version = if self.action_values.is_some() {
            2u32
        } else {
            1
        };
        put(&version.to_le_bytes())?;
        put(&self.tree.game_fingerprint)?;
        put(self.identity)?;
        put(&self.iteration.to_le_bytes())?;
        put(&self.elapsed.to_le_bytes())?;
        let mut scratch = [0; NUMERIC_BLOCK_BYTES];
        for p in [self.profile, self.regrets, self.sums] {
            // Solver profiles start explicit/uniform and never change defaulted
            // flags or fingerprint. Restore those invariants with uniform().
            for row in &p.rows {
                write_numbers(row, &mut scratch, f64::to_le_bytes, &mut put)?;
            }
        }
        for r in self.reach {
            write_numbers(&r.pi, &mut scratch, f64::to_le_bytes, &mut put)?;
            write_numbers(&r.mass, &mut scratch, f64::to_le_bytes, &mut put)?;
        }
        for l in &self.postflop.leaves {
            write_numbers(&l.regrets, &mut scratch, f64::to_le_bytes, &mut put)?;
            write_numbers(&l.sums, &mut scratch, f64::to_le_bytes, &mut put)?;
        }
        for m in self.regression {
            put(&m.weight.to_le_bytes())?;
            write_numbers(
                m.sums.as_flattened(),
                &mut scratch,
                f64::to_le_bytes,
                &mut put,
            )?;
        }
        if let Some(solve) = self.tree.solve_values() {
            let cache = solve.encode_state()?;
            put(&(cache.len() as u64).to_le_bytes())?;
            put(&cache)?;
        }
        let metadata = postcard::to_allocvec(&(
            &self.timings.trunk,
            [
                self.timings.board_preparation,
                self.timings.postflop,
                self.timings.evaluation_board_preparation,
            ],
            Checkpoints(self.checkpoints),
        ))?;
        put(&(metadata.len() as u64).to_le_bytes())?;
        put(&metadata)?;
        // Version 2 appends the final evaluation's action values in tree order.
        // Stream them like the solver arrays rather than allocating a copy.
        if let Some(values) = self.action_values {
            for row in &values.0 {
                write_numbers(row, &mut scratch, f32::to_le_bytes, &mut put)?;
            }
        }
        out.write_all(hash.finalize().as_bytes())?;
        out.flush()?;
        Ok(())
    }
}

fn read_exact(input: &mut impl Read, bytes: &mut [u8], truncated: &'static str) -> Result<()> {
    input.read_exact(bytes).map_err(|error| {
        if error.kind() == std::io::ErrorKind::UnexpectedEof {
            CheckpointError::InvalidSnapshot(truncated).into()
        } else {
            error.into()
        }
    })
}

/// Read the fixed state header for admission checks. Full state authentication
/// remains the responsibility of `read_state` before the state is used.
pub fn peek_iteration(input: &mut impl Read) -> Result<u64> {
    let mut header = [0u8; 84];
    read_exact(input, &mut header, "truncated L1 state header")?;
    ensure!(
        &header[..8] == b"P2L1STA1",
        CheckpointError::InvalidSnapshot("wrong L1 state magic")
    );
    ensure!(
        matches!(u32::from_le_bytes(header[8..12].try_into()?), 1 | 2),
        CheckpointError::InvalidSnapshot("unsupported L1 state version")
    );
    Ok(u64::from_le_bytes(header[76..84].try_into()?))
}

/// Decode and validate into private storage; no running state is modified on
/// failure. Dimensions are derived from the expected tree, never the file.
pub fn read_state(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    options: Options,
    input: &mut impl Read,
) -> Result<State> {
    let mut input = BufReader::new(input);
    let mut hash = blake3::Hasher::new();
    fn get<const N: usize>(input: &mut impl Read, hash: &mut blake3::Hasher) -> Result<[u8; N]> {
        let mut b = [0; N];
        read_exact(input, &mut b, "truncated L1 state")?;
        hash.update(&b);
        Ok(b)
    }
    ensure!(
        &get::<8>(&mut input, &mut hash)? == b"P2L1STA1",
        CheckpointError::InvalidSnapshot("wrong L1 state magic")
    );
    let version = u32::from_le_bytes(get(&mut input, &mut hash)?);
    ensure!(
        matches!(version, 1 | 2),
        CheckpointError::InvalidSnapshot("unsupported L1 state version")
    );
    ensure!(
        get::<32>(&mut input, &mut hash)? == tree.game_fingerprint,
        CheckpointError::InvalidSnapshot("L1 state game fingerprint mismatch")
    );
    let mut postflop = Strategies::try_new_for(tree, source, None)?;
    let expected = identity(tree, model, source, options, &postflop)?;
    ensure!(
        get::<32>(&mut input, &mut hash)? == expected,
        CheckpointError::InvalidSnapshot("L1 state options/source/layout identity mismatch")
    );
    let iteration = u64::from_le_bytes(get(&mut input, &mut hash)?);
    ensure!(
        iteration <= options.trunk.iterations,
        CheckpointError::InvalidSnapshot("L1 state iteration exceeds iterations upper bound")
    );
    let elapsed = f64::from_le_bytes(get(&mut input, &mut hash)?);
    ensure!(
        elapsed.is_finite() && elapsed >= 0.0,
        CheckpointError::InvalidSnapshot("invalid L1 state elapsed time")
    );
    let mut profile = Profile::uniform(tree);
    let mut regrets = Profile::uniform(tree);
    let mut sums = Profile::uniform(tree);
    let mut scratch = [0; NUMERIC_BLOCK_BYTES];
    let mut read_f64s = |values: &mut [f64]| {
        read_numbers(
            values,
            &mut scratch,
            f64::from_le_bytes,
            &mut input,
            &mut hash,
        )
    };
    for p in [&mut profile, &mut regrets, &mut sums] {
        for row in &mut p.rows {
            read_f64s(row)?;
        }
    }
    let mut reach = Vec::with_capacity(tree.nodes.len());
    for _ in &tree.nodes {
        let mut r = Reach {
            pi: vec![0.0; tree.seats * 169],
            mass: vec![0.0; tree.seats * 169],
            cards: None,
        };
        read_f64s(&mut r.pi)?;
        read_f64s(&mut r.mass)?;
        reach.push(r);
    }
    for l in &mut postflop.leaves {
        read_f64s(&mut l.regrets)?;
        read_f64s(&mut l.sums)?;
    }
    let mut regression = vec![
        Moments {
            weight: 0.0,
            sums: [[0.0; 169]; 4]
        };
        postflop.leaves.len() * tree.seats
    ];
    for m in &mut regression {
        m.weight = f64::from_le_bytes(get(&mut input, &mut hash)?);
        read_numbers(
            m.sums.as_flattened_mut(),
            &mut scratch,
            f64::from_le_bytes,
            &mut input,
            &mut hash,
        )?;
    }
    let flop_tables = if let Some(solve) = tree.solve_values() {
        let len = u64::from_le_bytes(get(&mut input, &mut hash)?);
        ensure!(
            len <= 64 * 1024 * 1024,
            CheckpointError::InvalidSnapshot("invalid leaf3 state cache length")
        );
        let mut bytes = vec![0; len as usize];
        read_exact(&mut input, &mut bytes, "truncated leaf3 state cache")?;
        hash.update(&bytes);
        Some(solve.decode_state(&bytes)?)
    } else {
        None
    };
    let len = u64::from_le_bytes(get(&mut input, &mut hash)?);
    // Read in bounded chunks so a corrupt length cannot cause a giant allocation.
    let mut metadata = Vec::new();
    let mut remaining = len;
    while remaining > 0 {
        let n = remaining.min(8192) as usize;
        let mut b = [0; 8192];
        read_exact(&mut input, &mut b[..n], "truncated L1 state metadata")?;
        hash.update(&b[..n]);
        metadata.extend_from_slice(&b[..n]);
        remaining -= n as u64;
    }
    let action_values = if version == 2 {
        let mut rows = options
            .action_values
            .then(|| Vec::with_capacity(tree.nodes.len()));
        for node in &tree.nodes {
            let len = 169 * node.children.len();
            if let Some(rows) = &mut rows {
                let mut row = vec![0.0; len];
                read_numbers(
                    &mut row,
                    &mut scratch,
                    f32::from_le_bytes,
                    &mut input,
                    &mut hash,
                )?;
                rows.push(row);
            } else {
                let bytes = len * size_of::<f32>();
                for offset in (0..bytes).step_by(scratch.len()) {
                    let n = (bytes - offset).min(scratch.len());
                    let block = &mut scratch[..n];
                    read_exact(&mut input, block, "truncated L1 state")?;
                    hash.update(block);
                }
            }
        }
        rows.map(ActionValues)
    } else {
        None
    };
    let mut checksum = [0; 32];
    read_exact(&mut input, &mut checksum, "truncated L1 state checksum")?;
    ensure!(
        checksum == *hash.finalize().as_bytes(),
        CheckpointError::ChecksumMismatch
    );
    ensure!(
        input.read(&mut [0; 1])? == 0,
        CheckpointError::InvalidSnapshot("trailing bytes in L1 state")
    );
    let (trunk, phases, saved): Metadata = postcard::from_bytes(&metadata)
        .context("invalid L1 state metadata")
        .map_err(CheckpointError::TrunkState)?;
    let timings = Timings {
        trunk,
        board_preparation: phases[0],
        postflop: phases[1],
        evaluation_board_preparation: phases[2],
    };
    let checkpoints: Vec<_> = saved
        .into_iter()
        .map(|(iteration, evaluation, seconds)| Checkpoint {
            iteration,
            evaluation,
            seconds,
        })
        .collect();
    ensure!(
        checkpoints.iter().all(|c| c.iteration <= iteration),
        CheckpointError::InvalidSnapshot("L1 state checkpoint beyond saved iteration")
    );
    Ok(State {
        iteration,
        elapsed,
        identity: expected,
        profile,
        regrets,
        sums,
        reach,
        postflop,
        regression,
        timings,
        checkpoints,
        action_values,
        flop_tables,
    })
}

/// Atomic checkpoint settings for fixed-profile Postflop training.
#[derive(Clone, Copy)]
#[cfg(any(test, feature = "research"))]
pub struct FixedState<'a> {
    pub path: &'a std::path::Path,
    pub every_seconds: f64,
}

#[cfg(any(test, feature = "research"))]
pub(super) fn fixed_identity(
    base: [u8; 32],
    profile: &Profile,
    storage: &Strategies,
    leaves: Option<&[usize]>,
    flops: Option<&super::FixedFlops>,
) -> [u8; 32] {
    let mut hash = blake3::Hasher::new();
    hash.update(b"p2-l1-fixed-state.v1");
    hash.update(&base);
    for x in profile.rows.iter().flatten() {
        hash.update(&x.to_bits().to_le_bytes());
    }
    for leaf in &storage.leaves {
        hash.update(&[u8::from(leaves.is_none_or(|l| l.contains(&leaf.terminal)))]);
    }
    match flops {
        None => {
            hash.update(b"all");
        }
        Some(super::FixedFlops::Weighted(subset)) => {
            hash.update(b"weighted");
            hash.update(&subset.state_identity());
        }
        Some(super::FixedFlops::RoundRobin(flops)) => {
            hash.update(b"round-robin");
            for flop in flops {
                for card in flop {
                    hash.update(&[card.index() as u8]);
                }
            }
        }
    }
    *hash.finalize().as_bytes()
}

#[cfg(any(test, feature = "research"))]
pub(super) fn write_fixed(
    path: &std::path::Path,
    identity: &[u8; 32],
    iteration: u64,
    elapsed: f64,
    storage: &Strategies,
) -> Result<()> {
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(".tmp");
    let tmp = std::path::PathBuf::from(tmp);
    let mut file = std::fs::File::create(&tmp)?;
    {
        let mut out = BufWriter::new(&mut file);
        let mut hash = blake3::Hasher::new();
        let mut put = |bytes: &[u8]| -> Result<()> {
            out.write_all(bytes)?;
            hash.update(bytes);
            Ok(())
        };
        put(b"P2L1FIX1")?;
        put(identity)?;
        put(&iteration.to_le_bytes())?;
        put(&elapsed.to_le_bytes())?;
        for leaf in &storage.leaves {
            for x in leaf.regrets.iter().chain(&leaf.sums) {
                put(&x.to_bits().to_le_bytes())?;
            }
        }
        out.write_all(hash.finalize().as_bytes())?;
        out.flush()?;
    }
    file.sync_all()?;
    drop(file);
    std::fs::rename(&tmp, path)?;
    #[cfg(unix)]
    std::fs::File::open(
        path.parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(std::path::Path::new(".")),
    )?
    .sync_all()?;
    Ok(())
}

#[cfg(any(test, feature = "research"))]
pub(super) fn read_fixed(
    path: &std::path::Path,
    identity: &[u8; 32],
    storage: &mut Strategies,
) -> Result<(u64, f64)> {
    let mut input = BufReader::new(std::fs::File::open(path)?);
    let mut hash = blake3::Hasher::new();
    fn get<const N: usize>(input: &mut impl Read, hash: &mut blake3::Hasher) -> Result<[u8; N]> {
        let mut bytes = [0; N];
        input
            .read_exact(&mut bytes)
            .context("truncated fixed-profile state")?;
        hash.update(&bytes);
        Ok(bytes)
    }
    ensure!(
        &get::<8>(&mut input, &mut hash)? == b"P2L1FIX1",
        "invalid fixed-profile state"
    );
    ensure!(
        &get::<32>(&mut input, &mut hash)? == identity,
        "fixed-profile state identity mismatch"
    );
    let iteration = u64::from_le_bytes(get(&mut input, &mut hash)?);
    let elapsed = f64::from_le_bytes(get(&mut input, &mut hash)?);
    ensure!(
        elapsed.is_finite() && elapsed >= 0.0,
        "invalid fixed-profile state elapsed time"
    );
    for leaf in &mut storage.leaves {
        for x in leaf.regrets.iter_mut().chain(&mut leaf.sums) {
            *x = f64::from_le_bytes(get(&mut input, &mut hash)?);
            ensure!(x.is_finite(), "nonfinite fixed-profile state value");
        }
    }
    let mut checksum = [0; 32];
    input.read_exact(&mut checksum)?;
    ensure!(
        checksum == *hash.finalize().as_bytes(),
        "fixed-profile state checksum mismatch"
    );
    let mut trailing = [0];
    ensure!(
        input.read(&mut trailing)? == 0,
        "trailing fixed-profile state bytes"
    );
    Ok((iteration, elapsed))
}
