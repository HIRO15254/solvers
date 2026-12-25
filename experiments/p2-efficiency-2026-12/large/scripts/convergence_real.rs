
fn record(tree: &Tree, profile: &Profile, av: &ActionValues, e: &Evaluation,
          options: &Options, t: u64, seconds: f64) -> Result<()> {
    use std::io::Write;
    use serde_json::json;
    let nodes = tree.nodes.iter().enumerate().filter_map(|(id,n)| {
        let seat = n.actor?;
        Some(json!({"id":id,"seat":seat,"path":tree.path(id),"actions":n.labels,
                    "strategy":profile.rows[id],"ev":av.0[id]}))
    }).collect::<Vec<_>>();
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    serde_json::to_writer(&mut out, &json!({"game":std::env::var("RANK_GAME")?,
        "arm":std::env::var("DCFR_ARM")?,"judge":"native","seed":options.l1_seed,
        "eval_seed":options.l1_eval_seed,"t":t,"seconds":seconds,"evaluation_seconds":e.seconds,
        "nash":e.nash_conv,"held":e.held_nash_conv,"nodes":nodes}))?;
    writeln!(out)?;
    out.flush()?;
    Ok(())
}

// Freeze each model half's PF response before scoring on a third, independent
// board sample. No fitting on the physical deals. Retain both halves per board.
fn physical(tree: &Tree, profile: &Profile, model: &Model<'_>, source: &dyn BucketSource,
            postflop: &Strategies, mut options: Options, responses: &[Vec<Vec<u8>>]) -> Result<()> {
    options.l1_eval_seed += 900001;
    options.l1_eval_sampling = Sampling::Random;
    options.l1_eval_boards = 128;
    let boards = evaluation_boards(source, &options);
    let rows = super::AverageRows::new(tree, postflop.clone())?;
    let score = super::evaluate_real(tree, profile, model, &rows, &boards,
        super::RelativeReach::Current, responses, super::RealOptions {
            deals_per_board: 4096, loose_deals_per_board: 1, seed: options.l1_eval_seed + 1,
        })?;
    for g in &score.response_gain_sums { eprintln!("MEAN {} {}",g.gain.mean,g.gain.stderr); }
    Ok(())
}
