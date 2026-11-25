# Secret Santa

A small, safe CLI that draws a random single-cycle Secret Santa assignment over
your players and emails each player their assignment.

- Assignment is a random single cycle (each player gives to the next, last to
  first), so nobody gets themselves and there are no closed pairs.
- `exclude` in the CSV lets a player skip a partner/spouse (`;`-separated).
- The default mode is a **dry run**: emails are written to `outbox/` and no
  names are printed. `--send` actually sends.
- The organiser's password is never stored in a file: it is read from the
  `SECRET_SANTA_SMTP_PASSWORD` environment variable, or prompted for with
  `getpass`.

## Quick start

1. Copy the example files and edit them:

   ```sh
   cp config.example.ini config.ini
   cp players.example.csv players.csv
   ```

2. Edit `config.ini` (SMTP user, event values) and `players.csv` (your players).

3. Check the template with a fake sample:

   ```sh
   python3 secret_santa.py --preview
   ```

4. Dry run — writes one `.eml` per player to `outbox/`:

   ```sh
   python3 secret_santa.py
   ```

5. Send for real:

   ```sh
   export SECRET_SANTA_SMTP_PASSWORD='your-app-password'
   python3 secret_santa.py --send
   ```

## Gmail app password

Gmail does not accept your normal account password. Enable 2-factor
authentication, then create an **app password** (Google Account → Security →
App passwords) and use that as the password in `SECRET_SANTA_SMTP_PASSWORD`.

## File formats

### `players.csv`

Header `name,email,exclude`. `exclude` is optional: names this player must NOT
give to, separated by `;`. The file is read as UTF-8 (a BOM saved by Excel or
Numbers is fine) and the delimiter is auto-detected as `,` or `;` (Excel in
some locales saves `;`).

```csv
name,email,exclude
Alice,alice@example.com,
Bob,bob@example.com,
Dave,dave@example.com,Alice
```

### `message.txt`

First line `Subject: ...`, a blank line, then the body. Placeholders use
`string.Template` syntax: `$giver`, `$receiver`, plus every key in the
`[event]` section of the config (e.g. `$budget`, `$date`, `$event_name`).
To write a literal `$` in the template, escape it as `$$` (e.g. `$$50` renders
as `$50`). An unknown placeholder or a malformed `$` sequence is a clear error
before anything is sent.

### `config.ini`

```ini
[smtp]
host = smtp.gmail.com
port = 587
user = you@example.com
sender_name = Secret Santa

[event]
event_name = 2026 Holiday Party
budget = $50
date = 2026-12-24
```

`host` (default `smtp.gmail.com`), `port` (default `587`) and `sender_name`
(default `Secret Santa`) are optional. `user` is required. `[event]` is free
key/values used as template placeholders. The password is **never** in the
file.

## Options

| Option | Description |
| ------ | ----------- |
| `--players FILE` | Players CSV (default: `players.csv` next to the script) |
| `--template FILE` | Email template (default: `message.txt` next to the script) |
| `--config FILE` | Config file (default: `config.ini` next to the script) |
| `--seed N` | Random seed for reproducible assignments (tests only) |
| `--preview` | Print one sample email with fake names and exit (no players.csv needed) |
| `--send` | Actually send the emails (default is a dry run) |
| `--save-assignments` | Also write `assignments-YYYYMMDD-HHMMSS.json` |
| `--resend NAME [NAME ...] --assignments FILE` | Resend one or more players' emails from a saved assignments file (no players.csv needed) |

## Output files

For the draw path (`--send` or the default dry run), `outbox/` and
`assignments-YYYYMMDD-HHMMSS.json` are written **next to the players file in
use** (`--players`), not next to the script. `--send` always writes the
assignments file before connecting; if a send fails halfway, the sent count,
the assignments file path and a `--resend` hint are printed to stderr.
`--resend` does not write any files.

## Assignments file

`--save-assignments` (and `--send`, which always writes one) writes a JSON
file with the giver→receiver mapping and player emails. **Do not open it** —
it reveals every pair. It exists only so the organiser can resend a lost
email with `--resend`.

## Project layout

| Path | Contents |
| ---- | -------- |
| `secret_santa.py` | Entry point (`python3 secret_santa.py` or `./secret_santa.py`) |
| `santa/config.py` | `config.ini`: SMTP account and event values |
| `santa/players.py` | `players.csv`: loading and validation |
| `santa/draw.py` | The draw (random single cycle with exclusions) |
| `santa/messages.py` | `message.txt` template and email rendering |
| `santa/mailer.py` | Password and SMTP delivery |
| `santa/storage.py` | `outbox/` and the saved assignments files |
| `santa/cli.py` | Command line options and the preview, resend and draw flows |
| `tests/` | Unit and end-to-end tests; email delivery is always mocked |

## Development

Standard library only; runs with Python 3.9+.

```sh
python3 -m unittest
uvx ruff check --extend-select I,EXE --fix . && uvx ruff format .
```

`ruff.toml` extends the shared config in `~/Documents/ruff.toml`.
