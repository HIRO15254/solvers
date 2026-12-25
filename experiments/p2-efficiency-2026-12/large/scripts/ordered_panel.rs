// Experimental x86-64 kernel. Keep every scalar multiply and add separate.
// The caller checks AVX2 at runtime. No padding reads or aligned loads.
#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx2")]
unsafe fn panel<const D: usize, const V: usize>(
    matrix: &[f64],
    q: &TerminalRows,
    r: &TerminalRows,
    ds: &[usize],
    es: &[usize],
) -> [f64; 16] {
    use std::arch::x86_64::*;
    const {
        assert!(D >= 1 && (V == 2 || V == 4));
    }
    let mut out = [0.; 16];
    let mut chunks = ds.chunks_exact(D);
    for chunk in &mut chunks {
        let rows: [&[f64; 169]; D] =
            std::array::from_fn(|j| matrix[chunk[j] * 169..][..169].try_into().unwrap());
        for group in 0..4 / V {
            let first = group * V * 4;
            let mut acc = [[_mm256_setzero_pd(); V]; D];
            macro_rules! step {
                ($e:expr) => {{
                    let e = $e;
                    let line = &r[e];
                    // Each group is V vectors, covers 4*V columns and fits in 16.
                    let lane: [_; V] = std::array::from_fn(|j| unsafe {
                        _mm256_loadu_pd(line.as_ptr().add(first + 4 * j))
                    });
                    for h in 0..D {
                        let scalar = _mm256_set1_pd(rows[h][e]);
                        for j in 0..V {
                            acc[h][j] = _mm256_add_pd(acc[h][j], _mm256_mul_pd(scalar, lane[j]));
                        }
                    }
                }};
            }
            if es.len() == 169 {
                for e in 0..169 {
                    step!(e);
                }
            } else {
                for &e in es {
                    step!(e);
                }
            }
            for h in 0..D {
                let row = &q[chunk[h]];
                for j in 0..V {
                    let k = first + 4 * j;
                    // Same groups as above, both input and output contain 16 f64s.
                    unsafe {
                        let dst = out.as_mut_ptr().add(k);
                        let v = _mm256_mul_pd(_mm256_loadu_pd(row.as_ptr().add(k)), acc[h][j]);
                        _mm256_storeu_pd(dst, _mm256_add_pd(_mm256_loadu_pd(dst), v));
                    }
                }
            }
        }
    }
    for &d in chunks.remainder() {
        let mut inner = [0.; 16];
        for &e in es {
            let value = matrix[d * 169 + e];
            for i in 0..16 {
                inner[i] += value * r[e][i];
            }
        }
        for i in 0..16 {
            out[i] += q[d][i] * inner[i];
        }
    }
    out
}
