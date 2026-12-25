// With 4096 samples, even the symmetrized diagonal is a whole number
// of 1/8192 units. The first three terms store half-units. The only
// non-dyadic factor (the all-tie one third) is applied last, as before.
const TIES: u16 = (1 << 6) | (1 << 7) | (1 << 12);
type DealGrid = Box<[[u16; 6]]>;

fn encode_deal(p: [f64; 13], impossible: bool) -> Option<[u16; 6]> {
    let mut n = [0u16; 13];
    for (dest, x) in n.iter_mut().zip(p) {
        *dest = (x * 8192.) as u16;
        if !(0.0..=1.0).contains(&x) || f64::from(*dest) != x * 8192. {
            return None;
        }
    }
    let count = n.iter().map(|&v| u32::from(v)).sum::<u32>();
    if count != if impossible { 0 } else { 8192 } {
        return None;
    }
    let win = n[0] + n[1] + n[9];
    Some([
        2 * win + n[6] + n[7],
        2 * (win + n[4] + n[7]) + n[6] + n[11] + n[12],
        2 * (win + n[2] + n[6]) + n[7] + n[10] + n[12],
        n[6],
        n[7],
        n[12],
    ])
}

fn prepare_deals(c: usize, model: &Model<'_>) -> Result<Option<DealGrid>> {
    let catalog = Classes::get();
    let mut packed = Vec::with_capacity(169 * 170 / 2);
    for d in 0..169 {
        for e in d..169 {
            let Some(v) = encode_deal(model.tables.p3(c, d, e)?, catalog.k3(c, d, e) == 0) else {
                return Ok(None);
            };
            packed.push(v);
        }
    }
    Ok(Some(packed.into_boxed_slice()))
}

fn unpack_deals(c: usize, entries: &[[u16; 6]], slab: &mut [f64], sides: bool, corrections: u16) {
    const N: usize = 169 * 169;
    let catalog = Classes::get();
    let mut pairs = entries.iter();
    for d in 0..169 {
        for e in d..169 {
            let &[main, x, y, left, right, tie] = pairs.next().unwrap();
            let deals = f64::from(catalog.k3(c, d, e));
            let unit = deals / 8192.;
            let last = f64::from(tie) * unit;
            let equity = f64::from(main) * (unit * 0.5) + (1. / 3.) * last;
            let i = d * 169 + e;
            let j = e * 169 + d;
            slab[i] = equity;
            slab[3 * N + i] = deals;
            slab[j] = equity;
            slab[3 * N + j] = deals;
            if sides {
                let a = f64::from(x) * (unit * 0.5);
                let b = f64::from(y) * (unit * 0.5);
                slab[N + i] = a;
                slab[2 * N + i] = b;
                slab[N + j] = b;
                slab[2 * N + j] = a;
            }
            if corrections != 0 {
                let a = f64::from(left) * unit;
                let b = f64::from(right) * unit;
                slab[10 * N + i] = a;
                slab[11 * N + i] = b;
                slab[16 * N + i] = last;
                slab[10 * N + j] = b;
                slab[11 * N + j] = a;
                slab[16 * N + j] = last;
            }
        }
    }
}

#[cfg(test)]
pub(crate) static PACK_DEALS: std::sync::atomic::AtomicBool =
    std::sync::atomic::AtomicBool::new(false);

#[cfg(test)]
pub(crate) fn verify_packed(model: &Model<'_>) -> Result<()> {
    const N: usize = 169 * 169;
    let mut tmp = vec![0.; 17 * N];
    let basis = three_basis();
    for c in 0..169 {
        let v = model.packed_deals[c].get().unwrap().as_deref().unwrap();
        unpack_deals(c, v, &mut tmp, true, TIES);
        for d in 0..169 {
            for e in 0..169 {
                let p = model.tables.p3(c, d, e)?;
                let i = d * 169 + e;
                let mass = f64::from(Classes::get().k3(c, d, e));
                for k in 0..4 {
                    let mut s = 0.;
                    for o in 0..13 {
                        s += basis[k][o] * (mass * p[o]);
                    }
                    assert_eq!(tmp[k * N + i].to_bits(), s.to_bits(), "{c} {d} {e} {k}");
                }
                for o in [6, 7, 12] {
                    assert_eq!(tmp[(4 + o) * N + i].to_bits(), (mass * p[o]).to_bits());
                }
            }
        }
    }
    Ok(())
}

#[test]
fn fixed_deal_edges() {
    assert_eq!(encode_deal([0.; 13], true), Some([0; 6]));
    assert!(encode_deal([0.; 13], false).is_none());
    let mut p = [0.; 13];
    p[0] = 0.1;
    p[1] = 0.9;
    assert!(encode_deal(p, false).is_none());
    let basis = three_basis();
    for o in 0..13 {
        let mut p = [0.; 13];
        p[o] = 1.;
        let u = encode_deal(p, false).unwrap();
        for k in 0..3 {
            let v = f64::from(u[k]) / 16384.
                + if k == 0 {
                    f64::from(u[5]) / 8192. * (1. / 3.)
                } else {
                    0.
                };
            assert_eq!(v, basis[k][o]);
        }
        assert!(encode_deal(p, true).is_none());
    }
}
