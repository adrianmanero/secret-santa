"""End-to-end runs of the CLI. Email delivery is always mocked."""

import io
import json
import smtplib
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from secret_santa.cli import main
from tests.helpers import ORGANISER, SENDER, THREE_PLAYERS, make_config, make_players_csv, make_template

PASSWORD_ENV = {'SECRET_SANTA_SMTP_PASSWORD': 'secret'}
FIVE_PLAYERS = [(name, f'{name.lower()}@example.com', '') for name in ('Alice', 'Bob', 'Carol', 'Dave', 'Eve')]


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.config = make_config(self.dir)
        self.template = make_template(self.dir)

    def run_cli(self, *args: str, players=THREE_PLAYERS, env=PASSWORD_ENV) -> tuple[int, str, str]:
        players_csv = make_players_csv(self.dir, players) if players else self.dir / 'missing.csv'
        argv = ['--players', str(players_csv), '--config', str(self.config), '--template', str(self.template)]
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict('os.environ', env, clear=True), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([*argv, *args])
        return code, stdout.getvalue(), stderr.getvalue()

    def assignments_files(self) -> list[Path]:
        return list(self.dir.glob('assignments/assignments-*.json'))


class DryRunTest(CliTestCase):
    def test_writes_one_eml_per_player_and_reveals_nothing(self):
        code, out, _ = self.run_cli('--seed', '1')
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f'3 emails written to {self.dir / "outbox"}')

        emls = sorted((self.dir / 'outbox').glob('*.eml'))
        self.assertEqual([path.stem for path in emls], ['Alice', 'Bob', 'Carol'])
        for path in emls:
            raw = path.read_text()
            self.assertIn(f'From: {SENDER}', raw)
            self.assertIn(f'To: {path.stem.lower()}@example.com', raw)
            self.assertIn('Subject: Gift (Party)', raw)
        self.assertEqual(self.assignments_files(), [])

    def test_save_assignments(self):
        self.run_cli('--seed', '1', '--save-assignments')
        self.assertEqual(len(self.assignments_files()), 1)


class PreviewTest(CliTestCase):
    def test_preview_uses_fake_names_and_needs_no_players_file(self):
        code, out, _ = self.run_cli('--preview', players=None)
        self.assertEqual(code, 0)
        self.assertIn('Hi Alice', out)
        self.assertIn('Gift for Bob', out)

    def test_preview_and_send_are_exclusive(self):
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            main(['--preview', '--send'])


class SendTest(CliTestCase):
    def test_starttls(self):
        with mock.patch('smtplib.SMTP') as smtp_class:
            code, out, _ = self.run_cli('--seed', '1', '--send')
        self.assertEqual(code, 0)

        connection = smtp_class.return_value
        smtp_class.assert_called_once_with('smtp.example.com', 587)
        connection.starttls.assert_called_once_with()
        connection.login.assert_called_once_with('organiser@example.com', 'secret')
        connection.quit.assert_called_once_with()

        messages = [call.args[0] for call in connection.send_message.call_args_list]
        self.assertEqual(sorted(message['To'] for message in messages), [email for _, email, _ in THREE_PLAYERS])
        for message in messages:
            self.assertEqual(message['From'], SENDER)
            self.assertEqual(message['Subject'], 'Gift (Party)')
        self.assertEqual(out.splitlines(), ['Sent 1/3', 'Sent 2/3', 'Sent 3/3'])
        self.assertEqual(len(self.assignments_files()), 1)

    def test_ssl_on_port_465(self):
        self.config = make_config(self.dir, port=465)
        with mock.patch('smtplib.SMTP_SSL') as smtp_class:
            code, _, _ = self.run_cli('--seed', '1', '--send')
        self.assertEqual(code, 0)
        smtp_class.assert_called_once_with('smtp.example.com', 465)
        self.assertEqual(smtp_class.return_value.send_message.call_count, 3)

    def test_authentication_failure(self):
        with mock.patch('smtplib.SMTP') as smtp_class:
            smtp_class.return_value.login.side_effect = smtplib.SMTPAuthenticationError(535, b'bad')
            code, _, err = self.run_cli('--seed', '1', '--send')
        self.assertEqual(code, 1)
        self.assertIn('SMTP authentication failed', err)
        self.assertIn('Nothing was sent', err)
        self.assertNotIn('--resend', err)
        self.assertEqual(list(self.dir.glob('assignments/assignments-*.json')), [])

    def test_partial_failure_lists_missing_givers_alphabetically(self):
        delivered = []

        def send_message(message):
            if len(delivered) == 2:
                raise smtplib.SMTPException('boom')
            delivered.append(message['To'])

        with mock.patch('smtplib.SMTP') as smtp_class:
            smtp_class.return_value.send_message.side_effect = send_message
            code, _, err = self.run_cli('--seed', '1', '--send', players=FIVE_PLAYERS)

        self.assertEqual(code, 1)
        self.assertIn('sent 2/5', err)
        missing = sorted(name for name, email, _ in FIVE_PLAYERS if email not in delivered)
        quoted = ' '.join(f'"{name}"' for name in missing)
        [assignments_file] = self.assignments_files()
        self.assertIn(f'python3 secret_santa.py --resend {quoted} --assignments {assignments_file}', err)
        smtp_class.return_value.quit.assert_called_once_with()


class FirstRunTest(CliTestCase):
    def test_creates_data_from_examples_and_stops(self):
        data_dir = self.dir / 'data'
        with mock.patch('secret_santa.cli.DATA_DIR', data_dir):
            code, out, _ = self.run_default_paths()
        self.assertEqual(code, 0)
        self.assertEqual(sorted(path.name for path in data_dir.iterdir()), ['config.ini', 'message.txt', 'players.csv'])
        self.assertIn('First run', out)
        self.assertFalse((data_dir / 'outbox').exists())

    def test_existing_files_are_kept(self):
        data_dir = self.dir / 'data'
        data_dir.mkdir()
        (data_dir / 'config.ini').write_text('mine', encoding='utf-8')
        with mock.patch('secret_santa.cli.DATA_DIR', data_dir):
            self.run_default_paths()
        self.assertEqual((data_dir / 'config.ini').read_text(encoding='utf-8'), 'mine')
        self.assertTrue((data_dir / 'players.csv').exists())

    def run_default_paths(self) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict('os.environ', {}, clear=True), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main([])
        return code, stdout.getvalue(), stderr.getvalue()


class PasswordTest(CliTestCase):
    def test_password_from_config(self):
        self.config.write_text(self.config.read_text().replace('[event]', 'password = from-config\n\n[event]'))
        with mock.patch('smtplib.SMTP') as smtp_class:
            code, _, _ = self.run_cli('--send', env={})
        self.assertEqual(code, 0)
        smtp_class.return_value.login.assert_called_once_with(ORGANISER, 'from-config')

    def test_no_tty(self):
        with mock.patch('getpass.getpass', side_effect=EOFError):
            code, _, err = self.run_cli('--send', env={})
        self.assertEqual(code, 1)
        self.assertIn('password', err.lower())

    def test_empty_password(self):
        with mock.patch('getpass.getpass', return_value=''):
            code, _, err = self.run_cli('--send', env={})
        self.assertEqual(code, 1)
        self.assertIn('Empty password', err)

    def test_keyboard_interrupt(self):
        with mock.patch('secret_santa.cli.EmailTemplate.load', side_effect=KeyboardInterrupt):
            code, _, err = self.run_cli('--preview')
        self.assertEqual(code, 130)
        self.assertIn('interrupted', err)


class ResendTest(CliTestCase):
    def write_assignments(self) -> Path:
        path = self.dir / 'assignments-test.json'
        data = {
            'created': '2026-11-24T10:00:00',
            'players': {name: email for name, email, _ in THREE_PLAYERS},
            'assignments': {'Alice': 'Bob', 'Bob': 'Carol', 'Carol': 'Alice'},
        }
        path.write_text(json.dumps(data), encoding='utf-8')
        return path

    def test_resend_several_players_without_players_file(self):
        assignments = self.write_assignments()
        with mock.patch('smtplib.SMTP') as smtp_class:
            code, out, _ = self.run_cli('--resend', 'alice', 'Carol', '--assignments', str(assignments), players=None)
        self.assertEqual(code, 0)

        messages = [call.args[0] for call in smtp_class.return_value.send_message.call_args_list]
        self.assertEqual([message['To'] for message in messages], ['alice@example.com', 'carol@example.com'])
        self.assertIn('Gift for Bob', messages[0].get_content())
        self.assertEqual(out.splitlines(), ['Resent 1/2', 'Resent 2/2'])

    def test_resend_needs_assignments_file(self):
        code, _, err = self.run_cli('--resend', 'Alice')
        self.assertEqual(code, 1)
        self.assertIn('--assignments', err)

    def test_resend_unknown_player_sends_nothing(self):
        assignments = self.write_assignments()
        with mock.patch('smtplib.SMTP') as smtp_class:
            code, _, err = self.run_cli('--resend', 'Zed', '--assignments', str(assignments))
        self.assertEqual(code, 1)
        self.assertIn('Zed', err)
        smtp_class.assert_not_called()


class PreviewEncodingTest(CliTestCase):
    def test_non_ascii_template_is_readable(self):
        self.template = make_template(self.dir, body='¡Hola, $giver! Regalo para $receiver 🎁\n', subject='Año $date')
        code, out, _ = self.run_cli('--preview', players=None)
        self.assertEqual(code, 0)
        self.assertIn('Subject: Año 2026-12-24', out)
        self.assertIn('¡Hola, Alice! Regalo para Bob 🎁', out)
