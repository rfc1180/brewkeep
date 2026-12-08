"""Unit tests for brewkeep."""

from __future__ import annotations

import contextlib
import io
import json
import plistlib
import tempfile
import unittest
from pathlib import Path
from typing import List, Sequence

from brewkeep.cli import main
from brewkeep.core import (
    CommandResult,
    check_outdated,
    install_schedule,
    parse_outdated_json,
    remove_schedule,
    run_updates,
    schedule_status,
)

SAMPLE_OUTDATED = json.dumps(
    {
        "formulae": [
            {
                "name": "jq",
                "installed_versions": ["1.7.0"],
                "current_version": "1.7.1",
                "pinned": False,
            },
            {
                "name": "postgresql@16",
                "installed_versions": ["16.2"],
                "current_version": "16.4",
                "pinned": True,
            },
            {
                "name": "ripgrep",
                "installed_versions": ["14.0.0"],
                "current_version": "14.1.0",
                "pinned": False,
            },
        ],
        "casks": [
            {
                "name": "iterm2",
                "installed_versions": ["3.5.0"],
                "current_version": "3.5.5",
            }
        ],
    }
)


class BrewkeepTests(unittest.TestCase):
    def test_parse_outdated_json_marks_excluded_and_pinned(self) -> None:
        pkgs = parse_outdated_json(SAMPLE_OUTDATED, exclude=["ripgrep"])
        self.assertEqual(len(pkgs), 4)
        by_name = {p.name: p for p in pkgs}
        self.assertTrue(by_name["ripgrep"].excluded)
        self.assertTrue(by_name["postgresql@16"].pinned)
        self.assertEqual(by_name["iterm2"].kind, "cask")
        self.assertFalse(by_name["jq"].excluded)

    def test_run_updates_dry_run_skips_excluded_and_pinned(self) -> None:
        calls: List[List[str]] = []

        def fake_runner(cmd: Sequence[str]) -> CommandResult:
            calls.append(list(cmd))
            if cmd[:2] == ["brew", "outdated"]:
                return CommandResult(0, stdout=SAMPLE_OUTDATED)
            raise AssertionError(f"Unexpected command during dry-run: {cmd}")

        res = run_updates(
            exclude=["ripgrep"],
            dry_run=True,
            cleanup=True,
            runner=fake_runner,
        )
        self.assertTrue(res.ok)
        self.assertTrue(res.dry_run)
        self.assertEqual(res.upgraded, ["jq", "iterm2"])
        self.assertEqual(len(res.skipped), 2)
        self.assertTrue(res.cleanup_ran)
        self.assertEqual(len(calls), 1)
        self.assertIn(["brew", "upgrade", "jq"], res.commands)
        self.assertIn(["brew", "upgrade", "--cask", "iterm2"], res.commands)
        self.assertIn(["brew", "cleanup"], res.commands)

    def test_run_updates_executes_and_writes_jsonl_log(self) -> None:
        calls: List[List[str]] = []

        def fake_runner(cmd: Sequence[str]) -> CommandResult:
            calls.append(list(cmd))
            if cmd[:2] == ["brew", "outdated"]:
                return CommandResult(0, stdout=SAMPLE_OUTDATED)
            return CommandResult(0, stdout="ok")

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "logs" / "brewkeep.jsonl"
            res = run_updates(
                exclude=["ripgrep"],
                dry_run=False,
                cleanup=True,
                log_file=log_path,
                runner=fake_runner,
            )
            self.assertTrue(res.ok)
            self.assertEqual(res.upgraded, ["jq", "iterm2"])
            self.assertTrue(log_path.exists())
            lines = log_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            logged = json.loads(lines[0])
            self.assertEqual(logged["upgraded"], ["jq", "iterm2"])
            self.assertEqual(len(calls), 4)

    def test_schedule_install_status_remove_in_custom_plist_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plist_dir = Path(tmp)
            info = install_schedule(
                cadence="weekly",
                hour=8,
                minute=30,
                weekday=2,
                exclude=["node,python"],
                cleanup=True,
                plist_dir=plist_dir,
            )
            self.assertTrue(info.installed)
            plist_file = Path(info.plist_path)
            self.assertTrue(plist_file.exists())

            with plist_file.open("rb") as fh:
                parsed = plistlib.load(fh)
            self.assertEqual(parsed["StartCalendarInterval"], {"Hour": 8, "Minute": 30, "Weekday": 2})
            self.assertIn("--cleanup", parsed["ProgramArguments"])
            self.assertIn("node,python", parsed["ProgramArguments"])

            status = schedule_status(plist_dir=plist_dir)
            self.assertTrue(status.installed)
            self.assertEqual(status.cadence, "weekly")

            removed, _ = remove_schedule(plist_dir=plist_dir)
            self.assertTrue(removed)
            self.assertFalse(schedule_status(plist_dir=plist_dir).installed)

    def test_cli_check_and_run_json_output(self) -> None:
        def fake_runner(cmd: Sequence[str]) -> CommandResult:
            if cmd[:2] == ["brew", "outdated"]:
                return CommandResult(0, stdout=SAMPLE_OUTDATED)
            return CommandResult(0)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["check", "--exclude", "iterm2", "--json"], runner=fake_runner)
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(len(data), 4)
        self.assertTrue(any(item["name"] == "iterm2" and item["excluded"] for item in data))

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = main(["run", "--dry-run", "--exclude", "ripgrep", "--json"], runner=fake_runner)
        self.assertEqual(rc2, 0)
        run_data = json.loads(buf2.getvalue())
        self.assertTrue(run_data["ok"])
        self.assertEqual(run_data["upgraded"], ["jq", "iterm2"])


if __name__ == "__main__":
    unittest.main()
