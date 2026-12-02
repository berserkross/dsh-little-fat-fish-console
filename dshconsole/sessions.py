"""读 DSH 的会话列表、中断正在跑的会话。

DSH 没有 REST 会话接口，也没有对应 CLI：会话能力挂在 /api 上的一层 RPC 后面。
调用形状（实测）：

    POST http://127.0.0.1:<port>/api/<endpoint>
    {"type": "client-request", "rpcId": "...", "method": "<endpoint>",
     "payload": {"args": {...}}}

鉴权靠 cookie：先 `GET /?token=<token>`，响应里的 dsh-auth cookie 带进后续请求。
用到的 endpoint（args 外层那个 request 是网关的 wire key，不能省）：

    session/list   args {"_request": {}}                  -> items[].{sessionId,running,updatedAt,projections}
    session/cancel args {"request": {"sessionId": "..."}} -> 中断该会话当前这一轮
    session/prompt args {"request": {"sessionId","requestId","mode","content"}} -> {"accepted": true}
    session/page   args {"request": {"address": {"kind": "session", "sessionId"}, "maxMessages": N}}
                                                          -> {cursor, hasMore, records}

prompt 只回 accepted，不给你 messageId；同一句话约 0.6 s 后会以 agent/inbox/spliced
事件落进历史，记录里 source.rpcId 就是发出去时的 requestId —— 回执靠它对号。
"""
from __future__ import annotations

import http.cookiejar
import json
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass

RPC_TIMEOUT = 6.0
LIST_ENDPOINT = "session/list"
CANCEL_ENDPOINT = "session/cancel"
PROMPT_ENDPOINT = "session/prompt"
PAGE_ENDPOINT = "session/page"
SPLICE_EVENT = "agent/inbox/spliced"
# 实测只有 queue 这一档能用；传别的字面量会被网关的边界校验挡掉，
# 而且错误信息不列出枚举值，所以这里只放确实跑通的那一个。
PROMPT_MODES = ("queue",)


class SessionsError(RuntimeError):
    """连不上、协议不认、或者 DSH 明确拒绝。"""


@dataclass(frozen=True)
class Running:
    """一条正在跑的会话：只留界面上要显示的三样。"""

    session_id: str
    title: str
    updated_at: int


@dataclass(frozen=True)
class Session:
    """列表里的一条会话：中断、换模型、投话都靠它定位。"""

    session_id: str
    title: str
    running: bool
    updated_at: int
    provider: str = ""
    model: str = ""
    effort: str = ""

    @property
    def selection(self) -> str:
        """给人看的一行：provider/model · effort。"""
        if not self.provider or not self.model:
            return "还没选模型"
        tail = f" · {self.effort}" if self.effort else ""
        return f"{self.model}{tail}"


def new_request_id(prefix: str = "console") -> str:
    """一串够独特、又能从历史里一眼认出来的投递号。"""
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def bare_token(token: str) -> str:
    """只留 token 本身。

    调用方手里常常是「带 token 的完整地址」（控制台的 _token 就是这种形态），
    直接拼进 ?token= 会拼出 ?token=http://…，DSH 一律回 401。
    """
    text = str(token or "").strip()
    return text.split("token=", 1)[1] if "token=" in text else text


class Client:
    def __init__(self, port: int, token: str, timeout: float = RPC_TIMEOUT, opener=None):
        self._port = int(port)
        self._token = bare_token(token)
        self._timeout = float(timeout)
        self._opener = opener or urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self._authed = False

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    def _auth(self) -> None:
        """token 换 cookie。302 之后 cookie 已经进 jar，重定向本身不必跟。"""
        if self._authed:
            return
        if not self._token:
            raise SessionsError("还没有 token，读不到会话列表（先刷新状态拿到 token）")
        request = urllib.request.Request(f"{self.base}/?token={self._token}")
        try:
            self._opener.open(request, timeout=self._timeout).close()
        except urllib.error.HTTPError:
            pass
        except (urllib.error.URLError, OSError) as exc:
            raise SessionsError(f"连不上 {self.base}：{exc}") from exc
        self._authed = True

    def _rpc(self, endpoint: str, args: dict) -> dict:
        self._auth()
        body = json.dumps({"type": "client-request", "rpcId": "console",
                           "method": endpoint, "payload": {"args": args}}).encode("utf-8")
        request = urllib.request.Request(f"{self.base}/api/{endpoint}", data=body,
                                         headers={"Content-Type": "application/json"},
                                         method="POST")
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise SessionsError(f"这份 DSH 不认识 {endpoint}（会话接口不可用）") from exc
            raise SessionsError(f"{endpoint} 返回 HTTP {exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise SessionsError(f"连不上 {self.base}：{exc}") from exc
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except ValueError as exc:
            raise SessionsError(f"{endpoint} 回来的内容不是 JSON") from exc
        result = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(result, dict) or not result.get("ok"):
            error = (result or {}).get("error") or {}
            raise SessionsError(str(error.get("message") or f"{endpoint} 被 DSH 拒绝"))
        return result.get("value") or {}

    def sessions(self) -> list[Session]:
        """全部会话，正在跑的在前面，其余按最近更新倒序。

        换模型必须知道会话当前的 provider/model/effort，所以顺路把 projections 里那份
        选择读出来，而不是再发一次请求。
        """
        value = self._rpc(LIST_ENDPOINT, {"_request": {}})
        rows: list[Session] = []
        for item in value.get("items") or []:
            if not isinstance(item, dict):
                continue
            projections = item.get("projections") or {}
            values = projections.get("values") if isinstance(projections, dict) else None
            values = values if isinstance(values, dict) else {}
            raw = values.get("modelSelection") or {}
            chosen = raw.get("next") if isinstance(raw, dict) else None
            chosen = chosen if isinstance(chosen, dict) else {}
            rows.append(Session(
                session_id=str(item.get("sessionId") or ""),
                title=str(values.get("title") or "（没有标题）"),
                running=bool(item.get("running")),
                updated_at=int(item.get("updatedAt") or 0),
                provider=str(chosen.get("provider") or ""),
                model=str(chosen.get("model") or ""),
                effort=str(chosen.get("reasoningEffort") or ""),
            ))
        rows.sort(key=lambda row: (not row.running, -row.updated_at))
        return rows

    def running(self) -> list[Running]:
        """只挑 running=true 的会话：列表里躺着的历史会话没有中断的意义。"""
        rows = [Running(session_id=row.session_id, title=row.title, updated_at=row.updated_at)
                for row in self.sessions() if row.running]
        rows.sort(key=lambda row: row.updated_at)
        return rows

    def cancel(self, session_id: str) -> None:
        self._rpc(CANCEL_ENDPOINT, {"request": {"sessionId": str(session_id)}})

    def prompt(self, session_id: str, text: str, *, request_id: str | None = None,
               mode: str = "queue") -> str:
        """把一句话送进会话，返回本次的 requestId（后面复核就靠它）。"""
        body = str(text or "")
        if not body.strip():
            raise SessionsError("内容是空的，没发出去")
        if mode not in PROMPT_MODES:
            raise SessionsError(f"不认的投放方式 {mode!r}；目前实测可用的只有 "
                                + "、".join(PROMPT_MODES))
        key = str(request_id or new_request_id())
        value = self._rpc(PROMPT_ENDPOINT, {"request": {
            "sessionId": str(session_id), "requestId": key, "mode": mode,
            "content": [{"type": "text", "text": body}]}})
        if value.get("accepted") is False:
            raise SessionsError("DSH 没有收下这条（accepted=false）")
        return key

    def page(self, session_id: str, *, limit: int = 40) -> dict:
        """读会话最近若干条历史记录；回执复核、内容抽查都走这里。"""
        return self._rpc(PAGE_ENDPOINT, {"request": {
            "address": {"kind": "session", "sessionId": str(session_id)},
            "maxMessages": max(1, int(limit))}})


def _client(port: int, token: str, **kwargs) -> Client:
    return Client(port, token, **kwargs)


def rpc_ids(page: dict) -> set[str]:
    """从一页历史里挖出所有「用户投递」的 rpcId。

    投递的消息不是一条 message，而是一个 agent/inbox/spliced 事件：
    data.inserted[i].source.rpcId 就是发出去时带的 requestId。
    """
    found: set[str] = set()
    for record in (page or {}).get("records") or []:
        event = record.get("event") if isinstance(record, dict) else None
        if not isinstance(event, dict) or event.get("type") != SPLICE_EVENT:
            continue
        data = event.get("data") or {}
        for item in data.get("inserted") or []:
            source = item.get("source") if isinstance(item, dict) else None
            key = (source or {}).get("rpcId")
            if key:
                found.add(str(key))
    return found


def landed(page: dict, request_id: str) -> bool:
    """这句话到底进没进历史。"""
    return bool(request_id) and str(request_id) in rpc_ids(page)


def running(port: int, token: str, **kwargs) -> list[Running]:
    return _client(port, token, **kwargs).running()


def sessions(port: int, token: str, **kwargs) -> list[Session]:
    return _client(port, token, **kwargs).sessions()


def prompt(port: int, token: str, session_id: str, text: str, *,
           request_id: str | None = None, mode: str = "queue", **kwargs) -> str:
    """一次性投递；kwargs 只给 Client 构造用（timeout/opener）。"""
    client = _client(port, token, **kwargs)
    return client.prompt(session_id, text, request_id=request_id, mode=mode)


def page(port: int, token: str, session_id: str, *, limit: int = 40, **kwargs) -> dict:
    return _client(port, token, **kwargs).page(session_id, limit=limit)


def cancel(port: int, token: str, session_ids, **kwargs) -> list[tuple[str, str]]:
    """逐个中断，返回 (会话号, 结果说明)；一个失败不影响其余。"""
    client = _client(port, token, **kwargs)
    results: list[tuple[str, str]] = []
    for session_id in session_ids:
        try:
            client.cancel(session_id)
        except SessionsError as exc:
            results.append((str(session_id), f"失败：{exc}"))
        else:
            results.append((str(session_id), "已中断"))
    return results
