//! Product-independent CLI argument values for artifact commands.
pub fn inspect_view(raw: &str) -> Result<mw_preflop::views::InspectView, String> {
    use mw_preflop::views::InspectView;
    match raw {
        "node" => Ok(InspectView::Node),
        "summary" => Ok(InspectView::Summary),
        "strategy" => Ok(InspectView::Strategy),
        "range" => Ok(InspectView::Range),
        "ev" => Ok(InspectView::Ev),
        _ => Err("expected node, summary, strategy, range or ev".into()),
    }
}

#[derive(Clone, Copy, Debug, clap::ValueEnum)]
pub enum ExportView {
    Strategy,
    Actions,
    Range,
    Ev,
    Tree,
    Summary,
    Decision,
    Lock,
}

#[derive(Clone, Copy, Debug, clap::ValueEnum)]
pub enum ExportFormat {
    Json,
    Csv,
}
