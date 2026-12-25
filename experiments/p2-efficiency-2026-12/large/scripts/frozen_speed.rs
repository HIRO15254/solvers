//! Restricted to an already verified two-action average from frozen_pairs.py.
//! Reconstruct the same payload, including the non-unit exceptions, in blocks.
use std::io::Read;
use std::time::Instant;
use zstd::bulk::{Compressor, Decompressor};

const ROWS: usize = 65536;

fn number(buf: &[u8]) -> f64 {
    f64::from_le_bytes(buf[..8].try_into().unwrap())
}

fn pair(buf: &[u8]) -> [f64; 2] {
    let (x, y) = (number(buf), number(&buf[8..]));
    let total = x + y;
    assert!(total.is_finite() && !x.is_sign_negative() && !y.is_sign_negative());
    if total == 0. {
        [0.5; 2]
    } else {
        [x / total, y / total]
    }
}

fn pack(input: &[u8], out: &mut Vec<u8>, raw: &mut Vec<u8>) {
    let n = input.len() / 16;
    out.clear();
    out.resize(n, 0);
    raw.clear();
    for (i, src) in input.chunks_exact(16).enumerate() {
        let [x, y] = pair(src);
        if x == y && x == 0.5 {
            continue;
        }
        let low = x.min(y);
        let d = x.max(y).to_bits() as i64 - (1. - low).to_bits() as i64;
        out[i] = if x + y != 1. || !(-1..=1).contains(&d) {
            raw.extend_from_slice(src);
            9
        } else if low == 0. {
            1 + u8::from(x > y)
        } else {
            out.extend_from_slice(&low.to_le_bytes());
            (5 + 2 * d) as u8 + u8::from(x > y)
        };
    }
    out.extend_from_slice(raw);
}

fn unpack(buf: &[u8], out: &mut [u8]) {
    let (codes, mut small) = buf.split_at(out.len() / 16);
    let count = codes.iter().filter(|&&c| (3..9).contains(&c)).count();
    let mut raw = &small[8 * count..];
    small = &small[..8 * count];
    for (&c, dest) in codes.iter().zip(out.chunks_exact_mut(16)) {
        let [x, y]: [f64; 2] = match c {
            // Zero sums also represent a uniform row for the native reader.
            0 => [0., 0.],
            1 => [0., 1.],
            2 => [1., 0.],
            3..=8 => {
                let low = number(small);
                small = &small[8..];
                let delta = i64::from((c - 3) / 2) - 1;
                let high = f64::from_bits((1. - low).to_bits().wrapping_add_signed(delta));
                if c % 2 == 0 { [high, low] } else { [low, high] }
            }
            9 => {
                dest.copy_from_slice(&raw[..16]);
                raw = &raw[16..];
                continue;
            }
            _ => panic!("unknown code"),
        };
        dest[..8].copy_from_slice(&x.to_le_bytes());
        dest[8..].copy_from_slice(&y.to_le_bytes());
    }
    assert!(small.is_empty() && raw.is_empty());
}

fn main() -> std::io::Result<()> {
    let args: Vec<_> = std::env::args().collect();
    let mut input = zstd::Decoder::new(std::fs::File::open(&args[1])?)?;
    let mut head = vec![0; 56];
    input.read_exact(&mut head)?;
    assert_eq!(&head[..8], b"P2L1AVG2");
    let leaves = u64::from_le_bytes(head[40..48].try_into().unwrap()) as usize;
    let slots = u64::from_le_bytes(head[48..56].try_into().unwrap()) as usize;
    assert!(
        leaves > 0
            && leaves <= 26
            && slots % 2 == 0
            && slots / 2 == args[2].parse::<usize>().unwrap()
    );
    head.resize(56 + 48 * leaves, 0);
    input.read_exact(&mut head[56..])?;
    let mut original = blake3::Hasher::new();
    original.update(&head);
    let mut rebuilt = original.clone();
    let mut buf = vec![0; 16 * ROWS];
    let mut expanded = vec![0; 16 * ROWS];
    let mut raw = Vec::new();
    let mut packed = Vec::with_capacity(17 * ROWS);
    let mut compressed = Vec::with_capacity(zstd::zstd_safe::compress_bound(17 * ROWS));
    let mut stage = Vec::with_capacity(17 * ROWS);
    let mut enc = Compressor::new(1)?;
    enc.set_parameter(zstd::zstd_safe::CParameter::ChecksumFlag(true))?;
    let mut dec = Decompressor::new()?;
    let mut size = [0; 2];
    let mut time = [0.; 4];
    for (index, first) in (0..slots / 2).step_by(ROWS).enumerate() {
        let n = (slots / 2 - first).min(ROWS);
        let block = &mut buf[..16 * n];
        let restored = &mut expanded[..16 * n];
        input.read_exact(block)?;
        original.update(block);
        // Alternate order, use the same Zstd contexts and allocation sizes.
        for mode in [index % 2, 1 - index % 2] {
            compressed.clear();
            stage.clear();
            let start = Instant::now();
            let src = if mode == 0 {
                &block[..]
            } else {
                pack(block, &mut packed, &mut raw);
                &packed
            };
            size[mode] += enc.compress_to_buffer(src, &mut compressed)?;
            let middle = Instant::now();
            dec.decompress_to_buffer(&compressed, &mut stage)?;
            if mode == 1 {
                unpack(&stage, restored);
            }
            time[mode] += (middle - start).as_secs_f64();
            time[mode + 2] += middle.elapsed().as_secs_f64();
            assert_eq!(stage, src);
        }
        for (a, b) in block.chunks_exact(16).zip(restored.chunks_exact(16)) {
            assert_eq!(pair(a).map(f64::to_bits), pair(b).map(f64::to_bits));
        }
        rebuilt.update(restored);
    }
    let mut checksum = [0; 32];
    input.read_exact(&mut checksum)?;
    assert_eq!(original.finalize().as_bytes(), &checksum);
    assert_eq!(input.read(&mut [0])?, 0);
    assert_eq!(&rebuilt.finalize().to_hex()[..], args[3]);
    println!("{{\"sizes\":{size:?},\"seconds\":{time:?}}}");
    Ok(())
}
