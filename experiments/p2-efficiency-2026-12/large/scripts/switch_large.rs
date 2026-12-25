// Study232 experiment-only dispatcher. switch_engine.py appends the reused kernels.
use std::{collections::HashSet, env, fs};

const ELIGIBLE: usize = 567;
const TOP: usize = 48;

#[derive(Clone, Copy, Debug)]
pub(super) enum Arm {
    A,
    B,
    C,
}

impl Arm {
    pub(super) fn open(phase: u8) -> Result<Option<Self>> {
        if phase != 2 {
            return Ok(None);
        }
        match env::var("SWITCH_ARM") {
            Ok(arm) => Ok(Some(match arm.as_str() {
                "A" => Self::A,
                "B" => Self::B,
                "C" => Self::C,
                _ => anyhow::bail!("SWITCH_ARM must be A, B or C"),
            })),
            Err(env::VarError::NotPresent) => Ok(None),
            Err(error) => Err(error).context("reading SWITCH_ARM"),
        }
    }

    pub(super) fn plan(self, tree: &Tree, model: &Model<'_>) -> Result<Option<Plan>> {
        let (mode, mut paths): (_, HashSet<Vec<String>>) = match self {
            Self::A => return Ok(None),
            Self::B => ("mass", HashSet::new()),
            Self::C => {
                let path = env::var_os("SWITCH_SITES").context("arm C requires SWITCH_SITES")?;
                let data = fs::read(&path).context("reading SWITCH_SITES")?;
                let paths: Vec<Vec<String>> =
                    serde_json::from_slice(&data).context("decoding SWITCH_SITES")?;
                ensure!(paths.len() == TOP, "SWITCH_SITES must contain {TOP} paths");
                let paths: HashSet<_> = paths.into_iter().collect();
                ensure!(paths.len() == TOP, "duplicate path in SWITCH_SITES");
                ("ordered", paths)
            }
        };
        let ordered = paths.len();
        let plan = Plan::build(tree, model, mode, true, &mut paths)?;
        eprintln!("SWITCH_PLAN {self:?} {} {ordered}", plan.sites.len());
        Ok(Some(plan))
    }
}

pub(super) fn evaluation_due(t: u64) -> bool {
    matches!(t, 7625 | 7750 | 8000)
}

pub(super) fn timing_due(t: u64) -> bool {
    (7501..=8000).contains(&t) && (t <= 7510 || t.is_multiple_of(25))
}
