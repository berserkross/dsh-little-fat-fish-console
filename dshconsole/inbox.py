"""入队回执：把一句话补进会话，再盯住它到底进没进历史。

为什么非要两步：`session/prompt` 只回一个 `{"accepted": true}` —— 「网关收下了」
不等于「会话历史里有了」。实测同一句话约 0.6 s 后才以 agent/inbox/spliced 事件
落进历史，而那条记录带着我们发出去的 requestId（`source.rpcId`），所以复核是
精确的：拿 requestId 去 session/page 里找，找到就是进了，找不到就是没进。

这个模块只做状态机，不碰线程、不碰界面：界面在工作线程里调 `send` 拿回执，
再每隔两秒调一次 `check`，或者直接 `wait` 到出结果。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace

from . import sessions

# 一条投递的五个状态：投递中 -> 已投递(等回执) -> 已进历史 / 没进历史；投递本身失败则失败。
SENDING = "sending"
QUEUED = "queued"
LANDED = "landed"
MISSING = "missing"
FAILED = "failed"

# 还没定论的两种：界面上要标成「待确认」，不能算成功也不能算失败。
PENDING = (SENDING, QUEUED)

TEXT = {
    SENDING: "正在投递…",
    QUEUED: "已投递，等回执",
    LANDED: "已进历史",
    MISSING: "没进历史",
    FAILED: "没投进去",
}

# 复核默认预算：0.6 s 是实测值，给到 30 s 已经宽松；再久就说明它压根没进去。
CONFIRM_SECONDS = 30.0
CONFIRM_EVERY = 2.0


@dataclass(frozen=True)
class Receipt:
    """一条投递的回执：谁、发了什么、现在到了哪一步。"""

    session_id: str
    title: str
    text: str
    request_id: str = ""
    state: str = SENDING
    detail: str = ""
    at: float = 0.0

    @property
    def done(self) -> bool:
        return self.state not in PENDING

    @property
    def ok(self) -> bool:
        return self.state == LANDED


def draft(session_id: str, title: str, text: str, *, now: float | None = None) -> Receipt:
    """还没发出去的一条草稿回执；时间戳取当下，方便看板排序。"""
    return Receipt(session_id=str(session_id), title=str(title or "（没有标题）"),
                   text=str(text or ""), state=SENDING, detail="", at=now if now is not None else time.time())


def send(client, receipt: Receipt, *, request_id: str | None = None,
         now: float | None = None) -> Receipt:
    """投递一次，返回新回执（失败也返回回执，不抛）。"""
    stamp = now if now is not None else time.time()
    try:
        key = client.prompt(receipt.session_id, receipt.text, request_id=request_id)
    except Exception as exc:  # noqa: BLE001 - 网络/协议/内容错误都要落成回执给人看
        return replace(receipt, state=FAILED, detail=str(exc) or type(exc).__name__, at=stamp)
    return replace(receipt, request_id=str(key), state=QUEUED, detail="网关已收下", at=stamp)


def check(client, receipt: Receipt, *, limit: int = 40, now: float | None = None) -> Receipt:
    """复核一次：历史里找到这条 requestId 就定案，找不到就保持待确认。"""
    if receipt.state != QUEUED or not receipt.request_id:
        return receipt
    stamp = now if now is not None else time.time()
    try:
        page = client.page(receipt.session_id, limit=limit)
    except Exception as exc:  # noqa: BLE001 - 复核失败不等于没进去，保持待确认
        return replace(receipt, detail=f"复核没成功：{exc}", at=stamp)
    if sessions.landed(page, receipt.request_id):
        return replace(receipt, state=LANDED, detail="历史里找到了这一条", at=stamp)
    return replace(receipt, detail="还没在历史里看到", at=stamp)


def wait(client, receipt: Receipt, *, seconds: float = CONFIRM_SECONDS,
         every: float = CONFIRM_EVERY, sleep=time.sleep, clock=time.monotonic) -> Receipt:
    """轮询到定案或超时；超时按「没进历史」收尾，并写清等了多少秒。"""
    current = check(client, receipt)
    deadline = clock() + max(0.0, float(seconds))
    while current.state == QUEUED and clock() < deadline:
        sleep(max(0.0, float(every)))
        current = check(client, current)
    if current.state == QUEUED:
        return replace(current, state=MISSING,
                       detail=f"{float(seconds):.0f} 秒内没在历史里看到", at=time.time())
    return current


def line(receipt: Receipt, *, width: int = 34) -> str:
    """看板上的一行：状态在前，谁和哪句话在后。"""
    clock_text = time.strftime("%H:%M:%S", time.localtime(receipt.at)) if receipt.at else "--:--:--"
    head = receipt.title or receipt.session_id
    if len(head) > width:
        head = head[: max(1, width - 1)] + "…"
    body = receipt.text.strip().replace("\n", " ")
    if len(body) > width:
        body = body[: max(1, width - 1)] + "…"
    tail = f"（{receipt.detail}）" if receipt.detail and not receipt.ok else ""
    return f"{clock_text}  {TEXT.get(receipt.state, receipt.state)}  {head}：{body}{tail}"
