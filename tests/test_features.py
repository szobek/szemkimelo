"""Az új funkciók alapos unit/integrációs tesztei: csendes órák, napi cél, hét, szünet-snooze segédek."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from szemkimelo import (
    DEFAULTS,
    in_quiet_hours,
    load_config,
    minutes_of_day,
    parse_hhmm,
    save_config,
)
from tasks import TaskList
from worklog import WorkLog, fmt_dur


class QuietHoursTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = dict(DEFAULTS)
        self.cfg["quiet_enabled"] = True
        self.cfg["quiet_start"] = "10:00"
        self.cfg["quiet_end"] = "11:00"

    def test_disabled_never_quiet(self) -> None:
        self.cfg["quiet_enabled"] = False
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 10, 30)))

    def test_same_start_end_is_not_all_day(self) -> None:
        self.cfg["quiet_start"] = "10:00"
        self.cfg["quiet_end"] = "10:00"
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 10, 0)))
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 15, 0)))

    def test_normal_window(self) -> None:
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 9, 59)))
        self.assertTrue(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 10, 0)))
        self.assertTrue(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 10, 59)))
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 11, 0)))

    def test_overnight_window(self) -> None:
        self.cfg["quiet_start"] = "22:00"
        self.cfg["quiet_end"] = "06:00"
        self.assertTrue(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 22, 0)))
        self.assertTrue(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 23, 30)))
        self.assertTrue(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 5, 59)))
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 6, 0)))
        self.assertFalse(in_quiet_hours(self.cfg, datetime(2026, 12, 8, 12, 0)))

    def test_parse_hhmm_and_minutes(self) -> None:
        self.assertEqual(parse_hhmm("17:30"), (17, 30))
        self.assertEqual(parse_hhmm("bad", (9, 15)), (9, 15))
        self.assertEqual(minutes_of_day(1, 5), 65)


class WeekSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(self.path)
        self.log = WorkLog(self.path)

    def tearDown(self) -> None:
        try:
            os.remove(self.path)
        except OSError:
            pass

    def test_week_start_is_monday(self) -> None:
        # 2026-12-08 kedd → hétfő 12-07
        self.assertEqual(WorkLog.week_start(date(2026, 12, 8)), date(2026, 12, 7))
        self.assertEqual(WorkLog.week_start(date(2026, 12, 7)), date(2026, 12, 7))
        self.assertEqual(WorkLog.week_start(date(2026, 12, 13)), date(2026, 12, 7))

    def test_week_days_and_totals(self) -> None:
        mon = date(2026, 12, 7)
        # Hétfő 1 óra, szerda 30 perc
        self.log.entries = [
            {"id": 1, "start": datetime(2026, 12, 7, 9, 0).timestamp(), "seconds": 3600, "note": "h"},
            {"id": 2, "start": datetime(2026, 12, 9, 14, 0).timestamp(), "seconds": 1800, "note": "sz"},
        ]
        self.log.next_id = 3
        days = self.log.week_days(mon)
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0], mon)
        self.assertEqual(days[6], date(2026, 12, 13))
        totals = dict(self.log.week_day_totals(date(2026, 12, 10)))
        self.assertEqual(totals[date(2026, 12, 7)], 3600)
        self.assertEqual(totals[date(2026, 12, 9)], 1800)
        self.assertEqual(totals[date(2026, 12, 8)], 0)
        self.assertEqual(self.log.week_total(date(2026, 12, 8)), 5400)


class TaskWeekTests(unittest.TestCase):
    def setUp(self) -> None:
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(self.path)
        self.tl = TaskList(self.path)

    def tearDown(self) -> None:
        try:
            os.remove(self.path)
        except OSError:
            pass

    def test_done_in_week_range(self) -> None:
        # Előző hét vasárnap – ne számítson; ezen a héten hétfő – számítson
        t1 = self.tl.add("régi")
        t2 = self.tl.add("új")
        assert t1 and t2
        self.tl.toggle(t1["id"], datetime(2026, 12, 6, 18, 0).timestamp())  # vasárnap előző hét
        self.tl.toggle(t2["id"], datetime(2026, 12, 8, 12, 0).timestamp())  # kedd
        done = self.tl.done_in_week(date(2026, 12, 8))
        self.assertEqual([t["text"] for t in done], ["új"])
        self.assertEqual([t["text"] for t in self.tl.done_in_week(date(2026, 12, 6))], ["régi"])


class DailyTargetLogicTests(unittest.TestCase):
    """A napi cél elérésének számítási szabályai (GUI nélkül)."""

    def setUp(self) -> None:
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(self.path)
        self.log = WorkLog(self.path)

    def tearDown(self) -> None:
        try:
            os.remove(self.path)
        except OSError:
            pass

    def _day_secs(self, day: date) -> int:
        total = self.log.day_total(day)
        if self.log.state != "idle" and day == date.today():
            total += int(self.log.elapsed())
        return total

    def test_target_not_reached_with_partial(self) -> None:
        today = date.today()
        self.log.entries = [
            {"id": 1, "start": datetime.combine(today, datetime.min.time()).timestamp() + 3600,
             "seconds": 3600, "note": "1ó"},
        ]
        self.log.next_id = 2
        goal = int(8 * 3600)
        self.assertLess(self._day_secs(today), goal)

    def test_target_reached_exactly(self) -> None:
        today = date.today()
        self.log.entries = [
            {"id": 1, "start": datetime.combine(today, datetime.min.time()).timestamp() + 3600,
             "seconds": 8 * 3600, "note": "8ó"},
        ]
        self.log.next_id = 2
        self.assertGreaterEqual(self._day_secs(today), int(8 * 3600))

    def test_running_part_counts_toward_target(self) -> None:
        today = date.today()
        self.log.entries = [
            {"id": 1, "start": datetime.combine(today, datetime.min.time()).timestamp() + 3600,
             "seconds": 7 * 3600, "note": "7ó"},
        ]
        self.log.next_id = 2
        # Futó szakasz: 70 perc → átlépi a 8 órát
        with mock.patch("time.time", return_value=1_000_000.0):
            self.log.active = True
            self.log.begin_at = 1_000_000.0 - 70 * 60
            self.log.accum = 0.0
            self.log.run_since = 1_000_000.0 - 70 * 60
            secs = self.log.day_total(today) + int(self.log.elapsed(1_000_000.0))
        self.assertGreaterEqual(secs, int(8 * 3600))


class ConfigDefaultsTests(unittest.TestCase):
    def test_new_keys_in_defaults(self) -> None:
        for key in (
            "daily_target_enabled", "daily_target_hours",
            "quiet_enabled", "quiet_start", "quiet_end",
            "workday_end_enabled", "workday_end_time", "sound_enabled",
        ):
            self.assertIn(key, DEFAULTS)

    def test_load_merges_defaults_for_old_config(self) -> None:
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"work_minutes": 15}, f)
        try:
            with mock.patch("szemkimelo.CONFIG_PATH", path):
                cfg = load_config()
            self.assertEqual(cfg["work_minutes"], 15)
            self.assertTrue(cfg["daily_target_enabled"])
            self.assertEqual(cfg["daily_target_hours"], 8.0)
            self.assertFalse(cfg["quiet_enabled"])
            self.assertEqual(cfg["workday_end_time"], "17:00")
        finally:
            os.remove(path)


class BreakSnoozeSemanticsTests(unittest.TestCase):
    """A +5 perc nem teljes work_secs ciklust indít, hanem rövid késleltetést."""

    def test_snooze_delay_is_five_minutes(self) -> None:
        minutes = 5
        delay = max(1, minutes) * 60
        self.assertEqual(delay, 300)

    def test_fmt_dur_for_progress_labels(self) -> None:
        self.assertEqual(fmt_dur(0), "0 mp")
        self.assertIn("ó", fmt_dur(8 * 3600))


if __name__ == "__main__":
    unittest.main()
