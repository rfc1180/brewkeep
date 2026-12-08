"""brewkeep — Safe macOS Homebrew auto-updater and launchd schedule manager."""

from .core import (
    DEFAULT_LABEL,
    OutdatedPackage,
    RunResult,
    ScheduleInfo,
    check_outdated,
    install_schedule,
    parse_outdated_json,
    remove_schedule,
    run_updates,
    schedule_status,
)

__all__ = [
    "DEFAULT_LABEL",
    "OutdatedPackage",
    "RunResult",
    "ScheduleInfo",
    "check_outdated",
    "install_schedule",
    "parse_outdated_json",
    "remove_schedule",
    "run_updates",
    "schedule_status",
]
__version__ = "0.1.0"
