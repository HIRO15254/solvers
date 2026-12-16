//! Versioned, checksummed, atomically replaced multiway solver checkpoints.

use std::fs::File;
use std::io::{BufWriter, Read, Seek, SeekFrom, Write};
use std::path::Path;

use serde::{Deserialize, Serialize};

mod stream;

use crate::solver::{
    ExternalSamplingGame, HistoryEntry, MultiwaySolver, PolicyEntry, SOLVER_STATE_VERSION,
    SnapshotError, SolverConfig, SolverState,
};

const CHECKPOINT_MAGIC: &[u8; 8] = b"SLVRMWCP";
/// Version 7 embeds the effective v1 config plus runtime stop/evaluation state
/// so the checkpoint can resume without a separate TOML file. Readers retain
/// versions 5-6 only for the explicit real-data migration gate, converting
/// their older solver/config shapes and defaulting the new metadata. Every
/// checkpoint this process writes uses the current version; versions 3-4 are
/// no longer loadable.
pub const CHECKPOINT_VERSION: u16 = 7;
/// Oldest checkpoint container version [`MultiwayCheckpoint::load_unchecked`]
/// still reads. Bump only alongside a matching legacy mirror struct and
/// `From` conversion into the current [`SolverState`] shape.
const MIN_SUPPORTED_CHECKPOINT_VERSION: u16 = 5;
const HEADER_LEN: usize = 8 + 2 + 32 + 32 + 8 + 8 + 8 + 32 + 4 + 32;
const CHUNK_ENTRY_LEN: usize = 8 + 8 + 8 + 32;
const CHUNK_UNCOMPRESSED_BYTES: usize = 4 * 1024 * 1024;
const MAX_UNCOMPRESSED_BYTES: u64 = 64 * 1024 * 1024 * 1024;

/// Trunk checkpoints use a separate payload layout; legacy checkpoints remain v7.
pub const TRUNK_CHECKPOINT_VERSION: u16 = 10;
const TRUNK_METADATA_MAX: u64 = 256 * 1024 * 1024;

/// The active phase of a two-pass trunk solve.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum TrunkCheckpointPhase {
    FirstPass,
    FinalPass,
}

/// Small, independently checksummed metadata preceding the streamed L1 state.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct TrunkCheckpointMetadata {
    pub method: String,
    pub config_toml: String,
    pub phase: TrunkCheckpointPhase,
    pub pass1_iterations: u64,
    pub pass1_profile_hash: Option<[u8; 32]>,
    /// The first-pass class profile is required to reconstruct own leaf groups
    /// even when the checkpoint is moved out of its original run directory.
    #[serde(default)]
    pub pass1_profile_json: Option<String>,
    pub t2_hash: [u8; 32],
    pub t3_hash: [u8; 32],
    pub elapsed_secs: f64,
}

/// Read the shared magic and version without decoding either payload.
pub fn checkpoint_version(path: &Path) -> anyhow::Result<u16> {
    let mut file = File::open(path)?;
    let mut header = [0u8; 10];
    file.read_exact(&mut header)
        .map_err(|_| CheckpointError::Truncated)?;
    if &header[..8] != CHECKPOINT_MAGIC {
        return Err(CheckpointError::BadMagic.into());
    }
    Ok(u16::from_le_bytes([header[8], header[9]]))
}

pub struct TrunkCheckpoint;

impl TrunkCheckpoint {
    /// Atomically stream metadata and solver state without allocating a copy of the state.
    pub fn write_atomic(
        path: &Path,
        metadata: &TrunkCheckpointMetadata,
        write_state: impl FnOnce(&mut File) -> anyhow::Result<()>,
    ) -> anyhow::Result<()> {
        use anyhow::ensure;
        ensure!(
            metadata.method == "trunk-dcfr",
            "invalid trunk checkpoint method"
        );
        let bytes = serde_json::to_vec(metadata)?;
        ensure!(
            (bytes.len() as u64) <= TRUNK_METADATA_MAX,
            "checkpoint metadata too large"
        );
        let directory = path
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .unwrap_or(Path::new("."));
        let mut tmp = tempfile::NamedTempFile::new_in(directory)?;
        let file = tmp.as_file_mut();
        file.write_all(CHECKPOINT_MAGIC)?;
        file.write_all(&TRUNK_CHECKPOINT_VERSION.to_le_bytes())?;
        file.write_all(&(bytes.len() as u64).to_le_bytes())?;
        file.write_all(blake3::hash(&bytes).as_bytes())?;
        file.write_all(&bytes)?;
        write_state(file)?;
        file.sync_all()?;
        tmp.persist(path).map_err(|e| e.error)?;
        #[cfg(unix)]
        File::open(directory)?.sync_all()?;
        Ok(())
    }

    /// Open and authenticate metadata; the returned file is positioned at the
    /// L1 state, whose own checksum is verified by `l1::read_state`.
    pub fn open(path: &Path) -> anyhow::Result<(TrunkCheckpointMetadata, File)> {
        let mut file = File::open(path)?;
        let mut header = [0u8; 50];
        file.read_exact(&mut header)
            .map_err(|_| CheckpointError::Truncated)?;
        if &header[..8] != CHECKPOINT_MAGIC {
            return Err(CheckpointError::BadMagic.into());
        }
        let version = u16::from_le_bytes([header[8], header[9]]);
        if matches!(version, 8 | 9) {
            return Err(CheckpointError::RetiredTrunkVersion { found: version }.into());
        }
        if version != TRUNK_CHECKPOINT_VERSION {
            return Err(CheckpointError::UnsupportedVersion {
                found: version,
                expected: TRUNK_CHECKPOINT_VERSION,
            }
            .into());
        }
        let len = u64::from_le_bytes(header[10..18].try_into()?);
        if len > TRUNK_METADATA_MAX {
            return Err(CheckpointError::UncompressedTooLarge {
                declared: len,
                limit: TRUNK_METADATA_MAX,
            }
            .into());
        }
        let mut bytes = vec![0; len as usize];
        file.read_exact(&mut bytes)
            .map_err(|_| CheckpointError::Truncated)?;
        if blake3::hash(&bytes).as_bytes() != &header[18..50] {
            return Err(CheckpointError::ChecksumMismatch.into());
        }
        let metadata: TrunkCheckpointMetadata = serde_json::from_slice(&bytes)
            .map_err(|_| CheckpointError::InvalidSnapshot("invalid trunk metadata"))?;
        if metadata.method != "trunk-dcfr" {
            return Err(CheckpointError::InvalidSnapshot("invalid trunk method").into());
        }
        if let Some(profile) = &metadata.pass1_profile_json
            && metadata.pass1_profile_hash != Some(*blake3::hash(profile.as_bytes()).as_bytes())
        {
            return Err(CheckpointError::ChecksumMismatch.into());
        }
        Ok((metadata, file))
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct MultiwayCheckpointHeader {
    pub version: u16,
    pub configuration_fingerprint: [u8; 32],
    pub abstraction_fingerprint: [u8; 32],
    pub next_sample_id: u64,
    pub payload_len: u64,
    pub uncompressed_len: u64,
    pub payload_checksum: [u8; 32],
    pub chunk_count: u32,
    pub chunk_table_checksum: [u8; 32],
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct ChunkEntry {
    compressed_offset: u64,
    compressed_len: u64,
    uncompressed_len: u64,
    checksum: [u8; 32],
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct MultiwayCheckpoint {
    pub header: MultiwayCheckpointHeader,
    pub state: SolverState,
    pub config_toml: Option<String>,
    pub runtime: CheckpointRuntimeState,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct CheckpointRuntimeState {
    pub confirmations_met: u32,
    pub next_evaluation_sweep: u64,
    pub evaluation_samples: u64,
    pub evaluation_sequence: u64,
    pub cumulative_solve_millis: u64,
}

#[derive(Deserialize, Serialize)]
struct CheckpointPayloadV7 {
    state: SolverState,
    config_toml: String,
    runtime: CheckpointRuntimeState,
}

#[derive(Serialize)]
struct CheckpointPayloadV7Ref<'a, S: ?Sized> {
    state: &'a S,
    config_toml: &'a str,
    runtime: CheckpointRuntimeState,
}

/// Mirrors [`SolverConfig`]'s on-disk shape for checkpoint container version
/// 5, i.e. every field it had before `prune`, `prune_threshold`, and
/// `prune_skip_probability` were appended.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
struct SolverConfigV5 {
    seed: u64,
    max_memory_bytes: u64,
    max_traversal_depth: u32,
    exploration_epsilon: f64,
    discount_every: u64,
    discount_until: u64,
    sweep_batch: u64,
    traverser_vector: bool,
}

/// Mirrors [`SolverState`]'s on-disk shape for checkpoint container version 5
/// (every field unchanged except `config`, which is the version-5 shape).
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct SolverStateV5 {
    schema_version: u16,
    config: SolverConfigV5,
    traversals: u64,
    completed_sweeps: u64,
    next_sample_id: u64,
    total_deal_attempts: u64,
    terminal_evaluations: u64,
    hand_updates: u64,
    histories: Vec<HistoryEntry>,
    policies: Vec<PolicyEntry>,
}

impl From<SolverStateV5> for SolverState {
    fn from(legacy: SolverStateV5) -> Self {
        SolverState {
            schema_version: legacy.schema_version,
            config: SolverConfig {
                seed: legacy.config.seed,
                max_memory_bytes: legacy.config.max_memory_bytes,
                max_traversal_depth: legacy.config.max_traversal_depth,
                exploration_epsilon: legacy.config.exploration_epsilon,
                discount_every: legacy.config.discount_every,
                discount_until: legacy.config.discount_until,
                sweep_batch: legacy.config.sweep_batch,
                traverser_vector: legacy.config.traverser_vector,
                // Version 5 checkpoints predate regret-based pruning.
                prune: false,
                prune_threshold: crate::solver::DEFAULT_PRUNE_THRESHOLD,
                prune_skip_probability: crate::solver::DEFAULT_PRUNE_SKIP_PROBABILITY,
            },
            traversals: legacy.traversals,
            completed_sweeps: legacy.completed_sweeps,
            next_sample_id: legacy.next_sample_id,
            total_deal_attempts: legacy.total_deal_attempts,
            terminal_evaluations: legacy.terminal_evaluations,
            hand_updates: legacy.hand_updates,
            histories: legacy.histories,
            policies: legacy.policies,
        }
    }
}

impl MultiwayCheckpoint {
    pub fn new(
        state: SolverState,
        configuration_fingerprint: [u8; 32],
        abstraction_fingerprint: [u8; 32],
    ) -> Self {
        Self {
            header: empty_header(
                configuration_fingerprint,
                abstraction_fingerprint,
                state.next_sample_id,
            ),
            state,
            config_toml: None,
            runtime: CheckpointRuntimeState::default(),
        }
    }

    pub fn capture<G: ExternalSamplingGame>(solver: &MultiwaySolver<G>) -> Self {
        Self::new(
            solver.snapshot_state(),
            solver.configuration_fingerprint(),
            solver.abstraction_fingerprint(),
        )
    }

    pub fn with_runtime_metadata(
        mut self,
        config_toml: impl Into<String>,
        runtime: CheckpointRuntimeState,
    ) -> Self {
        self.config_toml = Some(config_toml.into());
        self.runtime = runtime;
        self
    }

    /// Writes to a temporary file in the destination directory, fsyncs it,
    /// and atomically persists it over `path`.
    pub fn write_atomic(&self, path: &Path) -> Result<(), CheckpointError> {
        if self.state.schema_version != SOLVER_STATE_VERSION {
            return Err(CheckpointError::SolverStateVersion {
                found: self.state.schema_version,
                expected: SOLVER_STATE_VERSION,
            });
        }
        if self.header.next_sample_id != self.state.next_sample_id {
            return Err(CheckpointError::SampleIdMismatch {
                header: self.header.next_sample_id,
                state: self.state.next_sample_id,
            });
        }

        Self::write_payload_atomic(
            &self.header,
            &self.state,
            self.config_toml.as_deref().unwrap_or(""),
            self.runtime,
            path,
        )
    }

    /// Atomically saves a live solver without cloning its policy columns.
    ///
    /// The solver stays immutably borrowed until writing completes. Sorting
    /// scratch contains public node IDs; action labels, regrets and strategy
    /// sums remain in the solver.
    /// Payload and container bytes match [`Self::capture`] followed by
    /// [`Self::with_runtime_metadata`] and [`Self::write_atomic`].
    pub fn write_solver_atomic<G: ExternalSamplingGame>(
        solver: &MultiwaySolver<G>,
        path: &Path,
        config_toml: &str,
        runtime: CheckpointRuntimeState,
    ) -> Result<(), CheckpointError> {
        let state = solver.snapshot_state_ref().map_err(|error| match error {
            SnapshotError::AllocationFailed { requested } => {
                CheckpointError::AllocationFailed { requested }
            }
            SnapshotError::LengthOverflow => CheckpointError::LengthOverflow,
            SnapshotError::InconsistentState(reason) => CheckpointError::InvalidSnapshot(reason),
        })?;
        let header = empty_header(
            solver.configuration_fingerprint(),
            solver.abstraction_fingerprint(),
            state.next_sample_id(),
        );
        Self::write_payload_atomic(&header, &state, config_toml, runtime, path)
    }

    fn write_payload_atomic<S: Serialize + ?Sized>(
        source_header: &MultiwayCheckpointHeader,
        state: &S,
        config_toml: &str,
        runtime: CheckpointRuntimeState,
        path: &Path,
    ) -> Result<(), CheckpointError> {
        let parent = path
            .parent()
            .filter(|parent| !parent.as_os_str().is_empty());
        let directory = parent.unwrap_or_else(|| Path::new("."));

        // Serialize through std::io into an intermediate file. Keeping the
        // raw postcard payload off-heap is essential when a resource-limit
        // checkpoint is captured near the configured policy budget.
        let mut raw_file = tempfile::NamedTempFile::new_in(directory)?;
        {
            let writer = BufWriter::new(raw_file.as_file_mut());
            let payload = CheckpointPayloadV7Ref {
                state,
                config_toml,
                runtime,
            };
            let mut writer = postcard::to_io(&payload, writer)?;
            writer.flush()?;
        }
        let uncompressed_len = raw_file.as_file().metadata()?.len();
        if uncompressed_len > MAX_UNCOMPRESSED_BYTES {
            return Err(CheckpointError::UncompressedTooLarge {
                declared: uncompressed_len,
                limit: MAX_UNCOMPRESSED_BYTES,
            });
        }
        let chunk_count = chunk_count_for_len(uncompressed_len);
        let chunk_table_len = u64::from(chunk_count)
            .checked_mul(CHUNK_ENTRY_LEN as u64)
            .ok_or(CheckpointError::LengthOverflow)?;
        let payload_start = (HEADER_LEN as u64)
            .checked_add(chunk_table_len)
            .ok_or(CheckpointError::LengthOverflow)?;
        let mut temporary = tempfile::NamedTempFile::new_in(directory)?;
        temporary.seek(SeekFrom::Start(payload_start))?;
        raw_file.seek(SeekFrom::Start(0))?;

        let mut chunks = Vec::new();
        try_reserve_bytes(&mut chunks, chunk_count as usize, size_of_chunk_entry())?;
        let mut raw_chunk = Vec::new();
        try_reserve_u8(&mut raw_chunk, CHUNK_UNCOMPRESSED_BYTES)?;
        raw_chunk.resize(CHUNK_UNCOMPRESSED_BYTES, 0);
        let mut payload_len = 0u64;
        let mut payload_hasher = blake3::Hasher::new();
        let mut remaining = uncompressed_len;
        for index in 0..chunk_count {
            let raw_len = remaining.min(CHUNK_UNCOMPRESSED_BYTES as u64) as usize;
            raw_file.read_exact(&mut raw_chunk[..raw_len])?;
            let compressed = zstd::stream::encode_all(&raw_chunk[..raw_len], 3)?;
            let compressed_len =
                u64::try_from(compressed.len()).map_err(|_| CheckpointError::LengthOverflow)?;
            let compressed_limit = zstd::zstd_safe::compress_bound(raw_len) as u64;
            if compressed_len == 0 || compressed_len > compressed_limit {
                return Err(CheckpointError::ChunkCompressedLengthInvalid {
                    index,
                    declared: compressed_len,
                    limit: compressed_limit,
                });
            }

            let checksum = *blake3::hash(&compressed).as_bytes();
            chunks.push(ChunkEntry {
                compressed_offset: payload_len,
                compressed_len,
                uncompressed_len: raw_len as u64,
                checksum,
            });
            payload_len = payload_len
                .checked_add(compressed_len)
                .ok_or(CheckpointError::LengthOverflow)?;
            payload_hasher.update(&compressed);
            temporary.write_all(&compressed)?;
            remaining -= raw_len as u64;
        }
        debug_assert_eq!(chunks.len(), chunk_count as usize);
        debug_assert_eq!(remaining, 0);

        let chunk_table = encode_chunk_table(&chunks);
        let mut header = source_header.clone();
        header.version = CHECKPOINT_VERSION;
        header.payload_len = payload_len;
        header.uncompressed_len = uncompressed_len;
        header.payload_checksum = *payload_hasher.finalize().as_bytes();
        header.chunk_count = chunk_count;
        header.chunk_table_checksum = *blake3::hash(&chunk_table).as_bytes();

        temporary.seek(SeekFrom::Start(0))?;
        temporary.write_all(&encode_header(&header))?;
        temporary.write_all(&chunk_table)?;
        temporary.flush()?;
        temporary.as_file().sync_all()?;
        temporary
            .persist(path)
            .map_err(|error| CheckpointError::Io(error.error))?;
        Ok(())
    }

    pub fn load(
        path: &Path,
        expected_configuration: [u8; 32],
        expected_abstraction: [u8; 32],
    ) -> Result<Self, CheckpointError> {
        Self::load_internal(path, Some((expected_configuration, expected_abstraction)))
    }

    /// Loads and integrity-checks a checkpoint without compatibility hashes.
    /// This is intended for inspection tools; resumes should use [`Self::load`].
    pub fn load_unchecked(path: &Path) -> Result<Self, CheckpointError> {
        Self::load_internal(path, None)
    }

    fn load_internal(
        path: &Path,
        expected_fingerprints: Option<([u8; 32], [u8; 32])>,
    ) -> Result<Self, CheckpointError> {
        let mut file = File::open(path)?;
        let file_len = file.metadata()?.len();
        if file_len < HEADER_LEN as u64 {
            return Err(CheckpointError::Truncated);
        }
        let mut encoded_header = [0u8; HEADER_LEN];
        file.read_exact(&mut encoded_header)?;
        let header = decode_header(&encoded_header)?;
        if let Some((expected_configuration, expected_abstraction)) = expected_fingerprints {
            if header.configuration_fingerprint != expected_configuration {
                return Err(CheckpointError::ConfigurationMismatch);
            }
            if header.abstraction_fingerprint != expected_abstraction {
                return Err(CheckpointError::AbstractionMismatch);
            }
        }

        if header.uncompressed_len > MAX_UNCOMPRESSED_BYTES {
            return Err(CheckpointError::UncompressedTooLarge {
                declared: header.uncompressed_len,
                limit: MAX_UNCOMPRESSED_BYTES,
            });
        }
        let expected_chunk_count = chunk_count_for_len(header.uncompressed_len);
        if header.chunk_count != expected_chunk_count {
            return Err(CheckpointError::ChunkCountMismatch {
                declared: header.chunk_count,
                expected: expected_chunk_count,
            });
        }

        let chunk_table_len = u64::from(header.chunk_count)
            .checked_mul(CHUNK_ENTRY_LEN as u64)
            .ok_or(CheckpointError::LengthOverflow)?;
        let payload_start = (HEADER_LEN as u64)
            .checked_add(chunk_table_len)
            .ok_or(CheckpointError::LengthOverflow)?;
        let expected_file_len = payload_start
            .checked_add(header.payload_len)
            .ok_or(CheckpointError::LengthOverflow)?;
        if file_len < expected_file_len {
            return Err(CheckpointError::Truncated);
        }
        if file_len > expected_file_len {
            return Err(CheckpointError::LengthMismatch {
                declared: expected_file_len,
                actual: file_len,
            });
        }

        let chunk_table_len =
            usize::try_from(chunk_table_len).map_err(|_| CheckpointError::LengthOverflow)?;
        let mut encoded_chunk_table = vec![0u8; chunk_table_len];
        file.read_exact(&mut encoded_chunk_table)?;
        if *blake3::hash(&encoded_chunk_table).as_bytes() != header.chunk_table_checksum {
            return Err(CheckpointError::ChunkTableChecksumMismatch);
        }
        let chunks = decode_chunk_table(&encoded_chunk_table);

        let mut indexed_payload_len = 0u64;
        for (index, chunk) in chunks.iter().enumerate() {
            let index = index as u32;
            let expected_uncompressed_len =
                expected_chunk_len(header.uncompressed_len, index, header.chunk_count);
            if chunk.uncompressed_len != expected_uncompressed_len {
                return Err(CheckpointError::ChunkUncompressedLengthInvalid {
                    index,
                    declared: chunk.uncompressed_len,
                    expected: expected_uncompressed_len,
                });
            }
            if chunk.compressed_offset != indexed_payload_len {
                return Err(CheckpointError::ChunkOffsetMismatch {
                    index,
                    declared: chunk.compressed_offset,
                    expected: indexed_payload_len,
                });
            }
            let compressed_limit = zstd::zstd_safe::compress_bound(
                usize::try_from(expected_uncompressed_len)
                    .map_err(|_| CheckpointError::LengthOverflow)?,
            ) as u64;
            if chunk.compressed_len == 0 || chunk.compressed_len > compressed_limit {
                return Err(CheckpointError::ChunkCompressedLengthInvalid {
                    index,
                    declared: chunk.compressed_len,
                    limit: compressed_limit,
                });
            }
            indexed_payload_len = indexed_payload_len
                .checked_add(chunk.compressed_len)
                .ok_or(CheckpointError::LengthOverflow)?;
        }
        if indexed_payload_len != header.payload_len {
            return Err(CheckpointError::ChunkPayloadLengthMismatch {
                declared: header.payload_len,
                indexed: indexed_payload_len,
            });
        }

        // Decode directly from verified chunks instead of retaining the full
        // uncompressed payload alongside the owned SolverState. Even an early
        // codec failure must finish framing/integrity checks before returning.
        let mut reader = stream::PayloadReader::new(&mut file, &chunks, &header);
        let decoded = (|| -> Result<_, CheckpointError> {
            Ok(match header.version {
                7 => {
                    let payload: CheckpointPayloadV7 = stream::decode_owned(&mut reader)?;
                    (payload.state, Some(payload.config_toml), payload.runtime)
                }
                6 => (
                    stream::decode_owned(&mut reader)?,
                    None,
                    CheckpointRuntimeState::default(),
                ),
                5 => {
                    let legacy: SolverStateV5 = stream::decode_owned(&mut reader)?;
                    (legacy.into(), None, CheckpointRuntimeState::default())
                }
                other => {
                    // `decode_header` already rejected anything outside
                    // `MIN_SUPPORTED_CHECKPOINT_VERSION..=CHECKPOINT_VERSION`,
                    // and every version in that range is handled above.
                    unreachable!("unhandled supported checkpoint version {other}")
                }
            })
        })();
        reader.finish()?;
        let (state, config_toml, runtime) = decoded?;
        if state.schema_version != SOLVER_STATE_VERSION {
            return Err(CheckpointError::SolverStateVersion {
                found: state.schema_version,
                expected: SOLVER_STATE_VERSION,
            });
        }
        if state.next_sample_id != header.next_sample_id {
            return Err(CheckpointError::SampleIdMismatch {
                header: header.next_sample_id,
                state: state.next_sample_id,
            });
        }
        Ok(Self {
            header,
            state,
            config_toml: config_toml.filter(|value| !value.is_empty()),
            runtime,
        })
    }
}

fn empty_header(
    configuration_fingerprint: [u8; 32],
    abstraction_fingerprint: [u8; 32],
    next_sample_id: u64,
) -> MultiwayCheckpointHeader {
    MultiwayCheckpointHeader {
        version: CHECKPOINT_VERSION,
        configuration_fingerprint,
        abstraction_fingerprint,
        next_sample_id,
        payload_len: 0,
        uncompressed_len: 0,
        payload_checksum: [0; 32],
        chunk_count: 0,
        chunk_table_checksum: [0; 32],
    }
}

fn encode_header(header: &MultiwayCheckpointHeader) -> [u8; HEADER_LEN] {
    let mut bytes = [0u8; HEADER_LEN];
    let mut offset = 0;
    put(&mut bytes, &mut offset, CHECKPOINT_MAGIC);
    put(&mut bytes, &mut offset, &header.version.to_le_bytes());
    put(&mut bytes, &mut offset, &header.configuration_fingerprint);
    put(&mut bytes, &mut offset, &header.abstraction_fingerprint);
    put(
        &mut bytes,
        &mut offset,
        &header.next_sample_id.to_le_bytes(),
    );
    put(&mut bytes, &mut offset, &header.payload_len.to_le_bytes());
    put(
        &mut bytes,
        &mut offset,
        &header.uncompressed_len.to_le_bytes(),
    );
    put(&mut bytes, &mut offset, &header.payload_checksum);
    put(&mut bytes, &mut offset, &header.chunk_count.to_le_bytes());
    put(&mut bytes, &mut offset, &header.chunk_table_checksum);
    debug_assert_eq!(offset, HEADER_LEN);
    bytes
}

fn decode_header(bytes: &[u8; HEADER_LEN]) -> Result<MultiwayCheckpointHeader, CheckpointError> {
    if &bytes[..8] != CHECKPOINT_MAGIC {
        return Err(CheckpointError::BadMagic);
    }
    let version = u16::from_le_bytes(bytes[8..10].try_into().expect("two bytes"));
    if !(MIN_SUPPORTED_CHECKPOINT_VERSION..=CHECKPOINT_VERSION).contains(&version) {
        return Err(CheckpointError::UnsupportedVersion {
            found: version,
            expected: CHECKPOINT_VERSION,
        });
    }
    Ok(MultiwayCheckpointHeader {
        version,
        configuration_fingerprint: bytes[10..42].try_into().expect("32 bytes"),
        abstraction_fingerprint: bytes[42..74].try_into().expect("32 bytes"),
        next_sample_id: u64::from_le_bytes(bytes[74..82].try_into().expect("eight bytes")),
        payload_len: u64::from_le_bytes(bytes[82..90].try_into().expect("eight bytes")),
        uncompressed_len: u64::from_le_bytes(bytes[90..98].try_into().expect("eight bytes")),
        payload_checksum: bytes[98..130].try_into().expect("32 bytes"),
        chunk_count: u32::from_le_bytes(bytes[130..134].try_into().expect("four bytes")),
        chunk_table_checksum: bytes[134..166].try_into().expect("32 bytes"),
    })
}

fn chunk_count_for_len(uncompressed_len: u64) -> u32 {
    let chunk_count = uncompressed_len.div_ceil(CHUNK_UNCOMPRESSED_BYTES as u64);
    u32::try_from(chunk_count).expect("checkpoint size limit bounds chunk count")
}

fn expected_chunk_len(uncompressed_len: u64, index: u32, chunk_count: u32) -> u64 {
    debug_assert!(index < chunk_count);
    if index + 1 < chunk_count {
        CHUNK_UNCOMPRESSED_BYTES as u64
    } else {
        uncompressed_len - u64::from(index) * CHUNK_UNCOMPRESSED_BYTES as u64
    }
}

fn encode_chunk_table(chunks: &[ChunkEntry]) -> Vec<u8> {
    let capacity = chunks
        .len()
        .checked_mul(CHUNK_ENTRY_LEN)
        .expect("checkpoint size limit bounds chunk table");
    let mut bytes = Vec::with_capacity(capacity);
    for chunk in chunks {
        bytes.extend_from_slice(&chunk.compressed_offset.to_le_bytes());
        bytes.extend_from_slice(&chunk.compressed_len.to_le_bytes());
        bytes.extend_from_slice(&chunk.uncompressed_len.to_le_bytes());
        bytes.extend_from_slice(&chunk.checksum);
    }
    bytes
}

fn decode_chunk_table(bytes: &[u8]) -> Vec<ChunkEntry> {
    debug_assert_eq!(bytes.len() % CHUNK_ENTRY_LEN, 0);
    bytes
        .as_chunks::<CHUNK_ENTRY_LEN>()
        .0
        .iter()
        .map(|chunk| ChunkEntry {
            compressed_offset: u64::from_le_bytes(chunk[0..8].try_into().expect("eight bytes")),
            compressed_len: u64::from_le_bytes(chunk[8..16].try_into().expect("eight bytes")),
            uncompressed_len: u64::from_le_bytes(chunk[16..24].try_into().expect("eight bytes")),
            checksum: chunk[24..56].try_into().expect("32 bytes"),
        })
        .collect()
}

fn size_of_chunk_entry() -> usize {
    std::mem::size_of::<ChunkEntry>()
}

fn try_reserve_u8(target: &mut Vec<u8>, additional: usize) -> Result<(), CheckpointError> {
    target
        .try_reserve_exact(additional)
        .map_err(|_| CheckpointError::AllocationFailed {
            requested: u64::try_from(additional).unwrap_or(u64::MAX),
        })
}

fn try_reserve_bytes<T>(
    target: &mut Vec<T>,
    additional: usize,
    element_size: usize,
) -> Result<(), CheckpointError> {
    target
        .try_reserve_exact(additional)
        .map_err(|_| CheckpointError::AllocationFailed {
            requested: u64::try_from(additional.saturating_mul(element_size)).unwrap_or(u64::MAX),
        })
}

fn put(target: &mut [u8], offset: &mut usize, source: &[u8]) {
    let end = *offset + source.len();
    target[*offset..end].copy_from_slice(source);
    *offset = end;
}

#[derive(Debug, thiserror::Error)]
pub enum CheckpointError {
    #[error("checkpoint has bad magic bytes")]
    BadMagic,
    #[error("checkpoint version {found} is unsupported (expected {expected})")]
    UnsupportedVersion { found: u16, expected: u16 },
    #[error("checkpoint is shorter than its header")]
    Truncated,
    #[error("checkpoint length overflow")]
    LengthOverflow,
    #[error("checkpoint buffer allocation of {requested} bytes failed")]
    AllocationFailed { requested: u64 },
    #[error("checkpoint length differs from header: declared {declared}, actual {actual}")]
    LengthMismatch { declared: u64, actual: u64 },
    #[error("checkpoint uncompressed payload {declared} exceeds limit {limit}")]
    UncompressedTooLarge { declared: u64, limit: u64 },
    #[error("checkpoint chunk count differs: declared {declared}, expected {expected}")]
    ChunkCountMismatch { declared: u32, expected: u32 },
    #[error("checkpoint chunk table checksum mismatch")]
    ChunkTableChecksumMismatch,
    #[error(
        "checkpoint chunk {index} uncompressed length differs: declared {declared}, expected {expected}"
    )]
    ChunkUncompressedLengthInvalid {
        index: u32,
        declared: u64,
        expected: u64,
    },
    #[error("checkpoint chunk {index} offset differs: declared {declared}, expected {expected}")]
    ChunkOffsetMismatch {
        index: u32,
        declared: u64,
        expected: u64,
    },
    #[error(
        "checkpoint chunk {index} compressed length {declared} is outside the valid range 1..={limit}"
    )]
    ChunkCompressedLengthInvalid {
        index: u32,
        declared: u64,
        limit: u64,
    },
    #[error("checkpoint payload length differs: declared {declared}, indexed {indexed}")]
    ChunkPayloadLengthMismatch { declared: u64, indexed: u64 },
    #[error("checkpoint chunk {index} checksum mismatch")]
    ChunkChecksumMismatch { index: u32 },
    #[error(
        "checkpoint chunk {index} decoded length differs: declared {declared}, actual {actual}"
    )]
    ChunkDecodedLengthMismatch {
        index: u32,
        declared: u64,
        actual: u64,
    },
    #[error("checkpoint uncompressed length differs: declared {declared}, actual {actual}")]
    UncompressedLengthMismatch { declared: u64, actual: u64 },
    #[error("checkpoint payload checksum mismatch")]
    ChecksumMismatch,
    #[error("checkpoint belongs to a different solver configuration")]
    ConfigurationMismatch,
    #[error("checkpoint belongs to a different card abstraction")]
    AbstractionMismatch,
    #[error("solver state version {found} is unsupported (expected {expected})")]
    SolverStateVersion { found: u16, expected: u16 },
    #[error("checkpoint sample id differs between header ({header}) and state ({state})")]
    SampleIdMismatch { header: u64, state: u64 },
    #[error("solver snapshot is inconsistent: {0}")]
    InvalidSnapshot(&'static str),
    #[error(
        "trunk checkpoint version {found} is no longer supported; re-solve from the current configuration"
    )]
    RetiredTrunkVersion { found: u16 },
    #[error("invalid trunk checkpoint state: {0}")]
    TrunkState(String),
    #[error("io error: {0}")]
    Io(#[from] std::io::Error),
    #[error("checkpoint codec error: {0}")]
    Codec(#[from] postcard::Error),
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Seek, SeekFrom};

    #[test]
    fn trunk_round_trip_and_corruption() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("trunk.mwckpt");
        let profile = "{\"profile\":1}".to_string();
        let metadata = TrunkCheckpointMetadata {
            method: "trunk-dcfr".into(),
            config_toml: "kind = 'trunk'".into(),
            phase: TrunkCheckpointPhase::FinalPass,
            pass1_iterations: 3,
            pass1_profile_hash: Some(*blake3::hash(profile.as_bytes()).as_bytes()),
            pass1_profile_json: Some(profile),
            t2_hash: [2; 32],
            t3_hash: [3; 32],
            elapsed_secs: 4.0,
        };
        TrunkCheckpoint::write_atomic(&path, &metadata, |f| {
            f.write_all(b"solver state")?;
            Ok(())
        })
        .unwrap();
        assert_eq!(checkpoint_version(&path).unwrap(), TRUNK_CHECKPOINT_VERSION);
        let (opened, mut state) = TrunkCheckpoint::open(&path).unwrap();
        assert_eq!(opened.phase, metadata.phase);
        assert_eq!(opened.pass1_iterations, 3);
        assert_eq!(opened.pass1_profile_json, metadata.pass1_profile_json);
        let mut payload = Vec::new();
        state.read_to_end(&mut payload).unwrap();
        assert_eq!(payload, b"solver state");
        drop(state);

        let original = std::fs::read(&path).unwrap();
        for bytes in [
            original[..9].to_vec(),
            {
                let mut b = original.clone();
                b[0] ^= 1;
                b
            },
            {
                let mut b = original.clone();
                b[8] = 7;
                b
            },
            {
                let mut b = original.clone();
                b[10..18].copy_from_slice(&(TRUNK_METADATA_MAX + 1).to_le_bytes());
                b
            },
            {
                let mut b = original.clone();
                b[50] ^= 1;
                b
            },
            original[..original.len() - b"solver state".len() - 1].to_vec(),
        ] {
            std::fs::write(&path, bytes).unwrap();
            assert!(TrunkCheckpoint::open(&path).is_err());
        }
        let mut bad_profile = metadata.clone();
        bad_profile.pass1_profile_hash = Some([0; 32]);
        TrunkCheckpoint::write_atomic(&path, &bad_profile, |_| Ok(())).unwrap();
        assert!(TrunkCheckpoint::open(&path).is_err());
        let mut bad_method = metadata;
        bad_method.method = "other".into();
        assert!(TrunkCheckpoint::write_atomic(&path, &bad_method, |_| Ok(())).is_err());
    }

    #[test]
    fn retired_trunk_checkpoint_versions_require_resolving() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("trunk.mwckpt");
        let mut header = [0u8; 50];
        header[..8].copy_from_slice(CHECKPOINT_MAGIC);
        for version in [8u16, 9] {
            header[8..10].copy_from_slice(&version.to_le_bytes());
            std::fs::write(&path, header).unwrap();
            let error = TrunkCheckpoint::open(&path).unwrap_err();
            assert!(matches!(
                error.downcast_ref::<CheckpointError>(),
                Some(CheckpointError::RetiredTrunkVersion { found }) if *found == version
            ));
        }
    }

    use crate::solver::{HistoryKey, InfoKey, PolicyColumn};

    fn state() -> SolverState {
        SolverState {
            schema_version: SOLVER_STATE_VERSION,
            config: SolverConfig {
                seed: 9,
                max_memory_bytes: 1 << 20,
                max_traversal_depth: 64,
                exploration_epsilon: crate::solver::DEFAULT_EXPLORATION_EPSILON,
                discount_every: crate::solver::DEFAULT_DISCOUNT_EVERY,
                discount_until: crate::solver::DEFAULT_DISCOUNT_UNTIL,
                sweep_batch: 1,
                traverser_vector: false,
                prune: false,
                prune_threshold: crate::solver::DEFAULT_PRUNE_THRESHOLD,
                prune_skip_probability: crate::solver::DEFAULT_PRUNE_SKIP_PROBABILITY,
            },
            traversals: 6,
            completed_sweeps: 2,
            next_sample_id: 6,
            total_deal_attempts: 8,
            terminal_evaluations: 20,
            hand_updates: 6,
            histories: vec![HistoryEntry {
                key: HistoryKey::ROOT.child(1, 2),
                parent: HistoryKey::ROOT,
                actor: 1,
                action_index: 2,
                action_label: "raise".into(),
            }],
            policies: vec![PolicyEntry {
                key: InfoKey {
                    history: HistoryKey::ROOT.child(1, 2),
                    player: 2,
                    street: 1,
                    active_opponents: 2,
                    bucket_path: [
                        4,
                        17,
                        crate::solver::UNREACHED_BUCKET,
                        crate::solver::UNREACHED_BUCKET,
                    ],
                },
                column: PolicyColumn {
                    action_labels: vec!["fold".into(), "call".into()],
                    regrets: vec![-1.0, 2.5],
                    strategy_sum: vec![3.0, 7.0],
                },
            }],
        }
    }

    fn multi_chunk_state() -> SolverState {
        let mut state = state();
        state.histories[0].action_label = "x".repeat(CHUNK_UNCOMPRESSED_BYTES + 4096);
        assert!(
            postcard::to_allocvec(&state).unwrap().len() > CHUNK_UNCOMPRESSED_BYTES,
            "fixture must cross a production chunk boundary"
        );
        state
    }

    fn read_layout(path: &Path) -> (MultiwayCheckpointHeader, Vec<ChunkEntry>, u64) {
        let mut file = File::open(path).unwrap();
        let mut encoded_header = [0u8; HEADER_LEN];
        file.read_exact(&mut encoded_header).unwrap();
        let header = decode_header(&encoded_header).unwrap();
        let table_len = header.chunk_count as usize * CHUNK_ENTRY_LEN;
        let mut encoded_table = vec![0u8; table_len];
        file.read_exact(&mut encoded_table).unwrap();
        let chunks = decode_chunk_table(&encoded_table);
        let payload_start = HEADER_LEN as u64 + table_len as u64;
        (header, chunks, payload_start)
    }

    #[test]
    fn chunked_checkpoint_round_trips_multiple_chunks_and_overwrites() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("solve.mwckpt");
        let configuration = [3; 32];
        let abstraction = [7; 32];
        let checkpoint = MultiwayCheckpoint::new(multi_chunk_state(), configuration, abstraction);
        checkpoint.write_atomic(&path).unwrap();
        // Persisting over an existing destination exercises the atomic
        // replacement path used by periodic checkpoints.
        checkpoint.write_atomic(&path).unwrap();

        let loaded = MultiwayCheckpoint::load(&path, configuration, abstraction).unwrap();
        assert_eq!(loaded.state, checkpoint.state);
        assert_eq!(loaded.header.configuration_fingerprint, configuration);
        assert_eq!(loaded.header.abstraction_fingerprint, abstraction);
        assert!(loaded.header.payload_len > 0);
        assert!(loaded.header.uncompressed_len > CHUNK_UNCOMPRESSED_BYTES as u64);
        assert_eq!(
            loaded.header.chunk_count,
            chunk_count_for_len(loaded.header.uncompressed_len)
        );
        assert!(loaded.header.chunk_count > 1);
    }

    #[test]
    fn identical_state_produces_identical_checkpoint_bytes() {
        let directory = tempfile::tempdir().unwrap();
        let first = directory.path().join("first.mwcp");
        let second = directory.path().join("second.mwcp");
        let checkpoint = MultiwayCheckpoint::new(state(), [3; 32], [7; 32]);
        checkpoint.write_atomic(&first).unwrap();
        checkpoint.write_atomic(&second).unwrap();
        assert_eq!(
            std::fs::read(first).unwrap(),
            std::fs::read(second).unwrap()
        );
    }

    #[test]
    fn chunk_checksum_identifies_corrupted_chunk() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("corrupt.mwckpt");
        MultiwayCheckpoint::new(multi_chunk_state(), [1; 32], [2; 32])
            .write_atomic(&path)
            .unwrap();
        let (_, chunks, payload_start) = read_layout(&path);
        assert!(chunks.len() > 1);
        let corruption_offset =
            payload_start + chunks[0].compressed_offset + chunks[0].compressed_len / 2;

        let mut file = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .open(&path)
            .unwrap();
        file.seek(SeekFrom::Start(corruption_offset)).unwrap();
        let mut byte = [0u8; 1];
        file.read_exact(&mut byte).unwrap();
        file.seek(SeekFrom::Start(corruption_offset)).unwrap();
        file.write_all(&[byte[0] ^ 0x80]).unwrap();
        file.sync_all().unwrap();

        assert!(matches!(
            MultiwayCheckpoint::load_unchecked(&path),
            Err(CheckpointError::ChunkChecksumMismatch { index: 0 })
        ));
    }

    #[test]
    fn truncated_chunk_payload_is_rejected() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("truncated.mwckpt");
        MultiwayCheckpoint::new(state(), [1; 32], [2; 32])
            .write_atomic(&path)
            .unwrap();
        let file = std::fs::OpenOptions::new().write(true).open(&path).unwrap();
        let original_len = file.metadata().unwrap().len();
        file.set_len(original_len - 1).unwrap();
        file.sync_all().unwrap();

        assert!(matches!(
            MultiwayCheckpoint::load_unchecked(&path),
            Err(CheckpointError::Truncated)
        ));
    }

    #[test]
    fn chunk_offsets_are_validated_even_with_a_valid_table_checksum() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("bad-offset.mwckpt");
        MultiwayCheckpoint::new(state(), [1; 32], [2; 32])
            .write_atomic(&path)
            .unwrap();
        let (mut header, mut chunks, _) = read_layout(&path);
        chunks[0].compressed_offset = 1;
        let encoded_table = encode_chunk_table(&chunks);
        header.chunk_table_checksum = *blake3::hash(&encoded_table).as_bytes();

        let mut file = std::fs::OpenOptions::new().write(true).open(&path).unwrap();
        file.seek(SeekFrom::Start(0)).unwrap();
        file.write_all(&encode_header(&header)).unwrap();
        file.write_all(&encoded_table).unwrap();
        file.sync_all().unwrap();

        assert!(matches!(
            MultiwayCheckpoint::load_unchecked(&path),
            Err(CheckpointError::ChunkOffsetMismatch {
                index: 0,
                declared: 1,
                expected: 0
            })
        ));
    }

    #[test]
    fn declared_uncompressed_size_is_bounded_before_table_allocation() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("oversize.mwckpt");
        MultiwayCheckpoint::new(state(), [1; 32], [2; 32])
            .write_atomic(&path)
            .unwrap();
        let (mut header, _, _) = read_layout(&path);
        header.uncompressed_len = MAX_UNCOMPRESSED_BYTES + 1;

        let mut file = std::fs::OpenOptions::new().write(true).open(&path).unwrap();
        file.seek(SeekFrom::Start(0)).unwrap();
        file.write_all(&encode_header(&header)).unwrap();
        file.sync_all().unwrap();

        assert!(matches!(
            MultiwayCheckpoint::load_unchecked(&path),
            Err(CheckpointError::UncompressedTooLarge {
                declared,
                limit: MAX_UNCOMPRESSED_BYTES
            }) if declared == MAX_UNCOMPRESSED_BYTES + 1
        ));
    }

    #[test]
    fn impossible_raw_reservation_fails_gracefully() {
        let mut raw = Vec::new();
        assert!(matches!(
            try_reserve_u8(&mut raw, usize::MAX),
            Err(CheckpointError::AllocationFailed { .. })
        ));
        assert!(raw.is_empty());
    }

    #[test]
    fn compatibility_hashes_are_enforced_before_payload_decode() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("hashes.mwcp");
        MultiwayCheckpoint::new(state(), [1; 32], [2; 32])
            .write_atomic(&path)
            .unwrap();
        // Keep the valid header but remove the chunk table/payload. A
        // mismatched resume must reject from the header without allocating
        // or decoding the declared checkpoint state.
        std::fs::OpenOptions::new()
            .write(true)
            .open(&path)
            .unwrap()
            .set_len(HEADER_LEN as u64)
            .unwrap();
        assert!(matches!(
            MultiwayCheckpoint::load(&path, [9; 32], [2; 32]),
            Err(CheckpointError::ConfigurationMismatch)
        ));
        assert!(matches!(
            MultiwayCheckpoint::load(&path, [1; 32], [9; 32]),
            Err(CheckpointError::AbstractionMismatch)
        ));
    }

    /// Writes a checkpoint file whose container header declares `version`
    /// and whose payload is `raw` (already postcard-encoded, of whatever
    /// schema `version` implies), using the same chunked/checksummed framing
    /// [`MultiwayCheckpoint::write_atomic`] produces. This lets tests
    /// synthesize an on-disk legacy-version checkpoint directly, since
    /// production code always writes the current [`CHECKPOINT_VERSION`].
    pub(super) fn write_checkpoint_with_version(
        raw: &[u8],
        version: u16,
        configuration_fingerprint: [u8; 32],
        abstraction_fingerprint: [u8; 32],
        next_sample_id: u64,
        path: &Path,
    ) {
        let uncompressed_len = raw.len() as u64;
        let chunk_count = chunk_count_for_len(uncompressed_len);
        let mut chunks = Vec::new();
        let mut payload = Vec::new();
        let mut payload_hasher = blake3::Hasher::new();
        let mut offset = 0usize;
        for index in 0..chunk_count {
            let raw_len = expected_chunk_len(uncompressed_len, index, chunk_count) as usize;
            let slice = &raw[offset..offset + raw_len];
            let compressed = zstd::stream::encode_all(slice, 3).unwrap();
            let checksum = *blake3::hash(&compressed).as_bytes();
            chunks.push(ChunkEntry {
                compressed_offset: payload.len() as u64,
                compressed_len: compressed.len() as u64,
                uncompressed_len: raw_len as u64,
                checksum,
            });
            payload_hasher.update(&compressed);
            payload.extend_from_slice(&compressed);
            offset += raw_len;
        }
        let chunk_table = encode_chunk_table(&chunks);
        let header = MultiwayCheckpointHeader {
            version,
            configuration_fingerprint,
            abstraction_fingerprint,
            next_sample_id,
            payload_len: payload.len() as u64,
            uncompressed_len,
            payload_checksum: *payload_hasher.finalize().as_bytes(),
            chunk_count,
            chunk_table_checksum: *blake3::hash(&chunk_table).as_bytes(),
        };
        let mut bytes = Vec::new();
        bytes.extend_from_slice(&encode_header(&header));
        bytes.extend_from_slice(&chunk_table);
        bytes.extend_from_slice(&payload);
        std::fs::write(path, bytes).unwrap();
    }

    /// The version-5 mirror of [`state`]: same values, `SolverConfigV5`
    /// shape (no `prune`, `prune_threshold`, or `prune_skip_probability`).
    fn legacy_v5_state() -> SolverStateV5 {
        SolverStateV5 {
            schema_version: SOLVER_STATE_VERSION,
            config: SolverConfigV5 {
                seed: 9,
                max_memory_bytes: 1 << 20,
                max_traversal_depth: 64,
                exploration_epsilon: crate::solver::DEFAULT_EXPLORATION_EPSILON,
                discount_every: crate::solver::DEFAULT_DISCOUNT_EVERY,
                discount_until: crate::solver::DEFAULT_DISCOUNT_UNTIL,
                sweep_batch: 1,
                traverser_vector: true,
            },
            traversals: 6,
            completed_sweeps: 2,
            next_sample_id: 6,
            total_deal_attempts: 8,
            terminal_evaluations: 20,
            hand_updates: 6,
            histories: vec![HistoryEntry {
                key: HistoryKey::ROOT.child(1, 2),
                parent: HistoryKey::ROOT,
                actor: 1,
                action_index: 2,
                action_label: "raise".into(),
            }],
            policies: vec![PolicyEntry {
                key: InfoKey {
                    history: HistoryKey::ROOT.child(1, 2),
                    player: 2,
                    street: 1,
                    active_opponents: 2,
                    bucket_path: [
                        4,
                        17,
                        crate::solver::UNREACHED_BUCKET,
                        crate::solver::UNREACHED_BUCKET,
                    ],
                },
                column: PolicyColumn {
                    action_labels: vec!["fold".into(), "call".into()],
                    regrets: vec![-1.0, 2.5],
                    strategy_sum: vec![3.0, 7.0],
                },
            }],
        }
    }

    #[test]
    fn checkpoint_version_5_loads_with_prune_defaulted_to_false() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("legacy-v5.mwckpt");
        let legacy = legacy_v5_state();
        let raw = postcard::to_allocvec(&legacy).unwrap();
        write_checkpoint_with_version(&raw, 5, [3; 32], [7; 32], legacy.next_sample_id, &path);

        let loaded = MultiwayCheckpoint::load(&path, [3; 32], [7; 32]).unwrap();
        assert_eq!(loaded.header.version, 5);
        assert!(!loaded.state.config.prune);
        assert_eq!(
            loaded.state.config.prune_threshold,
            crate::solver::DEFAULT_PRUNE_THRESHOLD
        );
        assert_eq!(
            loaded.state.config.prune_skip_probability,
            crate::solver::DEFAULT_PRUNE_SKIP_PROBABILITY
        );
        assert_eq!(loaded.state, SolverState::from(legacy));

        // Re-saving an upgraded-in-memory checkpoint always writes the
        // current container version and the current `SolverState` shape.
        let upgraded_path = directory.path().join("upgraded-v5.mwckpt");
        loaded.write_atomic(&upgraded_path).unwrap();
        let reloaded = MultiwayCheckpoint::load(&upgraded_path, [3; 32], [7; 32]).unwrap();
        assert_eq!(reloaded.header.version, CHECKPOINT_VERSION);
        assert_eq!(reloaded.state, loaded.state);
    }

    #[test]
    fn checkpoint_version_6_streams_owned_fields_across_chunks() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("legacy-v6.mwckpt");
        let expected = multi_chunk_state();
        write_checkpoint_with_version(
            &postcard::to_allocvec(&expected).unwrap(),
            6,
            [1; 32],
            [2; 32],
            expected.next_sample_id,
            &path,
        );
        let loaded = MultiwayCheckpoint::load_unchecked(&path).unwrap();
        assert_eq!(loaded.state, expected);
        assert_eq!(loaded.config_toml, None);
    }

    #[test]
    fn streaming_decode_checks_unconsumed_chunks_even_after_codec_failure() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("trailing.mwckpt");
        for invalid_codec in [false, true] {
            let mut raw = postcard::to_allocvec(&state()).unwrap();
            if invalid_codec {
                // Invalid varint at the start makes the codec stop before
                // it could read a later corrupt chunk.
                raw[..16].fill(0xff);
            }
            raw.resize(CHUNK_UNCOMPRESSED_BYTES + 1024, 0);
            write_checkpoint_with_version(&raw, 6, [1; 32], [2; 32], 6, &path);
            if !invalid_codec {
                // Preserve the slice decoder's treatment of decoded tails.
                assert_eq!(
                    MultiwayCheckpoint::load_unchecked(&path).unwrap().state,
                    state()
                );
            }
            let (_, chunks, payload_start) = read_layout(&path);
            let mut bytes = std::fs::read(&path).unwrap();
            bytes[(payload_start + chunks[1].compressed_offset) as usize] ^= 1;
            std::fs::write(&path, bytes).unwrap();
            assert!(matches!(
                MultiwayCheckpoint::load_unchecked(&path),
                Err(CheckpointError::ChunkChecksumMismatch { index: 1 })
            ));
        }
    }

    #[test]
    fn streaming_decode_checks_whole_payload_checksum() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("checksum.mwckpt");
        MultiwayCheckpoint::new(state(), [1; 32], [2; 32])
            .write_atomic(&path)
            .unwrap();
        let (mut header, _, _) = read_layout(&path);
        header.payload_checksum[0] ^= 1;
        let mut bytes = std::fs::read(&path).unwrap();
        bytes[..HEADER_LEN].copy_from_slice(&encode_header(&header));
        std::fs::write(&path, bytes).unwrap();
        assert!(matches!(
            MultiwayCheckpoint::load_unchecked(&path),
            Err(CheckpointError::ChecksumMismatch)
        ));
    }

    #[test]
    fn streaming_payload_spans_numeric_and_string_boundaries_with_bounded_staging() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("fields.mwckpt");
        // Float values cross chunk boundaries; owned strings exercise both
        // contiguous and spanning temporary borrows, including UTF-8.
        let expected = (
            vec![0.125f64; CHUNK_UNCOMPRESSED_BYTES / 8 + 20],
            "日本語".repeat(CHUNK_UNCOMPRESSED_BYTES / 9 + 20),
            vec![String::new(), "tail".to_string()],
        );
        let raw = postcard::to_allocvec(&expected).unwrap();
        write_checkpoint_with_version(&raw, 6, [1; 32], [2; 32], 0, &path);
        let (header, chunks, payload_start) = read_layout(&path);
        let mut file = File::open(&path).unwrap();
        file.seek(SeekFrom::Start(payload_start)).unwrap();
        let mut reader = stream::PayloadReader::new(&mut file, &chunks, &header);
        let actual: (Vec<f64>, String, Vec<String>) = stream::decode_owned(&mut reader).unwrap();
        reader.finish().unwrap();
        assert_eq!(actual, expected);
    }

    #[test]
    fn checkpoint_round_trips_non_default_prune_fields() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("prune-round-trip.mwckpt");
        let mut pruned_state = state();
        pruned_state.config.prune = true;
        pruned_state.config.prune_threshold = -12_345.5;
        pruned_state.config.prune_skip_probability = 0.42;

        let checkpoint = MultiwayCheckpoint::new(pruned_state.clone(), [1; 32], [2; 32]);
        checkpoint.write_atomic(&path).unwrap();

        let loaded = MultiwayCheckpoint::load(&path, [1; 32], [2; 32]).unwrap();
        assert_eq!(loaded.header.version, CHECKPOINT_VERSION);
        assert!(loaded.state.config.prune);
        assert_eq!(loaded.state.config.prune_threshold, -12_345.5);
        assert_eq!(loaded.state.config.prune_skip_probability, 0.42);
        assert_eq!(loaded.state, pruned_state);
    }

    #[test]
    fn v7_round_trips_self_contained_config_and_runtime_state() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("self-contained.mwckpt");
        let runtime = CheckpointRuntimeState {
            confirmations_met: 2,
            next_evaluation_sweep: 30_000,
            evaluation_samples: 8_192,
            evaluation_sequence: 7,
            cumulative_solve_millis: 123_456,
        };
        let checkpoint = MultiwayCheckpoint::new(state(), [1; 32], [2; 32])
            .with_runtime_metadata("schema = \"solvers.nlh/v1\"", runtime);
        checkpoint.write_atomic(&path).unwrap();
        let loaded = MultiwayCheckpoint::load(&path, [1; 32], [2; 32]).unwrap();
        assert_eq!(
            loaded.config_toml.as_deref(),
            checkpoint.config_toml.as_deref()
        );
        assert_eq!(loaded.runtime, runtime);
    }

    #[test]
    fn checkpoint_version_below_minimum_supported_is_rejected() {
        // Versions 3-4 no longer have a decodable payload shape (their
        // legacy mirror structs were removed), but the version check in
        // `decode_header` runs before any payload decoding is attempted, so
        // a version-3 (or -4, or older) file must still fail cleanly with
        // `UnsupportedVersion`, never a panic from a missing decode arm.
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("too-old.mwckpt");
        let fixture = state();
        let raw = postcard::to_allocvec(&fixture).unwrap();
        write_checkpoint_with_version(&raw, 3, [3; 32], [7; 32], fixture.next_sample_id, &path);

        assert!(matches!(
            MultiwayCheckpoint::load_unchecked(&path),
            Err(CheckpointError::UnsupportedVersion {
                found: 3,
                expected: CHECKPOINT_VERSION
            })
        ));
    }
}
