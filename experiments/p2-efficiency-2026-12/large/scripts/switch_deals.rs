//! Independent, matched evaluation of HU closing calls, no solver reach code.
//! Sample villain from the envelope of all arms; uniform board and all but
//! one fold from the remaining deck. Sum over the last folded hand exactly.
use anyhow::{ensure, Result};
use nlh::{class_of_combo, combo_cards, rank_of, ALL_CARDS};
use rand::{Rng, SeedableRng};
use rand_chacha::ChaCha8Rng;
use serde::Deserialize;
use std::io::{self, BufRead};

#[derive(Deserialize)]
struct Request {
    hero: usize,
    pot: u32,
    tie: u32,
    seed: u64,
    // Per profile: villain, zero or more sampled folds, integrated fold.
    weights: Vec<Vec<Vec<f64>>>,
    samples: usize,
}

fn score(r: Request) -> Result<()> {
    let mut rng = ChaCha8Rng::seed_from_u64(r.seed);
    let n=r.weights.len();
    let k=r.weights[0].len();
    ensure!((2..=5).contains(&k) && r.pot.abs_diff(2*r.tie)<=1 && r.samples%32==0);
    ensure!(r.weights.iter().all(|w| w.len()==k && w.iter().all(|p| p.len()==169 && p.iter().all(|&x| (0.0..=1.0).contains(&x)))));
    let card: Vec<_> = ALL_CARDS.into_iter().collect();
    let pair=|i| { let (a,b)=combo_cards(i); [a.index(),b.index()] };
    let hero=pair((0..1326).find(|&i| class_of_combo(i)==r.hero).unwrap());
    let mut support=Vec::new();
    let mut z=0.;
    let mut id=[[0usize;52];52];
    let mut incident=vec![[0.;52];n];
    let mut total=vec![0.;n];
    for i in 0..1326 {
        let [a,b]=pair(i);
        let d=class_of_combo(i);
        id[a][b]=d; id[b][a]=d;
        let mut prob=0f64;
        for (j,w) in r.weights.iter().enumerate() {
            prob=prob.max(w[0][d]);
            let x=w[k-1][d];
            total[j]+=x; incident[j][a]+=x; incident[j][b]+=x;
        }
        if !hero.contains(&a) && !hero.contains(&b) && prob>0. {
            z+=prob;
            support.push((z,[a,b],d,prob));
        }
    }
    ensure!(z>0.);
    let mut out=vec![vec![[0.;4];n];32];
    let m=9+2*(k-2);
    let pairs=((52-m)*(51-m)/2) as f64;
    let mut factors=vec![0.;n];
    let mut gone=[0;15];
    gone[..2].copy_from_slice(&hero);
    for batch in &mut out {
        for _ in 0..r.samples/32 {
            let x=rng.gen_range(0.0..z);
            let (_,vill,d,prob)=support[support.partition_point(|s| s.0<=x)];
            gone[2..4].copy_from_slice(&vill);
            let mut mask=gone[..4].iter().fold(0u64,|v,&i|v|(1<<i));
            for g in &mut gone[4..m] {
                loop {
                    let a=rng.gen_range(0..52usize);
                    if mask&(1<<a)==0 { mask|=1<<a; *g=a; break; }
                }
            }
            let board=gone[4..9].iter().map(|&i| card[i]);
            let [a,b]=[hero,vill].map(|h|rank_of(board.clone().chain(h.map(|i|card[i]))));
            let cash=if a>b {r.pot} else if a==b {r.tie} else {0} as f64;
            for (j,w) in r.weights.iter().enumerate() {
                let mut q=total[j];
                for (i,&a) in gone[..m].iter().enumerate() {
                    q-=incident[j][a];
                    for &b in &gone[..i] { q+=w[k-1][id[a][b]]; }
                }
                factors[j]=q/pairs;
                for (i,h) in gone[9..m].chunks_exact(2).enumerate() { factors[j]*=w[i+1][id[h[0]][h[1]]]; }
                let a=w[0][d]/prob;
                let b=a*factors[j];
                let row=&mut batch[j];
                row[0]+=b; row[1]+=b*cash; row[2]+=a; row[3]+=a*cash;
            }
        }
    }
    println!("{}",serde_json::to_string(&(z,out))?);
    Ok(())
}

fn main()->Result<()> {
    for line in io::stdin().lock().lines() { score(serde_json::from_str(&line?)?)?; }
    Ok(())
}
