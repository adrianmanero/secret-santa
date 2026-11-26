import tempfile
import unittest
from pathlib import Path

from secret_santa.errors import SecretSantaError
from secret_santa.players import Player, load_players, validate_players
from tests.helpers import make_players


class LoadPlayersTest(unittest.TestCase):
    def load(self, content: str) -> list[Player]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'players.csv'
            path.write_bytes(content.encode('utf-8'))
            return load_players(path)

    def test_exclude_column(self):
        players = self.load('name,email,exclude\nA,a@example.com,B;C\nB,b@example.com,\n')
        self.assertEqual(players[0].exclude, ('B', 'C'))
        self.assertEqual(players[1].exclude, ())

    def test_bom_and_semicolon_delimiter(self):
        players = self.load('﻿name;email;exclude\nAlice;alice@example.com;\nBob;bob@example.com;\n')
        self.assertEqual([player.name for player in players], ['Alice', 'Bob'])

    def test_bom_and_comma_delimiter(self):
        players = self.load('﻿name,email,exclude\nAlice,alice@example.com,\nBob,bob@example.com,\n')
        self.assertEqual([player.name for player in players], ['Alice', 'Bob'])

    def test_blank_rows_skipped(self):
        players = self.load('name,email\nA,a@example.com\n,\nB,b@example.com\n')
        self.assertEqual(len(players), 2)

    def test_missing_email_fails(self):
        with self.assertRaises(SecretSantaError):
            self.load('name,email\nA,\n')

    def test_missing_header_fails(self):
        with self.assertRaises(SecretSantaError):
            self.load('who,address\nA,a@example.com\n')


class ValidatePlayersTest(unittest.TestCase):
    def assert_invalid(self, players: list[Player]) -> None:
        with self.assertRaises(SecretSantaError):
            validate_players(players)

    def test_valid(self):
        validate_players(make_players(['A', 'B', 'C'], excludes={'A': ['b']}))

    def test_too_few_players(self):
        self.assert_invalid(make_players(['A', 'B']))

    def test_duplicate_names_case_insensitive(self):
        self.assert_invalid([Player('Alice', 'a@example.com'), Player('alice', 'b@example.com'), *make_players(['C'])])

    def test_duplicate_emails(self):
        self.assert_invalid([Player('A', 'a@example.com'), Player('B', 'a@example.com'), *make_players(['C'])])

    def test_invalid_email(self):
        self.assert_invalid([Player('A', 'not-an-email'), *make_players(['B', 'C'])])

    def test_unknown_exclude(self):
        self.assert_invalid(make_players(['A', 'B', 'C'], excludes={'A': ['Nobody']}))

    def test_self_exclude(self):
        self.assert_invalid(make_players(['A', 'B', 'C'], excludes={'A': ['A']}))
