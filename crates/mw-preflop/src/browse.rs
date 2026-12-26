//! Saved P2 preflop browsing, independent of terminal rendering.
use crate::trunk::l0::{ClassProfileDocument, FlopValues, Profile, Tree};
use anyhow::{Context, Result, anyhow, ensure};
use std::{
    collections::BTreeMap,
    fs::File,
    io::{BufReader, Read, Seek},
    path::Path,
};

/// One public decision or leaf. Missing class rows remain unknown.
pub struct Node {
    pub actor: Option<usize>,
    /// Display labels (`raise to 2.5`), as `export` and `inspect` show them.
    pub actions: Vec<String>,
    /// Stored labels (`raise-to:2500`), parallel to `actions`; they match strategy rows.
    pub stored_actions: Vec<String>,
    pub children: Vec<Option<usize>>,
    pub parent: Option<(usize, usize)>,
    pub probabilities: Vec<Option<Vec<f64>>>,
    pub action_ev: BTreeMap<usize, Vec<f32>>,
    pub pot_bb: Option<f64>,
    pub stacks_bb: Option<Vec<f64>>,
}
impl Node {
    fn leaf() -> Self {
        Self {
            actor: None,
            actions: Vec::new(),
            stored_actions: Vec::new(),
            children: Vec::new(),
            parent: None,
            probabilities: vec![None; 169],
            action_ev: BTreeMap::new(),
            pot_bb: None,
            stacks_bb: None,
        }
    }
    /// The class value under its saved probabilities.
    pub fn ev(&self, class: usize) -> Option<f64> {
        Some(
            self.probabilities[class]
                .as_ref()?
                .iter()
                .zip(self.action_ev.get(&class)?)
                .map(|(&p, &v)| p * f64::from(v))
                .sum(),
        )
    }

    fn decision(actor: usize, stored_actions: Vec<String>, scale: nlh::ChipScale) -> Self {
        Self {
            actor: Some(actor),
            actions: stored_actions
                .iter()
                .map(|label| display_label(label, scale))
                .collect(),
            children: vec![None; stored_actions.len()],
            stored_actions,
            ..Self::leaf()
        }
    }
}
/// Display form of a stored action label (`raise-to:2500:all-in` is `raise to 2.5`), the
/// notation of `crate::views::display_action`. Unrecognized text is shown as stored.
fn display_label(label: &str, scale: nlh::ChipScale) -> String {
    let mut parts = label.split(':');
    let kind = parts.next().unwrap_or_default();
    let amount = parts.next().and_then(|amount| amount.parse::<u64>().ok());
    match (kind, amount) {
        ("call", Some(_)) => "call".into(),
        ("bet-to", Some(chips)) => format!("bet {}", scale.amount_text(nlh::MwChips(chips))),
        ("raise-to", Some(chips)) => {
            format!("raise to {}", scale.amount_text(nlh::MwChips(chips)))
        }
        _ => label.into(),
    }
}
/// In-memory index; loading and domain queries never depend on CLI state.
pub struct Solution {
    pub kind: &'static str,
    pub nodes: Vec<Node>,
    pub root: usize,
    pub positions: Vec<String>,
    pub prior_combos: Vec<Vec<f64>>,
    pub trunk_evaluation: Option<crate::mwsol::TrunkEvaluation>,
    pub ev_unit: Option<&'static str>,
    pub iterations: Option<u64>,
    pub stop_status: Option<String>,
    histories: BTreeMap<String, usize>,
    scale: nlh::ChipScale,
    rounding: nlh::Rounding,
}
pub use nlh::{class_combos, class_label};

impl Solution {
    /// Detect by magic/content, including files without a conventional extension.
    pub fn load(path: &Path) -> Result<Self> {
        Self::load_with_config(path, None)
    }
    /// Optional trunk configuration supplies context and must match every decision.
    pub fn load_with_config(path: &Path, config: Option<&Path>) -> Result<Self> {
        let mut magic = [0; 8];
        let mut file = File::open(path).with_context(|| format!("opening {}", path.display()))?;
        let length = file.read(&mut magic)?;
        file.rewind()?;
        if length == 8 && &magic == b"SLVRMWSL" {
            ensure!(
                config.is_none(),
                "--config is only supported for p2-class-profile JSON, not .mwsol"
            );
            return Self::mwsol(file);
        }
        let document: ClassProfileDocument = serde_json::from_reader(BufReader::with_capacity(
            1024 * 1024,
            file,
        ))
        .context(
            "browse expects a Preflop .mwsol or p2-class-profile version 1 JSON; Postflop .sol is unsupported",
        )?;
        if let Some(config) = config {
            Self::configured_profile(document, config)
        } else {
            Self::profile(document)
        }
    }
    fn profile(document: ClassProfileDocument) -> Result<Self> {
        ensure!(
            document.format == "p2-class-profile" && document.version == 1,
            "expected p2-class-profile version 1"
        );
        let mut paths = BTreeMap::new();
        let mut nodes = Vec::new();
        let mut seats = 0;
        for entry in &document.nodes {
            ensure!(entry.actor < 9, "profile actor outside Preflop seats 0..9");
            ensure!(!entry.actions.is_empty(), "profile decision has no actions");
            ensure!(
                entry
                    .actions
                    .iter()
                    .all(|a| !a.is_empty() && !a.contains('/')),
                "invalid action label"
            );
            let unique: std::collections::BTreeSet<_> = entry.actions.iter().collect();
            ensure!(
                unique.len() == entry.actions.len(),
                "duplicate action label"
            );
            ensure!(
                entry.probabilities.len() == 169,
                "profile needs 169 class rows"
            );
            for row in &entry.probabilities {
                ensure!(
                    row.len() == entry.actions.len()
                        && row.iter().all(|p| p.is_finite() && *p >= 0.0)
                        && (row.iter().sum::<f64>() - 1.0).abs() <= 1e-6,
                    "invalid profile probability row"
                );
            }
            ensure!(
                paths.insert(entry.path.clone(), nodes.len()).is_none(),
                "duplicate profile node"
            );
            seats = seats.max(entry.actor + 1);
            nodes.push(Node {
                probabilities: entry.probabilities.iter().cloned().map(Some).collect(),
                ..Node::decision(entry.actor, entry.actions.clone(), nlh::ChipScale::DEFAULT)
            });
        }
        let root = *paths.get(&Vec::new()).context("profile has no root node")?;
        for (path, &child) in &paths {
            if path.is_empty() {
                continue;
            }
            let parent = *paths
                .get(&path[..path.len() - 1])
                .context("profile path has missing parent")?;
            let action = nodes[parent]
                .stored_actions
                .iter()
                .position(|a| a == path.last().unwrap())
                .context("unknown profile path action")?;
            nodes[parent].children[action] = Some(child);
            nodes[child].parent = Some((parent, action));
        }
        // Exported profiles contain decisions only. Missing child paths are terminal leaves.
        let decisions = nodes.len();
        for parent in 0..decisions {
            for action in 0..nodes[parent].actions.len() {
                if nodes[parent].children[action].is_none() {
                    let child = nodes.len();
                    nodes.push(Node {
                        parent: Some((parent, action)),
                        ..Node::leaf()
                    });
                    nodes[parent].children[action] = Some(child);
                }
            }
        }
        Ok(Self {
            kind: "p2-class-profile v1 (experimental; assumed full starting ranges and default bb_chips)",
            nodes,
            root,
            positions: Vec::new(),
            prior_combos: vec![(0..169).map(|class| class_combos(class) as f64).collect(); seats],
            trunk_evaluation: None,
            ev_unit: None,
            iterations: None,
            stop_status: None,
            histories: BTreeMap::new(),
            scale: nlh::ChipScale::DEFAULT,
            rounding: nlh::Rounding::default(),
        })
    }
    fn configured_profile(document: ClassProfileDocument, config: &Path) -> Result<Self> {
        let raw = std::fs::read_to_string(config)?;
        let prepared = crate::prepare::prepare_saved(&raw, config)?;
        let lowered = &prepared.lowered;
        let game = crate::HoldemGame::new(&lowered.game, &lowered.utility, &lowered.rake)?;
        let tree = Tree::build_with(&game, FlopValues::JOINT)?;
        ensure!(
            document.nodes.len() == tree.nodes.iter().filter(|n| n.actor.is_some()).count(),
            "profile decision node count does not match config tree"
        );
        let profile = Profile::from_json(&tree, &document)?;
        // Also retain the standalone loader's strict probability-row validation.
        Self::profile(document)?;
        let setup = &prepared.document.spot.table.setup;
        let scale = setup.scale();
        let bb_chips = setup.nominal_big_blind.raw() as f64;
        let mut states = vec![game.root_state()];
        let mut nodes = Vec::with_capacity(tree.nodes.len());
        for (i, node) in tree.nodes.iter().enumerate() {
            let state = if let Some((parent, action)) = node.parent {
                let actions = game.legal_actions(&states[parent]);
                game.next_state_with(&states[parent], &actions, action)
            } else {
                game.root_state()
            };
            if i == 0 {
                states[0] = state.clone();
            } else {
                states.push(state.clone());
            }
            nodes.push(Node {
                actor: node.actor,
                actions: node
                    .labels
                    .iter()
                    .map(|label| display_label(label, scale))
                    .collect(),
                stored_actions: node.labels.clone(),
                children: node.children.iter().copied().map(Some).collect(),
                parent: node.parent,
                probabilities: (0..169)
                    .map(|c| node.actor.map(|_| profile.row(&tree, i, c).to_vec()))
                    .collect(),
                action_ev: BTreeMap::new(),
                pot_bb: Some(state.pot_size().0 as f64 / bb_chips),
                stacks_bb: Some(
                    state
                        .seats
                        .iter()
                        .map(|s| s.remaining.0 as f64 / bb_chips)
                        .collect(),
                ),
            });
        }
        Ok(Self {
            kind: "p2-class-profile v1 (experimental; config starting ranges)",
            nodes,
            root: 0,
            positions: prepared
                .document
                .spot
                .table
                .positions
                .iter()
                .cloned()
                .collect(),
            prior_combos: crate::views::prior_classes(&prepared).collect(),
            trunk_evaluation: None,
            ev_unit: None,
            iterations: None,
            stop_status: None,
            histories: BTreeMap::new(),
            scale,
            rounding: prepared.document.spot.table.setup.chip_rounding,
        })
    }
    fn mwsol(file: File) -> Result<Self> {
        let mut reader = crate::mwsol::MwSolReader::from_file(file)?;
        let prepared = crate::views::prepare_solution(reader.metadata())?;
        let blocks = reader.read_all_strategies()?;
        let metadata = reader.into_metadata();
        let positions = prepared
            .document
            .spot
            .table
            .positions
            .iter()
            .cloned()
            .collect();
        let ev_unit = Some(crate::prepare::utility_unit(&prepared));
        let prior_combos = crate::views::prior_classes(&prepared).collect();
        let mut ids = BTreeMap::new();
        let mut histories = BTreeMap::new();
        let mut nodes = Vec::new();
        let bb_chips = metadata.bb_chips as f64;
        for state in &metadata.public_states {
            ids.insert(state.history, nodes.len());
            histories.insert(
                state.history.iter().map(|b| format!("{b:02x}")).collect(),
                nodes.len(),
            );
            nodes.push(Node {
                actor: state.actor.map(usize::from),
                actions: state
                    .legal_actions
                    .iter()
                    .map(|a| crate::views::display_action(a, metadata.bb_chips))
                    .collect(),
                stored_actions: state.legal_actions.iter().map(|a| a.label()).collect(),
                children: vec![None; state.legal_actions.len()],
                pot_bb: Some(state.pot_chips as f64 / bb_chips),
                stacks_bb: Some(
                    state
                        .remaining_stacks_chips
                        .iter()
                        .map(|s| *s as f64 / bb_chips)
                        .collect(),
                ),
                ..Node::leaf()
            });
        }
        let root = *ids.get(&[0; 16]).context("artifact has no preflop root")?;
        for edge in &metadata.histories {
            if let Some(&parent) = ids.get(&edge.parent) {
                let action = edge.action_index as usize;
                ensure!(
                    action < nodes[parent].actions.len(),
                    "inconsistent artifact action"
                );
                let child = match ids.get(&edge.key) {
                    Some(&child) => child,
                    None => {
                        let child = nodes.len();
                        nodes.push(Node::leaf());
                        child
                    }
                };
                nodes[parent].children[action] = Some(child);
                nodes[child].parent = Some((parent, action));
            }
        }
        for block in blocks.into_iter().filter(|b| b.key.street == 0) {
            if let Some(&node) = ids.get(&block.key.history) {
                let class = block.key.bucket_path[0] as usize;
                ensure!(
                    class < 169 && nodes[node].actor == Some(usize::from(block.key.actor)),
                    "inconsistent artifact strategy"
                );
                let row = nodes[node]
                    .stored_actions
                    .iter()
                    .map(|a| {
                        block
                            .actions
                            .iter()
                            .position(|b| b == a)
                            .map_or(0.0, |i| f64::from(block.probabilities[i]))
                    })
                    .collect();
                nodes[node].probabilities[class] = Some(row);
                if !block.action_ev.is_empty() {
                    nodes[node].action_ev.insert(class, block.action_ev);
                }
            }
        }
        Ok(Self {
            kind: "Preflop .mwsol (preflop average)",
            nodes,
            root,
            positions,
            prior_combos,
            iterations: Some(metadata.trunk.iterations),
            stop_status: Some(metadata.stop_status),
            trunk_evaluation: metadata.trunk.evaluation,
            ev_unit,
            histories,
            scale: nlh::ChipScale::new(metadata.bb_chips).context("invalid bb_chips")?,
            rounding: prepared.document.spot.table.setup.chip_rounding,
        })
    }
    /// An action by display label (amounts in display notation, BB, `Nbb` or `Nc`) or index.
    pub fn action(&self, node: usize, selector: &str) -> Result<usize> {
        let actions: Vec<_> = self.nodes[node]
            .actions
            .iter()
            .map(String::as_str)
            .collect();
        nlh::resolve_scaled_action(&actions, selector, self.scale, self.rounding)
            .map_err(|error| anyhow!("{error}; use show to list actions"))
    }
    pub fn child(&self, node: usize, action: usize) -> Result<usize> {
        self.nodes[node].children[action].context("child is not saved in this artifact")
    }
    /// A node by the selectors `inspect --node` accepts: `root`, a history (`r2.5c`), a `/`
    /// path of action labels or indices, or (`.mwsol`) the 32-hex history key.
    pub fn select(&self, selector: &str) -> Result<usize> {
        if selector.is_empty() || selector == "root" {
            return Ok(self.root);
        }
        if let Some(&node) = self.histories.get(&selector.to_ascii_lowercase()) {
            return Ok(node);
        }
        crate::views::walk_selector(
            selector,
            self.scale,
            self.rounding,
            self.root,
            |node| Some(self.nodes[node].actions.clone()),
            |node, action| self.nodes[node].children.get(action).copied().flatten(),
        )
        .ok_or_else(|| anyhow!("invalid node selector {selector:?}"))
    }
    pub fn path(&self, mut node: usize) -> Vec<(usize, usize)> {
        let mut path = Vec::new();
        while let Some((parent, action)) = self.nodes[node].parent {
            path.push((parent, action));
            node = parent;
        }
        path.reverse();
        path
    }
    /// The node's history in the action-token grammar (`r2.5c`), or `root`.
    pub fn selector(&self, node: usize) -> String {
        let path: String = self
            .path(node)
            .iter()
            .map(|&(parent, action)| nlh::history_token(&self.nodes[parent].actions[action]))
            .collect();
        if path.is_empty() { "root".into() } else { path }
    }
    /// Seat's prior combo mass times only its own action probabilities; unknown stays unknown.
    pub fn range(&self, node: usize, seat: usize) -> Result<Vec<Option<f64>>> {
        let prior = self
            .prior_combos
            .get(seat)
            .context("seat outside saved table")?;
        let mut range: Vec<_> = prior.iter().copied().map(Some).collect();
        for (parent, action) in self.path(node) {
            if self.nodes[parent].actor != Some(seat) {
                continue;
            }
            crate::views::condition_classes(&mut range, |class| {
                self.nodes[parent].probabilities[class]
                    .as_ref()
                    .map(|row| row[action])
            });
        }
        Ok(range)
    }
    /// Frequencies conditional on known actor strategy and reach; coverage is explicit.
    pub fn frequencies(&self, node: usize) -> Result<(Vec<f64>, f64)> {
        let n = &self.nodes[node];
        let Some(actor) = n.actor else {
            return Ok((Vec::new(), 0.0));
        };
        let range = self.range(node, actor)?;
        let mut frequencies = vec![0.0; n.actions.len()];
        let mut covered = 0.0;
        for (weight, row) in range.iter().zip(&n.probabilities) {
            if let (Some(w), Some(row)) = (weight, row) {
                covered += w;
                for (f, p) in frequencies.iter_mut().zip(row) {
                    *f += w * p;
                }
            }
        }
        if covered > 0.0 {
            for f in &mut frequencies {
                *f /= covered;
            }
        }
        Ok((frequencies, covered))
    }
}
