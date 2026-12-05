"""定时启停：DSH 服务本体的时段规则（模型 + 存储 + 到点判定）。

一条规则 = 一个时间点 + 一个动作。控制台只在自己在跑的时候执行它们：DSH 停着的时候
没有任何进程能替它读这份文件，所以「控制台不在线则规则不生效」是物理事实，不是策略。
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from dshconsole import config

STORE_ENV = "DSH_CONSOLE_PLAN"
# 到点后这么久之内仍算「这一轮」；再晚就是错过了 —— 半夜关机规则不会在早上开机时才补一次。
GRACE = timedelta(minutes=10)
ACTIONS = ("start", "stop")
KINDS = ("daily", "once")
MODES = ("wait", "cut")
ACTION_TEXT = {"start": "启动", "stop": "停止"}
KIND_TEXT = {"daily": "每日", "once": "一次性"}
MODE_TEXT = {"wait": "等跑完再停", "cut": "直接中断"}


def store_path() -> Path:
    override = os.environ.get(STORE_ENV)
    if override:
        return Path(override)
    return config.config_path().parent / "plan.json"


@dataclass
class Rule:
    id: str
    action: str = "stop"
    at: str = "23:00"
    kind: str = "daily"
    enabled: bool = False
    # 仅停止用：wait = 等正在跑的会话结束（有上限），cut = 直接中断
    mode: str = "wait"
    remind: bool = False
    countdown: int = 30
    cap_min: int = 120
    last_fired: str = ""


@dataclass
class State:
    rules: list[Rule] = field(default_factory=list)
    dsh_autostart: bool = False


def parse_at(text: str) -> tuple[int, int] | None:
    """「HH:MM」→ (小时, 分钟)；写错了返回 None，不猜。"""
    try:
        hour, minute = (int(part) for part in str(text).strip().split(":", 1))
    except (TypeError, ValueError):
        return None
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return None


def normalize(rule: Rule) -> Rule:
    """把界面上手写的数字收进安全区间，越界不报错、就近夹住。"""
    rule.action = rule.action if rule.action in ACTIONS else "stop"
    rule.kind = rule.kind if rule.kind in KINDS else "daily"
    rule.mode = rule.mode if rule.mode in MODES else "wait"
    parsed = parse_at(rule.at)
    rule.at = "%02d:%02d" % parsed if parsed else "23:00"
    rule.countdown = max(5, min(600, int(rule.countdown or 30)))
    rule.cap_min = max(1, min(1440, int(rule.cap_min or 120)))
    return rule


def due(rule: Rule, now: datetime) -> bool:
    """这一条现在该不该执行：启用着、到点了、这一轮还没跑过、且没超过宽限。"""
    if not rule.enabled:
        return False
    parsed = parse_at(rule.at)
    if parsed is None:
        return False
    target = now.replace(hour=parsed[0], minute=parsed[1], second=0, microsecond=0)
    if now < target or now - target > GRACE:
        return False
    if not rule.last_fired:
        return True
    last = rule.last_fired[:10]
    if rule.kind == "once":
        return False
    return last != now.strftime("%Y-%m-%d")


def mark_fired(rule: Rule, now: datetime) -> None:
    rule.last_fired = now.strftime("%Y-%m-%d %H:%M")
    if rule.kind == "once":
        rule.enabled = False


def describe(rule: Rule) -> str:
    parts = [f"{rule.at} {ACTION_TEXT.get(rule.action, rule.action)}", KIND_TEXT.get(rule.kind, rule.kind)]
    if rule.action == "stop":
        parts.append(MODE_TEXT.get(rule.mode, rule.mode))
        if rule.mode == "wait":
            parts.append(f"最多等 {rule.cap_min} 分钟")
        if rule.remind:
            parts.append(f"倒计时 {rule.countdown}s")
    return " · ".join(parts)


def _rule_from(raw: dict) -> Rule | None:
    try:
        rule = Rule(**{key: raw[key] for key in Rule.__dataclass_fields__ if key in raw})
    except TypeError:
        return None
    return normalize(rule)


def load(path: str | Path | None = None) -> State:
    target = Path(path) if path else store_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return State()
    if not isinstance(raw, dict):
        return State()
    rules = [rule for rule in (_rule_from(item) for item in raw.get("rules") or [] if isinstance(item, dict))
             if rule is not None and rule.id]
    return State(rules=rules, dsh_autostart=bool(raw.get("dsh_autostart")))


def save(state: State, path: str | Path | None = None) -> Path:
    target = Path(path) if path else store_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"rules": [asdict(rule) for rule in state.rules], "dsh_autostart": state.dsh_autostart}
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def new_id(now: datetime | None = None) -> str:
    stamp = (now or datetime.now()).strftime("%Y%m%d%H%M%S")
    return "plan-" + stamp
