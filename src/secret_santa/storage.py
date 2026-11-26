"""Files written by a draw: the outbox of .eml files and the saved assignments."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from secret_santa.draw import Assignments
from secret_santa.errors import SecretSantaError
from secret_santa.players import Player

OUTBOX_DIR_NAME = 'outbox'
ASSIGNMENTS_DIR_NAME = 'assignments'


@dataclass(frozen=True)
class SavedDraw:
    """Content of an assignments-*.json file."""

    emails: dict[str, str]
    """Player name -> email."""
    assignments: Assignments

    def find_player(self, name: str) -> str:
        """Return the stored spelling of a player name, matched case-insensitively."""
        wanted = name.strip().lower()
        for stored in self.emails:
            if stored.lower() == wanted:
                return stored
        raise SecretSantaError(f'Player {name!r} not found in the assignments file')

    def receiver_of(self, giver: str) -> str:
        receiver = self.assignments.get(giver)
        if receiver is None:
            raise SecretSantaError(f'Player {giver!r} has no assignment in the assignments file')
        if receiver not in self.emails:
            raise SecretSantaError(f'Receiver {receiver!r} not found in the assignments file')
        return receiver


def write_outbox(emails: list[tuple[str, EmailMessage]], outbox: Path) -> None:
    """Write one <giver>.eml per (giver, message), replacing the .eml files of earlier draws."""
    outbox.mkdir(parents=True, exist_ok=True)
    for old in outbox.glob('*.eml'):
        old.unlink()

    used: set[str] = set()
    for giver, message in emails:
        stem = _unique_stem(_safe_filename(giver), used)
        (outbox / f'{stem}.eml').write_bytes(message.as_bytes())


def save_draw(assignments: Assignments, players: list[Player], directory: Path) -> Path:
    """Write assignments/assignments-YYYYMMDD-HHMMSS.json under directory and return its path."""
    now = datetime.now()
    folder = directory / ASSIGNMENTS_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'assignments-{now:%Y%m%d-%H%M%S}.json'
    data = {
        'created': now.isoformat(timespec='seconds'),
        'players': {player.name: player.email for player in players},
        'assignments': assignments,
    }
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    return path


def load_draw(path: Path) -> SavedDraw:
    if not path.is_file():
        raise SecretSantaError(f'Assignments file not found: {path}')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise SecretSantaError(f'Could not parse assignments file {path}: {error}') from error
    if not isinstance(data, dict) or 'assignments' not in data or 'players' not in data:
        raise SecretSantaError(f"Assignments file {path} is missing 'assignments' or 'players'")
    return SavedDraw(emails=data['players'], assignments=data['assignments'])


def _safe_filename(name: str) -> str:
    return re.sub(r'[^\w\-.]', '_', name)


def _unique_stem(stem: str, used: set[str]) -> str:
    candidate, suffix = stem, 2
    while candidate in used:
        candidate, suffix = f'{stem}-{suffix}', suffix + 1
    used.add(candidate)
    return candidate
