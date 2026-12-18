"""Isolated Linux wall and peak RSS through delivery of fixed, previously verified answers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
from time import perf_counter


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def measured(command, rss):
    start = perf_counter()
    answer = subprocess.check_output(['/usr/bin/time', '-f', '%M', '-o', rss, *command], timeout=120)
    elapsed = perf_counter() - start
    return json.loads(answer), elapsed, int(rss.read_text())


def arm(binary, method, member, solution, requests, expected, batch, rss):
    if method == 'new_batch':
        envelope, wall, peak = measured([binary, 'query-sol-batch', member, solution, batch], rss)
        assert Path(envelope['member_config']) == member and Path(envelope['source_artifact']) == solution
        assert envelope['answers'] == expected
        return {'seconds': wall, 'peakKiB': peak}
    total, max_rss = 0.0, 0
    for question, reference in zip(requests, expected, strict=True):
        argv = [binary, 'query-sol', member, solution, question['history'], question['combo']]
        if method == 'new':
            argv.append(str(question['seat']))
        answer, wall, peak = measured(argv, rss)
        assert answer == reference
        total += wall
        max_rss = max(peak, max_rss)
    return {'seconds': total, 'peakKiB': max_rss}


def main(a):
    if a.output.exists():
        raise FileExistsError(a.output)
    os.environ['RAYON_NUM_THREADS'] = '1'
    audit = json.loads(a.audit.read_bytes())
    assert sha(a.previous) == audit['previous_binary_sha256']
    assert sha(a.candidate) == audit['current_binary_sha256']
    assert audit['previous_binary_sha256'] != audit['current_binary_sha256']
    report = {'auditSha256': sha(a.audit), 'driverSha256': sha(Path(__file__)),
              'previousHelperRevision': audit['previous_helper_revision'],
              'previousBinarySha256': sha(a.previous), 'candidateBinarySha256': sha(a.candidate),
              'metric': 'complete query invocation; serial invocations sum wall and take max RSS; existing fixed artifact, no solve, no OS page-cache flush',
              'queryThreads': 1, 'warmupPairs': 1, 'measuredPairs': 5, 'cases': {}}
    with tempfile.TemporaryDirectory() as temporary:
        temp = Path(temporary)
        for case, fixture in [('rainbow_150_f32', 'rainbow-150-f32'), ('mono_150_f32', 'mono-150-f32')]:
            source = (a.inputs / fixture).resolve(strict=True)
            member, solution = source / '1.toml', source / '0/solution.sol'
            sample = audit['literal_cases'][case]
            full = sample['ordered_answers_bit_equal_to_previous_json']
            assert len(full) == 4 and full[0] == full[-1] and full[0]['literal_member_history'].count('[') == 2
            for label, answers in [('two-new-cards', full[:1]), ('four-in-order', full)]:
                requests = [dict(history=r['requested_history'], combo=r['requested_combo'], seat=r['seat']) for r in answers]
                assert all(r['source_iterations'] == 150 and r['member_training_iterations'] == 0 for r in answers)
                batch = temp / 'batch.json'
                batch.write_text(json.dumps(requests), encoding='utf-8')
                methods = ['previous', 'new'] if len(answers) == 1 else ['previous', 'new_batch']
                rows = []
                for k in range(-1, 5):
                    row = {}
                    for m in (methods if k % 2 == 0 else methods[::-1]):
                        row[m] = arm(a.previous if m == 'previous' else a.candidate, m, member, solution,
                                     requests, answers, batch, temp / 'rss')
                    if k < 0:
                        first_pair = row
                    else:
                        rows.append(row)
                ratios = {v: median(row[methods[1]][v] / row['previous'][v] for row in rows) for v in ('seconds', 'peakKiB')}
                report['cases'][case + '/' + label] = {'solutionSha256': sha(solution), 'memberSha256': sha(member),
                    'sourceConfigSha256': sha(source / '0.toml'), 'requests': requests, 'equal': True,
                    'firstPairAfterAudit': first_pair, 'pairs': rows, 'medianPairedRatio': ratios}
                print(case, label, ratios, flush=True)
    with a.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('audit', 'inputs', 'previous', 'candidate', 'output'):
        parser.add_argument(field, type=Path)
    main(parser.parse_args())
