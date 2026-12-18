# Experiment #2: temporary-file API source contracts

Official API references only; these notes delimit what the documented contracts say, not what a particular experiment implementation does.

## Rust `std::fs::File`

[`std::fs::File`](https://doc.rust-lang.org/std/fs/struct.File.html) documents that `File` is an open-file object and is closed automatically when it goes out of scope. Errors detected while closing are ignored by `Drop`; `sync_all` is the documented method for manually handling synchronization errors. The docs also warn that holding `&File` does not prevent modification through other means or by other processes. These statements concern a handle and I/O, not a guarantee that a pathname resolves to the same file later.

## `tempfile::tempfile` and `tempfile_in`

[`tempfile()`](https://docs.rs/tempfile/latest/tempfile/fn.tempfile.html) returns `io::Result<std::fs::File>` and creates a temporary file in `env::temp_dir()`. [`tempfile_in(dir)`](https://docs.rs/tempfile/latest/tempfile/fn.tempfile_in.html) creates one in the specified directory. Both pages state under “Resource Leaking” that the OS automatically removes the temporary file when its last handle closes, and that this does not rely on Rust destructors being run. Thus the documented cleanup trigger is closure of the last handle, not successful Rust-level error-path unwinding; if the process exits/crashes and OS closes its handles, this is the relevant documented cleanup mechanism. The docs characterize cleanup as “almost” never failing, not an absolute guarantee. Creation failure returns `Err`.

## Windows delete-on-close boundary

Microsoft’s [`CreateFileW`](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew) reference says `FILE_FLAG_DELETE_ON_CLOSE` requests deletion immediately after all handles to the file are closed, including specified, other open, and duplicated handles. Existing handles must have been opened with `FILE_SHARE_DELETE` or the call fails; subsequent opens fail unless `FILE_SHARE_DELETE` is specified. This describes a Windows flag contract; it is not a claim that Rust `File` or tempfile necessarily uses that flag on every platform/backend. Microsoft also describes supported technologies/filesystems separately; do not extend this statement to filesystems or remote providers beyond the documented support.

## Scope: pathname, hash, and failure claims

None of these cited contracts says that reopening a saved pathname returns the same underlying file/bytes that were originally opened, or that hashing content makes a later pathname reopen equivalent to the originally held handle. `File`’s warning about possible concurrent modification is especially relevant: handle lifetime alone does not assert immutable content. A content hash can establish a comparison between bytes actually hashed and an expected digest; these sources do not specify a hash procedure or claim it prevents later path replacement, reopens, or changes. Avoid treating handle-based lifetime/cleanup documentation as a generalized security guarantee, or claiming unconditional cleanup after every filesystem error, abrupt termination mode, or unsupported filesystem behavior.
