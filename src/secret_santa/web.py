"""Local web UI (`secret_santa.py --ui`): edit players, settings and the message, then preview or send.

The server only listens on 127.0.0.1 and every API call needs a random per-run token, sent in a
custom header. Browsers cannot add that header cross-origin without a CORS preflight, which this
server never grants, so other websites cannot drive it. Responses never contain the drawn pairs.
"""

from __future__ import annotations

import json
import secrets
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from secret_santa import service
from secret_santa.config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_SENDER_NAME,
    Settings,
    SmtpSettings,
    load_settings,
    save_settings,
)
from secret_santa.errors import SecretSantaError
from secret_santa.mailer import PASSWORD_ENV_VAR, get_password_from_env
from secret_santa.messages import EmailTemplate
from secret_santa.players import Player, format_players, load_players, parse_players, save_players

STATIC_DIR = Path(__file__).with_name('static')
PAGE = STATIC_DIR / 'index.html'
FAVICON = STATIC_DIR / 'favicon.svg'
TOKEN_HEADER = 'X-Santa-Token'
SAMPLE_GIVER, SAMPLE_RECEIVER, SAMPLE_EMAIL = 'Alice', 'Bob', 'alice@example.com'


@dataclass(frozen=True)
class UiFiles:
    players: Path
    config: Path
    template: Path


def serve(files: UiFiles, open_browser: bool = True, port: int = 0) -> None:
    """Run the UI until Ctrl+C."""
    token = secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(('127.0.0.1', port), _handler_class(Api(files), token))
    url = f'http://127.0.0.1:{server.server_address[1]}/?token={token}'
    print(f'Secret Santa UI at {url}\nPress Ctrl+C to stop.', flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        server.server_close()


class Api:
    """JSON endpoints. Every method takes the request body and returns the response body."""

    def __init__(self, files: UiFiles):
        self.files = files

    def routes(self) -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
        return {
            '/api/import-csv': self.import_csv,
            '/api/export-csv': self.export_csv,
            '/api/save': self.save,
            '/api/preview': self.preview,
            '/api/dry-run': self.dry_run,
            '/api/send': self.send,
        }

    def state(self) -> dict[str, Any]:
        """Current files, or empty defaults for the ones that do not exist yet."""
        players = load_players(self.files.players) if self.files.players.is_file() else []
        settings = load_settings(self.files.config) if self.files.config.is_file() else None
        template = EmailTemplate.load(self.files.template).text if self.files.template.is_file() else ''
        return {
            'players': [_player_to_json(player) for player in players],
            'smtp': _smtp_to_json(settings.smtp) if settings else _default_smtp(),
            'event': settings.event if settings else {'event_name': '', 'date': '', 'budget': ''},
            'template': template,
            'files': {name: str(path) for name, path in vars(self.files).items()},
            'passwordInEnvironment': get_password_from_env() is not None,
            'passwordVariable': PASSWORD_ENV_VAR,
        }

    def import_csv(self, body: dict[str, Any]) -> dict[str, Any]:
        players = parse_players(_text(body, 'csv'), source='Imported CSV')
        return {'players': [_player_to_json(player) for player in players]}

    def export_csv(self, body: dict[str, Any]) -> dict[str, Any]:
        """The players in the page as CSV, without validating them, so a half-filled list can be kept."""
        players = [_player_from_json(item) for item in body.get('players') or []]
        return {'csv': format_players(players)}

    def save(self, body: dict[str, Any]) -> dict[str, Any]:
        players, settings, template = _parse_all(body)
        for path in vars(self.files).values():
            path.parent.mkdir(parents=True, exist_ok=True)
        save_players(players, self.files.players)
        save_settings(settings, self.files.config)
        self.files.template.write_text(template.text, encoding='utf-8')
        return {'message': f'Saved {len(players)} players, settings and message.'}

    def preview(self, body: dict[str, Any]) -> dict[str, Any]:
        settings = _settings_from_json(body)
        template = EmailTemplate.parse(_text(body, 'template'), source='Message')
        message = template.render(settings, SAMPLE_GIVER, SAMPLE_RECEIVER, SAMPLE_EMAIL)
        headers = '\n'.join(f'{name}: {message[name]}' for name in ('From', 'To', 'Subject'))
        return {'text': f'{headers}\n\n{message.get_content()}'}

    def dry_run(self, body: dict[str, Any]) -> dict[str, Any]:
        players, settings, template = _parse_all(body)
        result = service.dry_run(players, settings, template, self.files.players.parent)
        return {'message': f'{result.count} emails written to {result.outbox}. Nothing was sent.'}

    def send(self, body: dict[str, Any]) -> dict[str, Any]:
        players, settings, template = _parse_all(body)
        password = get_password_from_env() or settings.smtp.password
        if not password:
            raise SecretSantaError('Enter the email password.')
        try:
            assignments_file = service.draw_and_send(players, settings, template, self.files.players.parent, password)
        except service.PartialSendError as error:
            raise SecretSantaError(
                f'Sent {error.sent} of {error.total} emails, then: {error.cause}. Still missing: '
                f'{", ".join(error.missing)}. Finish from a terminal with: {error.resend_command}'
            ) from error
        return {'message': f'Sent {len(players)} emails. Assignments saved to {assignments_file} (do not open it).'}


def _handler_class(api: Api, token: str) -> type[BaseHTTPRequestHandler]:
    routes = api.routes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == f'/?token={token}':
                self._send(HTTPStatus.OK, PAGE.read_bytes(), 'text/html; charset=utf-8')
            elif self.path == '/favicon.svg':
                # Public on purpose: browsers fetch the tab icon without the token header.
                self._send(HTTPStatus.OK, FAVICON.read_bytes(), 'image/svg+xml')
            elif self.path == '/api/state' and self._authorised():
                self._send_json(HTTPStatus.OK, api.state)
            else:
                self._send(HTTPStatus.NOT_FOUND, b'Not found', 'text/plain')

        def do_POST(self) -> None:
            route = routes.get(self.path)
            if route is None or not self._authorised():
                self._send(HTTPStatus.NOT_FOUND, b'Not found', 'text/plain')
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                body = json.loads(self.rfile.read(length) or b'{}')
            except ValueError:
                self._send(HTTPStatus.BAD_REQUEST, b'Invalid JSON', 'text/plain')
                return
            self._send_json(HTTPStatus.OK, lambda: route(body))

        def log_message(self, format: str, *args: Any) -> None:
            """Silence the default per-request log; it would only add noise to the terminal."""

        def _authorised(self) -> bool:
            return secrets.compare_digest(self.headers.get(TOKEN_HEADER, ''), token)

        def _send_json(self, status: HTTPStatus, produce: Callable[[], dict[str, Any]]) -> None:
            try:
                payload = produce()
            except SecretSantaError as error:
                status, payload = HTTPStatus.BAD_REQUEST, {'error': str(error)}
            except OSError as error:
                status, payload = HTTPStatus.INTERNAL_SERVER_ERROR, {'error': str(error)}
            self._send(status, json.dumps(payload).encode('utf-8'), 'application/json')

        def _send(self, status: HTTPStatus, content: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

    return Handler


def _parse_all(body: dict[str, Any]) -> tuple[list[Player], Settings, EmailTemplate]:
    players = [_player_from_json(item) for item in body.get('players') or []]
    return players, _settings_from_json(body), EmailTemplate.parse(_text(body, 'template'), source='Message')


def _player_from_json(item: dict[str, Any]) -> Player:
    exclude = tuple(str(name).strip() for name in item.get('exclude') or [] if str(name).strip())
    return Player(name=str(item.get('name', '')).strip(), email=str(item.get('email', '')).strip(), exclude=exclude)


def _player_to_json(player: Player) -> dict[str, Any]:
    return {'name': player.name, 'email': player.email, 'exclude': list(player.exclude)}


def _settings_from_json(body: dict[str, Any]) -> Settings:
    smtp = body.get('smtp') or {}
    user = str(smtp.get('user', '')).strip()
    if not user:
        raise SecretSantaError('Enter the email account that sends the emails.')
    try:
        port = int(smtp.get('port') or DEFAULT_PORT)
    except (TypeError, ValueError) as error:
        raise SecretSantaError('The SMTP port must be a number.') from error
    event = {str(key).strip(): str(value) for key, value in (body.get('event') or {}).items() if str(key).strip()}
    return Settings(
        smtp=SmtpSettings(
            user=user,
            host=str(smtp.get('host', '')).strip() or DEFAULT_HOST,
            port=port,
            sender_name=str(smtp.get('sender_name', '')).strip() or DEFAULT_SENDER_NAME,
            password=str(body.get('password') or '').strip(),
        ),
        event=event,
    )


def _smtp_to_json(smtp: SmtpSettings) -> dict[str, Any]:
    return {
        'host': smtp.host,
        'port': smtp.port,
        'user': smtp.user,
        'sender_name': smtp.sender_name,
        'password': smtp.password,
    }


def _default_smtp() -> dict[str, Any]:
    return {'host': DEFAULT_HOST, 'port': DEFAULT_PORT, 'user': '', 'sender_name': DEFAULT_SENDER_NAME, 'password': ''}


def _text(body: dict[str, Any], key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str):
        raise SecretSantaError(f'Missing {key}.')
    return value
