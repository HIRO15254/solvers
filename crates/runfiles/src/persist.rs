use std::path::Path;

/// Atomically replace a file, retrying transient replacement failures for ten seconds.
pub fn persist_with_retry(file: tempfile::NamedTempFile, path: &Path) -> std::io::Result<()> {
    persist_with_deadline(file, path, std::time::Duration::from_secs(10))
}

fn persist_with_deadline(
    mut file: tempfile::NamedTempFile,
    path: &Path,
    deadline: std::time::Duration,
) -> Result<(), std::io::Error> {
    let start = std::time::Instant::now();
    let mut delay = std::time::Duration::from_millis(50);
    loop {
        match file.persist(path) {
            Ok(_) => return Ok(()),
            Err(error) => {
                if start.elapsed() >= deadline {
                    return Err(error.error);
                }
                file = error.file;
                std::thread::sleep(delay.min(deadline.saturating_sub(start.elapsed())));
                delay = (delay * 2).min(std::time::Duration::from_secs(1));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn replacement_and_failure_preserve_destination() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("checkpoint");
        std::fs::write(&path, b"old").unwrap();
        let tmp = tempfile::NamedTempFile::new_in(dir.path()).unwrap();
        std::fs::write(tmp.path(), b"new").unwrap();
        persist_with_deadline(tmp, &path, std::time::Duration::ZERO).unwrap();
        assert_eq!(std::fs::read(&path).unwrap(), b"new");
        let tmp = tempfile::NamedTempFile::new_in(dir.path()).unwrap();
        assert!(persist_with_deadline(tmp, dir.path(), std::time::Duration::ZERO).is_err());
        assert_eq!(std::fs::read(&path).unwrap(), b"new");
    }
}
