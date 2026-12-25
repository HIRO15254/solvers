"""Build a fresh source-only Study232 switch fork: python switch_engine.py DEST.

Run the resulting solvers CLI with SWITCH_ARM=A|B|C and SIX_MONITOR=<dir>.
Arm C also uses SWITCH_SITES=<path>, the generated late-switch/priority.txt.
"""
import argparse
import csv
import json
from pathlib import Path
import shutil

SCRIPTS = Path(__file__).resolve().parent
LARGE = SCRIPTS.parents[3] / 'runs' / 'large'
STUDY = LARGE / 'study232'
ENGINE = STUDY / 'engine'
WORK = STUDY / 'late-switch'
L1 = Path('crates/mw-preflop/src/trunk/l1')
TOP = 48
ELIGIBLE = 567


def compact(path):
    # Only for resolving archived CSV keys; the runtime uses the raw paths.
    return ''.join('r' + a.split(':')[1] if a.startswith('raise-to:') else
                   'x' if a == 'check' else a[0] for a in path) or 'root'


def priority():
    tree = json.loads((LARGE / 'public/six-232/tree.json').read_bytes())
    decisions = {tuple(path) for path, _, _ in tree}
    sites = {}
    for path, _, actions in tree:
        if (len(actions) != 2 or actions[0] != 'fold' or not actions[1].startswith('call:')
                or path.count('fold') != 4
                or any((*path, a) in decisions for a in actions)):
            continue
        raises = [a for a in path if a.startswith('raise-to:')]
        if raises and raises[-1].endswith(':all-in'):
            sites.setdefault(compact(path), []).append(path)
    with (WORK / 'local/switch-priority.csv').open(encoding='utf-8-sig', newline='') as f:
        ranked = sorted((int(row['rank']), row['history']) for row in csv.DictReader(f))
    if (len(sites) != ELIGIBLE or any(len(paths) != 1 for paths in sites.values())
            or [rank for rank, _ in ranked] != list(range(1, ELIGIBLE + 1))
            or {key for _, key in ranked} != sites.keys()):
        raise ValueError(f'frozen priority does not match {ELIGIBLE} unique closing-jam paths')
    return [sites[key][0] for _, key in ranked[:TOP]]


def replace(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f'unexpected Study232 source around {old!r}')
    return source.replace(old, new, 1)


def solve_source(source):
    changes = [
        ('use monitor::Monitor;\n', 'use monitor::Monitor;\nuse super::switch_large;\n'),
        ('    let eval_boards = if o.eval_every > 0 {',
         '''    let switch_arm = switch_large::Arm::open(options.state_phase)?;
    let switch_eval_due = |t| switch_arm.is_some() && switch_large::evaluation_due(t);
    let eval_boards = if o.eval_every > 0 || switch_arm.is_some() {'''),
        ('    let mut monitor = Monitor::open(tree, options.state_phase)?;',
         '''    let mut monitor = Monitor::open(tree, options.state_phase)?;
    ensure!(switch_arm.is_none() || monitor.is_some(), "SWITCH_ARM requires SIX_MONITOR");
    let mut switch_plan = match switch_arm {
        Some(arm) => arm.plan(tree, model)?,
        None => None,
    };'''),
        ('        let formal = monitor.filter(|m| m.formal_due(iteration, o.eval_every));',
         '''        let formal = monitor.filter(|m| {
            m.formal_due(iteration, o.eval_every) || switch_eval_due(iteration)
        });'''),
        ('        if let Some(monitor) = formal {\n            monitor.write_evaluation(',
         '''        if let Some(monitor) = formal {
            if switch_eval_due(iteration) {
                monitor.write_average(iteration, average)?;
            }
            monitor.write_evaluation('''),
        ('        // Use only the validated pass-one ranges, never the regrets or sums.',
         '''        let switch_start = (switch_arm.is_some() && switch_large::timing_due(t))
            .then(Instant::now);
        // Use only the validated pass-one ranges, never the regrets or sums.'''),
        ('            let values = &mut leaves.values[p];\n            backward_values(',
         '''            let values = &mut leaves.values[p];
            if let Some(plan) = &mut switch_plan {
                plan.apply(tree, &mut reach, p, values)?;
            }
            backward_values('''),
        ('        iterations = t;\n        if let Some(monitor) = &mut monitor {',
         '''        if let Some(start) = switch_start {
            eprintln!("SWITCH_TIME {t} {:.9}", start.elapsed().as_secs_f64());
        }
        iterations = t;
        if let Some(monitor) = &mut monitor {'''),
        ('            let light = monitor.light_due(t, o.eval_every);',
         '            let light = !switch_eval_due(t) && monitor.light_due(t, o.eval_every);'),
        ('        let take = o.eval_every > 0 && (last || t.is_multiple_of(o.eval_every));',
         '''        let take = switch_eval_due(t)
            || (o.eval_every > 0 && (last || t.is_multiple_of(o.eval_every)));'''),
        ('        let take = o.eval_every > 0 && !evaluated_here;',
         '        let take = (switch_eval_due(iterations) || o.eval_every > 0) && !evaluated_here;'),
    ]
    for old, new in changes:
        source = replace(source, old, new)
    return source


def monitor_source(source):
    anchor = '    pub(super) fn write_ranges('
    return replace(source, anchor, '''    pub(super) fn write_average(&self, t: u64, average: &Profile) -> Result<()> {
        // Same decision order and class-major layout as tree.json and range-*.bin,
        // but preserve the evaluator's normalized f64 probabilities exactly.
        write_atomic(&self.dir, &format!("avg-{t}.f64"), |out| {
            for d in &self.decisions {
                write_f64(out, &average.rows[d.node])?;
            }
            Ok(())
        })
    }

''' + anchor)


def kernel_source():
    # Same in-crate kernel assembly as rank_live_build.sh. Omit the old
    # standalone runner, alternate evaluator, and diagnostic output.
    compact_source, _ = (SCRIPTS / 'jam_compact.rs').read_text(encoding='utf-8').split('\nfn main()')
    compact_source = '\n'.join(line for line in compact_source.splitlines()
                               if not line.startswith(('//!', 'use std::')))
    hooks = (SCRIPTS / 'rank_hooks.rs').read_text(encoding='utf-8')
    prelude, rest = hooks.split('    pub(super) fn new(', 1)
    _, hooks = rest.split('    fn build(', 1)
    hooks = prelude + '    fn build(' + hooks
    before, after = hooks.split('    // On the frozen evaluation profile', 1)
    _, drop = after.split('impl Drop for Plan', 1)
    hooks = before + '}\n\nimpl Drop for Plan' + drop.split('pub(super) fn record(', 1)[0]
    changes = [
        ('use super::{ActionValues, Evaluation, Options};\n', ''),
        ('    l0::{Model, Profile, Reach, Tree},\n', '    l0::{Model, Reach, Tree},\n'),
        ('    scratch::Reused,\n', ''),
        ('use std::io::Write;\n', ''),
        ('struct Site {\n', 'struct Site {\n    ordered: bool,\n'),
        ("    fn build(tree: &Tree, model: &Model<'_>, mode: &str, training: bool) -> Result<Self> {",
         '''    fn build(
        tree: &Tree,
        model: &Model<'_>,
        mode: &str,
        training: bool,
        selected: &mut HashSet<Vec<String>>,
    ) -> Result<Self> {'''),
        ('            sites.push(Site {\n', '            sites.push(Site {\n                ordered: selected.remove(&path),\n'),
        ('        ensure!(!sites.is_empty(), "no closing jam in the test tree");',
         '''        ensure!(sites.len() == ELIGIBLE, "expected {ELIGIBLE} closing jams, got {}", sites.len());
        ensure!(selected.is_empty(), "SWITCH_SITES path is not an eligible closing jam: {selected:?}");'''),
        ('            if self.mass_only {',
         '''            // Ordered replaces the native mass contraction only at selected sites.
            // Both paths correct fold/call mass; do not compute both there.
            if self.mass_only || !site.ordered {'''),
    ]
    for old, new in changes:
        hooks = replace(hooks, old, new)
    return '\n\n'.join([(SCRIPTS / 'switch_large.rs').read_text(encoding='utf-8').rstrip(),
                        compact_source, hooks.rstrip(), *[
                            (SCRIPTS / name).read_text(encoding='utf-8').rstrip()
                            for name in ('ordered_kernel.rs', 'ordered_mass.rs', 'residual.rs')]]) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path, help='new Study232 engine source directory')
    args = parser.parse_args()
    dest = args.dest.resolve()
    if dest.exists() or dest.is_relative_to(ENGINE):
        parser.error(f'DEST must be new and outside the immutable engine: {dest}')
    paths = priority()
    l1 = ENGINE / L1
    changes = {
        'mod.rs': replace((l1 / 'mod.rs').read_text(encoding='utf-8'),
                          'mod state;\n', 'mod state;\nmod switch_large;\n'),
        'solve.rs': solve_source((l1 / 'solve.rs').read_text(encoding='utf-8')),
        'monitor.rs': monitor_source((l1 / 'monitor.rs').read_text(encoding='utf-8')),
        'switch_large.rs': kernel_source(),
    }
    shutil.copytree(ENGINE, dest)
    for name, source in changes.items():
        (dest / L1 / name).write_text(source, encoding='utf-8', newline='\n')
    sites = WORK / 'priority.txt'
    sites.write_text(json.dumps(paths, separators=(',', ':')) + '\n', encoding='utf-8', newline='\n')
    print(f'{dest}\n{sites}: {TOP} of {ELIGIBLE} closing jams')


if __name__ == '__main__':
    main()
