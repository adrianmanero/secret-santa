#!/usr/bin/env python3
"""Secret Santa CLI.

Draws a random single-cycle Secret Santa assignment over the players in a CSV
file and emails each player their assignment. Default mode is a dry run that
writes one .eml file per player into outbox/. Use --send to actually send.
"""
from __future__ import annotations

import argparse
import configparser
import csv
import getpass
import json
import random
import re
import smtplib
import sys
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from string import Template

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_PLAYERS = SCRIPT_DIR / "players.csv"
DEFAULT_TEMPLATE = SCRIPT_DIR / "message.txt"
DEFAULT_CONFIG = SCRIPT_DIR / "config.ini"
DEFAULT_SENDER_NAME = "Secret Santa"
DEFAULT_HOST = "smtp.gmail.com"
DEFAULT_PORT = 587
MAX_ATTEMPTS = 10000
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SecretSantaError(Exception):
    """A user-facing error; printed as one line to stderr."""


@dataclass
class Player:
    name: str
    email: str
    exclude: list = field(default_factory=list)


# ---------------------------------------------------------------- config

def load_config(path: Path) -> dict:
    """Load and validate config.ini. Returns {'smtp': {...}, 'event': {...}}."""
    if not path.is_file():
        raise SecretSantaError(f"Config file not found: {path}")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except Exception as e:
        raise SecretSantaError(f"Could not parse config file {path}: {e}")
    if not parser.has_section("smtp"):
        raise SecretSantaError(f"Config file {path} is missing the [smtp] section")
    smtp = parser["smtp"]
    user = smtp.get("user", "").strip()
    if not user:
        raise SecretSantaError(f"Config file {path} is missing smtp.user")
    try:
        port = int(smtp.get("port", str(DEFAULT_PORT)))
    except ValueError:
        raise SecretSantaError(f"Config file {path} has an invalid smtp.port")
    event = {}
    if parser.has_section("event"):
        for key, value in parser["event"].items():
            event[key] = value
    return {
        "smtp": {
            "host": smtp.get("host", DEFAULT_HOST).strip() or DEFAULT_HOST,
            "port": port,
            "user": user,
            "sender_name": smtp.get("sender_name", DEFAULT_SENDER_NAME).strip() or DEFAULT_SENDER_NAME,
        },
        "event": event,
    }


# ---------------------------------------------------------------- players

def load_players(path: Path) -> list:
    """Load players from a CSV file with header name,email,exclude."""
    if not path.is_file():
        raise SecretSantaError(f"Players file not found: {path}")
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            first_line = f.readline()
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(first_line, delimiters=",;")
                delimiter = dialect.delimiter
            except Exception:
                delimiter = ","
            reader = csv.DictReader(f, delimiter=delimiter)
            if reader.fieldnames is None or "name" not in reader.fieldnames or "email" not in reader.fieldnames:
                raise SecretSantaError(f"Players file {path} must have a header with name and email columns")
            players = []
            for row_num, row in enumerate(reader, start=2):
                name = (row.get("name") or "").strip()
                email = (row.get("email") or "").strip()
                exclude_raw = (row.get("exclude") or "").strip()
                if not name and not email:
                    continue
                if not name or not email:
                    raise SecretSantaError(f"Players file {path}: row {row_num} is missing a name or email")
                exclude = [e.strip() for e in exclude_raw.split(";") if e.strip()]
                players.append(Player(name=name, email=email, exclude=exclude))
    except SecretSantaError:
        raise
    except Exception as e:
        raise SecretSantaError(f"Could not read players file {path}: {e}")
    if not players:
        raise SecretSantaError(f"Players file {path} contains no players")
    return players


def validate_players(players: list) -> None:
    """Validate the player list; raises SecretSantaError on any problem."""
    if len(players) < 3:
        raise SecretSantaError(f"Need at least 3 players, got {len(players)}")
    seen_names = {}
    for p in players:
        key = p.name.lower()
        if key in seen_names:
            raise SecretSantaError(f"Duplicate player name: {p.name!r} (case-insensitive)")
        seen_names[key] = p.name
    seen_emails = {}
    for p in players:
        if not EMAIL_RE.match(p.email):
            raise SecretSantaError(f"Invalid email for player {p.name!r}: {p.email!r}")
        key = p.email.lower()
        if key in seen_emails:
            raise SecretSantaError(f"Duplicate email {p.email!r} (players {seen_emails[key]!r} and {p.name!r})")
        seen_emails[key] = p.name
    known = {p.name.lower() for p in players}
    for p in players:
        for e in p.exclude:
            if e.lower() not in known:
                raise SecretSantaError(f"Player {p.name!r} excludes unknown name {e!r}")
        if p.name.lower() in {e.lower() for e in p.exclude}:
            raise SecretSantaError(f"Player {p.name!r} excludes themselves")


# ---------------------------------------------------------------- assignment

def build_assignments(players: list, seed=None, max_attempts: int = MAX_ATTEMPTS) -> dict:
    """Random single cycle: shuffle, each gives to the next, last to first."""
    rng = random.Random(seed)
    names = [p.name for p in players]
    excludes = {p.name.lower(): {e.lower() for e in p.exclude} for p in players}
    for _ in range(max_attempts):
        order = names[:]
        rng.shuffle(order)
        assign = {}
        ok = True
        for i, name in enumerate(order):
            receiver = order[(i + 1) % len(order)]
            if receiver.lower() in excludes[name.lower()]:
                ok = False
                break
            assign[name] = receiver
        if ok:
            return assign
    raise SecretSantaError(
        f"Could not find a valid assignment after {max_attempts} attempts; "
        "the exclusions may be impossible"
    )


# ---------------------------------------------------------------- template

def load_template(path: Path):
    """Load the email template. Returns (subject, Template)."""
    if not path.is_file():
        raise SecretSantaError(f"Template file not found: {path}")
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or not lines[0].strip().lower().startswith("subject:"):
        raise SecretSantaError(f"Template file {path} must start with a line like 'Subject: ...'")
    subject = lines[0].strip()[len("subject:"):].strip()
    if not subject:
        raise SecretSantaError(f"Template file {path} has an empty Subject line")
    body_lines = lines[1:]
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    body = "\n".join(body_lines).strip("\n")
    if not body.strip():
        raise SecretSantaError(f"Template file {path} has no body after the Subject line")
    return subject, Template(body)


def render_email(subject, template, giver, receiver, event, sender_name, user, giver_email):
    """Render subject and body; raises SecretSantaError on unknown placeholders."""
    values = {"giver": giver, "receiver": receiver}
    values.update(event)
    try:
        subj = Template(subject).substitute(values)
        body = template.substitute(values)
    except KeyError as e:
        missing = e.args[0] if e.args else str(e)
        raise SecretSantaError(
            f"Unknown placeholder '${missing}' in template; "
            f"available: giver, receiver, {', '.join(sorted(event)) or '(none)'}"
        )
    except ValueError as e:
        raise SecretSantaError(f"Invalid placeholder in template: {e}")
    msg = EmailMessage()
    msg["From"] = f"{sender_name} <{user}>"
    msg["To"] = giver_email
    msg["Subject"] = subj
    msg.set_content(body)
    return msg


# ---------------------------------------------------------------- smtp

def get_password() -> str:
    import os
    password = os.environ.get("SECRET_SANTA_SMTP_PASSWORD")
    if password:
        return password
    try:
        password = getpass.getpass("SMTP password: ")
    except EOFError:
        raise SecretSantaError(
            "Could not read password from tty; set SECRET_SANTA_SMTP_PASSWORD or run in a terminal"
        )
    if not password:
        raise SecretSantaError("Empty password; set SECRET_SANTA_SMTP_PASSWORD or enter a password")
    return password


def connect_smtp(smtp_cfg: dict, password: str):
    host = smtp_cfg["host"]
    port = smtp_cfg["port"]
    try:
        if port == 465:
            smtp = smtplib.SMTP_SSL(host, port)
        else:
            smtp = smtplib.SMTP(host, port)
            smtp.starttls()
        smtp.login(smtp_cfg["user"], password)
        return smtp
    except smtplib.SMTPAuthenticationError as e:
        raise SecretSantaError(f"SMTP authentication failed: {e}")
    except smtplib.SMTPException as e:
        raise SecretSantaError(f"SMTP error: {e}")
    except OSError as e:
        raise SecretSantaError(f"Could not connect to SMTP server {host}:{port}: {e}")


# ---------------------------------------------------------------- io helpers

def safe_filename(name: str) -> str:
    return re.sub(r"[^\w\-.]", "_", name)


def write_outbox(emails, outbox_dir: Path) -> int:
    outbox_dir.mkdir(parents=True, exist_ok=True)
    for old in outbox_dir.glob("*.eml"):
        old.unlink()
    used = {}
    for msg, giver_name in emails:
        base = safe_filename(giver_name)
        count = used.get(base, 0) + 1
        used[base] = count
        name = base if count == 1 else f"{base}-{count}"
        (outbox_dir / f"{name}.eml").write_bytes(msg.as_bytes())
    return len(emails)


def save_assignments(assignments: dict, players: list, path: Path) -> None:
    data = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "players": {p.name: p.email for p in players},
        "assignments": assignments,
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_assignments(path: Path) -> dict:
    if not path.is_file():
        raise SecretSantaError(f"Assignments file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise SecretSantaError(f"Could not parse assignments file {path}: {e}")
    if not isinstance(data, dict) or "assignments" not in data or "players" not in data:
        raise SecretSantaError(f"Assignments file {path} is missing 'assignments' or 'players'")
    return data


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Secret Santa: draw a random single-cycle assignment and email each player."
    )
    parser.add_argument("--players", type=Path, default=DEFAULT_PLAYERS,
                        help="CSV file with name,email,exclude (default: players.csv next to the script)")
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE,
                        help="Email template file (default: message.txt next to the script)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="Config file (default: config.ini next to the script)")
    parser.add_argument("--seed", type=int, default=None,
                        help="Random seed for reproducible assignments (tests only)")
    parser.add_argument("--preview", action="store_true",
                        help="Print one sample email with fake names and exit")
    parser.add_argument("--send", action="store_true",
                        help="Actually send the emails (default is a dry run)")
    parser.add_argument("--save-assignments", action="store_true",
                        help="Also write assignments-YYYYMMDD-HHMMSS.json (for the organiser)")
    parser.add_argument("--resend", metavar="NAME", nargs="+", default=None,
                        help="Resend the emails of one or more players from a saved assignments file")
    parser.add_argument("--assignments", type=Path, default=None,
                        help="Assignments file used with --resend")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except SecretSantaError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Error: interrupted", file=sys.stderr)
        return 130


def run(args) -> int:
    config = load_config(args.config)
    smtp_cfg = config["smtp"]
    event = config["event"]
    subject, template = load_template(args.template)

    # Preview mode: print one sample email with fake names and exit.
    if args.preview:
        msg = render_email(subject, template, "Alice", "Bob", event,
                           smtp_cfg["sender_name"], smtp_cfg["user"], "alice@example.com")
        print(msg.as_string())
        return 0

    # Resend mode: load saved assignments and resend one or more emails.
    if args.resend:
        if args.assignments is None:
            raise SecretSantaError("--resend requires --assignments FILE")
        data = load_assignments(args.assignments)
        wanted = [n.strip().lower() for n in args.resend]
        resolved = []
        for w in wanted:
            giver = None
            for name in data["players"]:
                if name.lower() == w:
                    giver = name
                    break
            if giver is None:
                raise SecretSantaError(f"Player {w!r} not found in assignments file {args.assignments}")
            resolved.append(giver)
        password = get_password()
        smtp = connect_smtp(smtp_cfg, password)
        sent = 0
        try:
            for giver in resolved:
                receiver = data["assignments"].get(giver)
                if receiver is None:
                    raise SecretSantaError(f"Player {giver!r} has no assignment in {args.assignments}")
                if receiver not in data["players"]:
                    raise SecretSantaError(f"Receiver {receiver!r} not found in assignments file {args.assignments}")
                msg = render_email(subject, template, giver, receiver, event,
                                   smtp_cfg["sender_name"], smtp_cfg["user"], data["players"][giver])
                smtp.send_message(msg)
                sent += 1
                print(f"Resent {sent}/{len(resolved)}")
        finally:
            try:
                smtp.quit()
            except Exception:
                pass
        return 0

    # Draw path: load and validate players.
    players = load_players(args.players)
    validate_players(players)
    assignments = build_assignments(players, seed=args.seed)
    by_name = {p.name.lower(): p for p in players}

    # Build all emails first (validates the template against the first pair).
    emails = []
    for giver_name, receiver_name in assignments.items():
        giver = by_name[giver_name.lower()]
        msg = render_email(subject, template, giver_name, receiver_name, event,
                           smtp_cfg["sender_name"], smtp_cfg["user"], giver.email)
        emails.append((msg, giver_name))

    outbox_dir = args.players.parent / "outbox"

    if args.send:
        # Always write the assignments file before connecting, so a partial
        # send can be resumed with --resend.
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        assignments_path = args.players.parent / f"assignments-{stamp}.json"
        save_assignments(assignments, players, assignments_path)
        sent = 0
        try:
            password = get_password()
            smtp = connect_smtp(smtp_cfg, password)
            try:
                for i, (msg, _) in enumerate(emails, start=1):
                    smtp.send_message(msg)
                    sent = i
                    print(f"Sent {i}/{len(emails)}")
            finally:
                try:
                    smtp.quit()
                except Exception:
                    pass
        except Exception as e:
            unsent = sorted(giver for _, giver in emails[sent:])
            names = " ".join(f'"{n}"' for n in unsent)
            print(
                f"Error: sent {sent}/{len(emails)}; assignments saved to {assignments_path}; "
                f"missing givers: {', '.join(unsent)}; "
                f"use: python3 secret_santa.py --resend {names} --assignments {assignments_path} ({e})",
                file=sys.stderr,
            )
            return 1
        return 0

    write_outbox(emails, outbox_dir)
    print(f"{len(emails)} emails written to outbox/")

    if args.save_assignments:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = args.players.parent / f"assignments-{stamp}.json"
        save_assignments(assignments, players, path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
