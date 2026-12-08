"""Core Homebrew update and launchd schedule management logic."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

DEFAULT_LABEL = "io.rfc1180.brewkeep"
DEFAULT_PLIST_DIR = Path.home() / "Library" / "LaunchAgents"


@dataclasses.dataclass
class CommandResult:
    """Result of executing an external command."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[Sequence[str]], CommandResult]


def default_runner(cmd: Sequence[str]) -> CommandResult:
    """Run an external command without invoking a shell."""
    proc = subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        check=False,
    )
    return CommandResult(
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


@dataclasses.dataclass
class OutdatedPackage:
    """Single outdated Homebrew formula or cask."""

    name: str
    kind: str  # "formula" or "cask"
    installed_versions: List[str]
    current_version: str
    pinned: bool = False
    excluded: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class RunResult:
    """Structured outcome of a brewkeep update run."""

    timestamp: str
    dry_run: bool
    upgraded: List[str]
    skipped: List[Dict[str, str]]
    failed: List[Dict[str, str]]
    cleanup_ran: bool
    commands: List[List[str]]

    @property
    def ok(self) -> bool:
        return len(self.failed) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "dry_run": self.dry_run,
            "ok": self.ok,
            "upgraded": self.upgraded,
            "skipped": self.skipped,
            "failed": self.failed,
            "cleanup_ran": self.cleanup_ran,
            "commands": self.commands,
        }


@dataclasses.dataclass
class ScheduleInfo:
    """State of a brewkeep launchd schedule."""

    label: str
    plist_path: str
    installed: bool
    cadence: Optional[str] = None
    calendar_interval: Optional[Dict[str, int]] = None
    program_arguments: Optional[List[str]] = None

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


def normalize_excludes(raw: Optional[Iterable[str]]) -> List[str]:
    """Normalize comma-separated or iterable package exclusion names."""
    if not raw:
        return []
    result: List[str] = []
    seen = set()
    for item in raw:
        for part in str(item).split(","):
            name = part.strip()
            if name and name not in seen:
                seen.add(name)
                result.append(name)
    return result


def parse_outdated_json(
    raw_json: str,
    exclude: Optional[Iterable[str]] = None,
) -> List[OutdatedPackage]:
    """Parse output of `brew outdated --json=v2`."""
    data = json.loads(raw_json or "{}")
    excluded_set = set(normalize_excludes(exclude))
    packages: List[OutdatedPackage] = []

    for item in data.get("formulae", []):
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        installed = [str(v) for v in item.get("installed_versions", [])]
        current = str(item.get("current_version", ""))
        pinned = bool(item.get("pinned", False))
        packages.append(
            OutdatedPackage(
                name=name,
                kind="formula",
                installed_versions=installed,
                current_version=current,
                pinned=pinned,
                excluded=name in excluded_set,
            )
        )

    for item in data.get("casks", []):
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        installed = [str(v) for v in item.get("installed_versions", [])]
        current = str(item.get("current_version", ""))
        packages.append(
            OutdatedPackage(
                name=name,
                kind="cask",
                installed_versions=installed,
                current_version=current,
                pinned=False,
                excluded=name in excluded_set,
            )
        )

    return packages


def check_outdated(
    exclude: Optional[Iterable[str]] = None,
    runner: Runner = default_runner,
    brew_bin: str = "brew",
) -> List[OutdatedPackage]:
    """Query Homebrew for outdated formulae and casks."""
    res = runner([brew_bin, "outdated", "--json=v2"])
    if res.returncode != 0:
        msg = (res.stderr or res.stdout or "brew outdated failed").strip()
        raise RuntimeError(f"brew outdated failed (exit {res.returncode}): {msg}")
    return parse_outdated_json(res.stdout, exclude=exclude)


def _append_log(log_file: Optional[Path], result: RunResult) -> None:
    if not log_file:
        return
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")


def run_updates(
    exclude: Optional[Iterable[str]] = None,
    dry_run: bool = False,
    cleanup: bool = False,
    log_file: Optional[Path] = None,
    runner: Runner = default_runner,
    brew_bin: str = "brew",
) -> RunResult:
    """Check outdated packages and upgrade all non-excluded, non-pinned ones."""
    packages = check_outdated(exclude=exclude, runner=runner, brew_bin=brew_bin)
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat()

    upgraded: List[str] = []
    skipped: List[Dict[str, str]] = []
    failed: List[Dict[str, str]] = []
    commands: List[List[str]] = []

    formulae_to_upgrade: List[str] = []
    casks_to_upgrade: List[str] = []

    for pkg in packages:
        if pkg.excluded:
            skipped.append({"name": pkg.name, "kind": pkg.kind, "reason": "excluded"})
        elif pkg.pinned:
            skipped.append({"name": pkg.name, "kind": pkg.kind, "reason": "pinned"})
        elif pkg.kind == "formula":
            formulae_to_upgrade.append(pkg.name)
        else:
            casks_to_upgrade.append(pkg.name)

    def _upgrade_group(names: List[str], is_cask: bool) -> None:
        if not names:
            return
        cmd = [brew_bin, "upgrade"]
        if is_cask:
            cmd.append("--cask")
        cmd.extend(names)
        commands.append(cmd)
        if dry_run:
            upgraded.extend(names)
            return
        res = runner(cmd)
        if res.returncode == 0:
            upgraded.extend(names)
        else:
            err = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
            for name in names:
                failed.append({"name": name, "error": err})

    _upgrade_group(formulae_to_upgrade, is_cask=False)
    _upgrade_group(casks_to_upgrade, is_cask=True)

    cleanup_ran = False
    if cleanup:
        cleanup_cmd = [brew_bin, "cleanup"]
        commands.append(cleanup_cmd)
        if dry_run:
            cleanup_ran = True
        else:
            res = runner(cleanup_cmd)
            if res.returncode == 0:
                cleanup_ran = True
            else:
                failed.append(
                    {
                        "name": "brew cleanup",
                        "error": (res.stderr or res.stdout or f"exit {res.returncode}").strip(),
                    }
                )

    result = RunResult(
        timestamp=timestamp,
        dry_run=dry_run,
        upgraded=upgraded,
        skipped=skipped,
        failed=failed,
        cleanup_ran=cleanup_ran,
        commands=commands,
    )
    _append_log(log_file, result)
    return result


def build_plist_payload(
    cadence: str = "daily",
    hour: int = 9,
    minute: int = 0,
    weekday: int = 1,
    exclude: Optional[Iterable[str]] = None,
    cleanup: bool = False,
    log_file: Optional[Path] = None,
    label: str = DEFAULT_LABEL,
    executable: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a valid macOS launchd plist dictionary."""
    if cadence not in ("daily", "weekly"):
        raise ValueError(f"Unsupported cadence: {cadence!r} (use 'daily' or 'weekly')")
    if not (0 <= hour <= 23):
        raise ValueError(f"Hour must be 0..23, got {hour}")
    if not (0 <= minute <= 59):
        raise ValueError(f"Minute must be 0..59, got {minute}")
    if cadence == "weekly" and not (0 <= weekday <= 7):
        raise ValueError(f"Weekday must be 0..7, got {weekday}")

    exe = executable or shutil.which("brewkeep")
    if exe:
        program_args = [exe, "run"]
    else:
        program_args = [sys.executable, "-m", "brewkeep.cli", "run"]

    excludes = normalize_excludes(exclude)
    if excludes:
        program_args.extend(["--exclude", ",".join(excludes)])
    if cleanup:
        program_args.append("--cleanup")
    if log_file:
        program_args.extend(["--log-file", str(log_file)])

    calendar: Dict[str, int] = {"Hour": hour, "Minute": minute}
    if cadence == "weekly":
        calendar["Weekday"] = weekday

    out_log = str(log_file) if log_file else str(Path.home() / "Library" / "Logs" / "brewkeep.log")

    return {
        "Label": label,
        "ProgramArguments": program_args,
        "StartCalendarInterval": calendar,
        "StandardOutPath": out_log,
        "StandardErrorPath": out_log,
        "EnvironmentVariables": {
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        },
        "RunAtLoad": False,
    }


def _plist_path(plist_dir: Optional[Path], label: str) -> Path:
    base = Path(plist_dir) if plist_dir is not None else DEFAULT_PLIST_DIR
    return base / f"{label}.plist"


def _should_use_launchctl(plist_dir: Optional[Path], use_launchctl: Optional[bool]) -> bool:
    if use_launchctl is not None:
        return use_launchctl
    # Avoid touching the real system launchd when writing to a custom directory or non-macOS.
    return plist_dir is None and sys.platform == "darwin"


def install_schedule(
    cadence: str = "daily",
    hour: int = 9,
    minute: int = 0,
    weekday: int = 1,
    exclude: Optional[Iterable[str]] = None,
    cleanup: bool = False,
    log_file: Optional[Path] = None,
    plist_dir: Optional[Path] = None,
    label: str = DEFAULT_LABEL,
    use_launchctl: Optional[bool] = None,
    runner: Runner = default_runner,
) -> ScheduleInfo:
    """Write the launchd plist and optionally load it with launchctl."""
    path = _plist_path(plist_dir, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_plist_payload(
        cadence=cadence,
        hour=hour,
        minute=minute,
        weekday=weekday,
        exclude=exclude,
        cleanup=cleanup,
        log_file=log_file,
        label=label,
    )
    with path.open("wb") as fh:
        plistlib.dump(payload, fh, fmt=plistlib.FMT_XML, sort_keys=True)

    if _should_use_launchctl(plist_dir, use_launchctl):
        runner(["launchctl", "unload", str(path)])
        res = runner(["launchctl", "load", str(path)])
        if res.returncode != 0:
            msg = (res.stderr or res.stdout or "launchctl load failed").strip()
            raise RuntimeError(f"launchctl load failed: {msg}")

    return ScheduleInfo(
        label=label,
        plist_path=str(path),
        installed=True,
        cadence=cadence,
        calendar_interval=payload["StartCalendarInterval"],
        program_arguments=payload["ProgramArguments"],
    )


def schedule_status(
    plist_dir: Optional[Path] = None,
    label: str = DEFAULT_LABEL,
) -> ScheduleInfo:
    """Inspect whether a brewkeep launchd schedule is installed."""
    path = _plist_path(plist_dir, label)
    if not path.exists():
        return ScheduleInfo(label=label, plist_path=str(path), installed=False)
    with path.open("rb") as fh:
        payload = plistlib.load(fh)
    interval = payload.get("StartCalendarInterval") or {}
    cadence = "weekly" if "Weekday" in interval else "daily"
    return ScheduleInfo(
        label=str(payload.get("Label", label)),
        plist_path=str(path),
        installed=True,
        cadence=cadence,
        calendar_interval=interval,
        program_arguments=list(payload.get("ProgramArguments", [])),
    )


def remove_schedule(
    plist_dir: Optional[Path] = None,
    label: str = DEFAULT_LABEL,
    use_launchctl: Optional[bool] = None,
    runner: Runner = default_runner,
) -> Tuple[bool, Path]:
    """Unload (if active) and delete the launchd plist."""
    path = _plist_path(plist_dir, label)
    if not path.exists():
        return False, path
    if _should_use_launchctl(plist_dir, use_launchctl):
        runner(["launchctl", "unload", str(path)])
    path.unlink()
    return True, path
