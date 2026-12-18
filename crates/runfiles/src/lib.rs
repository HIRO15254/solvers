//! Run-directory contracts, progress metrics, and config-file hashing.

mod persist;
pub use persist::persist_with_retry;

mod hash;
mod memory;
mod metrics;
mod run;

pub use hash::{config_hash, config_hash_hex};
pub use memory::{physical_memory_bytes, resolve_memory_limit};
pub use metrics::{MetricsRow, MetricsWriter};
pub use run::{
    JsonlWriter, RUN_CHECKPOINT_FILE, RUN_CONFIG_FILE, RUN_EVENTS_FILE, RUN_HU_CHECKPOINT_FILE,
    RUN_HU_SOLUTION_FILE, RUN_LOCK_FILE, RUN_MANIFEST_FILE, RUN_MANIFEST_VERSION,
    RUN_PASS1_PROFILE_FILE, RUN_PROGRESS_FILE, RUN_RESULT_FILE, RUN_SOLUTION_FILE, RunDisplay,
    RunEvent, RunEventLevel, RunEventLog, RunEventPayload, RunLock, RunLockError, RunManifest,
    RunState, RunSummary, complete_record_boundary, is_run_directory, last_progress_row,
    process_is_alive, read_events, read_progress, unix_millis,
};
