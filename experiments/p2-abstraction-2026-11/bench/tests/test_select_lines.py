import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from select_lines import allocate, candidate_listing, candidates, sample, select


def node(path, actor, actions, probabilities=None):
    return dict(path=path, actor=actor, actions=actions,
                probabilities=[probabilities or [1 / len(actions)] * len(actions) for _ in range(169)])


class SelectorTests(unittest.TestCase):
    def test_heads_up_pot_spr_and_reach(self):
        config = {'table': {'players': 6, 'stacks': dict.fromkeys(('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO'), 100)}}
        moves = ['fold', 'fold', 'fold', 'raise-to:2500', 'fold', 'call:1500']
        actors = [3, 4, 5, 0, 1, 2]
        nodes = [node(moves[:i], actor, [move]) for i, (actor, move) in enumerate(zip(actors, moves))]
        row, = candidates(config, {'nodes': nodes})
        self.assertEqual(row['band'], 'srp')
        self.assertEqual(row['position'], 'IP')
        self.assertEqual(row['pot'], 5.5)
        self.assertAlmostEqual(row['spr'], 97.5 / 5.5)
        self.assertAlmostEqual(row['reach'], 1)
        self.assertAlmostEqual(row['score'], 5.5)
        self.assertAlmostEqual(row['effective_stack'], 97.5)

    def test_heads_up_custom_units_antes_and_stacks(self):
        config = {'table': {'players': 2, 'stack': 50, 'stacks': {'BB': 30},
                            'bb_chips': 2000, 'sb': 0.25, 'ante': 0.1, 'bb_ante': 0.5}}
        moves = ['raise-to:4000', 'call:2000']
        nodes = [node(moves[:i], actor, [move]) for i, (actor, move) in enumerate(zip([0, 1], moves))]
        row, = candidates(config, {'nodes': nodes})
        self.assertAlmostEqual(row['pot'], 4.7)
        self.assertAlmostEqual(row['effective_stack'], 27.4)
        self.assertEqual(row['position'], 'IP')

    def test_limped_heads_up_leaf(self):
        config = {'table': {'players': 2, 'stack': 25}}
        moves = ['call:500', 'check']
        nodes = [node(moves[:i], actor, [move]) for i, (actor, move) in enumerate(zip([0, 1], moves))]
        row, = candidates(config, {'nodes': nodes})
        self.assertEqual((row['band'], row['position'], row['raiser'], row['caller']),
                         ('limp', 'none', 'BB', 'BTN'))
        self.assertEqual(row['pot'], 2)

    def test_material_coverage_and_score_fill(self):
        rows = [dict(band='5bet', line=str(i), position=pos, spr=spr, score=score)
                for i, (pos, spr, score) in enumerate([
                    ('IP', 3, 100), ('IP', 2, 90), ('OOP', 4, 10),
                    ('OOP', 0.1, 0.001), ('IP', 8, 0.002)])]
        chosen = select(rows, 3)
        self.assertEqual({r['line'] for r in chosen}, {'0', '1', '2'})
        self.assertIn('3', {r['line'] for r in select(rows, 3, min_share=0)})
        self.assertIn('3', {r['line'] for r in select(rows, 5)})
        with self.assertRaises(ValueError):
            select(rows, 3, min_share=1.1)

    def test_limp_spr_coverage(self):
        rows = [dict(band='limp', line=str(i), position='none', spr=spr, score=score)
                for i, (spr, score) in enumerate([(2, 100), (5, 90), (1, 80), (0, 1)])]
        self.assertEqual({r['line'] for r in select(rows, 2)}, {'1', '2'})

    def test_all_in_is_excluded(self):
        config = {'table': {'players': 6, 'stacks': dict.fromkeys(('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO'), 1)}}
        moves = ['fold', 'fold', 'fold', 'raise-to:1000', 'fold', 'call:0']
        nodes = [node(moves[:i], actor, [move]) for i, (actor, move) in enumerate(zip([3, 4, 5, 0, 1, 2], moves))]
        self.assertEqual(candidates(config, {'nodes': nodes}), [])

    def test_allocation_and_coverage(self):
        rows = [dict(band=b, line=f'{b}{i}', position='IP' if i % 2 else 'OOP', spr=i,
                     score=(100 if b == 'srp' else 1) / (i + 1))
                for b in ('srp', '3bet') for i in range(6)]
        self.assertEqual(allocate(rows, 8), {'srp': 6, '3bet': 2})
        picked = select(rows, 8)
        self.assertEqual(len(picked), 8)
        for b in ('srp', '3bet'):
            self.assertEqual({r['position'] for r in picked if r['band'] == b}, {'IP', 'OOP'})
        self.assertEqual(select(rows, 8), select(list(reversed(rows)), 8))

    def test_candidate_listing_uses_band_local_indexes(self):
        rows = [dict(band=b, line=str(i), reach=0.1, pot=2, effective_stack=20,
                     spr=10, position='IP', score=0.2)
                for i, b in enumerate(('srp', '3bet', 'srp', '3bet'))]
        listing = candidate_listing(rows, [rows[2], rows[1], rows[0]])
        self.assertEqual([r['diag'] for r in listing], [2, 1, 1, ''])
        self.assertEqual([r['selected'] for r in listing], [1, 1, 1, 0])
        self.assertEqual(listing[1]['pot_type'], '3bet')

    def test_systematic_sample(self):
        rows = [(('As', str(i), '2c'), i // 4, 4) for i in range(32)]
        a = sample(rows, 8, 12)
        self.assertEqual(a, sample(rows, 8, 12))
        self.assertEqual(len(set(a)), 8)
        self.assertEqual(len(a), 8)


if __name__ == '__main__':
    unittest.main()
