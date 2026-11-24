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
give to, separated by `;`.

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
| `--preview` | Print one sample email with fake names and exit |
| `--send` | Actually send the emails (default is a dry run) |
| `--save-assignments` | Also write `assignments-YYYYMMDD-HHMMSS.json` |
| `--resend NAME --assignments FILE` | Resend one player's email from a saved assignments file |

## Assignments file

`--save-assignments` writes a JSON file with the giver→receiver mapping and
player emails. **Do not open it** — it reveals every pair. It exists only so
the organiser can resend a lost email with `--resend`.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
