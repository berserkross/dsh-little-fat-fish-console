"""入队回执与 session/prompt|page 的线上形状（不联网，全部打桩）。"""
from __future__ import annotations

import pytest

from dshconsole import inbox, sessions


class FakeClient:
    """只实现 inbox 用到的两个方法，并按脚本吐出历史页。"""

    def __init__(self, pages=None, *, prompt_error=None):
        self.pages = list(pages or [])
        self.prompt_error = prompt_error
        self.sent = []
        self.asked = []

    def prompt(self, session_id, text, *, request_id=None, mode="queue"):
        if self.prompt_error:
            raise self.prompt_error
        key = request_id or "console-test"
        self.sent.append((session_id, text, key, mode))
        return key

    def page(self, session_id, *, limit=40):
        self.asked.append((session_id, limit))
        return self.pages.pop(0) if self.pages else {"records": []}


def page_with(rpc_id: str) -> dict:
    return {"cursor": 9, "hasMore": False, "records": [
        {"type": "event", "event": {"type": "assistant/message", "seq": 1, "data": {}}},
        {"type": "event", "event": {"type": sessions.SPLICE_EVENT, "seq": 2, "data": {
            "target": "next-turn", "start": 0,
            "inserted": [{"role": "user", "content": [{"type": "text", "text": "hi"}],
                          "source": {"kind": "user", "rpcId": rpc_id}, "id": "m1"}]}}},
    ]}


# ---- 线上形状：args 外层必须包 request ----

def test_prompt_wire_shape(monkeypatch):
    client = sessions.Client(3080, "tok")
    seen = {}

    def fake_rpc(endpoint, args):
        seen["endpoint"], seen["args"] = endpoint, args
        return {"accepted": True}

    monkeypatch.setattr(client, "_rpc", fake_rpc)
    key = client.prompt("session-x", "补一句", request_id="console-abc")
    assert seen["endpoint"] == "session/prompt"
    assert seen["args"] == {"request": {
        "sessionId": "session-x", "requestId": "console-abc", "mode": "queue",
        "content": [{"type": "text", "text": "补一句"}]}}
    assert key == "console-abc"


def test_prompt_generates_request_id_and_rejects_empty(monkeypatch):
    client = sessions.Client(3080, "tok")
    monkeypatch.setattr(client, "_rpc", lambda endpoint, args: {"accepted": True})
    key = client.prompt("session-x", "补一句")
    assert key.startswith("console-") and len(key) > len("console-")
    with pytest.raises(sessions.SessionsError):
        client.prompt("session-x", "   ")
    with pytest.raises(sessions.SessionsError):
        client.prompt("session-x", "补一句", mode="interrupt")


def test_prompt_reports_rejection(monkeypatch):
    client = sessions.Client(3080, "tok")
    monkeypatch.setattr(client, "_rpc", lambda endpoint, args: {"accepted": False})
    with pytest.raises(sessions.SessionsError):
        client.prompt("session-x", "补一句")


def test_page_wire_shape(monkeypatch):
    client = sessions.Client(3080, "tok")
    seen = {}

    def fake_rpc(endpoint, args):
        seen["endpoint"], seen["args"] = endpoint, args
        return {}

    monkeypatch.setattr(client, "_rpc", fake_rpc)
    client.page("session-x", limit=7)
    assert seen["endpoint"] == "session/page"
    assert seen["args"] == {"request": {"address": {"kind": "session", "sessionId": "session-x"},
                                        "maxMessages": 7}}


# ---- 历史里认回执 ----

def test_rpc_ids_walks_splice_events():
    page = page_with("console-1")
    assert sessions.rpc_ids(page) == {"console-1"}
    assert sessions.landed(page, "console-1")
    assert not sessions.landed(page, "console-2")
    assert sessions.rpc_ids({"records": [{"type": "event", "event": {"type": "other"}}]}) == set()
    assert sessions.rpc_ids({}) == set()


# ---- 回执状态机 ----

def test_send_marks_queued_and_keeps_request_id():
    client = FakeClient()
    receipt = inbox.draft("s1", "会话一", "补一句", now=100.0)
    assert receipt.state == inbox.SENDING and not receipt.done
    sent = inbox.send(client, receipt, request_id="console-1", now=101.0)
    assert sent.state == inbox.QUEUED and sent.request_id == "console-1" and sent.at == 101.0
    assert client.sent == [("s1", "补一句", "console-1", "queue")]


def test_send_failure_becomes_receipt_not_exception():
    client = FakeClient(prompt_error=sessions.SessionsError("session \"s1\" not found"))
    sent = inbox.send(client, inbox.draft("s1", "会话一", "补一句"), request_id="console-1")
    assert sent.state == inbox.FAILED and "not found" in sent.detail and sent.done


def test_check_lands_when_history_has_request_id():
    client = FakeClient([page_with("console-1")])
    sent = inbox.send(client, inbox.draft("s1", "会话一", "补一句"), request_id="console-1")
    checked = inbox.check(client, sent)
    assert checked.state == inbox.LANDED and checked.ok and "找到" in checked.detail


def test_check_keeps_pending_when_not_yet_in_history():
    client = FakeClient([{"records": []}])
    sent = inbox.send(client, inbox.draft("s1", "会话一", "补一句"), request_id="console-1")
    checked = inbox.check(client, sent)
    assert checked.state == inbox.QUEUED and not checked.done


def test_check_survives_page_error():
    class Broken(FakeClient):
        def page(self, session_id, *, limit=40):
            raise sessions.SessionsError("连不上")

    sent = inbox.send(Broken(), inbox.draft("s1", "会话一", "补一句"), request_id="console-1")
    checked = inbox.check(Broken(), sent)
    assert checked.state == inbox.QUEUED and "复核没成功" in checked.detail


def test_wait_polls_until_landed():
    client = FakeClient([{"records": []}, {"records": []}, page_with("console-1")])
    sent = inbox.send(client, inbox.draft("s1", "会话一", "补一句"), request_id="console-1")
    slept = []
    done = inbox.wait(client, sent, seconds=10.0, every=1.0, sleep=slept.append, clock=iter([0, 1, 2, 3]).__next__)
    assert done.state == inbox.LANDED and slept == [1.0, 1.0]
    assert len(client.asked) == 3


def test_wait_times_out_as_missing():
    client = FakeClient()
    sent = inbox.send(client, inbox.draft("s1", "会话一", "补一句"), request_id="console-1")
    ticks = iter([0, 0, 5, 11])
    done = inbox.wait(client, sent, seconds=10.0, every=1.0, sleep=lambda s: None, clock=lambda: next(ticks))
    assert done.state == inbox.MISSING and "10 秒" in done.detail


def test_line_shows_state_and_truncates():
    receipt = inbox.draft("s1", "一个很长很长很长很长很长很长很长很长的会话标题", "x" * 80, now=100.0)
    landed = inbox.Receipt(**{**receipt.__dict__, "state": inbox.LANDED, "detail": "历史里找到了这一条"})
    text = inbox.line(landed, width=20)
    assert "已进历史" in text and "…" in text and "（" not in text
    missing = inbox.Receipt(**{**receipt.__dict__, "state": inbox.MISSING, "detail": "30 秒内没在历史里看到"})
    assert "没进历史" in inbox.line(missing)
    assert inbox.TEXT[inbox.QUEUED] == "已投递，等回执"
