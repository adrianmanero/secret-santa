"""The draw and delivery flows shared by the command line and the web UI."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path

from secret_santa.config import Settings
from secret_santa.draw import draw
from secret_santa.errors import SecretSantaError
from secret_santa.mailer import smtp_connection
from secret_santa.messages import EmailTemplate
from secret_santa.players import Player, validate_players
from secret_santa.storage import OUTBOX_DIR_NAME, save_draw, write_outbox

Email = tuple[str, EmailMessage]
"""(giver name, message)."""


class PartialSendError(SecretSantaError):
    """Sending stopped early. Carries what the organiser needs to finish with --resend."""

    def __init__(self, sent: int, total: int, missing: list[str], assignments_file: Path, cause: Exception):
        self.sent = sent
        self.total = total
        self.missing = missing
        self.assignments_file = assignments_file
        self.cause = cause
        super().__init__(f'sent {sent}/{total}; {cause}')

    @property
    def resend_command(self) -> str:
        names = ' '.join(f'"{name}"' for name in self.missing)
        return f'python3 secret_santa.py --resend {names} --assignments {self.assignments_file}'


@dataclass(frozen=True)
class DryRunResult:
    count: int
    outbox: Path
    assignments_file: Path | None


def prepare(
    players: list[Player], settings: Settings, template: EmailTemplate, seed: int | None = None
) -> tuple[dict[str, str], list[Email]]:
    """Validate, draw and render every email (so template errors show up before anything is sent)."""
    validate_players(players)
    assignments = draw(players, seed=seed)
    email_of = {player.name: player.email for player in players}
    emails = [
        (giver, template.render(settings, giver, receiver, email_of[giver])) for giver, receiver in assignments.items()
    ]
    return assignments, emails


def dry_run(
    players: list[Player],
    settings: Settings,
    template: EmailTemplate,
    output_dir: Path,
    save_assignments: bool = False,
    seed: int | None = None,
) -> DryRunResult:
    assignments, emails = prepare(players, settings, template, seed)
    outbox = output_dir / OUTBOX_DIR_NAME
    write_outbox(emails, outbox)
    assignments_file = save_draw(assignments, players, output_dir) if save_assignments else None
    return DryRunResult(count=len(emails), outbox=outbox, assignments_file=assignments_file)


def draw_and_send(
    players: list[Player],
    settings: Settings,
    template: EmailTemplate,
    output_dir: Path,
    password: str,
    on_sent: Callable[[int, int], None] = lambda sent, total: None,
    seed: int | None = None,
) -> Path:
    """Draw, save the assignments, then send. Returns the assignments file.

    Raises PartialSendError if some emails went out, or SecretSantaError if none did.
    """
    assignments, emails = prepare(players, settings, template, seed)
    # Saved before connecting, so a send that fails halfway can be finished with --resend.
    assignments_file = save_draw(assignments, players, output_dir)
    try:
        send(settings, emails, password, assignments_file, on_sent)
    except PartialSendError as error:
        if error.sent:
            raise
        # Nobody got this draw, so it is not worth keeping: the next attempt makes a new one.
        assignments_file.unlink()
        raise SecretSantaError(f'Nothing was sent ({error.cause}). Nobody got an email; try again.') from error
    return assignments_file


def send(
    settings: Settings,
    emails: list[Email],
    password: str,
    assignments_file: Path,
    on_sent: Callable[[int, int], None] = lambda sent, total: None,
) -> None:
    sent = 0
    try:
        with smtp_connection(settings.smtp, password) as connection:
            for _, message in emails:
                connection.send_message(message)
                sent += 1
                on_sent(sent, len(emails))
    except (SecretSantaError, OSError) as error:
        # Sorted, never in send order: the send order is the drawn cycle and would reveal the pairs.
        missing = sorted(giver for giver, _ in emails[sent:])
        raise PartialSendError(sent, len(emails), missing, assignments_file, error) from error
