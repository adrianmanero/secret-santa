# Secret Santa

Draws a random Secret Santa and emails each player who they give a gift to, from a local web page
or from the terminal. Nobody, not even the organiser, sees the pairs.

- The draw is a random single cycle (each player gives to the next, the last to the first), so
  nobody gets themselves and there are no closed pairs.
- `exclude` lets a player skip someone (e.g. a partner).
- Any event value left empty (e.g. no budget) removes the message lines that use it.
- The password comes from `SECRET_SANTA_SMTP_PASSWORD`, else `password` in `config.ini` (optional,
  plain text), else the UI's password field or a terminal prompt.

## Setup

Standard library only. `uv sync` creates `.venv` with Python 3.12 (see `.python-version`);
`secret_santa.py` switches to that venv by itself, so `python3 secret_santa.py` and
`./secret_santa.py` both use it. Without `uv`, any Python 3.9+ works.

```sh
uv sync
```

Your game lives in `data/` (git-ignored: settings with the password, players, message, draws and
outbox). The first run creates it by copying `examples/`; edit those copies, or use the web UI.

## Web UI

```sh
python3 secret_santa.py --ui
```

Opens a local page (only reachable from this computer) to add players or import a CSV, fill in the
event, edit the message, preview it with fake names, do a test run and send. "Save to files" writes
`data/players.csv`, `data/config.ini` (password included) and `data/message.txt`, creating `data/` if
needed. `--no-browser` prints the
address instead of opening it. Stop it with Ctrl+C.

## Terminal

1. Run it once to create `data/` from `examples/`, then edit `data/config.ini`,
   `data/players.csv` and `data/message.txt`:

   ```sh
   python3 secret_santa.py
   ```

2. Check the message with a fake sample:

   ```sh
   python3 secret_santa.py --preview
   ```

3. Test run: writes one `.eml` per player to `data/outbox/` and sends nothing:

   ```sh
   python3 secret_santa.py
   ```

4. Send for real:

   ```sh
   export SECRET_SANTA_SMTP_PASSWORD='your-app-password'
   python3 secret_santa.py --send
   ```

## Gmail app password

Gmail does not accept your normal account password. Enable 2-factor
authentication, then create an **app password** (Google Account → Security →
App passwords) and use that as the password (in `config.ini`, the UI or `SECRET_SANTA_SMTP_PASSWORD`).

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

A placeholder whose value is set but empty is optional: every body line that uses it is left out.
For no budget, write `budget =` in `config.ini` (or tick "No budget" in the UI) and the line
`Your budget is $budget.` disappears. Removing the key altogether is still an error, so typos are
caught.

### `config.ini`

```ini
[smtp]
host = smtp.gmail.com
port = 587
user = you@example.com
sender_name = Secret Santa
password =

[event]
event_name = 2026 Holiday Party
budget = $50
date = 2026-12-24
```

`host` (default `smtp.gmail.com`), `port` (default `587`) and `sender_name`
(default `Secret Santa`) are optional. `user` is required. `[event]` is free
key/values used as template placeholders. `password` is optional and stored as
plain text (`data/` is git-ignored); `SECRET_SANTA_SMTP_PASSWORD` overrides it.

## Options

| Option | Description |
| ------ | ----------- |
| `--players FILE` | Players CSV (default: `data/players.csv`) |
| `--template FILE` | Email template (default: `data/message.txt`) |
| `--config FILE` | Config file (default: `data/config.ini`) |
| `--seed N` | Random seed for reproducible assignments (tests only) |
| `--ui` | Open the web UI (`--no-browser` to only print its address) |
| `--preview` | Print one sample email with fake names and exit (no players.csv needed) |
| `--send` | Actually send the emails (default is a dry run) |
| `--save-assignments` | Also write `assignments/assignments-YYYYMMDD-HHMMSS.json` |
| `--resend NAME [NAME ...] --assignments FILE` | Resend one or more players' emails from a saved assignments file (no players.csv needed) |

## Output files

For the draw path (`--send` or the default dry run), `outbox/` and
`assignments/assignments-YYYYMMDD-HHMMSS.json` are written **next to the players
file in use** (`--players`), so in `data/` by default. `--send` always writes the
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
| `examples/` | Starting `config.ini`, `players.csv` and `message.txt` |
| `data/` | Your game, git-ignored: `config.ini`, `players.csv`, `message.txt`, `assignments/`, `outbox/` |
| `src/secret_santa/config.py` | `config.ini`: SMTP account and event values |
| `src/secret_santa/players.py` | `players.csv`: loading and validation |
| `src/secret_santa/draw.py` | The draw (random single cycle with exclusions) |
| `src/secret_santa/messages.py` | `message.txt` template and email rendering |
| `src/secret_santa/mailer.py` | Password and SMTP delivery |
| `src/secret_santa/storage.py` | `outbox/` and the saved assignments files |
| `src/secret_santa/service.py` | Draw, test run and send flows shared by the terminal and the UI |
| `src/secret_santa/cli.py` | Command line options |
| `src/secret_santa/web.py`, `src/secret_santa/static/` | Local web UI |
| `tests/` | Unit and end-to-end tests; email delivery is always mocked |

## Development

```sh
uv run python -m unittest
uv run ruff check --extend-select I,EXE --fix . && uv run ruff format .
```

`ruff.toml` extends the shared config in `~/Documents/ruff.toml`.
