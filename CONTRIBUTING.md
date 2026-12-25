# Contributing to Antigravity Multi

Thanks for your interest in improving **Antigravity Multi**! Bug reports, docs improvements, and pull requests are welcome.

## Important Guidelines

- Keep the project **zero-dependency** (Python 3.9+ standard library + `tkinter` only).
- **Do not** add features aimed at quota pooling, quota sharing, or bypassing Google's rate limits / Terms of Service.
- Keep logins strictly isolated per profile — never share credentials, cookies, or keyrings across profiles.
- Never commit personal emails, tokens, local paths, or profile data.

## Local Setup

```bash
git clone https://github.com/nitinsingh2006/antigravity-multi.git
cd antigravity-multi
```

Make sure Python 3.9+ and Tkinter are installed (see [README.md](README.md#requirements)).

## Running Checks

Before opening a pull request, run:

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile core.py launcher.py
bash -n setup.sh run.sh
```

## Making Changes

1. Fork the repository and create a branch from `main` (e.g., `fix/short-description` or `feat/short-description`).
2. Keep pull requests focused and small.
3. Add or update unit tests in `tests/test_core.py` for any behavior change in `core.py`.
4. Open a PR describing **what** changed, **why**, and **how you tested it** (include your OS — Linux, macOS, or Windows).

## Reporting Bugs

Please open an issue with:
- Your OS & version (e.g., Ubuntu 24.04, macOS 15, Windows 11)
- Python version (`python3 --version`)
- Whether you were using **Launch App** (Desktop) or **Web Hub** (`agy --hub`)
- Steps to reproduce and any error popup text (redact emails/tokens!)
