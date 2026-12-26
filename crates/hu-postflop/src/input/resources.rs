use super::Storage;
use crate::MemoryEstimate;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MemoryLimitError {
    pub required: u64,
    pub limit: u64,
    pub auto_f32_required: Option<u64>,
}

impl std::fmt::Display for MemoryLimitError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        if let Some(f32) = self.auto_f32_required {
            write!(
                f,
                "resource limit: Postflop solver storage auto requires f32 {f32} bytes or i16-f32avg {} bytes, exceeding memory limit {} bytes",
                self.required, self.limit
            )
        } else {
            write!(
                f,
                "resource limit: Postflop solver memory estimate {} bytes exceeds memory limit {} bytes",
                self.required, self.limit
            )
        }
    }
}
impl std::error::Error for MemoryLimitError {}

/// Check the peak before/after regret release plus codec workspace before building a game.
/// The CLI maps this resource error to exit code 75, as for P2.
pub fn check_memory_limit(
    estimate: &MemoryEstimate,
    storage: Storage,
    limit: u64,
) -> Result<(), MemoryLimitError> {
    let required = estimate.required_bytes(storage);
    if required > limit {
        Err(MemoryLimitError {
            required,
            limit,
            auto_f32_required: None,
        })
    } else {
        Ok(())
    }
}
