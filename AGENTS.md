# Agent rules for secret-santa

- Read the task file you were given and do only what it asks.
- Code lives in the `src/secret_santa/` package (one module per concern, see README); `secret_santa.py` is only the entry point.
- `data/` is the user's own game (settings with the password, real players, draws). Never read, change or commit it; use `examples/` or temporary folders instead.
- Python standard library only; must run with the system `python3` (3.9). No `tomllib`, no `match`, no `X | Y` type unions at runtime (use `from __future__ import annotations`).
- Never send real emails. Never run the script with `--send`. Never read or print `credentials.json`, `data/config.ini` or any password.
- Never start, stop or reconfigure local model servers.
- If something blocks you, retry once (max 10 minutes), then stop and write the problem in your final answer.
- Python: after changing any Python code, format and lint it with Ruff using the config at
  `/Users/adrianmanero/Documents/ruff.toml` (picked up automatically for files under `~/Documents`; elsewhere pass
  `--config /Users/adrianmanero/Documents/ruff.toml`):
  `uvx ruff check --extend-select I,EXE --fix <files>` then `uvx ruff format <files>`. Finish with zero warnings.
  `I` sorts imports in PEP 8 order (standard library, then third-party, then local, one blank line between groups);
  `EXE` means a file with a shebang must be executable (`chmod +x`, committed with that mode).
- Run `python3 -m unittest` from the project root before finishing; all tests must pass.
- Commit at the end with Conventional Commits 1.0.0 messages (one logical change per commit). Do not push.
