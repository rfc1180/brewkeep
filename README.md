# brewkeep

[![CI](https://github.com/rfc1180/brewkeep/actions/workflows/ci.yml/badge.svg)](https://github.com/rfc1180/brewkeep/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Safe macOS Homebrew auto-updater and `launchd` schedule manager with package exclusions, dry-run previews, structured JSONL logs, and zero external dependencies.

## Problem & Solution

Running `brew upgrade` unattended can unexpectedly upgrade databases, language runtimes, or GUI apps you want to hold back, while hand-writing `~/Library/LaunchAgents/*.plist` files is tedious and error-prone.

`brewkeep` wraps `brew outdated --json=v2` and `brew upgrade` with:
- Explicit `--exclude` lists (plus automatic respect for pinned formulae)
- `--dry-run` previews and `--json` output for scripting
- Append-only JSONL run logs via `--log-file`
- One-command `launchd` schedule installation, inspection, and removal

## Installation

```bash
# Try instantly without installing (requires uv)
uvx --from git+https://github.com/rfc1180/brewkeep.git brewkeep --help

# Or install permanently
pip install git+https://github.com/rfc1180/brewkeep.git@v0.1.0
```

## Quick Start

```bash
# Check outdated formulae and casks
brewkeep check --exclude postgresql@16,node

# Preview an update run without changing anything
brewkeep run --dry-run --exclude postgresql@16 --cleanup

# Run updates and append structured JSONL logs
brewkeep run --exclude postgresql@16 --cleanup --log-file ~/Library/Logs/brewkeep.jsonl

# Install a daily 09:00 launchd agent
brewkeep schedule install --cadence daily --hour 9 --minute 0 --exclude postgresql@16 --cleanup

# Check or remove the schedule
brewkeep schedule status
brewkeep schedule remove
```

## Commands & Options

| Command | Key Options | Description |
| --- | --- | --- |
| `brewkeep check` | `--exclude pkg1,pkg2`, `--json` | Lists outdated formulae and casks via `brew outdated --json=v2`. |
| `brewkeep run` | `--dry-run`, `--exclude pkg1,pkg2`, `--cleanup`, `--log-file PATH`, `--json` | Upgrades non-excluded, non-pinned packages and optionally runs `brew cleanup`. |
| `brewkeep schedule install` | `--cadence daily\|weekly`, `--hour N`, `--minute N`, `--weekday N`, `--exclude`, `--cleanup`, `--log-file`, `--plist-dir`, `--json` | Generates and loads `~/Library/LaunchAgents/io.rfc1180.brewkeep.plist`. |
| `brewkeep schedule status` | `--plist-dir PATH`, `--label NAME`, `--json` | Reports whether the launchd plist is installed and its trigger interval. |
| `brewkeep schedule remove` | `--plist-dir PATH`, `--label NAME`, `--json` | Unloads and removes the launchd plist. |

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Related

- [cronpeek](https://github.com/rfc1180/cronpeek) — cron expression explainer & crontab collision detector
- [portkill](https://github.com/rfc1180/portkill) — inspect listening ports with project directory & free them safely

## License

MIT
