"""只读 DSH 自己的调度存储，回答「接下来有没有排好的任务」。

DSH 的定时任务存在 <DSH_HOME>/storages/schedule.json：tables.tasks[*].record 里有
title 与 scheduledAt（UTC ISO）。控制台只读这一个文件，绝不写它 —— 写坏了等于替用户
毁掉他排的活。停 DSH 前拿它提醒一句「23:05 还有任务待跑」就够了。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


def home_dir(dsh_home: str | Path | None = None) -> Path:
    if dsh_home:
        return Path(dsh_home)
    env = os.environ.get("DSH_HOME")
    if env:
        return Path(env)
    return Path.home() / ".dsh"


def store_path(dsh_home: str | Path | None = None) -> Path:
    return home_dir(dsh_home) / "storages" / "schedule.json"


def _instant(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def upcoming(within_minutes: int = 30, now: datetime | None = None,
             path: str | Path | None = None) -> list[dict]:
    """未来 within_minutes 内会触发的任务，按时间排序；读不到就当没有，不抛异常。"""
    target = Path(path) if path else store_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    tasks = ((raw.get("tables") or {}).get("tasks") or {}) if isinstance(raw, dict) else {}
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.astimezone()
    found = []
    for entry in tasks.values():
        record = (entry or {}).get("record") or {}
        when = _instant(record.get("scheduledAt") or "")
        if when is None:
            continue
        delta = when - moment
        if timedelta(0) <= delta <= timedelta(minutes=max(0, int(within_minutes))):
            found.append({"title": str(record.get("title") or "（没有标题）"),
                          "at": when.astimezone().strftime("%H:%M"),
                          "in_min": int(delta.total_seconds() // 60)})
    found.sort(key=lambda item: item["in_min"])
    return found


def summary(items: list[dict]) -> str:
    """一行话术：给倒计时窗用。没有任务时返回空串。"""
    if not items:
        return ""
    head = items[0]
    more = f"（还有 {len(items) - 1} 个）" if len(items) > 1 else ""
    return f"注意：{head['at']} 有 1 个任务待跑{more}"
