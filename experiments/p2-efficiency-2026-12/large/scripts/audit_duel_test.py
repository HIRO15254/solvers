"""Checks of the independent oracle in audit_duel_core (run: python -B audit_duel_test.py)."""
import unittest

import numpy as np
from scipy.sparse import csr_matrix

import audit_duel_core as core


def cards(text):
    ranks = "23456789TJQKA"
    suits = "cdhs"
    return [core.card(ranks.index(t[0]), suits.index(t[1])) for t in text.split()]


def score(text):
    return int(core.evaluate([np.array([c]) for c in cards(text)])[0])


class Evaluator(unittest.TestCase):
    def test_five_card_category_counts(self):
        idx = core.combination_index(52, 5)
        cats = core.evaluate([idx[:, j] for j in range(5)]) >> 30
        expected = [1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40]
        self.assertEqual(np.bincount(cats, minlength=9).tolist(), expected)

    def test_seven_card_orderings(self):
        better = [
            ("6c 2d 3h 4s 5c Kd Qh", "Ac 2d 3h 4s 5c Kd Kh"),   # 6-high straight beats wheel
            ("Ac 2d 3h 4s 5c Kd Kh", "Kc Kd Ah Qs 7c 2d 3h"),   # wheel beats a pair
            ("2h 3h 4h 7h 9h Ac Ad", "6c 7d 8h 9s Tc Ad Ah"),   # flush beats straight
            ("Ac Ad Ah Kc Kd Qs Qh", "Ac Ad Ah Qc Qd Ks 2h"),   # AAAKK beats AAAQQ (two trips/pairs)
            ("Kc Kd Kh 2c 2d 2s 9h", "Qc Qd Qh Ac Ad 2s 3h"),   # KKK22 beats QQQAA
            ("Ac Ad Kc Kd Qc Qd Jh", "Ac Ad Kc Kd Tc Td 9h"),   # three pairs: kicker Q
            ("9c 9d 9h 9s 2c 3d Ah", "9c 9d 9h 9s Kc Kd Qh"),   # quad kicker A over K
            ("Ah Kh Qh Jh 9h 8h 2c", "Ah Kh Qh Jh 8h 7h 6h"),   # 6-card flush uses top five
            ("5h 6h 7h 8h 9h Th 2c", "Ah Kh Qh Jh 9h Ac Ad"),   # straight flush beats a flush
        ]
        for a, b in better:
            self.assertGreater(score(a), score(b), (a, b))
        self.assertEqual(score("Ac Kd Qh Js 9c 3d 2h"), score("Ad Kc Qs Jh 9d 4c 2s"))


class Combinatorics(unittest.TestCase):
    def test_pair_counts(self):
        p = core.pair_counts()
        self.assertEqual(p.sum(), core.DEALS)
        self.assertEqual(p[core.INDEX["AA"], core.INDEX["AA"]], 6)
        self.assertEqual(p[core.INDEX["AKs"], core.INDEX["AKo"]], 4 * 6)
        self.assertEqual(p[core.INDEX["AKo"], core.INDEX["72o"]], 12 * 12)
        self.assertTrue((p == p.T).all())
        self.assertEqual(sorted(set(core.CLASS_SIZE.tolist())), [4, 6, 12])


class Equilibrium(unittest.TestCase):
    def test_matrix_game(self):
        a = csr_matrix(np.array([[3.0, -1.0], [-2.0, 1.0]]))
        e = csr_matrix(np.array([[1.0, 1.0]]))
        x, v = core._maximin(a, e, np.ones(1), e, np.ones(1))
        self.assertAlmostEqual(v, 1 / 7, places=9)
        np.testing.assert_allclose(x, [3 / 7, 4 / 7], atol=1e-9)

    def test_lp_profile_is_unexploitable_and_mixes_indifferently(self):
        rng = np.random.default_rng(5)
        upper = rng.uniform(0.2, 0.8, (169, 169))
        equity = np.triu(upper, 1) + np.tril(1 - upper.T, -1) + np.diag(np.full(169, 0.5))
        pairs = core.pair_counts()
        for kind in ("pushfold", "limpjam"):
            game = core.build_game(kind, 10, equity, pairs)
            value, profile = game.equilibrium()
            self.assertAlmostEqual(value["btn_value"] + value["bb_value"], 0, places=9)
            ev = game.evaluation(profile)
            self.assertLess(ev["nash_conv"], 1e-8)
            self.assertAlmostEqual(ev["seats"][0]["value"], value["btn_value"], places=8)
            # random profile: best response gains are non-negative and EVs average to node values
            rnd = {h: rng.dirichlet(np.ones(p.shape[1]), 169) for h, p in profile.items()}
            ev = game.evaluation(rnd)
            self.assertTrue(all(s["gain"] >= -1e-12 for s in ev["seats"]))
            for seat in (0, 1):
                node, _, _ = game.values(rnd, seat)
                for h, evs in game.action_ev(rnd, seat).items():
                    weight = (game.pairs if seat == 0 else game.pairs.T) @ game.reach(rnd, 1 - seat)[h]
                    np.testing.assert_allclose((evs * rnd[h]).sum(1) * weight, node[h], rtol=1e-12, atol=1e-9)


if __name__ == "__main__":
    unittest.main()
