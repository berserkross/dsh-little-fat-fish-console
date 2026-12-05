"""定时启停的纯逻辑：写错了的时间、宽限窗、一次性规则自停、文件读写。"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from dshconsole import plan


def _rule(**kwargs):
    base = dict(id="plan-1", action="stop", at="23:00", kind="daily", enabled=True)
    base.update(kwargs)
    return plan.normalize(plan.Rule(**base))


class ParseAtTests(unittest.TestCase):
    def test_accepts_hh_mm(self):
        self.assertEqual(plan.parse_at("07:05"), (7, 5))
        self.assertEqual(plan.parse_at(" 23:59 "), (23, 59))

    def test_rejects_garbage(self):
        for bad in ("", "23", "24:00", "12:60", "abc", "12-30"):
            self.assertIsNone(plan.parse_at(bad), bad)


class NormalizeTests(unittest.TestCase):
    def test_clamps_numbers_into_range(self):
        rule = _rule(countdown=1, cap_min=99999)
        self.assertEqual(rule.countdown, 5)
        self.assertEqual(rule.cap_min, 1440)

    def test_falls_back_to_defaults(self):
        rule = _rule(at="乱写", action="爆炸", kind="weekly", mode="maybe")
        self.assertEqual(rule.at, "23:00")
        self.assertEqual(rule.action, "stop")
        self.assertEqual(rule.kind, "daily")
        self.assertEqual(rule.mode, "wait")


class DueTests(unittest.TestCase):
    def test_fires_at_the_minute_and_within_grace(self):
        rule = _rule(at="23:00")
        self.assertFalse(plan.due(rule, datetime(2026, 12, 5, 22, 59)))
        self.assertTrue(plan.due(rule, datetime(2026, 12, 5, 23, 0)))
        self.assertTrue(plan.due(rule, datetime(2026, 12, 5, 23, 9)))

    def test_does_not_fire_long_after_the_window(self):
        # 半夜的关机规则不该在早上开机时补一次
        self.assertFalse(plan.due(_rule(at="23:00"), datetime(2026, 12, 6, 8, 0)))

    def test_disabled_rule_never_fires(self):
        self.assertFalse(plan.due(_rule(at="23:00", enabled=False), datetime(2026, 12, 5, 23, 0)))

    def test_daily_rule_fires_once_per_day(self):
        rule = _rule(at="23:00")
        noon = datetime(2026, 12, 5, 23, 1)
        plan.mark_fired(rule, noon)
        self.assertFalse(plan.due(rule, datetime(2026, 12, 5, 23, 5)))
        # 第二天同一时间又是一轮
        self.assertTrue(plan.due(rule, datetime(2026, 12, 6, 23, 0)))

    def test_once_rule_pauses_itself(self):
        rule = _rule(at="07:30", kind="once")
        plan.mark_fired(rule, datetime(2026, 12, 6, 7, 30))
        self.assertFalse(rule.enabled)
        self.assertEqual(rule.last_fired, "2026-12-06 07:30")


class StoreTests(unittest.TestCase):
    def test_roundtrip_keeps_rules_and_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            state = plan.State(rules=[_rule(at="08:00", action="start"), _rule(id="plan-2")],
                               dsh_autostart=True)
            plan.save(state, path)
            back = plan.load(path)
            self.assertEqual([item.at for item in back.rules], ["08:00", "23:00"])
            self.assertTrue(back.dsh_autostart)
            self.assertEqual(back.rules[1].id, "plan-2")

    def test_missing_or_broken_file_is_empty_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plan.json"
            self.assertEqual(plan.load(path).rules, [])
            path.write_text("{ 这不是 json", encoding="utf-8")
            self.assertEqual(plan.load(path).rules, [])
            path.write_text(json.dumps({"rules": [{"no_id": True}, "垃圾"]}), encoding="utf-8")
            self.assertEqual(plan.load(path).rules, [])

    def test_env_override_moves_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "custom" / "plan.json"
            old = os.environ.get(plan.STORE_ENV)
            os.environ[plan.STORE_ENV] = str(target)
            try:
                self.assertEqual(plan.store_path(), target)
                plan.save(plan.State(rules=[_rule()]))
                self.assertTrue(target.exists())
            finally:
                if old is None:
                    os.environ.pop(plan.STORE_ENV, None)
                else:
                    os.environ[plan.STORE_ENV] = old


class DescribeTests(unittest.TestCase):
    def test_stop_rule_says_how_it_stops(self):
        text = plan.describe(_rule(at="23:00", mode="cut"))
        self.assertIn("23:00 停止", text)
        self.assertIn("直接中断", text)

    def test_wait_rule_mentions_the_cap(self):
        text = plan.describe(_rule(at="23:00", mode="wait", cap_min=45))
        self.assertIn("最多等 45 分钟", text)

    def test_once_kind_is_visible(self):
        self.assertIn("一次性", plan.describe(_rule(kind="once")))


if __name__ == "__main__":
    unittest.main()
