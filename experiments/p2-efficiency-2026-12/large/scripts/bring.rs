// A prefix reader, NOT a checkpoint validator or restart path. Run only
// against a trusted, already authenticated v11 file. Check the externally
// recorded training identity and reproduce the supplied PF from its sums.
fn load_prefix(
    tree: &Tree,
    model: &Model<'_>,
    source: &dyn BucketSource,
    reference: &Profile,
    leaves: &mut [LeafStrategy],
    step: u64,
) -> Result<Value> {
    use std::io::{self, BufReader, Read};
    let file = PathBuf::from(std::env::var_os("SNAPSHOT").unwrap());
    let stream = fs::File::open(&file)?;
    let mut reader: Box<dyn Read> = if file.extension().is_some_and(|s| s == "zst") {
        Box::new(zstd::stream::read::Decoder::new(stream)?)
    } else {
        Box::new(BufReader::new(stream))
    };
    let mut hdr = [0u8; 50];
    reader.read_exact(&mut hdr)?;
    ensure!(&hdr[..10] == b"SLVRMWCP\x0b\x00");
    let len = u64::from_le_bytes(hdr[10..18].try_into()?);
    ensure!(len < 256 << 20);
    let mut hash = blake3::Hasher::new();
    ensure!(io::copy(&mut reader.by_ref().take(len), &mut hash)? == len);
    ensure!(hash.finalize().as_bytes() == &hdr[18..]);
    let mut header = [0u8; 92];
    reader.read_exact(&mut header)?;
    ensure!(
        &header[..8] == b"P2L1STA1"
            && matches!(u32::from_le_bytes(header[8..12].try_into()?), 1 | 2)
    );
    ensure!(tree.game_fingerprint == header[12..44], "game mismatch");
    ensure!(
        blake3::Hash::from_hex(std::env::var("STATE_ID")?)?.as_bytes() == &header[44..76],
        "training identity mismatch"
    );
    ensure!(
        step == u64::from_le_bytes(header[76..84].try_into()?),
        "different iteration"
    );
    let skip = |reader: &mut dyn Read, size: usize| -> Result<()> {
        ensure!(
            io::copy(&mut reader.take(size as u64), &mut io::sink())? == size as u64,
            "truncated"
        );
        Ok(())
    };
    let mut buf = vec![0u8; 65536];
    let read = |reader: &mut dyn Read,
                dest: &mut [f64],
                buf: &mut [u8],
                hash: &mut blake3::Hasher,
                nonnegative: bool|
     -> Result<()> {
        for chunk in dest.chunks_mut(buf.len() / 8) {
            let b = &mut buf[..chunk.len() * 8];
            reader.read_exact(b)?;
            hash.update(b);
            for (v, bytes) in chunk.iter_mut().zip(b.chunks_exact(8)) {
                *v = f64::from_le_bytes(bytes.try_into()?);
                ensure!(
                    v.is_finite() && (!nonnegative || *v >= 0.),
                    "invalid HU value"
                );
            }
        }
        Ok(())
    };
    let pf = 169 * 8 * (tree.nodes.len() - 1);
    skip(&mut reader, 2 * pf)?;
    let mut sums = Profile::uniform(tree);
    let mut tmp = blake3::Hasher::new();
    for row in &mut sums.rows {
        read(&mut reader, row, &mut buf, &mut tmp, true)?;
    }
    let avg = average_profile(tree, &sums, model);
    drop(sums);
    let delta = reference
        .rows
        .iter()
        .flatten()
        .zip(avg.rows.iter().flatten())
        .map(|(a, b)| (a - b).abs())
        .fold(0., f64::max);
    ensure!(delta < 1e-10, "not the trained PF: {delta}");
    drop(avg);
    let layout = Strategies::layout(tree, source)?;
    ensure!(
        layout.slots == std::env::var("TOTAL_SLOTS")?.parse::<usize>()?,
        "different slot count"
    );
    let prefix = 2 * tree.nodes.len() * tree.seats * 169 * 8;
    let mut offset = 50 + len as usize + 92 + 3 * pf + prefix;
    let bytes = 16 * layout.leaf_slots[..leaves.len()].iter().sum::<usize>();
    ensure!(offset + bytes < 4usize << 30, "not a leading set of leaves");
    skip(&mut reader, prefix)?;
    let trusted = blake3::Hash::from_hex(std::env::var("SUM_HASH")?)?;
    let mut matched = false;
    let mut records = Vec::new();
    for (i, leaf) in leaves.iter_mut().enumerate() {
        let n = layout.leaf_slots[i];
        ensure!(n > 0 && leaf.regrets.len() == n && leaf.sums.len() == n);
        let mut r = blake3::Hasher::new();
        read(&mut reader, &mut leaf.regrets, &mut buf, &mut r, false)?;
        let mut s = blake3::Hasher::new();
        read(&mut reader, &mut leaf.sums, &mut buf, &mut s, true)?;
        let digest = s.finalize();
        matched |= digest == trusted;
        records.push(json!({"terminal":leaf.terminal,"offset":offset,"slots":n,
            "regrets":r.finalize().to_hex().to_string(),"sums":digest.to_hex().to_string()}));
        offset += 16 * n;
    }
    ensure!(matched, "not the expected HU sample");
    Ok(json!({"bytes":bytes,"delta":delta,"iteration":step,"leaves":records}))
}
