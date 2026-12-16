//! Experimental: export a product trunk run's final averages for the L1 leaf
//! diagnostics. Writes the checkpoint's postflop average (the `--postflop`
//! input of `l1_leaf_diag`) and its preflop average as a `p2-class-profile`
//! document (the `--profile`/`--fixed-profile` format).
use anyhow::{Context, Result, bail};
use std::path::PathBuf;

const USAGE: &str =
    "trunk_export --run RUN_DIR|CHECKPOINT --cache-dir DIR --postflop OUT.bin --profile OUT.json";

fn main() -> Result<()> {
    let mut run = None;
    let mut cache = None;
    let mut postflop = None;
    let mut profile = None;
    let mut args = std::env::args().skip(1);
    while let Some(flag) = args.next() {
        if flag == "--help" || flag == "-h" {
            println!("{USAGE}");
            return Ok(());
        }
        let value = PathBuf::from(
            args.next()
                .with_context(|| format!("{flag} needs a value; {USAGE}"))?,
        );
        match flag.as_str() {
            "--run" => run = Some(value),
            "--cache-dir" => cache = Some(value),
            "--postflop" => postflop = Some(value),
            "--profile" => profile = Some(value),
            _ => bail!("unknown argument {flag}; {USAGE}"),
        }
    }
    mw_preflop::trunk_run::export_artifact(
        &run.context(USAGE)?,
        Some(&cache.context(USAGE)?),
        &postflop.context(USAGE)?,
        &profile.context(USAGE)?,
    )
}
