//! Versioned, checksummed, atomically replaced multiway solver checkpoints.

use std::fs::File;
use std::io::{Read, Write};
use std::path::Path;

use serde::{Deserialize, Serialize};

const CHECKPOINT_MAGIC: &[u8; 8] = b"SLVRMWCP";
pub const TRUNK_CHECKPOINT_VERSION: u16 = 11;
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
            "invalid preflop checkpoint method"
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
        let saved = (|| -> anyhow::Result<()> {
            let mut tmp = tempfile::NamedTempFile::new_in(directory)?;
            let file = tmp.as_file_mut();
            file.write_all(CHECKPOINT_MAGIC)?;
            file.write_all(&TRUNK_CHECKPOINT_VERSION.to_le_bytes())?;
            file.write_all(&(bytes.len() as u64).to_le_bytes())?;
            file.write_all(blake3::hash(&bytes).as_bytes())?;
            file.write_all(&bytes)?;
            write_state(file)?;
            file.sync_all()?;
            runfiles::persist_with_retry(tmp, path)?;
            #[cfg(unix)]
            File::open(directory)?.sync_all()?;
            Ok(())
        })();
        if let Err(error) = saved {
            return match error.downcast::<std::io::Error>() {
                Ok(source) => Err(CheckpointError::WriteIo {
                    path: path.to_owned(),
                    source,
                }
                .into()),
                Err(error) => Err(error),
            };
        }
        Ok(())
    }

    /// Open and authenticate metadata; the returned file is positioned at the
    /// L1 state, whose own checksum is verified by `l1::read_state`.
    pub fn open(path: &Path) -> anyhow::Result<(TrunkCheckpointMetadata, File)> {
        let mut file = File::open(path)?;
        let mut prefix = [0u8; 10];
        file.read_exact(&mut prefix)
            .map_err(checkpoint_read_error)?;
        if &prefix[..8] != CHECKPOINT_MAGIC {
            return Err(CheckpointError::BadMagic.into());
        }
        let version = u16::from_le_bytes([prefix[8], prefix[9]]);
        if version < TRUNK_CHECKPOINT_VERSION {
            return Err(CheckpointError::RetiredVersion { found: version }.into());
        }
        if version != TRUNK_CHECKPOINT_VERSION {
            return Err(CheckpointError::UnsupportedVersion {
                found: version,
                expected: TRUNK_CHECKPOINT_VERSION,
            }
            .into());
        }
        let mut header = [0u8; 40];
        file.read_exact(&mut header)
            .map_err(checkpoint_read_error)?;
        let len = u64::from_le_bytes(header[..8].try_into()?);
        if len > TRUNK_METADATA_MAX {
            return Err(CheckpointError::UncompressedTooLarge {
                declared: len,
                limit: TRUNK_METADATA_MAX,
            }
            .into());
        }
        let mut bytes = vec![0; len as usize];
        file.read_exact(&mut bytes).map_err(checkpoint_read_error)?;
        if blake3::hash(&bytes).as_bytes() != &header[8..] {
            return Err(CheckpointError::ChecksumMismatch.into());
        }
        let metadata: TrunkCheckpointMetadata = serde_json::from_slice(&bytes)
            .map_err(|_| CheckpointError::InvalidSnapshot("invalid preflop metadata"))?;
        if metadata.method != "trunk-dcfr" {
            return Err(CheckpointError::InvalidSnapshot("invalid preflop method").into());
        }
        if let Some(profile) = &metadata.pass1_profile_json
            && metadata.pass1_profile_hash != Some(*blake3::hash(profile.as_bytes()).as_bytes())
        {
            return Err(CheckpointError::ChecksumMismatch.into());
        }
        Ok((metadata, file))
    }
}

fn checkpoint_read_error(error: std::io::Error) -> anyhow::Error {
    if error.kind() == std::io::ErrorKind::UnexpectedEof {
        CheckpointError::Truncated.into()
    } else {
        error.into()
    }
}

#[derive(Debug, thiserror::Error)]
pub enum CheckpointError {
    #[error("writing {path}: {source}")]
    WriteIo {
        path: std::path::PathBuf,
        #[source]
        source: std::io::Error,
    },
    #[error("checkpoint has bad magic bytes")]
    BadMagic,
    #[error("checkpoint version {found} is unsupported (expected {expected})")]
    UnsupportedVersion { found: u16, expected: u16 },
    #[error("checkpoint is shorter than its header")]
    Truncated,
    #[error("checkpoint uncompressed payload {declared} exceeds limit {limit}")]
    UncompressedTooLarge { declared: u64, limit: u64 },
    #[error("checkpoint payload checksum mismatch")]
    ChecksumMismatch,
    #[error("solver snapshot is inconsistent: {0}")]
    InvalidSnapshot(&'static str),
    #[error(
        "checkpoint version {found} is no longer supported; re-solve from the current configuration"
    )]
    RetiredVersion { found: u16 },
    #[error("invalid embedded preflop checkpoint config: {0:#}")]
    EmbeddedConfig(#[source] anyhow::Error),
    #[error("invalid preflop checkpoint first-pass profile: {0:#}")]
    FirstPassProfile(#[source] anyhow::Error),
    #[error("invalid preflop checkpoint state: {0:#}")]
    TrunkState(#[source] anyhow::Error),
}

#[cfg(test)]
mod tests {
    use super::*;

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
        assert_eq!(
            &std::fs::read(&path).unwrap()[8..10],
            &TRUNK_CHECKPOINT_VERSION.to_le_bytes()
        );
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
    fn retired_checkpoint_versions_require_resolving() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("trunk.mwckpt");
        let mut prefix = [0u8; 10];
        prefix[..8].copy_from_slice(CHECKPOINT_MAGIC);
        for version in [0u16, 5, 7, 8, 9, 10] {
            prefix[8..10].copy_from_slice(&version.to_le_bytes());
            std::fs::write(&path, prefix).unwrap();
            let error = TrunkCheckpoint::open(&path).unwrap_err();
            assert!(matches!(
                error.downcast_ref::<CheckpointError>(),
                Some(CheckpointError::RetiredVersion { found }) if *found == version
            ));
            assert_eq!(
                error.to_string(),
                format!(
                    "checkpoint version {version} is no longer supported; re-solve from the current configuration"
                )
            );
        }
    }
}
