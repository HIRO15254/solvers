//! The L1 card abstraction (docs/plans/p2-method-redesign.jp.md §3.4): range-relative
//! buckets split by flop group, the combo's own hand and the runout card, with the
//! recommended values and every part replaceable by hand.
use super::BucketSource;
use super::cards::HandFeatures;
use super::own::{FlopFeatures, OWN_FLOP_GROUPS, own_flop_groups};
#[cfg(any(test, feature = "research"))]
use super::refine::Runout;
use super::refine::{FlopClusters, HandSplit, Relative, RelativeReach, bucket_product};
use crate::input::invalid;
use crate::trunk::l0::{ClassProfileDocument, Model, Profile, Tree};
use anyhow::{Context, Result, ensure};
use nlh::{Card, NUM_COMBOS, Street};
use std::path::PathBuf;

/// The bundled flop groups: weighted k-medoids (K = 49) of the 1755
/// isomorphic flops by the mean 128-bucket EHS2 strength of the 169 hand
/// classes, stratified by suits and pairing
/// (experiments/p2-method-2026-10/gtow-fixed/subsets/k49-groups.txt).
pub const RECOMMENDED_FLOP_GROUPS: &str = include_str!("flop_groups_k49.txt");

impl FlopClusters {
    /// The bundled groups ([`RECOMMENDED_FLOP_GROUPS`]) on every street.
    pub fn recommended() -> Self {
        Self::parse(RECOMMENDED_FLOP_GROUPS).expect("bundled flop groups are valid")
    }

    /// `none`, `recommended` or a file of [`FlopClusters::parse`], the last
    /// two optionally followed by `:flop` to split only the flop.
    pub fn from_spec(spec: &str) -> anyhow::Result<Option<Self>> {
        if spec == "none" {
            return Ok(None);
        }
        let (name, flop_only) = match spec.strip_suffix(":flop") {
            Some(name) => (name, true),
            None => (spec, false),
        };
        let mut groups = if name == "recommended" {
            Self::recommended()
        } else {
            let text = std::fs::read_to_string(name)
                .with_context(|| format!("reading flop groups {name}"))?;
            Self::parse(&text).map_err(|e| invalid("solver.leaves.flop_groups", e.to_string()))?
        };
        groups.flop_only = flop_only;
        Ok(Some(groups))
    }
}

/// An L1 card abstraction: which combos share a Postflop strategy.
pub struct CardSpec {
    /// Percentile buckets of the actor's reach on the flop, turn and river.
    pub buckets: [usize; 3],
    /// Absolute strength levels crossed with each percentile bucket.
    pub levels: usize,
    /// Uniform prior mass in combos mixed into the reach percentiles.
    pub prior: f64,
    pub reach: RelativeReach,
    /// Flop groups splitting the buckets (none: one strategy for all flops).
    pub flops: Option<FlopClusters>,
    /// Own flop groups at every L1 leaf (P2D12): this many groups from the
    /// leaf's two ranges ([`own_flop_groups`]) replace `flops` there. The
    /// ranges come from a class profile, such as that of a solve with
    /// `flops` alone; leaves no seat reaches keep `flops`.
    pub leaf_flops: Option<usize>,
    pub hand: HandSplit,
    #[cfg(any(test, feature = "research"))]
    pub runout: Runout,
    /// Streets (flop, turn, river) whose strength levels are equal ranges of
    /// the showdown equity against the opponent's reach at the node.
    pub opponent_levels: [bool; 3],
    /// The cards of low-SPR L1 leaves ([`LeafCardSpec::low_spr_levels`]).
    pub low_spr_levels: Option<LowSprLevels>,
}

impl CardSpec {
    /// The recommended abstraction: 16 percentile buckets × 4 strength
    /// levels by the showdown equity against the opponent's reach on every
    /// street, 2 levels at L1 leaves whose flop SPR is at most 2.5 (P2D14),
    /// a 10-combo prior, 49 flop groups on every street (each L1 leaf's own
    /// from its ranges, the bundled ones where they are not known), and
    /// flush/open-ended straight draws and pocket pairs split on the flop
    /// and turn. Flop and turn nodes bucket the combos live on the cards
    /// dealt so far (P2D15), which is not a part to replace.
    pub fn recommended() -> Self {
        Self {
            buckets: [16; 3],
            levels: 4,
            prior: 10.0,
            reach: RelativeReach::Current,
            flops: Some(FlopClusters::recommended()),
            leaf_flops: Some(OWN_FLOP_GROUPS),
            hand: HandSplit::new(true, true),
            #[cfg(any(test, feature = "research"))]
            runout: Runout::default(),
            opponent_levels: [true; 3],
            low_spr_levels: Some(LowSprLevels {
                max_spr: 2.5,
                buckets: None,
                levels: 2,
            }),
        }
    }

    /// The bucket source over `strength`, a 128-bucket EHS2 table.
    pub fn source<'a>(&'a self, strength: &'a dyn BucketSource) -> Relative<'a> {
        Relative {
            strength,
            counts: self.buckets,
            levels: self.levels,
            prior: self.prior,
            reach: self.reach,
            flops: self.flops.as_ref(),
            hand: self.hand,
            #[cfg(any(test, feature = "research"))]
            runout: self.runout,
            opponent_levels: self.opponent_levels,
        }
    }
}

/// The tree node of the L1 leaf at the end of `line`, `/`-separated action
/// labels from the root.
#[cfg(any(test, feature = "research"))]
pub fn leaf_of_line(tree: &Tree, line: &str) -> Result<usize> {
    let mut z = 0;
    for label in line.split('/').filter(|l| !l.is_empty()) {
        let n = &tree.nodes[z];
        let a = n
            .labels
            .iter()
            .position(|l| l == label)
            .with_context(|| format!("no action {label} at node {z}: {:?}", n.labels))?;
        z = n.children[a];
    }
    ensure!(
        tree.nodes[z]
            .terminal
            .as_ref()
            .is_some_and(|t| t.joint().is_some()),
        "line {line} does not end at an L1 leaf"
    );
    Ok(z)
}

/// Flop groups by L1 leaf tree node (`None` = no groups at that leaf).
type LeafGroups = Vec<(usize, Option<FlopClusters>)>;

/// The experimental CLIs' `--l1-leaf-flop-groups`: which L1 leaves have
/// their own flop groups instead of the base mapping's.
#[derive(Clone, Debug, PartialEq)]
pub enum LeafFlopGroups {
    /// `none`: no leaf.
    None,
    /// `own[:K]:PROFILE`: every leaf that a seat reaches under the class
    /// profile PROFILE, with K groups from its ranges ([`own_flop_groups`],
    /// default [`OWN_FLOP_GROUPS`]).
    Own { groups: usize, profile: PathBuf },
}

impl LeafFlopGroups {
    #[cfg(any(test, feature = "research"))]
    pub fn parse(value: &str) -> Result<Self> {
        if value == "none" {
            return Ok(Self::None);
        }
        let Some(rest) = value.strip_prefix("own:") else {
            anyhow::bail!("leaf flop groups are none or own[:K]:PROFILE");
        };
        // Only digits make a count, so `own:C:/x.json` is a profile path.
        let (groups, profile) = match rest.split_once(':') {
            Some((k, path)) if !k.is_empty() && k.bytes().all(|b| b.is_ascii_digit()) => {
                (k.parse()?, path)
            }
            _ => (OWN_FLOP_GROUPS, rest),
        };
        ensure!(
            !profile.is_empty(),
            "own leaf flop groups are own[:K]:PROFILE"
        );
        Ok(Self::Own {
            groups,
            profile: profile.into(),
        })
    }
    /// The leaves' flop groups by tree node for [`LeafCardSpec::flops`],
    /// `None` for `none`. Own groups read the profile and compare flops by
    /// `strength`, the relative buckets' 128-bucket EHS2 table.
    pub fn resolve(
        &self,
        tree: &Tree,
        model: &Model<'_>,
        strength: &dyn BucketSource,
    ) -> Result<Option<LeafGroups>> {
        match self {
            Self::None => Ok(None),
            Self::Own { groups, profile } => {
                let bytes = std::fs::read(profile)
                    .with_context(|| format!("reading {}", profile.display()))?;
                Self::own_from_profile(tree, model, strength, *groups, &bytes).map(Some)
            }
        }
    }

    pub(crate) fn own_from_profile(
        tree: &Tree,
        model: &Model<'_>,
        strength: &dyn BucketSource,
        groups: usize,
        bytes: &[u8],
    ) -> Result<LeafGroups> {
        let profile = {
            let document: ClassProfileDocument = serde_json::from_slice(bytes)?;
            Profile::from_json(tree, &document)?
        };
        let features = FlopFeatures::new(strength);
        Ok(own_flop_groups(tree, model, &profile, &features, groups)?
            .into_iter()
            .map(|(z, g)| (z, Some(g)))
            .collect())
    }
}

/// Which leaves of a [`LeafCards`] mapping change.
pub struct LeafCardSpec<'a> {
    /// Flop groups by leaf tree node (`None` = no groups) instead of the base's.
    pub flops: Vec<(usize, Option<&'a FlopClusters>)>,
    /// Leaves whose flop SPR is at most `max_spr` have these percentile
    /// buckets and strength levels instead of the base's.
    pub low_spr_levels: Option<LowSprLevels>,
}

/// `MAX_SPR:[BUCKETSx]LEVELS` ([`parse_low_spr_levels`]): L1 leaves whose
/// flop SPR is at most `max_spr` have `buckets` percentile buckets (the
/// base's when `None`) and `levels` strength levels. `levels` divides the
/// base's levels, which come from the opponent's range on every street.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct LowSprLevels {
    pub max_spr: f64,
    pub buckets: Option<usize>,
    pub levels: usize,
}

/// `MAX_SPR:[BUCKETSx]LEVELS` of [`LeafCardSpec::low_spr_levels`], or `none`.
pub fn parse_low_spr_levels(value: &str) -> Result<Option<LowSprLevels>> {
    if value == "none" {
        return Ok(None);
    }
    let (max_spr, cards) = value
        .split_once(':')
        .context("expected MAX_SPR:[BUCKETSx]LEVELS or none")?;
    let max_spr: f64 = max_spr.parse().context("MAX_SPR")?;
    let (buckets, levels) = match cards.split_once('x') {
        Some((buckets, levels)) => (Some(buckets.parse().context("BUCKETS")?), levels),
        None => (None, cards),
    };
    let levels: usize = levels.parse().context("LEVELS")?;
    ensure!(
        max_spr.is_finite() && max_spr >= 0.0,
        "MAX_SPR must be finite and nonnegative"
    );
    ensure!(
        levels > 0 && buckets != Some(0),
        "BUCKETS and LEVELS must be positive"
    );
    ensure!(
        bucket_product(&[buckets.unwrap_or(1), levels]).is_some(),
        "BUCKETS times LEVELS must fit in u32"
    );
    Ok(Some(LowSprLevels {
        max_spr,
        buckets,
        levels,
    }))
}

/// Product splits are largest on the flop. Include the second pass even
/// when the base mapping has no flop groups. No tree or table is needed.
pub(crate) fn validate_product_dimensions(
    leaves: &crate::input::Leaves,
    low: Option<LowSprLevels>,
) -> Result<(), spot::SpotError> {
    let groups = if leaves.flop_groups == "none" && leaves.leaf_groups == "none" {
        1
    } else {
        OWN_FLOP_GROUPS
    };
    let hand = HandSplit::parse(&leaves.hand).map_err(|e| {
        spot::SpotError::new(spot::Code::NLH003, "solver.leaves.hand", e.to_string())
    })?;
    let check = |buckets, levels, key| {
        bucket_product(&[buckets, levels, groups, hand.classes(Street::Flop)])
            .map(|_| ())
            .ok_or_else(|| {
                spot::SpotError::new(
                    spot::Code::NLH003,
                    key,
                    "bucket count including levels, flop groups and hand splits must fit in u32",
                )
            })
    };
    let buckets = usize::from(leaves.buckets);
    check(buckets, usize::from(leaves.levels), "solver.leaves.buckets")?;
    if let Some(low) = low {
        check(
            low.buckets.unwrap_or(buckets),
            low.levels,
            "solver.leaves.low_spr_levels",
        )?;
    }
    Ok(())
}

pub(super) fn validate_counts(source: &dyn BucketSource) -> Result<()> {
    for street in [Street::Flop, Street::Turn, Street::River] {
        ensure!(
            (1..=u32::MAX as usize).contains(&source.count(street)),
            invalid(
                "solver.leaves.buckets",
                format!("{street:?} bucket count must be positive and fit in u32")
            )
        );
    }
    Ok(())
}

/// Per-leaf card mapping with different flop groups, percentile buckets or
/// strength levels. Variants share the boards' strength order and hand classes.
pub struct LeafCards<'a> {
    base: Relative<'a>,
    variants: Vec<Relative<'a>>,
    /// Variant per tree node: 0 off the leaves and at leaves with the base's.
    by_node: Vec<usize>,
    identity: [u8; 32],
}

fn same(a: &Relative<'_>, b: &Relative<'_>) -> bool {
    a.levels == b.levels
        && a.counts == b.counts
        && match (a.flops, b.flops) {
            (None, None) => true,
            (Some(x), Some(y)) => std::ptr::eq(x, y),
            _ => false,
        }
}

impl<'a> LeafCards<'a> {
    pub fn new(tree: &Tree, base: Relative<'a>, spec: &LeafCardSpec<'a>) -> Result<Self> {
        validate_counts(&base)?;
        if let Some(rule) = spec.low_spr_levels {
            ensure!(
                rule.levels > 0 && base.levels.is_multiple_of(rule.levels),
                invalid(
                    "solver.leaves.low_spr_levels",
                    format!(
                        "the low-SPR levels must divide the base mapping's {} levels",
                        base.levels
                    )
                )
            );
            ensure!(
                base.opponent_levels == [true; 3],
                invalid(
                    "solver.leaves.opponent_levels",
                    "per-leaf levels need opponent levels on the flop, turn and river"
                )
            );
        }
        let mut flops = std::collections::HashMap::new();
        for &(z, groups) in &spec.flops {
            ensure!(
                tree.nodes
                    .get(z)
                    .and_then(|n| n.terminal.as_ref())
                    .is_some_and(|t| t.joint().is_some()),
                "node {z} is not an L1 leaf"
            );
            ensure!(
                flops.insert(z, groups).is_none(),
                "leaf {z} has flop groups twice"
            );
        }
        let mut variants: Vec<Relative<'a>> = Vec::new();
        let mut by_node = vec![0; tree.nodes.len()];
        let mut hash = blake3::Hasher::new();
        hash.update(b"leaf-cards");
        hash.update(&base.state_identity());
        for (z, n) in tree.nodes.iter().enumerate() {
            let Some(subtree) = n.terminal.as_ref().and_then(|t| t.joint()) else {
                continue;
            };
            let mut mapping = Relative {
                flops: flops.get(&z).copied().unwrap_or(base.flops),
                ..base
            };
            if let Some(rule) = spec.low_spr_levels
                && subtree.flop_spr <= rule.max_spr
            {
                mapping.levels = rule.levels;
                if let Some(buckets) = rule.buckets {
                    mapping.counts = [buckets; 3];
                }
            }
            if same(&mapping, &base) {
                continue;
            }
            let v = match variants.iter().position(|m| same(m, &mapping)) {
                Some(i) => i + 1,
                None => {
                    validate_counts(&mapping).with_context(|| format!("leaf {z}"))?;
                    hash.update(&mapping.state_identity());
                    variants.push(mapping);
                    variants.len()
                }
            };
            by_node[z] = v;
            hash.update(&(z as u64).to_le_bytes());
            hash.update(&(v as u64).to_le_bytes());
        }
        Ok(Self {
            base,
            variants,
            by_node,
            identity: *hash.finalize().as_bytes(),
        })
    }

    /// Counts leaves with their own flop groups or different strength levels or buckets.
    pub fn changed_leaves(&self) -> (usize, usize) {
        let mut counts = (0, 0);
        for &v in self.by_node.iter().filter(|&&v| v > 0) {
            let m = &self.variants[v - 1];
            let flops = Relative {
                levels: self.base.levels,
                counts: self.base.counts,
                ..*m
            };
            counts.0 += usize::from(!same(&flops, &self.base));
            counts.1 += usize::from(m.levels != self.base.levels || m.counts != self.base.counts);
        }
        counts
    }
}

impl BucketSource for LeafCards<'_> {
    fn state_identity(&self) -> [u8; 32] {
        self.identity
    }
    fn leaf_variant(&self, terminal: usize) -> usize {
        self.by_node[terminal]
    }
    fn variants(&self) -> &[Relative<'_>] {
        &self.variants
    }
    fn count(&self, street: Street) -> usize {
        self.base.count(street)
    }
    fn row(&self, board: &[Card]) -> [u32; NUM_COMBOS] {
        self.base.row(board)
    }
    fn relative(&self) -> bool {
        true
    }
    fn relative_prior(&self) -> f64 {
        self.base.relative_prior()
    }
    fn relative_reach(&self) -> RelativeReach {
        self.base.relative_reach()
    }
    fn levels(&self) -> usize {
        self.base.levels()
    }
    fn opponent_levels(&self, street: Street) -> bool {
        self.base.opponent_levels(street)
    }
    fn classes(&self, street: Street) -> usize {
        self.base.classes(street)
    }
    fn class(&self, board: &[Card], strength: u32) -> u32 {
        self.base.class(board, strength)
    }
    fn hand_classes(&self, street: Street) -> usize {
        self.base.hand_classes(street)
    }
    fn hand_class(&self, street: Street, features: &HandFeatures) -> u32 {
        self.base.hand_class(street, features)
    }
    #[cfg(any(test, feature = "research"))]
    fn hand_potential(&self, street: Street) -> bool {
        self.base.hand_potential(street)
    }
    #[cfg(any(test, feature = "research"))]
    fn hand_category(&self) -> bool {
        self.base.hand_category()
    }
    #[cfg(any(test, feature = "research"))]
    fn flop_draw_classes(&self, street: Street) -> usize {
        self.base.flop_draw_classes(street)
    }
    #[cfg(any(test, feature = "research"))]
    fn flop_draw_class(&self, flop: &[Card], hole: [Card; 2]) -> u32 {
        self.base.flop_draw_class(flop, hole)
    }
}
