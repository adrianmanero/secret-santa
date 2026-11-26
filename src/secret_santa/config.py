"""Settings file (config.ini): SMTP account and event values for the template."""

from __future__ import annotations

import configparser
from dataclasses import dataclass, field
from pathlib import Path

from secret_santa.errors import SecretSantaError

DEFAULT_HOST = 'smtp.gmail.com'
DEFAULT_PORT = 587
DEFAULT_SENDER_NAME = 'Secret Santa'


@dataclass(frozen=True)
class SmtpSettings:
    user: str
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    sender_name: str = DEFAULT_SENDER_NAME
    # Optional, in plain text. Kept out of repr so it never shows up in tracebacks or logs.
    password: str = field(default='', repr=False)

    @property
    def sender(self) -> str:
        """Value for the From header."""
        return f'{self.sender_name} <{self.user}>'


@dataclass(frozen=True)
class Settings:
    smtp: SmtpSettings
    event: dict[str, str] = field(default_factory=dict)


def load_settings(path: Path) -> Settings:
    """Read config.ini. Only smtp.user is required."""
    if not path.is_file():
        raise SecretSantaError(f'Config file not found: {path}')

    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding='utf-8')
    except configparser.Error as error:
        raise SecretSantaError(f'Could not parse config file {path}: {error}') from error

    if not parser.has_section('smtp'):
        raise SecretSantaError(f'Config file {path} is missing the [smtp] section')
    smtp = parser['smtp']

    user = smtp.get('user', '').strip()
    if not user:
        raise SecretSantaError(f'Config file {path} is missing smtp.user')

    try:
        port = int(smtp.get('port', str(DEFAULT_PORT)))
    except ValueError as error:
        raise SecretSantaError(f'Config file {path} has an invalid smtp.port') from error

    event = dict(parser['event']) if parser.has_section('event') else {}
    return Settings(
        smtp=SmtpSettings(
            user=user,
            host=smtp.get('host', '').strip() or DEFAULT_HOST,
            port=port,
            sender_name=smtp.get('sender_name', '').strip() or DEFAULT_SENDER_NAME,
            password=smtp.get('password', '').strip(),
        ),
        event=event,
    )


def save_settings(settings: Settings, path: Path) -> None:
    """Write config.ini, including the password (empty if there is none)."""
    parser = configparser.ConfigParser(interpolation=None)
    parser['smtp'] = {
        'host': settings.smtp.host,
        'port': str(settings.smtp.port),
        'user': settings.smtp.user,
        'sender_name': settings.smtp.sender_name,
        'password': settings.smtp.password,
    }
    parser['event'] = settings.event
    with open(path, 'w', encoding='utf-8') as config_file:
        parser.write(config_file)
