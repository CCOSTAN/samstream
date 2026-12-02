# Contributing to Samstream

Thanks for helping. Bug reports from real TVs are the most valuable thing here, since
Samsung behaves differently by model year.

By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
Security problems go through [SECURITY.md](SECURITY.md), not public issues.

## Reporting a bug or asking for a feature

Open an [issue](https://github.com/Mrslimon/samstream/issues/new/choose) and fill in the
form. For a bug, the TV model and year, the Samstream version and the Home Assistant log
around the failure are usually what makes it fixable. Remove tokens and PINs from logs
before pasting.

Reports that a model works (or does not) are useful too; the supported-devices table is
built from them.

## Sending a change

1. For anything bigger than a small fix, open an issue first so we agree on the approach.
2. Fork, branch from `main`, keep the change focused.
3. Run the checks below.
4. Open a pull request and fill in the template.

### Layout

| Path | What |
|---|---|
| `custom_components/samstream/` | Home Assistant integration |
| `lib/aiosamstream/` | Protocol library (TV control, local control, sdb, signing) |
| `tv-app/` | Tizen web app and native notifier |
| `card/` | Optional Lovelace card |
| `tests/` | Integration tests |

### Checks

```sh
uv sync
uv run pytest lib/aiosamstream/tests
uv run ruff check . && uv run mypy lib/aiosamstream/src

cd tv-app && npm install
npm run typecheck && npm test && npm run build
```

Integration tests need Home Assistant, which does not install on native Windows. Run
`uv sync --all-groups && uv run pytest` in WSL or Linux, or let CI do it. CI must be green
before a change is merged.

### Style

- Python: ruff and mypy settings are in `pyproject.toml`; code is fully typed and async.
- Add or update tests for behavior changes.
- Add a line to [CHANGELOG.md](CHANGELOG.md) for anything a user would notice.
- Never commit tokens, certificates, `.env` files or real TV identifiers.
- One logical change per commit, with a message that says why.

## Licensing

Contributions are licensed under the project's [Apache 2.0](LICENSE) license.
