//! Experiment-only: rewrite a saved L1 Postflop average of the `P2L1AVG1` format as `P2L1AVG2`.
//!
//! usage: l1_avg1_upgrade OLD TEMPLATE OUT
//!
//! `P2L1AVG2` adds one 32-byte layout hash per leaf to the header. This tool takes those hashes from
//! TEMPLATE, a `P2L1AVG2` average written by the current code for the same tree and the same L1 card
//! options (for example one iteration of `trunk_solve --fixed-profile ... --output-postflop`), and
//! the sums from OLD. It checks OLD's checksum and that the leaf count, the slot count and every
//! leaf's terminal id and length agree; the template's own sums are not read. OUT carries TEMPLATE's
//! game fingerprint, as `l1_leaf_diag --rebind-postflop` does for `P2L1AVG2` files: the fingerprint
//! scheme changed with the merges of 2026-10-29 and 2026-11-05 while the game stayed the same
//! (`experiments/p2-method-2026-10/artifacts.md`). That the trees are equal and that the slots mean
//! the same buckets in both versions is not checked here: evaluate OUT and compare with the value
//! recorded for OLD.
use anyhow::{Context, Result, bail, ensure};
use std::io::{BufReader, BufWriter, Read, Write};

fn word(bytes: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(bytes[at..at + 8].try_into().unwrap())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [old, template, out] = args.as_slice() else {
        bail!("usage: l1_avg1_upgrade OLD TEMPLATE OUT");
    };
    let mut old = BufReader::new(std::fs::File::open(old).with_context(|| old.clone())?);
    let mut template =
        BufReader::new(std::fs::File::open(template).with_context(|| template.clone())?);

    let mut head = [0; 56];
    old.read_exact(&mut head).context("truncated OLD")?;
    ensure!(&head[..8] == b"P2L1AVG1", "OLD is not a P2L1AVG1 average");
    let leaves = word(&head, 40) as usize;
    let slots = word(&head, 48) as usize;
    let mut old_leaves = vec![0; 16 * leaves];
    old.read_exact(&mut old_leaves).context("truncated OLD")?;

    let mut new_head = vec![0; 56 + 48 * leaves];
    template
        .read_exact(&mut new_head)
        .context("truncated TEMPLATE")?;
    ensure!(
        &new_head[..8] == b"P2L1AVG2",
        "TEMPLATE is not a P2L1AVG2 average"
    );
    ensure!(word(&new_head, 40) as usize == leaves, "leaf counts differ");
    ensure!(word(&new_head, 48) as usize == slots, "slot counts differ");
    let mut total = 0;
    for i in 0..leaves {
        ensure!(
            new_head[56 + 48 * i..72 + 48 * i] == old_leaves[16 * i..16 * i + 16],
            "leaf {i}: terminal id or length differs"
        );
        total += word(&old_leaves, 16 * i + 8) as usize;
    }
    ensure!(
        total == slots,
        "leaf lengths of OLD do not sum to its slots"
    );

    let mut old_hash = blake3::Hasher::new();
    old_hash.update(&head);
    old_hash.update(&old_leaves);
    let mut new_hash = blake3::Hasher::new();
    new_hash.update(&new_head);
    let mut out = BufWriter::new(std::fs::File::create(out).with_context(|| out.clone())?);
    out.write_all(&new_head)?;
    let mut left = slots * 8;
    let mut chunk = vec![0; left.min(1 << 20)];
    while left > 0 {
        let n = left.min(chunk.len());
        old.read_exact(&mut chunk[..n]).context("truncated OLD")?;
        old_hash.update(&chunk[..n]);
        new_hash.update(&chunk[..n]);
        out.write_all(&chunk[..n])?;
        left -= n;
    }
    let mut checksum = [0; 32];
    old.read_exact(&mut checksum)
        .context("truncated OLD checksum")?;
    ensure!(
        checksum == *old_hash.finalize().as_bytes(),
        "OLD checksum mismatch"
    );
    ensure!(old.read(&mut [0; 1])? == 0, "trailing bytes in OLD");
    out.write_all(new_hash.finalize().as_bytes())?;
    out.flush()?;
    let hex = |bytes: &[u8]| bytes.iter().map(|b| format!("{b:02x}")).collect::<String>();
    println!(
        "{leaves} leaves, {slots} slots; game fingerprint {} -> {}",
        hex(&head[8..40]),
        hex(&new_head[8..40])
    );
    Ok(())
}
