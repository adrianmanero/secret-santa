"""Players file (players.csv): loading and validation."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from santa.errors import SecretSantaError

MIN_PLAYERS = 3
EMAIL_PATTERN = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


@dataclass(frozen=True)
class Player:
    name: str
    email: str
    exclude: tuple[str, ...] = field(default_factory=tuple)

    @property
    def key(self) -> str:
        """Case-insensitive identity used for duplicates and exclusions."""
        return self.name.lower()

    @property
    def excluded_keys(self) -> set[str]:
        return {name.lower() for name in self.exclude}


def load_players(path: Path) -> list[Player]:
    """Read a CSV with header name,email[,exclude]; ',' or ';' delimited, BOM allowed."""
    if not path.is_file():
        raise SecretSantaError(f'Players file not found: {path}')

    try:
        with open(path, newline='', encoding='utf-8-sig') as csv_file:
            dialect = _sniff_dialect(csv_file.readline())
            csv_file.seek(0)
            reader = csv.DictReader(csv_file, dialect=dialect)
            if not reader.fieldnames or not {'name', 'email'} <= set(reader.fieldnames):
                raise SecretSantaError(f'Players file {path} must have a header with name and email columns')
            rows = [_parse_row(path, number, row) for number, row in enumerate(reader, start=2)]
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise SecretSantaError(f'Could not read players file {path}: {error}') from error

    players = [player for player in rows if player is not None]
    if not players:
        raise SecretSantaError(f'Players file {path} contains no players')
    return players


def validate_players(players: list[Player]) -> None:
    """Check count, unique names and emails, and that every excluded name exists."""
    if len(players) < MIN_PLAYERS:
        raise SecretSantaError(f'Need at least {MIN_PLAYERS} players, got {len(players)}')

    names: dict[str, str] = {}
    emails: dict[str, str] = {}
    for player in players:
        if player.key in names:
            raise SecretSantaError(f'Duplicate player name: {player.name!r} (case-insensitive)')
        names[player.key] = player.name

        if not EMAIL_PATTERN.match(player.email):
            raise SecretSantaError(f'Invalid email for player {player.name!r}: {player.email!r}')
        email_key = player.email.lower()
        if email_key in emails:
            raise SecretSantaError(
                f'Duplicate email {player.email!r} (players {emails[email_key]!r} and {player.name!r})'
            )
        emails[email_key] = player.name

    for player in players:
        unknown = [name for name in player.exclude if name.lower() not in names]
        if unknown:
            raise SecretSantaError(f'Player {player.name!r} excludes unknown name {unknown[0]!r}')
        if player.key in player.excluded_keys:
            raise SecretSantaError(f'Player {player.name!r} excludes themselves')


def _sniff_dialect(first_line: str) -> type[csv.Dialect]:
    try:
        return csv.Sniffer().sniff(first_line, delimiters=',;')
    except csv.Error:
        return csv.excel


def _parse_row(path: Path, number: int, row: dict[str, str | None]) -> Player | None:
    name = (row.get('name') or '').strip()
    email = (row.get('email') or '').strip()
    if not name and not email:
        return None
    if not name or not email:
        raise SecretSantaError(f'Players file {path}: row {number} is missing a name or email')
    exclude = tuple(item.strip() for item in (row.get('exclude') or '').split(';') if item.strip())
    return Player(name=name, email=email, exclude=exclude)
