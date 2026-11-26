"""Web UI API, called directly and over HTTP. Email delivery is always mocked."""

import json
import smtplib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from secret_santa import web
from secret_santa.config import load_settings
from secret_santa.errors import SecretSantaError
from secret_santa.players import load_players
from tests.helpers import EVENT, ORGANISER, THREE_PLAYERS, make_players_csv

TEMPLATE = 'Subject: Gift ($event_name)\n\nHi $giver, gift for $receiver.\nBudget: $budget\n'


def request_body(**overrides):
    body = {
        'players': [{'name': name, 'email': email, 'exclude': []} for name, email, _ in THREE_PLAYERS],
        'smtp': {'user': ORGANISER, 'host': 'smtp.example.com', 'port': '587', 'sender_name': 'Santa'},
        'event': dict(EVENT),
        'template': TEMPLATE,
    }
    body.update(overrides)
    return body


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.files = web.UiFiles(self.dir / 'players.csv', self.dir / 'config.ini', self.dir / 'message.txt')
        self.api = web.Api(self.files)
        env = mock.patch.dict('os.environ', {}, clear=True)
        env.start()
        self.addCleanup(env.stop)


class ApiTest(ApiTestCase):
    def test_state_without_files_has_defaults(self):
        state = self.api.state()
        self.assertEqual(state['players'], [])
        self.assertEqual(state['smtp']['host'], 'smtp.gmail.com')
        self.assertEqual(state['template'], '')
        self.assertFalse(state['passwordInEnvironment'])

    def test_save_then_state_round_trip(self):
        body = request_body()
        body['players'][0]['exclude'] = ['Bob']
        self.api.save(body)

        self.assertEqual([player.name for player in load_players(self.files.players)], ['Alice', 'Bob', 'Carol'])
        settings = load_settings(self.files.config)
        self.assertEqual(settings.smtp.sender, f'Santa <{ORGANISER}>')
        self.assertEqual(settings.smtp.password, '')
        state = self.api.state()
        self.assertEqual(state['players'][0]['exclude'], ['Bob'])
        self.assertEqual(state['event'], EVENT)
        self.assertEqual(state['template'], TEMPLATE)

    def test_import_csv(self):
        result = self.api.import_csv({'csv': '﻿name;email;exclude\nAna;ana@example.com;Luis\n'})
        self.assertEqual(result['players'], [{'name': 'Ana', 'email': 'ana@example.com', 'exclude': ['Luis']}])

    def test_export_csv_round_trips_through_import(self):
        players = [
            {'name': 'Ana', 'email': 'ana@example.com', 'exclude': ['Luis', 'Eva']},
            {'name': 'Luis, Jr.', 'email': 'luis@example.com', 'exclude': []},
        ]
        csv_text = self.api.export_csv({'players': players})['csv']
        self.assertEqual(self.api.import_csv({'csv': csv_text})['players'], players)

    def test_preview_with_no_budget(self):
        text = self.api.preview(request_body(event={**EVENT, 'budget': ''}))['text']
        self.assertIn('Subject: Gift (Party)', text)
        self.assertIn('Hi Alice, gift for Bob.', text)
        self.assertNotIn('Budget', text)

    def test_dry_run_writes_outbox(self):
        message = self.api.dry_run(request_body())['message']
        self.assertIn('3 emails', message)
        self.assertEqual(len(list((self.dir / 'outbox').glob('*.eml'))), 3)

    def test_validation_errors(self):
        with self.assertRaises(SecretSantaError):
            self.api.dry_run(request_body(players=request_body()['players'][:2]))
        with self.assertRaises(SecretSantaError):
            self.api.preview(request_body(smtp={'user': ''}))


class ApiSendTest(ApiTestCase):
    def test_send_needs_a_password(self):
        with mock.patch('smtplib.SMTP') as smtp_class, self.assertRaises(SecretSantaError):
            self.api.send(request_body())
        smtp_class.assert_not_called()

    def test_password_is_saved_and_loaded(self):
        self.api.save(request_body(password='secret'))
        self.assertEqual(self.api.state()['smtp']['password'], 'secret')

    def test_send(self):
        with mock.patch('smtplib.SMTP') as smtp_class:
            result = self.api.send(request_body(password='secret'))
        smtp_class.return_value.login.assert_called_once_with(ORGANISER, 'secret')
        self.assertEqual(smtp_class.return_value.send_message.call_count, 3)
        self.assertIn('Sent 3 emails', result['message'])
        self.assertNotIn('Bob', result['message'])

    def test_partial_send_explains_how_to_finish(self):
        with mock.patch('smtplib.SMTP') as smtp_class:
            smtp_class.return_value.send_message.side_effect = [None, OSError('connection lost')]
            with self.assertRaises(SecretSantaError) as raised:
                self.api.send(request_body(password='secret'))
        self.assertIn('Sent 1 of 3', str(raised.exception))
        self.assertIn('--resend', str(raised.exception))

    def test_nothing_sent_says_to_try_again(self):
        with mock.patch('smtplib.SMTP') as smtp_class:
            smtp_class.return_value.login.side_effect = smtplib.SMTPServerDisconnected('Connection unexpectedly closed')
            with self.assertRaises(SecretSantaError) as raised:
                self.api.send(request_body(password='secret'))
        self.assertIn('Nothing was sent', str(raised.exception))
        self.assertNotIn('--resend', str(raised.exception))


class HttpTest(unittest.TestCase):
    TOKEN = 'test-token'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        directory = Path(self._tmp.name)
        make_players_csv(directory, THREE_PLAYERS)
        files = web.UiFiles(directory / 'players.csv', directory / 'config.ini', directory / 'message.txt')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), web._handler_class(web.Api(files), self.TOKEN))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def call(self, path, body=None, token=TOKEN):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, headers={web.TOKEN_HEADER: token})
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read()

    def test_page_needs_the_token(self):
        status, content = self.call(f'/?token={self.TOKEN}')
        self.assertEqual(status, 200)
        self.assertIn(b'Secret Santa', content)
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.call('/?token=wrong')
        self.assertEqual(raised.exception.code, 404)

    def test_favicon_is_public(self):
        status, content = self.call('/favicon.svg', token='')
        self.assertEqual(status, 200)
        self.assertIn(b'<svg', content)

    def test_api_needs_the_token_header(self):
        status, content = self.call('/api/state')
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(content)['players']), 3)
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.call('/api/state', token='wrong')
        self.assertEqual(raised.exception.code, 404)

    def test_errors_are_json(self):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.call('/api/preview', {'smtp': {'user': ''}, 'template': TEMPLATE})
        self.assertEqual(raised.exception.code, 400)
        self.assertIn('email account', json.loads(raised.exception.read())['error'])
