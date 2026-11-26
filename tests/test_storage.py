import json
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

from secret_santa.errors import SecretSantaError
from secret_santa.storage import load_draw, save_draw, write_outbox
from tests.helpers import make_players


def message(text: str = 'hi') -> EmailMessage:
    result = EmailMessage()
    result.set_content(text)
    return result


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.outbox = Path(self._tmp.name) / 'outbox'

    def test_stale_eml_files_removed(self):
        self.outbox.mkdir()
        (self.outbox / 'old.eml').write_text('stale')
        (self.outbox / 'keep.txt').write_text('keep')
        write_outbox([('Alice', message())], self.outbox)
        self.assertFalse((self.outbox / 'old.eml').exists())
        self.assertTrue((self.outbox / 'keep.txt').exists())
        self.assertTrue((self.outbox / 'Alice.eml').exists())

    def test_filename_collision_appends_suffix(self):
        write_outbox([('A B', message()), ('A_B', message())], self.outbox)
        self.assertEqual(sorted(path.name for path in self.outbox.glob('*.eml')), ['A_B-2.eml', 'A_B.eml'])


class SavedDrawTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_round_trip(self):
        players = make_players(['Alice', 'Bob', 'Carol'])
        path = save_draw({'Alice': 'Bob', 'Bob': 'Carol', 'Carol': 'Alice'}, players, self.dir)
        self.assertRegex(path.name, r'^assignments-\d{8}-\d{6}\.json$')

        saved = load_draw(path)
        self.assertEqual(saved.find_player('alice'), 'Alice')
        self.assertEqual(saved.receiver_of('Alice'), 'Bob')
        self.assertEqual(saved.emails['Bob'], 'bob@example.com')

    def test_unknown_player(self):
        path = save_draw({'A': 'B', 'B': 'C', 'C': 'A'}, make_players(['A', 'B', 'C']), self.dir)
        with self.assertRaises(SecretSantaError):
            load_draw(path).find_player('Zed')

    def test_malformed_file(self):
        path = self.dir / 'assignments.json'
        path.write_text(json.dumps({'players': {}}))
        with self.assertRaises(SecretSantaError):
            load_draw(path)
