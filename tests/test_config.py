import tempfile
import unittest
from pathlib import Path

from secret_santa.config import Settings, SmtpSettings, load_settings, save_settings
from secret_santa.errors import SecretSantaError
from tests.helpers import make_config, write_file


class LoadSettingsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_defaults(self):
        settings = load_settings(write_file(self.dir / 'config.ini', '[smtp]\nuser = me@example.com\n'))
        self.assertEqual(settings.smtp.host, 'smtp.gmail.com')
        self.assertEqual(settings.smtp.port, 587)
        self.assertEqual(settings.smtp.sender, 'Secret Santa <me@example.com>')
        self.assertEqual(settings.event, {})

    def test_custom_values(self):
        settings = load_settings(make_config(self.dir, port=465, event={'budget': '$10'}))
        self.assertEqual(settings.smtp.host, 'smtp.example.com')
        self.assertEqual(settings.smtp.port, 465)
        self.assertEqual(settings.event, {'budget': '$10'})

    def test_password_round_trip(self):
        path = self.dir / 'config.ini'
        save_settings(Settings(smtp=SmtpSettings(user='me@example.com', password='app pass')), path)
        settings = load_settings(path)
        self.assertEqual(settings.smtp.password, 'app pass')
        self.assertNotIn('app pass', repr(settings))

    def test_percent_sign_in_value(self):
        path = write_file(self.dir / 'config.ini', '[smtp]\nuser = me@example.com\n\n[event]\nbudget = 20%\n')
        self.assertEqual(load_settings(path).event['budget'], '20%')

    def test_missing_user(self):
        with self.assertRaises(SecretSantaError):
            load_settings(write_file(self.dir / 'config.ini', '[smtp]\nhost = smtp.example.com\n'))

    def test_invalid_port(self):
        with self.assertRaises(SecretSantaError):
            load_settings(write_file(self.dir / 'config.ini', '[smtp]\nuser = me@example.com\nport = abc\n'))

    def test_missing_file(self):
        with self.assertRaises(SecretSantaError):
            load_settings(self.dir / 'nope.ini')
