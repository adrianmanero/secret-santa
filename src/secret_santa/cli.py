"""Command line interface."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from secret_santa import service, web
from secret_santa.config import Settings, load_settings
from secret_santa.errors import SecretSantaError
from secret_santa.mailer import get_password, smtp_connection
from secret_santa.messages import EmailTemplate
from secret_santa.players import load_players
from secret_santa.storage import load_draw

PROJECT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_DIR / 'data'
EXAMPLES_DIR = PROJECT_DIR / 'examples'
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
        '--players', type=Path, default=DATA_DIR / 'players.csv', help='players CSV (default: data/players.csv)'
    )
    parser.add_argument(
        '--template', type=Path, default=DATA_DIR / 'message.txt', help='email template (default: data/message.txt)'
    )
    parser.add_argument(
        '--config', type=Path, default=DATA_DIR / 'config.ini', help='settings file (default: data/config.ini)'
    )
    parser.add_argument('--seed', type=int, help='random seed for a reproducible draw (tests only)')

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--ui', action='store_true', help='open the web UI in the browser to edit and send')
    mode.add_argument('--preview', action='store_true', help='print one sample email with fake names and exit')
    mode.add_argument('--send', action='store_true', help='send the emails (default: dry run into outbox/)')
    mode.add_argument(
        '--resend', metavar='NAME', nargs='+', help='resend these players their email (needs --assignments)'
    )

    parser.add_argument(
        '--save-assignments',
        action='store_true',
        help='dry run: also write assignments/assignments-YYYYMMDD-HHMMSS.json',
    )
    parser.add_argument('--assignments', type=Path, help='assignments file used by --resend')
    parser.add_argument('--no-browser', action='store_true', help='with --ui: print the address instead of opening it')
    return parser


def run(args: argparse.Namespace) -> int:
    created = create_missing_data_files(args)
    if created:
        print(f'First run: copied {", ".join(path.name for path in created)} from examples/ into {DATA_DIR}.')
        if not args.ui:
            print('Edit them (or use --ui) and run again.')
            return EXIT_OK

    if args.ui:
        files = web.UiFiles(players=args.players, config=args.config, template=args.template)
        web.serve(files, open_browser=not args.no_browser)
        return EXIT_OK

    settings = load_settings(args.config)
    template = EmailTemplate.load(args.template)

    if args.preview:
        return preview(settings, template)
    if args.resend:
        if args.assignments is None:
            raise SecretSantaError('--resend requires --assignments FILE')
        return resend(settings, template, args.assignments, args.resend)
    return draw_and_deliver(args, settings, template)


def create_missing_data_files(args: argparse.Namespace) -> list[Path]:
    """Copy each missing default data file (data/config.ini, players.csv, message.txt) from examples/.

    Only the defaults: a path given with --players, --config or --template is never created.
    """
    created = []
    for path in (args.config, args.players, args.template):
        example = EXAMPLES_DIR / path.name
        if path.parent == DATA_DIR and not path.exists() and example.is_file():
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(example, path)
            created.append(path)
    return created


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

    with smtp_connection(settings.smtp, get_password(settings.smtp)) as connection:
        for number, message in enumerate(messages, start=1):
            connection.send_message(message)
            print(f'Resent {number}/{len(messages)}')
    return EXIT_OK


def draw_and_deliver(args: argparse.Namespace, settings: Settings, template: EmailTemplate) -> int:
    players = load_players(args.players)
    output_dir = args.players.parent

    if not args.send:
        result = service.dry_run(players, settings, template, output_dir, args.save_assignments, args.seed)
        print(f'{result.count} emails written to {result.outbox}')
        return EXIT_OK

    try:
        service.draw_and_send(
            players, settings, template, output_dir, get_password(settings.smtp), _print_progress, args.seed
        )
    except service.PartialSendError as error:
        print(
            f'Error: sent {error.sent}/{error.total}; assignments saved to {error.assignments_file}; '
            f'missing givers: {", ".join(error.missing)}; use: {error.resend_command} ({error.cause})',
            file=sys.stderr,
        )
        return EXIT_ERROR
    return EXIT_OK


def _print_progress(sent: int, total: int) -> None:
    print(f'Sent {sent}/{total}')
