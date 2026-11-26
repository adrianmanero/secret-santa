"""Builders for the files and objects the tests need."""

from __future__ import annotations

from pathlib import Path

from secret_santa.config import Settings, SmtpSettings
from secret_santa.players import Player

ORGANISER = 'organiser@example.com'
SENDER = f'Secret Santa <{ORGANISER}>'
EVENT = {'event_name': 'Party', 'budget': '$50', 'date': '2026-12-24'}
THREE_PLAYERS = [
    ('Alice', 'alice@example.com', ''),
    ('Bob', 'bob@example.com', ''),
    ('Carol', 'carol@example.com', ''),
]


def write_file(path: Path, content: str) -> Path:
    path.write_text(content, encoding='utf-8')
    return path


def make_players(names: list[str], excludes: dict[str, list[str]] | None = None) -> list[Player]:
    excludes = excludes or {}
    return [Player(name, f'{name.lower()}@example.com', tuple(excludes.get(name, ()))) for name in names]


def make_settings(event: dict[str, str] | None = None) -> Settings:
    return Settings(smtp=SmtpSettings(user=ORGANISER), event=EVENT if event is None else event)


def make_config(directory: Path, port: int = 587, event: dict[str, str] | None = None) -> Path:
    event_lines = '\n'.join(f'{key} = {value}' for key, value in (EVENT if event is None else event).items())
    content = (
        f'[smtp]\nhost = smtp.example.com\nport = {port}\nuser = {ORGANISER}\nsender_name = Secret Santa\n\n'
        f'[event]\n{event_lines}\n'
    )
    return write_file(directory / 'config.ini', content)


def make_template(
    directory: Path,
    body: str = 'Hi $giver,\n\nGift for $receiver ($budget) on $date.\n',
    subject: str = 'Gift ($event_name)',
) -> Path:
    return write_file(directory / 'message.txt', f'Subject: {subject}\n\n{body}')


def make_players_csv(directory: Path, rows: list[tuple[str, str, str]]) -> Path:
    lines = ['name,email,exclude'] + [','.join(row) for row in rows]
    return write_file(directory / 'players.csv', '\n'.join(lines) + '\n')
