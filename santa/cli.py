"""Command line interface."""

from __future__ import annotations

import argparse
import sys
from email.message import EmailMessage
from pathlib import Path

from santa.config import Settings, load_settings
from santa.draw import draw
from santa.errors import SecretSantaError
from santa.mailer import get_password, smtp_connection
from santa.messages import EmailTemplate
from santa.players import load_players, validate_players
from santa.storage import OUTBOX_DIR_NAME, load_draw, save_draw, write_outbox

PROJECT_DIR = Path(__file__).resolve().parent.parent
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INTERRUPTED = 130


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except SecretSantaError as error:
        print(f'Error: {error}', file=sys.stderr)
        return EXIT_ERROR
    except OSError as error:
        print(f'Error: {error}', file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print('Error: interrupted', file=sys.stderr)
        return EXIT_INTERRUPTED


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='secret_santa.py',
        description='Draw a random single-cycle Secret Santa assignment and email each player.',
    )
    parser.add_argument(
        '--players', type=Path, default=PROJECT_DIR / 'players.csv', help='players CSV (default: players.csv)'
    )
    parser.add_argument(
        '--template', type=Path, default=PROJECT_DIR / 'message.txt', help='email template (default: message.txt)'
    )
    parser.add_argument(
        '--config', type=Path, default=PROJECT_DIR / 'config.ini', help='settings file (default: config.ini)'
    )
    parser.add_argument('--seed', type=int, help='random seed for a reproducible draw (tests only)')

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--preview', action='store_true', help='print one sample email with fake names and exit')
    mode.add_argument('--send', action='store_true', help='send the emails (default: dry run into outbox/)')
    mode.add_argument(
        '--resend', metavar='NAME', nargs='+', help='resend these players their email (needs --assignments)'
    )

    parser.add_argument(
        '--save-assignments', action='store_true', help='dry run: also write assignments-YYYYMMDD-HHMMSS.json'
    )
    parser.add_argument('--assignments', type=Path, help='assignments file used by --resend')
    return parser


def run(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    template = EmailTemplate.load(args.template)

    if args.preview:
        return preview(settings, template)
    if args.resend:
        if args.assignments is None:
            raise SecretSantaError('--resend requires --assignments FILE')
        return resend(settings, template, args.assignments, args.resend)
    return draw_and_deliver(args, settings, template)


def preview(settings: Settings, template: EmailTemplate) -> int:
    """Print a sample email with fake players, so a real pair is never shown."""
    message = template.render(settings, 'Alice', 'Bob', 'alice@example.com')
    # Decoded text, not the transfer encoding (quoted-printable for non-ASCII), so it stays readable.
    for header in ('From', 'To', 'Subject'):
        print(f'{header}: {message[header]}')
    print()
    print(message.get_content(), end='')
    return EXIT_OK


def resend(settings: Settings, template: EmailTemplate, assignments_file: Path, names: list[str]) -> int:
    saved = load_draw(assignments_file)
    givers = [saved.find_player(name) for name in names]
    messages = [template.render(settings, giver, saved.receiver_of(giver), saved.emails[giver]) for giver in givers]

    with smtp_connection(settings.smtp, get_password()) as connection:
        for number, message in enumerate(messages, start=1):
            connection.send_message(message)
            print(f'Resent {number}/{len(messages)}')
    return EXIT_OK


def draw_and_deliver(args: argparse.Namespace, settings: Settings, template: EmailTemplate) -> int:
    players = load_players(args.players)
    validate_players(players)
    assignments = draw(players, seed=args.seed)

    email_of = {player.name: player.email for player in players}
    emails = [
        (giver, template.render(settings, giver, receiver, email_of[giver])) for giver, receiver in assignments.items()
    ]

    output_dir = args.players.parent
    if args.send:
        # Saved before connecting, so a send that fails halfway can be finished with --resend.
        assignments_file = save_draw(assignments, players, output_dir)
        return send_all(settings, emails, assignments_file)

    write_outbox(emails, output_dir / OUTBOX_DIR_NAME)
    print(f'{len(emails)} emails written to {OUTBOX_DIR_NAME}/')
    if args.save_assignments:
        save_draw(assignments, players, output_dir)
    return EXIT_OK


def send_all(settings: Settings, emails: list[tuple[str, EmailMessage]], assignments_file: Path) -> int:
    """Send every email; on failure, say who is still missing one and how to resend it."""
    sent = 0
    try:
        with smtp_connection(settings.smtp, get_password()) as connection:
            for _, message in emails:
                connection.send_message(message)
                sent += 1
                print(f'Sent {sent}/{len(emails)}')
    except (SecretSantaError, OSError) as error:
        print(_partial_send_report(emails, sent, assignments_file, error), file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def _partial_send_report(
    emails: list[tuple[str, EmailMessage]], sent: int, assignments_file: Path, error: Exception
) -> str:
    # Sorted, never in send order: the send order is the drawn cycle and would reveal the pairs.
    missing = sorted(giver for giver, _ in emails[sent:])
    quoted = ' '.join(f'"{name}"' for name in missing)
    return (
        f'Error: sent {sent}/{len(emails)}; assignments saved to {assignments_file}; '
        f'missing givers: {", ".join(missing)}; '
        f'use: python3 secret_santa.py --resend {quoted} --assignments {assignments_file} ({error})'
    )
