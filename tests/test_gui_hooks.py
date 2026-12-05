"""GUI 的进程守卫、异常显式化、可注入探测口（不实例化 Tk，不弹窗阻塞）。"""
import dataclasses
import io
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    import dsh_gui
except Exception as exc:  # noqa: BLE001 - 缺 GUI 依赖时跳过
    raise unittest.SkipTest("无法导入 GUI：" + str(exc))

from dshconsole import adopt, bootstrap, control, inbox, portal, psrun, sessions, snapshot, status, tasks

FAKE_BIN_JS = r"C:\自检\node_modules\@deepseek-ai\dsh\lib\bin.js"


class Widget:
    """够用的控件替身：记下 configure / pack 的调用。"""

    def __init__(self):
        self.kw = {}
        self.packed = False

    def configure(self, **kw):
        self.kw.update(kw)

    def pack(self, **kw):
        self.packed = True
        self.kw.update(kw)

    def pack_forget(self):
        self.packed = False


class FakeApp:
    def __init__(self):
        self.logged = []
        self._candidates = []
        self._adopt_shown = False
        self._token = None
        self._log_follow = True
        self._close_to_tray = True
        self.refreshed = 0
        self.lbl_service = Widget()
        self.lbl_phone = Widget()
        self.lbl_net = Widget()
        self.lbl_detail = Widget()
        self.lbl_residue = Widget()
        self.btn_adopt = Widget()
        self.lbl_close_hint = Widget()
        self._queue = tasks.TaskQueue()                      # 真队列：on_change 同步执行
        self._snapshot = snapshot.Snapshot(lambda: None, ttl=60)

    def _post(self, fn, *args):
        fn(*args)                # 主线程投递在测试里同步执行

    def logline(self, text):
        self.logged.append(text)

    def _append_log(self, lines, prefix="", limit=dsh_gui.MAX_LOG_LINES):
        for line in lines:
            self.logged.append(prefix + line)

    def log_async(self, text):
        self.logged.append(text)

    def after(self, _ms, fn, *args):
        fn(*args)            # 主线程回调在测试里同步执行

    def clear_qr(self):
        pass

    def _on_tray_card(self, x, y):
        """托盘右键卡片的入口：这里只验证托盘起不来时的降级。"""
        self.card_at = (x, y)

    _on_card_closed = dsh_gui.ConsoleApp._on_card_closed
    _close_tray_card = dsh_gui.ConsoleApp._close_tray_card
    _add_receipt = dsh_gui.ConsoleApp._add_receipt
    _replace_receipt = dsh_gui.ConsoleApp._replace_receipt
    _render_receipts = dsh_gui.ConsoleApp._render_receipts
    _health_home = dsh_gui.ConsoleApp._health_home
    _health_check = dsh_gui.ConsoleApp._health_check
    _health_clean = dsh_gui.ConsoleApp._health_clean

    def _health_dialog(self, items):
        self.health_items = list(items)

    def _control_dialog(self, rows, book):
        self.dialog_args = (rows, book)

    def refresh(self, force=False):
        self.refreshed += 1

    def _sync_adopt_button(self):
        dsh_gui.ConsoleApp._sync_adopt_button(self)

    def _on_residue_click(self):
        dsh_gui.ConsoleApp._on_residue_click(self)

    def _cleanup_residue(self):
        dsh_gui.ConsoleApp._cleanup_residue(self)

    def _startup_line(self, state):
        return dsh_gui.ConsoleApp._startup_line(self, state)

    def _sync_primary(self, phase):
        dsh_gui.ConsoleApp._sync_primary(self, phase)

    def _sync_close_hint(self):
        dsh_gui.ConsoleApp._sync_close_hint(self)

    def _on_tray_lost(self, reason):
        dsh_gui.ConsoleApp._on_tray_lost(self, reason)

    def _tray_items(self):
        return dsh_gui.ConsoleApp._tray_items(self)

    def _pick_candidate(self, cands):
        return dsh_gui.ConsoleApp._pick_candidate(self, cands)

    def _sync_detail(self, state):
        dsh_gui.ConsoleApp._sync_detail(self, state)

    def _sync_group_labels(self):
        dsh_gui.ConsoleApp._sync_group_labels(self)

    def _log_net_once(self, state):
        dsh_gui.ConsoleApp._log_net_once(self, state)


def degraded(pid=9856, path=FAKE_BIN_JS):
    return status.Status(phase=status.Phase.DEGRADED, pids=[], port_open=True,
                         phone_open=False, ts_ip=None, lan_ips=None, notes=[],
                         others=[(pid, path)])


def running():
    return status.Status(phase=status.Phase.RUNNING, pids=[9856], port_open=True,
                         phone_open=False, ts_ip=None, lan_ips=None, notes=[])


class AdoptButtonTests(unittest.TestCase):
    app_cls = dsh_gui.ConsoleApp

    def test_button_appears_only_for_degraded_with_candidates(self):
        app = FakeApp()
        self.app_cls._apply_status(app, running())
        self.assertEqual(app._candidates, [])
        self.assertFalse(app._adopt_shown)
        self.assertFalse(app.btn_adopt.packed)

        self.app_cls._apply_status(app, degraded())
        self.assertEqual([c.pid for c in app._candidates], [9856])
        self.assertTrue(app._adopt_shown)
        self.assertTrue(app.btn_adopt.packed)
        self.assertIn("改为控制运行中的实例", app.btn_adopt.kw["text"])
        self.assertIn("9856", app.btn_adopt.kw["text"])

    def test_button_disappears_once_status_recovers(self):
        app = FakeApp()
        self.app_cls._apply_status(app, degraded())
        self.app_cls._apply_status(app, running())
        self.assertFalse(app._adopt_shown)
        self.assertFalse(app.btn_adopt.packed)
        self.assertEqual(app._candidates, [])

    def test_multiple_candidates_are_announced_not_auto_picked(self):
        app = FakeApp()
        state = status.Status(phase=status.Phase.DEGRADED, others=[(1, FAKE_BIN_JS),
                                                                  (2, FAKE_BIN_JS)])
        self.app_cls._apply_status(app, state)
        self.assertEqual(len(app._candidates), 2)
        self.assertIn("2 个候选", app.btn_adopt.kw["text"])

    def test_degraded_without_candidates_keeps_button_hidden(self):
        app = FakeApp()
        self.app_cls._apply_status(app, status.Status(phase=status.Phase.DEGRADED,
                                                      others=None))
        self.assertFalse(app._adopt_shown)


class AdoptActionTests(unittest.TestCase):
    app_cls = dsh_gui.ConsoleApp

    def test_single_candidate_is_adopted_and_global_config_replaced(self):
        app = FakeApp()
        app._candidates = [adopt.Candidate(pid=7, bin_js=FAKE_BIN_JS, harness=Path(FAKE_BIN_JS))]
        new_cfg = SimpleNamespace(harness=Path(r"C:\harness"), port=3080, token_log=None)
        with mock.patch.object(dsh_gui.adopt, "adopt",
                               lambda cfg, cand: (new_cfg, "已改为控制 C:\\harness（PID 7）")), \
             mock.patch.object(dsh_gui, "CFG"), mock.patch.object(dsh_gui, "HARNESS"), \
             mock.patch.object(dsh_gui, "PORT"), mock.patch.object(dsh_gui, "TOKEN_LOG"):
            self.app_cls._adopt(app)
            self.assertIs(dsh_gui.CFG, new_cfg)
            self.assertEqual(dsh_gui.PORT, 3080)
        self.assertTrue(any("已改为控制" in line for line in app.logged))

    def test_refusal_is_logged_and_explained(self):
        app = FakeApp()
        app._candidates = [adopt.Candidate(pid=7, bin_js=FAKE_BIN_JS, harness=None)]
        shown = []
        app._ask_main = lambda fn, *args: shown.append(args)
        with mock.patch.object(dsh_gui.adopt, "adopt",
                               lambda cfg, cand: (None, "推不出 harness，请用 --harness 指定")):
            self.app_cls._adopt(app)
        self.assertIn("--harness", app.logged[0])
        self.assertTrue(shown)            # 同时弹一次说明，不静默

    def test_no_candidate_is_logged(self):
        app = FakeApp()
        self.app_cls._adopt(app)
        self.assertIn("没有可采纳的候选进程", app.logged[0])

    def test_cancel_from_picker_is_logged(self):
        app = FakeApp()
        app._candidates = [adopt.Candidate(pid=1, bin_js=FAKE_BIN_JS, harness=None),
                           adopt.Candidate(pid=2, bin_js=FAKE_BIN_JS, harness=None)]
        app._ask_main = lambda fn, *args: None
        self.app_cls._adopt(app)
        self.assertIn("已取消", app.logged[0])

    def test_picker_parses_only_valid_indexes(self):
        app = FakeApp()
        cands = [adopt.Candidate(pid=1, bin_js=FAKE_BIN_JS, harness=None),
                 adopt.Candidate(pid=2, bin_js=FAKE_BIN_JS, harness=None)]
        for raw, want in (("2", 1), ("1", 0), ("0", None), ("9", None), ("abc", None), ("", None)):
            with mock.patch.object(dsh_gui.ctk, "CTkInputDialog",
                                   lambda **kw: SimpleNamespace(get_input=lambda: raw)):
                self.assertEqual(dsh_gui.ConsoleApp._pick_candidate(app, cands), want, raw)


class ExceptionVisibilityTests(unittest.TestCase):
    app_cls = dsh_gui.ConsoleApp

    def test_background_failure_logs_traceback_and_leaves_queue_idle(self):
        app = FakeApp()

        def work():
            raise RuntimeError("后台炸了")

        task = self.app_cls._submit(app, "测试任务", work)
        self.assertTrue(app._queue.wait_idle(5))
        joined = "\n".join(app.logged)
        self.assertIs(task.state, tasks.State.FAILED)     # 失败有明确状态，不靠全局锁
        self.assertTrue(app._queue.idle())                # 队列回到空闲：不会有永久禁用的按钮
        self.assertIn("出错：后台炸了", joined)
        self.assertIn("Traceback", joined)                # 有栈帧摘要，不是只有一句话
        self.assertGreaterEqual(app.refreshed, 1)         # 失败后仍然刷新一次状态

    def test_tk_callback_error_logs_redacted_traceback(self):
        app = FakeApp()
        try:
            raise ValueError("回调里炸了 token=abcd1234")
        except ValueError as exc:
            self.app_cls._on_callback_error(app, type(exc), exc, exc.__traceback__)
        joined = "\n".join(app.logged)
        self.assertTrue(app._queue.idle())                # 回调炸了也不留任何「进行中」状态
        self.assertIn("界面回调异常", joined)
        self.assertIn("ValueError", joined)
        self.assertNotIn("abcd1234", joined)

    def test_broken_log_widget_does_not_swallow_the_error(self):
        app = FakeApp()

        def broken(_text):
            raise RuntimeError("日志框坏了")

        app.logline = broken
        buffer = io.StringIO()
        try:
            raise ValueError("x")
        except ValueError as exc:
            with redirect_stderr(buffer):     # 日志框坏时退回 stderr，而不是吞掉
                self.app_cls._on_callback_error(app, type(exc), exc, exc.__traceback__)
        self.assertIn("ValueError: x", buffer.getvalue())


class LogScrollTests(unittest.TestCase):
    """滚到末尾要便宜：see("end") 实测一次吃掉 56 ms，yview_moveto 近乎免费。"""

    app_cls = dsh_gui.ConsoleApp

    def test_scroll_prefers_the_cheap_yview_moveto(self):
        app = FakeApp()
        calls = []
        app.log = SimpleNamespace(yview_moveto=lambda frac: calls.append(("yview", frac)),
                                  see=lambda index: calls.append(("see", index)))
        self.app_cls._scroll_log_to_end(app)
        self.assertEqual(calls, [("yview", 1.0)])

    def test_scroll_falls_back_to_see_without_yview_moveto(self):
        app = FakeApp()
        calls = []
        app.log = SimpleNamespace(see=lambda index: calls.append(("see", index)))
        self.app_cls._scroll_log_to_end(app)
        self.assertEqual(calls, [("see", "end")])

    def test_scroll_swallows_a_dead_widget(self):
        app = FakeApp()

        def boom(*_a, **_k):
            raise RuntimeError("窗口没了")

        app.log = SimpleNamespace(yview_moveto=boom, see=boom)
        self.app_cls._scroll_log_to_end(app)      # 退出路径上不许抛


class TestabilityTests(unittest.TestCase):
    def test_gui_does_not_monkeypatch_module_globals(self):
        source = Path(dsh_gui.__file__).read_text(encoding="utf-8")
        self.assertNotIn('globals()["', source)

    def test_probe_seams_are_instance_level(self):
        source = Path(dsh_gui.__file__).read_text(encoding="utf-8")
        self.assertIn("self._pids_provider", source)
        self.assertIn("self._status_provider", source)


class TrayFallbackTests(unittest.TestCase):
    """托盘起不来或托盘线程没了：退回普通窗口，不许抛 AttributeError（页脚提示要同步）。"""

    app_cls = dsh_gui.ConsoleApp

    def _fake_tray(self, ok, why):
        return SimpleNamespace(start=lambda items: (ok, why), running=False,
                               stop=lambda: None)

    def test_start_failure_falls_back_to_plain_window(self):
        app = FakeApp()
        app._close_to_tray = True
        app._tray = None
        app._window_label = "显示窗口"
        for attr in ("_toggle_window", "_tray_copy", "on_stop", "_quit"):
            setattr(app, attr, lambda: None)      # 托盘菜单项只是被列出来，不会被调用
        with mock.patch.object(dsh_gui.tray, "Tray", lambda **_kw: self._fake_tray(False, "没有可用的托盘库")):
            self.assertFalse(self.app_cls._start_tray(app))
        self.assertIsNone(app._tray)
        self.assertFalse(app._close_to_tray)
        self.assertEqual(app.lbl_close_hint.kw["text"], "关闭按钮：退出程序")
        self.assertTrue(any("按普通窗口运行" in line for line in app.logged))

    def test_tray_lost_resets_close_hint(self):
        app = FakeApp()
        app._close_to_tray = True
        app._tray = SimpleNamespace(running=True, stop=lambda: None)
        app._window_label = "显示窗口"
        self.app_cls._on_tray_lost(app, "托盘线程退出")
        self.assertIsNone(app._tray)
        self.assertFalse(app._close_to_tray)
        self.assertEqual(app.lbl_close_hint.kw["text"], "关闭按钮：退出程序")
        self.assertTrue(any("退回普通窗口" in line for line in app.logged))


class TrayCardTests(unittest.TestCase):
    """托盘右键卡片：状态进卡片、危险动作要点两下、弹完顺手刷新、失败只写日志。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self):
        app = FakeApp()
        app._last_status = None
        app._tray_card = None
        app._window_label = lambda: "隐藏主窗口"
        for attr in ("_toggle_window", "_tray_copy", "on_stop", "_quit"):
            setattr(app, attr, lambda: "ran")
        return app

    def _card_cls(self, seen, boom=False):
        class Card:
            def __init__(self, master, **kw):
                if boom:
                    raise RuntimeError("卡片画不出来")
                self.kw = kw
                seen.append(("new", kw))

            def arm(self, label, text, action=None):
                seen.append(("arm", label, text))

            def popup_near(self, x, y):
                seen.append(("popup", x, y))

            def close(self):
                seen.append(("close",))
        return Card

    def test_the_card_gets_the_status_snapshot_and_four_actions(self):
        app, seen = self._app(), []
        with mock.patch.object(dsh_gui.traycard, "TrayCard", self._card_cls(seen)):
            self.app_cls._on_tray_card(app, 100, 200)
        kind, kw = seen[0]
        self.assertEqual(kind, "new")
        self.assertEqual(len(kw["rows"]), 3)
        labels = [item[0] for item in kw["actions"]]
        self.assertEqual(labels, ["隐藏主窗口", "复制手机访问地址", "停止 DSH", "退出"])
        self.assertTrue([item[2] for item in kw["actions"]][2:], "危险动作要标红")
        self.assertFalse([item[2] for item in kw["actions"]][:2].count(True))
        self.assertIn(("popup", 100, 200), seen)
        self.assertEqual(app.refreshed, 1)          # 弹完再刷一次
        self.assertIsNotNone(app._tray_card)

    def test_the_two_dangerous_actions_need_a_second_click(self):
        app, seen = self._app(), []
        with mock.patch.object(dsh_gui.traycard, "TrayCard", self._card_cls(seen)):
            self.app_cls._on_tray_card(app, 0, 0)
        armed = [entry for entry in seen if entry[0] == "arm"]
        self.assertEqual([entry[1] for entry in armed], ["停止 DSH", "退出"])
        self.assertEqual([entry[2] for entry in armed],
                         ["再点一次确认停止", "再点一次确认退出"])

    def test_a_second_right_click_replaces_the_old_card(self):
        app, seen = self._app(), []
        with mock.patch.object(dsh_gui.traycard, "TrayCard", self._card_cls(seen)):
            self.app_cls._on_tray_card(app, 1, 1)
            self.app_cls._on_tray_card(app, 2, 2)
        self.assertIn(("close",), seen)
        self.assertEqual(len([entry for entry in seen if entry[0] == "popup"]), 2)

    def test_a_broken_card_does_not_take_the_console_down(self):
        app = self._app()
        with mock.patch.object(dsh_gui.traycard, "TrayCard", self._card_cls([], boom=True)):
            self.app_cls._on_tray_card(app, 0, 0)      # 不该抛
        self.assertIsNone(app._tray_card)
        self.assertTrue(any("状态卡片" in line for line in app.logged))

    def test_closing_the_card_clears_the_reference(self):
        app, seen = self._app(), []
        with mock.patch.object(dsh_gui.traycard, "TrayCard", self._card_cls(seen)):
            self.app_cls._on_tray_card(app, 0, 0)
            self.app_cls._on_card_closed(app)
            self.assertIsNone(app._tray_card)
            self.app_cls._close_tray_card(app)         # 已经空着，也不许抛


class ResidueChipTests(unittest.TestCase):
    """状态条上的「端口转发残留」芯片：残留态可见、点击走 -CleanupOnly、结果如实写日志。"""

    app_cls = dsh_gui.ConsoleApp

    def _residue_state(self):
        return status.Status(phase=status.Phase.STOPPED, pids=[], port_open=False,
                             phone_open=False, ts_ip=None, lan_ips=None, notes=[],
                             residue=True)

    def test_apply_status_shows_residue_chip(self):
        app = FakeApp()
        self.app_cls._apply_status(app, self._residue_state())
        self.assertIn("残留", app.lbl_residue.kw.get("text", ""))

    def test_apply_status_hides_chip_when_clean(self):
        app = FakeApp()
        state = status.Status(phase=status.Phase.STOPPED, pids=[], port_open=False,
                              phone_open=False, ts_ip=None, lan_ips=None, notes=[],
                              residue=False)
        self.app_cls._apply_status(app, state)
        self.assertEqual(app.lbl_residue.kw.get("text", ""), "")

    def test_residue_click_runs_cleanup_and_logs_success(self):
        app = FakeApp()
        calls = []
        app._run_switch = (lambda script, *args, **kw:
                           calls.append((script, args, kw)) or
                           psrun.PsResult(ok=True, code=0, stdout="", stderr="", error=None))
        with mock.patch.object(dsh_gui.probe, "portproxy_targets",
                               lambda port: (["127.0.0.1"], None)):
            self.app_cls._on_residue_click(app)
        self.assertEqual(len(calls), 1)
        self.assertIn("-CleanupOnly", calls[0][1])
        self.assertTrue(any("端口转发残留清理完成" in line for line in app.logged))

    def test_residue_cleanup_failure_is_logged(self):
        app = FakeApp()
        app._run_switch = lambda *a, **kw: psrun.PsResult(
            ok=False, code=1, stdout="", stderr="用户取消了 UAC", error=None)
        with mock.patch.object(dsh_gui.probe, "portproxy_targets",
                               lambda port: (["127.0.0.1"], None)):
            self.app_cls._on_residue_click(app)
        self.assertTrue(any("端口转发残留清理失败" in line for line in app.logged))


class PortalBridgeTests(unittest.TestCase):
    """手机端能看的和能做的：状态是只读事实，动作必须凭电脑上签的那枚码。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self):
        app = FakeApp()
        app._gate = portal.ActionGate(clock=lambda: 1000.0, rand=lambda span: 482913 % span)
        app.lbl_action_code = Widget()
        app._relay = None
        app._last_status = status.Status(
            phase=status.Phase.RUNNING, pids=[4242], port_open=True, serving=True,
            phone_open=True, ts_ip="100.124.206.105", lan_ips=None, notes=[])
        app._start = lambda: None
        app._restart = lambda **kw: None
        app._stop_prepare = lambda **kw: None
        app.submitted = []
        app._submit = lambda name, work, on_done=None: app.submitted.append(name)
        app._expire_action_code = lambda code: self.app_cls._expire_action_code(app, code)
        return app

    def test_minting_shows_the_code_in_the_footer_and_the_log(self):
        app = self._app()
        self.app_cls.on_mint_action_code(app)
        self.assertIn("482913", app.lbl_action_code.kw.get("text", ""))
        self.assertTrue(any("手机动作码：482913" in line for line in app.logged))

    def test_state_payload_carries_facts_and_no_token(self):
        app = self._app()
        payload = self.app_cls._portal_state(app)
        self.assertEqual(payload["phase"], "running")
        self.assertEqual(payload["pid"], 4242)
        self.assertTrue(payload["serving"])
        self.assertFalse(payload["relay"])
        self.assertEqual(payload["actions"], ["interrupt", "restart", "start", "stop"])
        self.assertNotIn("token", " ".join(payload))

    def test_state_payload_survives_before_the_first_probe(self):
        app = self._app()
        app._last_status = None
        payload = self.app_cls._portal_state(app)
        self.assertIsNone(payload["pid"])
        self.assertEqual(payload["label"], "未知")

    def test_action_with_a_wrong_code_is_refused_and_nothing_runs(self):
        app = self._app()
        app._gate.mint()
        ok, message = self.app_cls._portal_action(app, "000000", "restart")
        self.assertFalse(ok)
        self.assertIn("不对", message)
        self.assertEqual(app.submitted, [])
        self.assertTrue(any("手机端动作被拒" in line for line in app.logged))

    def test_action_with_the_minted_code_queues_the_lifecycle_step(self):
        app = self._app()
        code = app._gate.mint()
        ok, message = self.app_cls._portal_action(app, code, "stop")
        self.assertTrue(ok)
        self.assertIn("关闭 DSH", message)
        self.assertEqual(app.submitted, ["手机：关闭 DSH"])
        self.assertEqual(app._gate.remaining(), 0)

    def test_a_used_code_cannot_drive_a_second_action(self):
        app = self._app()
        code = app._gate.mint()
        self.app_cls._portal_action(app, code, "start")
        ok, _message = self.app_cls._portal_action(app, code, "stop")
        self.assertFalse(ok)
        self.assertEqual(len(app.submitted), 1)


class AutoRelayToggleTests(unittest.TestCase):
    """「免 token 自动开」是用户偏好：关掉之后不再偷偷开，切换要写回 config.json。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self):
        app = FakeApp()
        app._auto_relay = True
        synced = []
        app._sync_group_labels = lambda: synced.append(True)
        return app, synced

    def _state(self, ip="100.124.206.105"):
        return status.Status(phase=status.Phase.RUNNING, pids=[1], port_open=True,
                             phone_open=False, ts_ip=ip, lan_ips=None, notes=[])

    def test_toggle_flips_the_preference_and_writes_it(self):
        app, synced = self._app()
        written = []
        with mock.patch.object(dsh_gui.config, "set_auto_relay", written.append):
            self.app_cls.on_toggle_auto_relay(app)
        self.assertFalse(app._auto_relay)
        self.assertEqual(written, [False])
        self.assertEqual(len(synced), 1)
        self.assertTrue(any("不再自动开启" in line for line in app.logged))

    def test_turning_it_back_on_arms_one_more_auto_start(self):
        app, _ = self._app()
        app._auto_relay = False
        app._relay_auto_done = True
        with mock.patch.object(dsh_gui.config, "set_auto_relay", lambda value: None):
            self.app_cls.on_toggle_auto_relay(app)
        self.assertTrue(app._auto_relay)
        self.assertFalse(app._relay_auto_done)

    def test_disabled_preference_skips_the_auto_start(self):
        app, _ = self._app()
        app._auto_relay = False
        built = []
        with mock.patch.object(dsh_gui.bridge, "Relay", lambda *a, **kw: built.append(a)):
            self.app_cls._maybe_auto_relay(app, self._state())
        self.assertEqual(built, [])
        self.assertEqual(app.logged, [])


class StartupLineTests(unittest.TestCase):
    """阶段 4：启动中状态条显示已用秒数 + 最近一行启动日志；完成后停留 2 秒再回正常。"""

    app_cls = dsh_gui.ConsoleApp

    def test_starting_phase_shows_elapsed_and_redacted_log_line(self):
        app = FakeApp()
        app._start_epoch = 100.0
        state = status.Status(phase=status.Phase.STARTING, pids=[123], port_open=False)
        with mock.patch.object(dsh_gui.time, "time", lambda: 113.5), \
             mock.patch.object(dsh_gui.logtail, "read_tail",
                               lambda path, count: "dsh web: http://127.0.0.1:3080/?token=secret\n"):
            self.app_cls._sync_detail(app, state)
        text = app.lbl_detail.kw.get("text", "")
        self.assertIn("启动中 13.5s", text)
        self.assertNotIn("secret", text)          # 日志行含 token，必须脱敏

    def test_after_running_holds_two_seconds_then_normal(self):
        app = FakeApp()
        app._start_epoch = 100.0
        state = status.Status(phase=status.Phase.RUNNING, pids=[123], port_open=True)
        with mock.patch.object(dsh_gui.time, "time", lambda: 115.0):
            self.app_cls._sync_detail(app, state)
        self.assertIn("启动完成", app.lbl_detail.kw.get("text", ""))
        with mock.patch.object(dsh_gui.time, "time", lambda: 118.0):
            self.app_cls._sync_detail(app, state)
        self.assertIn("PID 123", app.lbl_detail.kw.get("text", ""))

    def test_seconds_tick_with_elapsed_time(self):
        app = FakeApp()
        app._start_epoch = 100.0
        state = status.Status(phase=status.Phase.STARTING, pids=[123], port_open=False)
        with mock.patch.object(dsh_gui.logtail, "read_tail", lambda path, count: ""):
            with mock.patch.object(dsh_gui.time, "time", lambda: 100.0):
                self.app_cls._sync_detail(app, state)
            first = app.lbl_detail.kw.get("text", "")
            with mock.patch.object(dsh_gui.time, "time", lambda: 101.5):
                self.app_cls._sync_detail(app, state)
            second = app.lbl_detail.kw.get("text", "")
        self.assertNotEqual(first, second)          # 秒数在递增


class AutostartToggleTests(unittest.TestCase):
    """「开机自启动」是机器级偏好：切换写 HKCU 的启动项，写不进去就别谎报已开。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self, current=False):
        app = FakeApp()
        app._autostart = current
        synced = []
        app._sync_group_labels = lambda: synced.append(True)
        return app, synced

    def test_toggle_writes_the_startup_entry(self):
        app, synced = self._app()
        calls = []
        with mock.patch.object(dsh_gui.autostart, "available", lambda: True), \
             mock.patch.object(dsh_gui.autostart, "set_enabled", calls.append):
            self.app_cls.on_toggle_autostart(app)
        self.assertTrue(app._autostart)
        self.assertEqual(calls, [True])
        self.assertEqual(len(synced), 1)

    def test_toggle_off_removes_it_again(self):
        app, _ = self._app(current=True)
        calls = []
        with mock.patch.object(dsh_gui.autostart, "available", lambda: True), \
             mock.patch.object(dsh_gui.autostart, "set_enabled", calls.append):
            self.app_cls.on_toggle_autostart(app)
        self.assertFalse(app._autostart)
        self.assertEqual(calls, [False])

    def test_write_failure_keeps_the_label_and_says_so(self):
        app, synced = self._app()

        def boom(_value):
            raise OSError("拒绝访问")

        with mock.patch.object(dsh_gui.autostart, "available", lambda: True), \
             mock.patch.object(dsh_gui.autostart, "set_enabled", boom):
            self.app_cls.on_toggle_autostart(app)
        self.assertFalse(app._autostart)
        self.assertEqual(synced, [])
        self.assertTrue(any("没能写进启动项" in line for line in app.logged))

    def test_non_windows_says_so_instead_of_pretending(self):
        app, synced = self._app()
        with mock.patch.object(dsh_gui.autostart, "available", lambda: False):
            self.app_cls.on_toggle_autostart(app)
        self.assertFalse(app._autostart)
        self.assertEqual(synced, [])
        self.assertTrue(any("只在 Windows 上有效" in line for line in app.logged))


class AutoRefreshTests(unittest.TestCase):
    """自动刷新：外因（Tailscale 起晚了、DSH 被别处重启）不该等用户点按钮。"""

    app_cls = dsh_gui.ConsoleApp

    def test_idle_tick_refreshes_and_reschedules(self):
        app = FakeApp()
        app._refreshing = False
        scheduled = []
        app.after = lambda ms, _fn, *a: scheduled.append(ms)
        app._schedule_auto_refresh = lambda: app.after(dsh_gui.AUTO_REFRESH_MS, None)
        self.app_cls._auto_refresh(app)
        self.assertEqual(app.refreshed, 1)
        self.assertEqual(scheduled, [dsh_gui.AUTO_REFRESH_MS])

    def test_in_flight_refresh_is_not_stacked(self):
        app = FakeApp()
        app._refreshing = True
        scheduled = []
        app.after = lambda ms, _fn, *a: scheduled.append(ms)
        app._schedule_auto_refresh = lambda: app.after(dsh_gui.AUTO_REFRESH_MS, None)
        self.app_cls._auto_refresh(app)
        self.assertEqual(app.refreshed, 0)
        self.assertEqual(scheduled, [dsh_gui.AUTO_REFRESH_MS])   # 下一轮照样排

    def test_refresh_failure_clears_the_in_flight_flag(self):
        app = FakeApp()
        app._refreshing = True
        app.lbl_service = Widget()
        self.app_cls._show_refresh_failed(app, "探测炸了")
        self.assertFalse(app._refreshing)


class InterruptAllTests(unittest.TestCase):
    """托盘与手机的一次性入口：在跑的会话一起中断，一个失败不影响其余。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self, rows):
        app = FakeApp()
        app._sessions_running = lambda: rows
        app.cancelled = []

        def cancel(ids):
            app.cancelled.extend(ids)
            return [(sid, "已中断") for sid in ids]

        app._sessions_cancel = cancel
        return app

    @staticmethod
    def _rows(*pairs):
        return [sessions.Running(session_id=sid, title=title, updated_at=0)
                for sid, title in pairs]

    def test_nothing_to_interrupt_says_so(self):
        app = self._app([])
        self.app_cls._interrupt_all(app)
        self.assertEqual(app.cancelled, [])
        self.assertTrue(any("没有正在进行" in line for line in app.logged))

    def test_interrupt_all_cancels_every_listed_session(self):
        app = self._app(self._rows(("session-a", "写文档"), ("b", "跑测试")))
        self.app_cls._interrupt_all(app)
        self.assertEqual(app.cancelled, ["session-a", "b"])
        self.assertTrue(any("写文档" in line and "已中断" in line for line in app.logged))
        self.assertTrue(any("跑测试" in line and "已中断" in line for line in app.logged))

    def test_unreadable_list_is_reported_not_swallowed(self):
        app = self._app([])

        def boom():
            raise sessions.SessionsError("连不上 http://127.0.0.1:3080")

        app._sessions_running = boom
        self.app_cls._interrupt_all(app)
        self.assertTrue(any("读不到会话列表" in line for line in app.logged))

    def test_status_is_refreshed_after_cancelling(self):
        app = self._app(self._rows(("a", "一")))
        self.app_cls._interrupt_all(app)
        self.assertEqual(app.refreshed, 1)


class ControlCenterTests(unittest.TestCase):
    """对话控制：读不到会话不开窗；目录读不到也要能中断和投话。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self, rows):
        app = FakeApp()
        app._sessions_list = lambda: rows
        app._inbox_client = lambda: object()
        app.opened = []
        app._ask_main = lambda fn, *args: app.opened.append(args)
        return app

    @staticmethod
    def _rows(*pairs):
        return [sessions.Session(session_id=sid, title=title, running=running, updated_at=0)
                for sid, title, running in pairs]

    def test_rows_and_catalog_reach_the_window(self):
        rows = self._rows(("a", "写文档", True), ("b", "看文档", False))
        book = {"default": None, "groups": [], "failures": []}
        app = self._app(rows)
        with mock.patch.object(control, "catalog", return_value=book):
            self.app_cls._control_center(app)
        self.assertEqual(len(app.opened), 1)
        self.assertEqual(app.opened[0], (rows, book))

    def test_unreadable_list_opens_nothing(self):
        app = self._app([])

        def boom():
            raise sessions.SessionsError("连不上 http://127.0.0.1:3080")

        app._sessions_list = boom
        self.app_cls._control_center(app)
        self.assertEqual(app.opened, [])
        self.assertTrue(any("读不到会话列表" in line for line in app.logged))

    def test_catalog_failure_still_opens_with_empty_book(self):
        rows = self._rows(("a", "写文档", True))
        app = self._app(rows)
        with mock.patch.object(control, "catalog", side_effect=control.ControlError("读不到模型目录：boom")):
            self.app_cls._control_center(app)
        self.assertEqual(len(app.opened), 1)
        self.assertEqual(app.opened[0][1]["groups"], [])
        self.assertTrue(any("换模型先放着" in line for line in app.logged))


class SupplyMessageTests(unittest.TestCase):
    """补一句话：没有会话就明说；投递后的回执要落到「进没进历史」这一档。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self, rows=(), client=None):
        app = FakeApp()
        app._sessions_running = lambda: list(rows)
        app._receipts = []
        app._receipt_box = None
        app._inbox_client = lambda: client
        app._ask_main = lambda fn, *args: fn(*args)
        app._supply_dialog = lambda rows: None          # 真弹窗在 Tk 里，单测不碰
        return app

    @staticmethod
    def _rows(*pairs):
        return [sessions.Running(session_id=sid, title=title, updated_at=0)
                for sid, title in pairs]

    def test_nothing_running_says_so_instead_of_opening_a_dialog(self):
        app = self._app()
        app._ask_main = lambda *a: self.fail("没有会话就不该弹窗")
        self.app_cls._supply_message(app)
        self.assertTrue(any("没有正在跑的会话" in line for line in app.logged))

    def test_dialog_gets_the_running_rows(self):
        app = self._app(self._rows(("session-a", "写文档")))
        seen = {}
        app._ask_main = lambda fn, rows: seen.setdefault("rows", rows)
        self.app_cls._supply_message(app)
        self.assertEqual([row.session_id for row in seen["rows"]], ["session-a"])

    def test_unreadable_list_is_reported_not_swallowed(self):
        app = self._app()

        def boom():
            raise sessions.SessionsError("连不上 http://127.0.0.1:3080")

        app._sessions_running = boom
        self.app_cls._supply_message(app)
        self.assertTrue(any("读不到会话列表" in line for line in app.logged))

    def test_worker_records_landed_receipt(self):
        class Client:
            def prompt(self, session_id, text, *, request_id=None, mode="queue"):
                return request_id or "console-x"

            def page(self, session_id, *, limit=40):
                return {"records": []}

        app = self._app(client=Client())
        with mock.patch.object(dsh_gui.inbox, "wait",
                               lambda client, receipt, **kw: dataclasses.replace(
                                   receipt, state=inbox.LANDED, detail="历史里找到了这一条")):
            self.app_cls._supply_worker(app, "session-a", "写文档", "补一句")
        self.assertEqual([row.state for row in app._receipts], [inbox.LANDED])
        self.assertTrue(any("已进历史" in line for line in app.logged))

    def test_prompt_failure_becomes_failed_receipt(self):
        class Client:
            def prompt(self, session_id, text, *, request_id=None, mode="queue"):
                raise sessions.SessionsError('session "session-a" not found')

            def page(self, session_id, *, limit=40):
                return {"records": []}

        app = self._app(client=Client())
        self.app_cls._supply_worker(app, "session-a", "写文档", "补一句")
        self.assertEqual([row.state for row in app._receipts], [inbox.FAILED])
        self.assertTrue(any("没投进去" in line for line in app.logged))

    def test_missing_token_becomes_failed_receipt(self):
        app = self._app()

        def no_token():
            raise sessions.SessionsError("还没有 token，读不到会话列表（先刷新状态拿到 token）")

        app._inbox_client = no_token
        self.app_cls._supply_worker(app, "session-a", "写文档", "补一句")
        self.assertEqual([row.state for row in app._receipts], [inbox.FAILED])
        self.assertTrue(any("还没有 token" in line for line in app.logged))

    def test_replace_inserts_when_unknown_and_keeps_twenty(self):
        app = self._app()
        old = inbox.draft("s", "t", "x", now=1.0)
        new = dataclasses.replace(old, state=inbox.QUEUED, request_id="console-1")
        self.app_cls._replace_receipt(app, old, new)
        self.assertEqual(len(app._receipts), 1)
        for index in range(25):
            self.app_cls._add_receipt(app, inbox.draft("s", "t", str(index), now=100.0 + index))
        self.assertEqual(len(app._receipts), 20)


class SessionTokenTests(unittest.TestCase):
    """_token 存的是完整地址，会话接口要裸 token，否则 401。"""

    app_cls = dsh_gui.ConsoleApp

    @staticmethod
    def _app(token):
        app = FakeApp()
        app._token = token
        app._current_token = lambda: token      # 替身没有真身那条「回落到日志」的路
        return app

    def test_full_url_is_unwrapped(self):
        app = self._app("http://127.0.0.1:3080/?token=abc123")
        self.assertEqual(self.app_cls._session_token(app), "abc123")

    def test_bare_token_passes_through(self):
        self.assertEqual(self.app_cls._session_token(self._app("abc123")), "abc123")

    def test_no_token_returns_none(self):
        self.assertIsNone(self.app_cls._session_token(self._app(None)))



class HealthTests(unittest.TestCase):
    """磁盘体检：只报告不动手，清理也只落在 health 认作可清的那些上。"""

    app_cls = dsh_gui.ConsoleApp

    @staticmethod
    def _app():
        app = FakeApp()
        app.submitted = []
        app._submit = lambda name, work, on_done=None: app.submitted.append(name)
        return app

    def test_entry_goes_through_the_task_queue(self):
        app = self._app()
        self.app_cls.on_health_check(app)
        self.assertEqual(app.submitted, ["磁盘体检"])

    def test_check_logs_lines_and_shows_the_dialog(self):
        app = self._app()
        items = [dsh_gui.health.Item("temp", "临时运行目录（1 个）", Path("C:/tmp"), 2048, 3,
                                     True, "可以清")]
        with mock.patch.object(dsh_gui.health, "scan", return_value=items):
            self.app_cls._health_check(app)
        self.assertTrue(any("合计" in line for line in app.logged))
        self.assertEqual(app.health_items, items)

    def test_home_probe_failure_is_not_fatal(self):
        app = self._app()
        with mock.patch.object(dsh_gui.config, "detect_dsh_home", side_effect=OSError("没有")):
            self.assertIsNone(self.app_cls._health_home(app))

    def test_clean_without_candidates_says_so(self):
        app = self._app()
        with mock.patch.object(dsh_gui.health, "removable", return_value=[]):
            self.app_cls._health_clean(app, [])
        self.assertIn("没有可以清理的临时目录。", app.logged)

    def test_clean_reports_freed_bytes(self):
        app = self._app()
        item = dsh_gui.health.Item("temp", "临时运行目录", Path("C:/tmp"), 2048, 3, True, "")
        with mock.patch.object(dsh_gui.health, "removable", return_value=[Path("C:/tmp/dsh-a")]), \
                mock.patch.object(dsh_gui.health, "remove", return_value=(2048, "")):
            self.app_cls._health_clean(app, [item])
        self.assertIn("清理了 1 个临时目录，释放 2.0 KB。", app.logged)

class EnvCheckTests(unittest.TestCase):
    """环境体检与一键装 DSH：只读探测不给安装按钮添乱，装的结果要说人话。"""

    app_cls = dsh_gui.ConsoleApp

    def _app(self):
        app = FakeApp()
        app.dialog = None
        app._ask_main = lambda fn, *args: fn(*args)
        app._env_dialog = lambda rows, root: setattr(app, "dialog", (rows, root))
        app._submitted = []
        app._submit = lambda name, fn, *args: (app._submitted.append(name), fn(*args))
        app._env_check = lambda: self.app_cls._env_check(app)     # 绑定：_submit 只给函数本身
        app._run_streaming = lambda args, root, tag="": self.app_cls._run_streaming(
            app, args, root, tag=tag)
        return app

    def test_probe_logs_every_tool_and_opens_the_dialog(self):
        app = self._app()
        rows = [bootstrap.Tool("Node.js", "C:/n/node.exe", "v22.0.0", "")]
        with mock.patch.object(dsh_gui.bootstrap, "base_dir", return_value=Path("C:/app")), \
                mock.patch.object(dsh_gui.bootstrap, "probe", return_value=rows), \
                mock.patch.object(dsh_gui.bootstrap, "lines", return_value=["Node.js v22.0.0"]):
            self.app_cls.on_env_check(app)
        self.assertEqual(app._submitted, ["环境体检"])
        self.assertIn("Node.js v22.0.0", app.logged)
        self.assertEqual(app.dialog[0], rows)
        self.assertEqual(app.dialog[1], Path("C:/app"))

    def test_install_reports_success_only_when_the_command_lands(self):
        app = self._app()
        with mock.patch.object(dsh_gui.bootstrap, "install_args", return_value=["npm", "install"]), \
                mock.patch.object(dsh_gui.subprocess, "Popen", return_value=_Proc(["added 1 package"], 0)), \
                mock.patch.object(dsh_gui.bootstrap, "dsh_exe", return_value=Path("C:/app/dsh.cmd")), \
                mock.patch.object(Path, "is_file", return_value=True):
            self.app_cls._install_dsh(app, Path("C:/app"))
        self.assertTrue(any(line.startswith("[npm] added 1 package") for line in app.logged))
        self.assertTrue(any("装好了" in line for line in app.logged))

    def test_install_failure_keeps_the_exit_code(self):
        app = self._app()
        with mock.patch.object(dsh_gui.bootstrap, "install_args", return_value=["npm", "install"]), \
                mock.patch.object(dsh_gui.subprocess, "Popen", return_value=_Proc([], 7)), \
                mock.patch.object(dsh_gui.bootstrap, "dsh_exe", return_value=Path("C:/app/dsh.cmd")):
            self.app_cls._install_dsh(app, Path("C:/app"))
        self.assertTrue(any("没装成：npm 退出码 7" in line for line in app.logged))

    def test_install_says_so_when_the_process_cannot_start(self):
        app = self._app()
        with mock.patch.object(dsh_gui.bootstrap, "install_args", return_value=["npm"]), \
                mock.patch.object(dsh_gui.subprocess, "Popen", side_effect=OSError("找不到")):
            self.app_cls._install_dsh(app, Path("C:/app"))
        self.assertTrue(any("装不上：起不来安装进程" in line for line in app.logged))


class PickerRowsTests(unittest.TestCase):
    """模型下拉的纯逻辑：分组标题行不可选、当前值定位。"""

    def test_header_rows_are_marked_not_selectable(self):
        rows = dsh_gui.picker_rows([("▲ DeepSeek（deepseek-official）", "deepseek-official", None),
                                    ("DeepSeek-V4.1-Flash", "deepseek-official", "m1")])
        self.assertEqual(rows, [("▲ DeepSeek（deepseek-official）", True), ("DeepSeek-V4.1-Flash", False)])

    def test_index_finds_the_current_model(self):
        rows = [("▲ A", True), ("a-1", False), ("a-2", False)]
        self.assertEqual(dsh_gui.picker_index(rows, "a-2"), 2)

    def test_index_falls_back_to_first_model_when_value_is_unknown(self):
        rows = [("▲ A", True), ("a-1", False)]
        self.assertEqual(dsh_gui.picker_index(rows, "（还没选模型）"), 1)
        self.assertEqual(dsh_gui.picker_index(rows, ""), 1)

    def test_index_never_lands_on_a_header(self):
        self.assertEqual(dsh_gui.picker_index([("▲ A", True)], "x"), 0)


class UiEnvDialogTests(unittest.TestCase):
    """环境窗搬出去后，主脚本只负责转发；窗口本身由 dshconsole.ui.env_dialog 负责。"""

    def test_build_takes_app_rows_root(self):
        import inspect

        from dshconsole.ui import env_dialog

        self.assertEqual(list(inspect.signature(env_dialog.build).parameters), ["app", "rows", "root"])

    def test_console_env_dialog_forwards(self):
        app = FakeApp()
        calls = []
        root = Path("C:/selftest")
        with mock.patch.object(dsh_gui.ui_env, "build", lambda a, rows, r: calls.append((a, rows, r))):
            dsh_gui.ConsoleApp._env_dialog(app, ["row"], root)
        self.assertEqual(calls, [(app, ["row"], root)])


class _Proc:
    def __init__(self, lines, code):
        self.stdout = iter([line + "\n" for line in lines])
        self._code = code

    def wait(self):
        return self._code


if __name__ == "__main__":
    unittest.main()
