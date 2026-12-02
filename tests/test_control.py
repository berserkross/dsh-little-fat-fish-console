"""会话控制面的纯逻辑：目录解析、能不能换、wire 形状、错误话术。"""
import unittest
from types import SimpleNamespace

from dshconsole import control


def _catalog():
    return {
        "default": {"provider": "deepseek-official", "model": "deepseek-flash",
                    "reasoningEffort": "high"},
        "routableProviders": ["deepseek-official"],
        "groups": [
            {
                "id": "deepseek-official",
                "name": "DeepSeek",
                "models": [
                    {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash",
                     "reasoning": {"efforts": [{"id": "off"}, {"id": "low"}, {"id": "high"}],
                                   "defaultEffort": "high"}},
                    {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro",
                     "reasoning": {"efforts": [{"id": "max"}]}},
                ],
            },
            {"id": "other", "name": "", "models": [{"id": "m-1"}]},
        ],
        "failures": ["provider x 没登上"],
    }


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def _rpc(self, endpoint, args):
        self.calls.append((endpoint, args))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class ParseCatalogTests(unittest.TestCase):
    def test_reads_default_groups_and_efforts(self):
        book = control.parse_catalog(_catalog())
        self.assertEqual(book["default"]["model"], "deepseek-flash")
        self.assertEqual([group.id for group in book["groups"]], ["deepseek-official", "other"])
        first = book["groups"][0]
        self.assertEqual(first.name, "DeepSeek")
        self.assertEqual([model.id for model in first.models],
                         ["deepseek-flash", "deepseek-v4-pro"])
        flash = first.models[0]
        self.assertEqual(flash.efforts, ("off", "low", "high"))
        self.assertEqual(flash.default_effort, "high")
        self.assertEqual(book["failures"], ["provider x 没登上"])

    def test_missing_keys_never_crash(self):
        book = control.parse_catalog({})
        self.assertIsNone(book["default"])
        self.assertEqual(book["groups"], [])
        self.assertEqual(book["failures"], [])

    def test_non_dict_is_treated_as_empty(self):
        book = control.parse_catalog(None)          # type: ignore[arg-type]
        self.assertEqual((book["default"], book["groups"], book["failures"]), (None, [], []))

    def test_models_without_id_and_empty_groups_are_dropped(self):
        book = control.parse_catalog({"groups": [
            {"id": "g", "models": [{"name": "没 id"}, {"id": "ok"}]},
            {"id": "empty", "models": []},
            "不是字典",
        ]})
        self.assertEqual([group.id for group in book["groups"]], ["g"])
        self.assertEqual([model.id for model in book["groups"][0].models], ["ok"])

    def test_group_and_model_fall_back_to_ids(self):
        book = control.parse_catalog({"groups": [{"id": "g", "models": [{"id": "m"}]}]})
        self.assertEqual(book["groups"][0].name, "g")
        self.assertEqual(book["groups"][0].models[0].label, "m")


class MaySwitchTests(unittest.TestCase):
    def test_running_session_is_refused_with_a_reason(self):
        ok, why = control.may_switch(SimpleNamespace(running=True))
        self.assertFalse(ok)
        self.assertIn("下一轮", why)

    def test_idle_session_may_switch(self):
        self.assertEqual(control.may_switch(SimpleNamespace(running=False)), (True, ""))


class SelectBodyTests(unittest.TestCase):
    def test_empty_effort_leaves_the_field_out(self):
        body = control.select_body("session-a", "deepseek-official", "deepseek-flash")
        self.assertEqual(body, {"request": {"sessionId": "session-a",
                                            "provider": "deepseek-official",
                                            "model": "deepseek-flash"}})

    def test_effort_is_passed_through(self):
        body = control.select_body("s", "p", "m", "max")
        self.assertEqual(body["request"]["reasoningEffort"], "max")

    def test_missing_parts_are_refused_before_the_call(self):
        for args in (("", "p", "m"), ("s", "", "m"), ("s", "p", "")):
            with self.assertRaises(control.ControlError):
                control.select_body(*args)


class SelectTests(unittest.TestCase):
    def test_returns_the_normalised_selection(self):
        client = FakeClient([{"selected": {"provider": "p", "model": "m",
                                          "reasoningEffort": "high"}}])
        selected = control.select(client, "s", "p", "m", "high")
        self.assertEqual(selected["model"], "m")
        self.assertEqual(client.calls, [("session/selectModel",
                                         {"request": {"sessionId": "s", "provider": "p",
                                                      "model": "m", "reasoningEffort": "high"}})])

    def test_gateway_error_becomes_one_sentence(self):
        client = FakeClient([RuntimeError("boundary validation")])
        with self.assertRaises(control.ControlError) as caught:
            control.select(client, "s", "p", "m")
        self.assertIn("换模型没成功", str(caught.exception))

    def test_a_reply_without_selected_counts_as_failure(self):
        client = FakeClient([{}])
        with self.assertRaises(control.ControlError) as caught:
            control.select(client, "s", "p", "m")
        self.assertIn("按失败算", str(caught.exception))


class CatalogTests(unittest.TestCase):
    def test_reads_with_no_arguments(self):
        client = FakeClient([_catalog()])
        book = control.catalog(client)
        self.assertEqual(client.calls, [("session/modelCatalog", {})])
        self.assertEqual(book["groups"][0].models[0].id, "deepseek-flash")

    def test_failure_is_wrapped(self):
        client = FakeClient([RuntimeError("连不上")])
        with self.assertRaises(control.ControlError) as caught:
            control.catalog(client)
        self.assertIn("读不到模型目录", str(caught.exception))


class EffortAndSummaryTests(unittest.TestCase):
    def test_models_without_reasoning_get_a_single_blank_choice(self):
        self.assertEqual(control.effort_choices(control.Model(id="m", name="M")), ("",))

    def test_summary_shows_provider_and_effort(self):
        self.assertEqual(control.summary({"provider": "p", "model": "m", "reasoningEffort": "max"}),
                         "m（p） · max")
        self.assertEqual(control.summary({"provider": "", "model": "m"}), "m")


def _row(sid, *, running=False, title="", selection="m"):
    """批量规则只看三样：id、在不在跑、标题（拒绝时点名用）。"""
    return SimpleNamespace(session_id=sid, running=running, title=title or sid, selection=selection)


class BatchSelectionTests(unittest.TestCase):
    def setUp(self):
        self.rows = [_row("a", running=True, title="跑着的"),
                     _row("b", title="闲着的"),
                     _row("c")]

    def test_check_all_takes_every_visible_session(self):
        self.assertEqual(control.check_all(self.rows), {"a", "b", "c"})

    def test_invert_flips_only_what_is_listed(self):
        self.assertEqual(control.invert(self.rows, {"a", "gone"}), {"b", "c"})
        self.assertEqual(control.invert(self.rows, {"a", "b", "c"}), set())

    def test_picked_ids_keeps_list_order_and_drops_stale_ids(self):
        self.assertEqual(control.picked_ids(self.rows, {"c", "a", "gone"}), ["a", "c"])

    def test_interrupt_targets_splits_running_from_idle(self):
        running, idle = control.interrupt_targets(self.rows, {"a", "b"})
        self.assertEqual(running, ["a"])
        self.assertEqual(idle, ["b"])

    def test_interrupt_targets_ignores_unchecked(self):
        running, idle = control.interrupt_targets(self.rows, set())
        self.assertEqual((running, idle), ([], []))

    def test_switch_blocker_asks_for_a_selection_first(self):
        self.assertIn("先勾选", control.switch_blocker(self.rows, set()))

    def test_switch_blocker_names_the_running_session(self):
        why = control.switch_blocker(self.rows, {"a", "b"})
        self.assertIn("跑着的", why)
        self.assertIn("还在跑", why)

    def test_switch_is_allowed_when_everything_selected_is_idle(self):
        self.assertEqual(control.switch_blocker(self.rows, {"b", "c"}), "")

    def test_selection_line_says_how_many_are_running(self):
        self.assertEqual(control.selection_line(self.rows, set()), "还没勾选（勾上才能批量操作）")
        self.assertEqual(control.selection_line(self.rows, {"b"}), "已选 1 个")
        self.assertEqual(control.selection_line(self.rows, {"a", "b"}), "已选 2 个 · 1 个在跑")


class MenuRowsTests(unittest.TestCase):
    """下拉按上游供应商分组：标题行不可选，模型行要能分辨同名。"""

    def test_each_provider_gets_a_header_then_its_models(self):
        book = control.parse_catalog(_catalog())
        rows = control.menu_rows(book)
        texts = [text for text, _p, _m in rows]
        self.assertIn(control.SECTION_MARK + " DeepSeek", texts[0])
        self.assertEqual([m.id for _t, _p, m in rows if m is not None],
                         ["deepseek-flash", "deepseek-v4-pro", "m-1"])

    def test_header_rows_carry_no_model(self):
        rows = control.menu_rows(control.parse_catalog(_catalog()))
        headers = [(text, provider) for text, provider, model in rows if model is None]
        self.assertEqual(len(headers), 2)
        self.assertTrue(all(text.startswith(control.SECTION_MARK) for text, _p in headers))
        self.assertEqual([provider for _t, provider in headers], ["deepseek-official", "other"])

    def test_same_label_from_two_providers_is_disambiguated(self):
        book = {"groups": [control.Group(id="a", name="A", models=(control.Model(id="m", name="同名"),)),
                           control.Group(id="b", name="B", models=(control.Model(id="m", name="同名"),))]}
        texts = [text for text, _p, model in control.menu_rows(book) if model is not None]
        self.assertEqual(texts, ["同名", "同名（b）"])

    def test_empty_catalog_gives_no_rows(self):
        self.assertEqual(control.menu_rows({"groups": []}), [])


if __name__ == "__main__":
    unittest.main()
