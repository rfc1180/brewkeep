"""Command-line interface for brewkeep."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from .core import (
    DEFAULT_LABEL,
    Runner,
    check_outdated,
    default_runner,
    install_schedule,
    remove_schedule,
    run_updates,
    schedule_status,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brewkeep",
        description="Safe macOS Homebrew auto-updater and launchd schedule manager.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_check = subparsers.add_parser("check", help="List outdated Homebrew formulae and casks.")
    p_check.add_argument("--exclude", action="append", default=[], help="Comma-separated packages to exclude.")
    p_check.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_run = subparsers.add_parser("run", help="Upgrade non-excluded outdated packages.")
    p_run.add_argument("--dry-run", action="store_true", help="Show planned upgrades without executing them.")
    p_run.add_argument("--exclude", action="append", default=[], help="Comma-separated packages to exclude.")
    p_run.add_argument("--cleanup", action="store_true", help="Run `brew cleanup` after upgrading.")
    p_run.add_argument("--log-file", type=Path, default=None, help="Append JSONL run summary to this file.")
    p_run.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_sched = subparsers.add_parser("schedule", help="Manage macOS launchd schedule.")
    sched_sub = p_sched.add_subparsers(dest="schedule_action", required=True)

    p_inst = sched_sub.add_parser("install", help="Install a daily or weekly launchd agent.")
    p_inst.add_argument("--cadence", choices=["daily", "weekly"], default="daily", help="Run cadence.")
    p_inst.add_argument("--hour", type=int, default=9, help="Hour of day (0-23).")
    p_inst.add_argument("--minute", type=int, default=0, help="Minute of hour (0-59).")
    p_inst.add_argument("--weekday", type=int, default=1, help="Day of week for weekly cadence (0=Sun..7=Sun).")
    p_inst.add_argument("--exclude", action="append", default=[], help="Comma-separated packages to exclude.")
    p_inst.add_argument("--cleanup", action="store_true", help="Include --cleanup in scheduled runs.")
    p_inst.add_argument("--log-file", type=Path, default=None, help="Log file path for scheduled runs.")
    p_inst.add_argument("--plist-dir", type=Path, default=None, help="Override LaunchAgents directory.")
    p_inst.add_argument("--label", default=DEFAULT_LABEL, help="launchd job label.")
    p_inst.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_stat = sched_sub.add_parser("status", help="Show current launchd schedule status.")
    p_stat.add_argument("--plist-dir", type=Path, default=None, help="Override LaunchAgents directory.")
    p_stat.add_argument("--label", default=DEFAULT_LABEL, help="launchd job label.")
    p_stat.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    p_rem = sched_sub.add_parser("remove", help="Remove the installed launchd schedule.")
    p_rem.add_argument("--plist-dir", type=Path, default=None, help="Override LaunchAgents directory.")
    p_rem.add_argument("--label", default=DEFAULT_LABEL, help="launchd job label.")
    p_rem.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")

    return parser


def main(argv: Optional[Sequence[str]] = None, runner: Runner = default_runner) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "check":
            packages = check_outdated(exclude=args.exclude, runner=runner)
            if args.as_json:
                print(json.dumps([p.to_dict() for p in packages], indent=2))
            else:
                if not packages:
                    print("All Homebrew packages are up to date.")
                else:
                    for p in packages:
                        flags: List[str] = []
                        if p.pinned:
                            flags.append("pinned")
                        if p.excluded:
                            flags.append("excluded")
                        suffix = f" [{' '.join(flags)}]" if flags else ""
                        installed = ",".join(p.installed_versions) or "?"
                        print(f"{p.kind:7s}  {p.name:24s}  {installed} -> {p.current_version}{suffix}")
            return 0

        if args.command == "run":
            result = run_updates(
                exclude=args.exclude,
                dry_run=args.dry_run,
                cleanup=args.cleanup,
                log_file=args.log_file,
                runner=runner,
            )
            if args.as_json:
                print(json.dumps(result.to_dict(), indent=2))
            else:
                mode = "[DRY-RUN] " if result.dry_run else ""
                print(f"{mode}Upgraded ({len(result.upgraded)}): {', '.join(result.upgraded) or 'none'}")
                if result.skipped:
                    skipped_str = ", ".join(f"{s['name']} ({s['reason']})" for s in result.skipped)
                    print(f"{mode}Skipped ({len(result.skipped)}): {skipped_str}")
                if result.cleanup_ran:
                    print(f"{mode}Cleanup: completed")
                if result.failed:
                    for f in result.failed:
                        print(f"ERROR {f['name']}: {f['error']}", file=sys.stderr)
            return 0 if result.ok else 1

        if args.command == "schedule":
            if args.schedule_action == "install":
                info = install_schedule(
                    cadence=args.cadence,
                    hour=args.hour,
                    minute=args.minute,
                    weekday=args.weekday,
                    exclude=args.exclude,
                    cleanup=args.cleanup,
                    log_file=args.log_file,
                    plist_dir=args.plist_dir,
                    label=args.label,
                    runner=runner,
                )
                if args.as_json:
                    print(json.dumps(info.to_dict(), indent=2))
                else:
                    print(f"Installed {info.cadence} schedule at {info.plist_path}")
                return 0

            if args.schedule_action == "status":
                info = schedule_status(plist_dir=args.plist_dir, label=args.label)
                if args.as_json:
                    print(json.dumps(info.to_dict(), indent=2))
                else:
                    if info.installed:
                        print(f"Installed ({info.cadence}): {info.plist_path} {info.calendar_interval}")
                    else:
                        print(f"Not installed: {info.plist_path}")
                return 0

            if args.schedule_action == "remove":
                removed, path = remove_schedule(
                    plist_dir=args.plist_dir,
                    label=args.label,
                    runner=runner,
                )
                if args.as_json:
                    print(json.dumps({"removed": removed, "plist_path": str(path)}, indent=2))
                else:
                    if removed:
                        print(f"Removed schedule: {path}")
                    else:
                        print(f"No schedule found at: {path}")
                return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
