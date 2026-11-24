# Agent rules for SecretSanta

- Read the task file you were given and do only what it asks.
- Python standard library only; must run with the system `python3` (3.9). No `tomllib`, no `match`, no `X | Y` type unions at runtime (use `from __future__ import annotations`).
- Never send real emails. Never run the script with `--send`. Never read or print `credentials.json` or any password.
- Never start, stop or reconfigure local model servers.
- If something blocks you, retry once (max 10 minutes), then stop and write the problem in your final answer.
- Run `python3 -m unittest discover -s tests -v` before finishing; all tests must pass.
- Commit at the end with Conventional Commits 1.0.0 messages (one logical change per commit). Do not push.
