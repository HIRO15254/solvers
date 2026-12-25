//! Range-relative buckets and their board and hand classifications.
use super::BucketSource;
use super::cards::HandFeatures;
#[cfg(any(test, feature = "research"))]
use super::cards::{DRAW_CATEGORIES, MADE_CATEGORIES};
use nlh::{Card, NUM_COMBOS, Street};
use serde::Serialize;

/// A bucket ID is a u32, even when the host uses wider indices. Zero is
/// never a valid dimension; `BucketSource::count` uses it for overflow too.
pub(super) fn bucket_product(factors: &[usize]) -> Option<usize> {
    factors
        .iter()
        .try_fold(1u32, |n, &factor| {
            n.checked_mul(u32::try_from(factor).ok()?)
        })
        .filter(|&n| n != 0)
        .map(|n| n as usize)
}

/// Buckets by percentile within the actor's own reach at each node, ordered by
/// a (finer) strength table on the flop and turn and the showdown rank on the
/// river, crossed with `levels` equal ranges of that table's bucket and with
/// the group of the flop in `flops`.
#[derive(Clone, Copy)]
pub struct Relative<'a> {
    pub strength: &'a dyn BucketSource,
    /// Percentile buckets on the flop, turn and river.
    pub counts: [usize; 3],
    /// Absolute strength levels per percentile bucket (1 = percentile only).
    pub levels: usize,
    /// Uniform prior mass in combos (finite and nonnegative; 0 = reach only).
    pub prior: f64,
    /// Strategy reaches used for the bucket mapping during training.
    pub reach: RelativeReach,
    /// Flop groups splitting the buckets on every street.
    pub flops: Option<&'a FlopClusters>,
    /// Split by the combo's own hand on the flop and turn.
    pub hand: HandSplit,
    /// Split of the turn and river by the card just dealt (experimental tools only).
    #[cfg(any(test, feature = "research"))]
    pub runout: Runout,
    /// Per street (flop, turn, river), whether a pass replaces
    /// the `levels` part of each class with equal ranges of the combo's
    /// showdown equity on the board so far against the opponent's reach at
    /// the node (`BucketSource::opponent_levels`).
    pub opponent_levels: [bool; 3],
}

/// Parses `none` or a comma list of `flop`, `turn` and `river` into
/// [`Relative::opponent_levels`].
pub fn parse_streets(spec: &str) -> anyhow::Result<[bool; 3]> {
    let mut streets = [false; 3];
    if spec == "none" {
        return Ok(streets);
    }
    for part in spec.split(',') {
        anyhow::ensure!(part != "none", "none cannot be combined with streets");
        let s = ["flop", "turn", "river"]
            .iter()
            .position(|s| *s == part)
            .ok_or_else(|| anyhow::anyhow!("unknown street {part} (flop, turn, river)"))?;
        streets[s] = true;
    }
    Ok(streets)
}

/// Split of turn and river buckets by the kind of the card just dealt. The
/// product input has no key for it; only the experimental tools set it. Each
/// enabled kind is a class; a card takes the first enabled kind it matches in
/// the order flush, pair, straight, over, and class 0 (blank) if none.
#[cfg(any(test, feature = "research"))]
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
pub struct Runout {
    /// Bit `k` enables kind `k` of [`Runout::KINDS`].
    kinds: u8,
}

#[cfg(any(test, feature = "research"))]
impl Runout {
    /// `flush`: three or more of the card's suit on the board. `pair`: the
    /// card's rank was on the board. `straight`: the card makes three ranks
    /// within five consecutive ranks (ace also low) possible for the first
    /// time. `over`: the card is above every earlier board card.
    pub const KINDS: [&'static str; 4] = ["flush", "pair", "straight", "over"];

    /// Parses `none` or a comma list of [`Runout::KINDS`].
    pub fn parse(spec: &str) -> anyhow::Result<Self> {
        let mut kinds = 0;
        for part in spec.split(',').filter(|p| *p != "none") {
            let k = Self::KINDS.iter().position(|k| *k == part).ok_or_else(|| {
                anyhow::anyhow!("unknown runout kind {part} (flush, pair, straight, over)")
            })?;
            kinds |= 1 << k;
        }
        Ok(Self { kinds })
    }

    fn classes(self, street: Street) -> usize {
        if street == Street::Flop {
            1
        } else {
            1 + self.kinds.count_ones() as usize
        }
    }

    /// The class of the last card of a turn or river board (0 on the flop).
    fn class_of(self, board: &[Card]) -> usize {
        if board.len() == 3 || self.kinds == 0 {
            return 0;
        }
        let (card, before) = board.split_last().unwrap();
        let suited = board.iter().filter(|c| c.suit() == card.suit()).count();
        let ranks = |cards: &[Card]| cards.iter().fold(0_u16, |m, c| m | 1 << c.rank());
        let connected = |mask: u16| {
            // Ranks 0..13 are 2..A; bit 0 of the shifted mask is the low ace.
            let mask = (mask << 1) | (mask >> 12 & 1);
            (0..10).any(|low| (mask >> low & 0x1f).count_ones() >= 3)
        };
        let matched = [
            suited >= 3,
            before.iter().any(|c| c.rank() == card.rank()),
            connected(ranks(board)) && !connected(ranks(before)),
            before.iter().all(|c| c.rank() < card.rank()),
        ];
        let mut class = 0;
        for (k, &m) in matched.iter().enumerate() {
            if self.kinds >> k & 1 == 1 {
                class += 1;
                if m {
                    return class;
                }
            }
        }
        0
    }
}

/// Split of relative buckets by what makes a combo strong: its
/// made hand now, its draws or its potential on the flop and turn, or its
/// made-hand and draw categories (`cards::category`) on every street. The
/// product input reaches `draws` and `pairs`; only the experimental tools set
/// the other parts.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[cfg_attr(any(test, feature = "research"), derive(Serialize))]
pub struct HandSplit {
    /// Equal ranges of the made-hand percentile among the live combos
    /// (1 = no split).
    #[cfg(any(test, feature = "research"))]
    pub made: usize,
    /// Split by flush draw and open-ended straight draw (`cards::draws`).
    pub draws: bool,
    /// Equal ranges of the potential percentile (`BucketSource::hand_potential`:
    /// the variance of the strength bucket over the next card) among the live
    /// combos (1 = no split). Hashed separately so that the identities of
    /// earlier splits stay unchanged.
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub potential: usize,
    /// 0 = no category split; N = split by the made-hand and draw category
    /// (`cards::category`), each category into N equal ranges of the strength
    /// percentile among its live combos. Excludes the other splits. Hashed
    /// separately like `potential`.
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub category: usize,
    /// Keep whether the hand had a flush draw or OESD on the original flop,
    /// as a binary split on the turn and river.
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub flop_draws: bool,
    /// Add a pocket-pair / non-pair split on the flop and turn.
    #[cfg_attr(any(test, feature = "research"), serde(skip))]
    pub pairs: bool,
    /// With `draws`, split the flop's no-flush-draw combos by a backdoor flush
    /// draw (`cards::weak_draws`): three flush levels on the flop.
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub backdoor: bool,
    /// With `draws`, split the flop's no-OESD combos by a gutshot
    /// (`cards::weak_draws`): three straight levels on the flop.
    #[cfg(any(test, feature = "research"))]
    #[serde(skip)]
    pub gutshot: bool,
}

impl Default for HandSplit {
    fn default() -> Self {
        Self::new(false, false)
    }
}

impl HandSplit {
    pub(super) fn new(draws: bool, pairs: bool) -> Self {
        Self {
            draws,
            pairs,
            #[cfg(any(test, feature = "research"))]
            made: 1,
            #[cfg(any(test, feature = "research"))]
            potential: 1,
            #[cfg(any(test, feature = "research"))]
            category: 0,
            #[cfg(any(test, feature = "research"))]
            flop_draws: false,
            #[cfg(any(test, feature = "research"))]
            backdoor: false,
            #[cfg(any(test, feature = "research"))]
            gutshot: false,
        }
    }

    /// Parses `none` or a comma list of `draws` and `pairs`. Research builds
    /// also accept `made:N`, `potential:N`, `flop-draws`, `backdoor` and
    /// `gutshot` (the last two with `draws`), or `category` / `category:N` alone.
    pub fn parse(spec: &str) -> anyhow::Result<Self> {
        let mut split = Self::default();
        for part in spec.split(',').filter(|p| *p != "none") {
            match part {
                "draws" => split.draws = true,
                "pairs" => split.pairs = true,
                #[cfg(any(test, feature = "research"))]
                "flop-draws" => split.flop_draws = true,
                #[cfg(any(test, feature = "research"))]
                "backdoor" => split.backdoor = true,
                #[cfg(any(test, feature = "research"))]
                "gutshot" => split.gutshot = true,
                #[cfg(any(test, feature = "research"))]
                "category" => split.category = 1,
                #[cfg(any(test, feature = "research"))]
                _ => {
                    if let Some(n) = part.strip_prefix("made:") {
                        split.made = n.parse()?;
                        anyhow::ensure!(split.made >= 1, "made levels must be at least 1");
                    } else if let Some(n) = part.strip_prefix("potential:") {
                        split.potential = n.parse()?;
                        anyhow::ensure!(
                            split.potential >= 1,
                            "potential levels must be at least 1"
                        );
                    } else if let Some(n) = part.strip_prefix("category:") {
                        split.category = n.parse()?;
                        anyhow::ensure!(split.category >= 1, "category levels must be at least 1");
                    } else {
                        anyhow::bail!(
                            "unknown hand split {part} (made:N, draws, potential:N, flop-draws, pairs, backdoor, gutshot, category[:N])"
                        );
                    }
                }
                #[cfg(not(any(test, feature = "research")))]
                _ => anyhow::bail!("unknown hand split {part} (draws, pairs)"),
            }
        }
        #[cfg(any(test, feature = "research"))]
        {
            anyhow::ensure!(
                split.category == 0
                    || (split.made == 1
                        && !split.draws
                        && split.potential == 1
                        && !split.flop_draws
                        && !split.pairs),
                "category excludes the made, draws, potential, flop-draws and pairs splits"
            );
            anyhow::ensure!(
                split.draws || !(split.backdoor || split.gutshot),
                "backdoor and gutshot require draws"
            );
        }
        Ok(split)
    }

    /// Extra flush/straight levels only when weak draws split the flop.
    #[cfg(any(test, feature = "research"))]
    fn weak_draw_levels(self, street: Street) -> Option<(usize, usize)> {
        (self.draws && street == Street::Flop && (self.backdoor || self.gutshot)).then_some((
            2 + usize::from(self.backdoor),
            2 + usize::from(self.gutshot),
        ))
    }

    fn draw_classes(self, _street: Street) -> usize {
        #[cfg(any(test, feature = "research"))]
        if let Some((flush, straight)) = self.weak_draw_levels(_street) {
            return flush * straight;
        }
        if self.draws { 4 } else { 1 }
    }

    fn pair_classes(self) -> usize {
        if self.pairs { 2 } else { 1 }
    }

    pub(super) fn classes(self, street: Street) -> usize {
        #[cfg(any(test, feature = "research"))]
        if self.category > 0 {
            let draws = if street == Street::River {
                1
            } else {
                DRAW_CATEGORIES
            };
            return bucket_product(&[MADE_CATEGORIES, draws, self.category]).unwrap_or(0);
        }
        if street == Street::River {
            return 1;
        }

        bucket_product(&[
            #[cfg(any(test, feature = "research"))]
            self.made,
            self.draw_classes(street),
            #[cfg(any(test, feature = "research"))]
            self.potential,
            self.pair_classes(),
        ])
        .unwrap_or(0)
    }
}

/// Groups of flops: a strategy is shared only by the flops of one
/// group (on the flop and on every later street of those flops).
/// Suit-isomorphic flops always share a group.
pub struct FlopClusters {
    /// Group by raw flop `(a * 52 + b) * 52 + c` of ascending card indices.
    groups: Vec<u16>,
    count: usize,
    identity: [u8; 32],
    /// Split only the flop; the turn and river share across groups.
    pub flop_only: bool,
}

impl FlopClusters {
    /// Parses `card card card group` lines (`Ks 7h 2d 3`) naming every one of
    /// the 1755 suit-isomorphism classes of flops once; groups are 0..count
    /// and each is used.
    pub fn parse(text: &str) -> anyhow::Result<Self> {
        let mut by_class = std::collections::BTreeMap::new();
        for line in text.lines().map(str::trim).filter(|l| !l.is_empty()) {
            let parts: Vec<&str> = line.split_whitespace().collect();
            anyhow::ensure!(
                parts.len() == 4,
                "flop group line {line} is not `card card card group`"
            );
            let cards: Vec<Card> = parts[..3]
                .iter()
                .map(|c| c.parse().map_err(|e| anyhow::anyhow!("card {c}: {e:?}")))
                .collect::<anyhow::Result<_>>()?;
            let flop: [Card; 3] = cards.try_into().unwrap();
            anyhow::ensure!(
                flop[0] != flop[1] && flop[0] != flop[2] && flop[1] != flop[2],
                "flop {line} repeats a card"
            );
            let group: u16 = parts[3].parse()?;
            anyhow::ensure!(
                by_class.insert(canonical_flop(flop), group).is_none(),
                "flop {line} repeats an isomorphic flop"
            );
        }
        Self::from_classes(&by_class)
    }

    /// Groups by suit-isomorphism class of flop, naming every one of the 1755
    /// classes; groups are 0..count and each is used.
    pub(super) fn from_classes(
        by_class: &std::collections::BTreeMap<FlopClass, u16>,
    ) -> anyhow::Result<Self> {
        anyhow::ensure!(by_class.len() == 1755, "{} of 1755 flops", by_class.len());
        let count = usize::from(*by_class.values().max().unwrap()) + 1;
        let mut used = vec![false; count];
        for &g in by_class.values() {
            used[usize::from(g)] = true;
        }
        anyhow::ensure!(used.iter().all(|&u| u), "flop groups are not 0..{count}");
        let mut groups = vec![u16::MAX; 52 * 52 * 52];
        for a in 0..52_u8 {
            for b in a + 1..52 {
                for c in b + 1..52 {
                    let flop = [a, b, c].map(Card::from_index);
                    groups[(usize::from(a) * 52 + usize::from(b)) * 52 + usize::from(c)] =
                        by_class[&canonical_flop(flop)];
                }
            }
        }
        let mut hash = blake3::Hasher::new();
        for g in by_class.values() {
            hash.update(&g.to_le_bytes());
        }
        Ok(Self {
            groups,
            count,
            identity: *hash.finalize().as_bytes(),
            flop_only: false,
        })
    }

    pub fn count(&self) -> usize {
        self.count
    }

    fn groups(&self, street: Street) -> usize {
        if self.flop_only && street != Street::Flop {
            1
        } else {
            self.count
        }
    }

    pub(super) fn group(&self, board: &[Card]) -> usize {
        if self.flop_only && board.len() > 3 {
            return 0;
        }
        let mut f = [board[0].index(), board[1].index(), board[2].index()].map(usize::from);
        f.sort_unstable();
        usize::from(self.groups[(f[0] * 52 + f[1]) * 52 + f[2]])
    }
}

/// A flop's suit-isomorphism class (`canonical_flop`).
pub type FlopClass = [(u8, u8); 3];

/// The suit-isomorphism class of a flop: its (rank, suit) pairs under the
/// suit relabelling that gives the smallest descending list.
pub fn canonical_flop(flop: [Card; 3]) -> FlopClass {
    let mut best = [(u8::MAX, u8::MAX); 3];
    for a in 0..4_u8 {
        for b in 0..4 {
            for c in 0..4 {
                if a == b || a == c || b == c {
                    continue;
                }
                let p = [a, b, c, 6 - a - b - c];
                let mut key = flop.map(|x| (x.rank(), p[x.suit() as usize]));
                key.sort_unstable_by(|x, y| y.cmp(x));
                best = best.min(key);
            }
        }
    }
    best
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum RelativeReach {
    #[default]
    Current,
    Average,
}

impl BucketSource for Relative<'_> {
    fn state_identity(&self) -> [u8; 32] {
        let mut hash = blake3::Hasher::new();
        hash.update(b"relative");
        hash.update(&self.strength.state_identity());
        hash.update(&postcard::to_allocvec(&(self.counts, self.levels)).unwrap());
        // The former default texture (0u8) and recall (1u16) in postcard.
        hash.update(&[0, 1]);
        if self.prior != 0.0 {
            hash.update(b"relative-prior");
            hash.update(&self.prior.to_le_bytes());
        }
        if self.reach == RelativeReach::Average {
            hash.update(b"relative-reach-average");
        }
        if let Some(flops) = self.flops {
            hash.update(b"relative-flop-groups");
            hash.update(&flops.identity);
            if flops.flop_only {
                hash.update(b"flop-only");
            }
        }
        if self.hand != HandSplit::default() {
            hash.update(b"relative-hand");
            // Keep the original postcard sequence (made levels, draws).
            #[cfg(any(test, feature = "research"))]
            let made = self.hand.made;
            #[cfg(not(any(test, feature = "research")))]
            let made = 1usize;
            hash.update(&postcard::to_allocvec(&(made, self.hand.draws)).unwrap());
        }
        #[cfg(any(test, feature = "research"))]
        {
            if self.hand.potential != 1 {
                hash.update(b"relative-potential");
                hash.update(&(self.hand.potential as u64).to_le_bytes());
            }
            if self.hand.category != 0 {
                hash.update(b"relative-category");
                hash.update(&(self.hand.category as u64).to_le_bytes());
            }
            if self.hand.flop_draws {
                hash.update(b"relative-flop-draws");
            }
        }
        if self.hand.pairs {
            hash.update(b"relative-pairs");
        }
        #[cfg(any(test, feature = "research"))]
        {
            if self.hand.backdoor {
                hash.update(b"relative-backdoor");
            }
            if self.hand.gutshot {
                hash.update(b"relative-gutshot");
            }
            if self.runout != Runout::default() {
                hash.update(b"relative-runout");
                hash.update(&[self.runout.kinds]);
            }
        }
        if self.opponent_levels != [false; 3] {
            hash.update(b"relative-opponent-levels");
            hash.update(&self.opponent_levels.map(u8::from));
        }
        hash.update(b"relative-public-cards");
        *hash.finalize().as_bytes()
    }

    fn count(&self, street: Street) -> usize {
        bucket_product(&[self.counts[street.index() - 1], self.classes(street)]).unwrap_or(0)
    }

    fn row(&self, board: &[Card]) -> [u32; NUM_COMBOS] {
        self.strength.row(board)
    }

    fn relative(&self) -> bool {
        true
    }

    fn relative_prior(&self) -> f64 {
        self.prior
    }

    fn relative_reach(&self) -> RelativeReach {
        self.reach
    }

    fn levels(&self) -> usize {
        self.levels
    }

    fn opponent_levels(&self, street: Street) -> bool {
        self.opponent_levels[street.index() - 1]
    }

    fn classes(&self, street: Street) -> usize {
        bucket_product(&[
            self.levels,
            self.flops.map_or(1, |f| f.groups(street)),
            self.hand.classes(street),
            #[cfg(any(test, feature = "research"))]
            self.runout.classes(street),
            #[cfg(any(test, feature = "research"))]
            self.flop_draw_classes(street),
        ])
        .unwrap_or(0)
    }

    fn hand_classes(&self, street: Street) -> usize {
        self.hand.classes(street)
    }

    fn hand_class(&self, _street: Street, f: &HandFeatures) -> u32 {
        // The original encoding: bit 0 the flush draw, bit 1 the OESD.
        let class = if self.hand.draws {
            usize::from(f.draws)
        } else {
            0
        };
        #[cfg(any(test, feature = "research"))]
        let class = {
            let level = |p: f64, n: usize| ((p * n as f64) as usize).min(n - 1);
            if self.hand.category > 0 {
                return (f.category * self.hand.category + level(f.within, self.hand.category))
                    as u32;
            }
            let draws = if let Some((flush_levels, straight_levels)) =
                self.hand.weak_draw_levels(_street)
            {
                let weak = |bit: u8, levels: usize| levels == 3 && f.weak_draws & bit != 0;
                let flush = if f.draws & 1 != 0 {
                    flush_levels - 1
                } else {
                    usize::from(weak(1, flush_levels))
                };
                let straight = if f.draws & 2 != 0 {
                    straight_levels - 1
                } else {
                    usize::from(weak(2, straight_levels))
                };
                flush * straight_levels + straight
            } else {
                class
            };
            let class = level(f.made, self.hand.made) * self.hand.draw_classes(_street) + draws;
            class * self.hand.potential + level(f.potential, self.hand.potential)
        };
        (class * self.hand.pair_classes() + usize::from(self.hand.pairs && f.pocket_pair)) as u32
    }

    #[cfg(any(test, feature = "research"))]
    fn hand_potential(&self, street: Street) -> bool {
        self.hand.potential > 1 && street != Street::River
    }

    #[cfg(any(test, feature = "research"))]
    fn hand_category(&self) -> bool {
        self.hand.category > 0
    }

    #[cfg(any(test, feature = "research"))]
    fn flop_draw_classes(&self, street: Street) -> usize {
        if street == Street::Flop {
            1
        } else {
            if self.hand.flop_draws { 2 } else { 1 }
        }
    }

    #[cfg(any(test, feature = "research"))]
    fn flop_draw_class(&self, flop: &[Card], hole: [Card; 2]) -> u32 {
        u32::from(self.hand.flop_draws && super::cards::draws(flop, hole) != 0)
    }

    fn class(&self, board: &[Card], strength: u32) -> u32 {
        let street = [Street::Flop, Street::Turn, Street::River][board.len() - 3];
        let level = strength as usize * self.levels / self.strength.count(street);
        let group = self.flops.map_or(0, |f| f.group(board));
        #[cfg(any(test, feature = "research"))]
        let group = group * self.runout.classes(street) + self.runout.class_of(board);
        (group * self.levels + level) as u32
    }
}

#[cfg(test)]
mod tests {
    use super::parse_streets;

    #[test]
    fn parse_streets_allows_none_only_by_itself() {
        assert_eq!(parse_streets("none").unwrap(), [false; 3]);
        assert_eq!(parse_streets("river,flop").unwrap(), [true, false, true]);
        for mixed in ["none,flop", "river,none", "none,none"] {
            assert_eq!(
                parse_streets(mixed).unwrap_err().to_string(),
                "none cannot be combined with streets"
            );
        }
    }
}
