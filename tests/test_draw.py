import unittest

from secret_santa.draw import draw
from secret_santa.errors import SecretSantaError
from tests.helpers import make_players


class DrawTest(unittest.TestCase):
    def test_single_cycle_without_self_gift(self):
        players = make_players([f'P{i}' for i in range(6)])
        assignments = draw(players, seed=42)

        names = {player.name for player in players}
        self.assertEqual(set(assignments), names)
        self.assertEqual(set(assignments.values()), names)

        start = current = next(iter(assignments))
        visited = []
        for _ in assignments:
            visited.append(current)
            current = assignments[current]
        self.assertEqual(len(set(visited)), len(names))
        self.assertEqual(current, start)

    def test_exclusions_respected(self):
        players = make_players(['A', 'B', 'C', 'D'], excludes={'A': ['B'], 'B': ['A'], 'C': ['D']})
        excluded = {player.name: player.excluded_keys for player in players}
        for seed in range(20):
            for giver, receiver in draw(players, seed=seed).items():
                self.assertNotIn(receiver.lower(), excluded[giver])

    def test_impossible_exclusions_fail(self):
        players = make_players(['A', 'B', 'C'], excludes={'C': ['A', 'B']})
        with self.assertRaises(SecretSantaError):
            draw(players, seed=1, max_attempts=50)

    def test_seed_is_reproducible(self):
        players = make_players([f'P{i}' for i in range(5)])
        self.assertEqual(draw(players, seed=7), draw(players, seed=7))
