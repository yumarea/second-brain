"""Regression checks for closed windows and non-mutating preview paths."""

import contextlib
import datetime as dt
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_periodic_schedule as installer
import run_periodic as runner
from periodic_config import MODES, NAMES, TIMES, ZONE, period_bounds


class PeriodTests(unittest.TestCase):
    def assert_window(self, mode, timestamp, expected_start, expected_end):
        start, end = period_bounds(mode, dt.datetime.fromisoformat(timestamp))
        self.assertEqual(start.isoformat(), expected_start + "+08:00")
        self.assertEqual(end.isoformat(), expected_end + "+08:00")
        self.assertLessEqual(end, dt.datetime.fromisoformat(timestamp))

    def test_daily_boundary(self):
        for time, start, end in (
            ("16:59:59", "2026-11-09", "2026-11-10"),
            ("17:00:00", "2026-11-10", "2026-11-11"),
            ("23:59:59", "2026-11-10", "2026-11-11"),
        ):
            with self.subTest(time=time):
                self.assert_window("daily", f"2026-11-11T{time}+08:00", f"{start}T17:00:00", f"{end}T17:00:00")

    def test_daily_month_year_and_leap_transitions(self):
        for day, previous in (("2026-01-01", "2025-12-31"), ("2024-03-01", "2024-02-29"), ("2025-03-01", "2025-02-28")):
            with self.subTest(day=day):
                self.assert_window("daily", f"{day}T17:00:00+08:00", f"{previous}T17:00:00", f"{day}T17:00:00")

    def test_utc_timestamp_normalized_before_boundary(self):
        self.assert_window("daily", "2026-11-11T09:00:00+00:00", "2026-11-10T17:00:00", "2026-11-11T17:00:00")

    def test_calendar_periods_unchanged(self):
        cases = (
            ("weekly", "2026-01-01", "2025-12-22", "2025-12-29"),
            ("weekly", "2026-11-09", "2026-11-02", "2026-11-09"),
            ("monthly", "2024-03-01", "2024-02-01", "2024-03-01"),
            ("monthly", "2026-01-01", "2025-12-01", "2026-01-01"),
            ("quarterly", "2026-01-01", "2025-10-01", "2026-01-01"),
            ("quarterly", "2024-04-01", "2024-01-01", "2024-04-01"),
            ("yearly", "2025-01-01", "2024-01-01", "2025-01-01"),
        )
        for mode, day, start, end in cases:
            with self.subTest(mode=mode, day=day):
                self.assert_window(mode, f"{day}T00:00:00+08:00", f"{start}T00:00:00", f"{end}T00:00:00")

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            period_bounds("daily", dt.datetime(2026, 11, 11))
        with self.assertRaises(ValueError):
            period_bounds("invalid", dt.datetime.now(ZONE))

    def test_schedule_and_boundary_share_daily_time(self):
        with patch.dict(TIMES, daily={"Hour": 18, "Minute": 15}):
            self.assert_window("daily", "2026-11-11T18:15:00+08:00", "2026-11-10T18:15:00", "2026-11-11T18:15:00")


class PreviewTests(unittest.TestCase):
    def test_correction_candidates_are_in_the_weekly_prompt_only(self):
        now = dt.datetime(2026, 11, 23, 10, tzinfo=ZONE)
        for mode in MODES:
            with self.subTest(mode=mode):
                has_step = "Weekly candidates from user corrections" in runner.prompt(mode, now)
                self.assertEqual(has_step, mode == "weekly")
        weekly_prompt = runner.prompt("weekly", now)
        self.assertIn("'纠正提炼的候选规则' section in the same weekly review", weekly_prompt)
        self.assertIn("under kb/_meta/reviews/", weekly_prompt)
        self.assertIn("including when none qualify", weekly_prompt)
        self.assertIn("Keep all pending candidates out of active rules", weekly_prompt)

    def test_dry_run_has_no_task_or_filesystem_effect(self):
        with tempfile.TemporaryDirectory() as directory:
            output = io.StringIO()
            with patch.object(runner, "ROOT", Path(directory)), patch("sys.argv", ["run_periodic.py", "daily", "--dry-run"]), patch.object(runner.subprocess, "run", side_effect=AssertionError("Task executed")), contextlib.redirect_stdout(output):
                self.assertEqual(runner.main(), 0)
            self.assertIn("(inclusive)", output.getvalue())
            self.assertIn("(exclusive)", output.getvalue())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_check_skips_all_active_cards_without_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            agent_dir = home / "Library/LaunchAgents"
            agent_dir.mkdir(parents=True)
            existing = agent_dir / "com.local.second-brain-periodic-daily.plist"
            existing.write_text("unchanged")
            output = io.StringIO()
            with patch.object(Path, "home", return_value=home), patch.object(installer, "app_automations", return_value=set(NAMES.values())), patch.object(installer.shutil, "which", return_value=None), patch.object(Path, "is_file", return_value=False), patch.object(installer.sys, "platform", "darwin"), patch("sys.argv", ["installer", "--check"]), patch.object(installer.subprocess, "run", side_effect=AssertionError("launchctl invoked")), contextlib.redirect_stdout(output):
                self.assertEqual(installer.main(), 0)
            self.assertEqual(output.getvalue().count("local fallback skipped"), 5)
            self.assertEqual(existing.read_text(), "unchanged")
            self.assertEqual(list(agent_dir.iterdir()), [existing])

    def test_check_missing_cards_does_not_install(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(Path, "home", return_value=home), patch.object(installer, "app_automations", return_value=set()), patch.object(installer.shutil, "which", return_value="/fake/codex"), patch.object(installer.sys, "platform", "darwin"), patch("sys.argv", ["installer", "--check"]), patch.object(installer.subprocess, "run", side_effect=AssertionError("launchctl invoked")), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertIn(installer.main(), (0, 2))
            self.assertEqual(list(home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
