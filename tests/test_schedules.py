"""读 DSH 自己的定时任务：只读、读不到当没有、只报临近的。"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dshconsole import schedules


def _store(tmp: str, *records) -> Path:
    path = Path(tmp) / "schedule.json"
    tasks = {f"t{index}": {"record": record} for index, record in enumerate(records)}
    path.write_text(json.dumps({"unit": {"name": "schedule"}, "tables": {"tasks": tasks}}),
                    encoding="utf-8")
    return path


class UpcomingTests(unittest.TestCase):
    def test_only_reports_tasks_inside_the_window(self):
        now = datetime(2026, 12, 5, 23, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path = _store(
                tmp,
                {"title": "晨间报告", "scheduledAt": (now + timedelta(minutes=5)).isoformat()},
                {"title": "很久以后", "scheduledAt": (now + timedelta(hours=3)).isoformat()},
                {"title": "已经过了", "scheduledAt": (now - timedelta(minutes=5)).isoformat()},
            )
            rows = schedules.upcoming(30, now=now, path=path)
            self.assertEqual([row["title"] for row in rows], ["晨间报告"])
            self.assertEqual(rows[0]["in_min"], 5)

    def test_missing_file_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(schedules.upcoming(path=Path(tmp) / "nope.json"), [])

    def test_broken_file_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "schedule.json"
            path.write_text("不是 json", encoding="utf-8")
            self.assertEqual(schedules.upcoming(path=path), [])

    def test_bad_timestamp_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _store(tmp, {"title": "时间坏了", "scheduledAt": "下午三点"})
            self.assertEqual(schedules.upcoming(path=path), [])


class SummaryTests(unittest.TestCase):
    def test_names_the_first_task_and_counts_the_rest(self):
        text = schedules.summary([{"title": "a", "at": "23:05", "in_min": 2},
                                  {"title": "b", "at": "23:20", "in_min": 17}])
        self.assertIn("23:05", text)
        self.assertIn("还有 1 个", text)

    def test_empty_is_silent(self):
        self.assertEqual(schedules.summary([]), "")


class HomeTests(unittest.TestCase):
    def test_store_path_follows_dsh_home(self):
        self.assertEqual(schedules.store_path("C:/x/.dsh"),
                         Path("C:/x/.dsh") / "storages" / "schedule.json")


if __name__ == "__main__":
    unittest.main()
