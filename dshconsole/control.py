"""会话控制面：读模型目录、给某个会话换模型与思考强度。

为什么单独一个模块：这两件事都不是「读列表」也不是「投一句话」，而是**改会话的选择**，
出错时要说清是网关不认、还是会话已经跑起来了。界面只负责摆按钮。

wire（实测）：

    session/modelCatalog  args {}                                     -> {default, routableProviders, groups, failures}
    session/selectModel   args {"request": {sessionId, provider, model, reasoningEffort?}}
                                                                       -> {"selected": {...}}

两条都踩过的坑：reasoningEffort 传空串会被边界校验挡回来，所以没值就整个字段不传。
"""
from __future__ import annotations

from dataclasses import dataclass

CATALOG_ENDPOINT = "session/modelCatalog"
SELECT_ENDPOINT = "session/selectModel"


class ControlError(RuntimeError):
    """网关不认、会话不存在，或者这次不允许改。"""


@dataclass(frozen=True)
class Model:
    """目录里的一个模型。"""

    id: str
    name: str
    efforts: tuple[str, ...] = ()
    default_effort: str = ""

    @property
    def label(self) -> str:
        return self.name or self.id


@dataclass(frozen=True)
class Group:
    """一个 provider 下的模型。"""

    id: str
    name: str
    models: tuple[Model, ...]


def parse_catalog(value: dict) -> dict:
    """把 modelCatalog 的回包收成界面要的三样：默认选择、分组的模型、失败项。

    目录是外部数据：字段缺了就当没有，绝不让界面因为少一个键而崩。
    """
    raw_groups = value.get("groups") if isinstance(value, dict) else None
    groups: list[Group] = []
    for raw in raw_groups or []:
        if not isinstance(raw, dict):
            continue
        models: list[Model] = []
        for item in raw.get("models") or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            reasoning = item.get("reasoning") if isinstance(item.get("reasoning"), dict) else {}
            efforts = tuple(str(effort.get("id")) for effort in reasoning.get("efforts") or []
                            if isinstance(effort, dict) and effort.get("id"))
            models.append(Model(id=str(item["id"]),
                                name=str(item.get("name") or item["id"]),
                                efforts=efforts,
                                default_effort=str(reasoning.get("defaultEffort") or "")))
        if models:
            groups.append(Group(id=str(raw.get("id") or ""),
                                name=str(raw.get("name") or raw.get("id") or ""),
                                models=tuple(models)))
    default = value.get("default") if isinstance(value, dict) else None
    failures = value.get("failures") if isinstance(value, dict) else None
    return {
        "default": default if isinstance(default, dict) else None,
        "groups": groups,
        "failures": [str(item) for item in failures or []],
    }


def may_switch(session) -> tuple[bool, str]:
    """跑着的时候不让换：写的是「下一轮选择」，这一轮还会用旧模型，容易让人误判。"""
    if getattr(session, "running", False):
        return False, "这一轮还在跑，等它结束再换（换的是下一轮的选择）"
    return True, ""


def select_body(session_id: str, provider: str, model: str, effort: str = "") -> dict:
    """拼 selectModel 的 args：空 effort 不传字段，否则网关边界校验会拒。"""
    if not session_id or not provider or not model:
        raise ControlError("会话、provider、model 三样都得有")
    request = {"sessionId": str(session_id), "provider": str(provider), "model": str(model)}
    if effort:
        request["reasoningEffort"] = str(effort)
    return {"request": request}


def select(client, session_id: str, provider: str, model: str, effort: str = "") -> dict:
    """换一个会话的模型选择，返回网关归一化之后的 selected。"""
    try:
        value = client._rpc(SELECT_ENDPOINT, select_body(session_id, provider, model, effort))
    except Exception as exc:      # noqa: BLE001 - 统一换成带上下文的错误，界面只显示这一句
        raise ControlError(f"换模型没成功：{exc}") from exc
    selected = value.get("selected") if isinstance(value, dict) else None
    if not isinstance(selected, dict) or not selected.get("model"):
        raise ControlError("网关没说换成什么，按失败算")
    return selected


def catalog(client) -> dict:
    try:
        value = client._rpc(CATALOG_ENDPOINT, {})
    except Exception as exc:      # noqa: BLE001
        raise ControlError(f"读不到模型目录：{exc}") from exc
    return parse_catalog(value if isinstance(value, dict) else {})


SECTION_MARK = "▸"


def menu_rows(book: dict) -> list[tuple[str, str, "Model | None"]]:
    """下拉里的每一行：(显示文本, provider, 模型)。分组标题那一行的模型是 None。

    原生输入框就是按上游供应商分组的。这里把同一份目录摊平成「标题 + 模型」，
    下拉里才能一眼看出每个模型属于哪个上游；不同 provider 撞同名时补上 provider，
    否则两个同名模型在下拉里根本分不出来。
    """
    rows: list[tuple[str, str, Model | None]] = []
    seen: set[str] = set()
    for group in book["groups"]:
        title = group.name or group.id
        rows.append((f"{SECTION_MARK} {title}（{group.id}）", group.id, None))
        for item in group.models:
            text = item.label
            if text in seen:
                text = f"{text}（{group.id}）"
            seen.add(text)
            rows.append((text, group.id, item))
    return rows


def effort_choices(model: Model) -> tuple[str, ...]:
    """思考强度候选：没有 reasoning 的模型给一个空串，界面据此把下拉禁用。"""
    return model.efforts or ("",)


def summary(selected: dict) -> str:
    """一条给人看的回执：daemon/deepseek-flash · high。"""
    provider = str(selected.get("provider") or "")
    model = str(selected.get("model") or "")
    effort = str(selected.get("reasoningEffort") or "")
    text = f"{model}（{provider}）" if provider else model
    return f"{text} · {effort}" if effort else text


# ---------------- 批量勾选 ----------------
# 勾选是界面状态，但「勾了之后按下去会发生什么」是规则：全选/反选怎么算、批量中断跳过谁、
# 批量换模型什么时候整批拒绝。这些规则放在这里，界面只管摆按钮和画结果。


def check_all(rows) -> set[str]:
    """全选：当前列表里的每一个会话。"""
    return {row.session_id for row in rows}


def invert(rows, checked) -> set[str]:
    """反选：列表里有、没勾的勾上，勾了的取消；顺着 rows 走，不依赖 set 顺序。"""
    chosen = set(checked or ())
    return {row.session_id for row in rows if row.session_id not in chosen}


def picked_ids(rows, checked) -> list[str]:
    """勾选集 ∩ 现有会话，按列表顺序给出：界面靠这个顺序，而不是 set 的迭代顺序。"""
    wanted = set(checked or ())
    return [row.session_id for row in rows if row.session_id in wanted]


def interrupt_targets(rows, checked) -> tuple[list[str], list[str]]:
    """分成「会真的中断」和「没在跑、跳过」两拨，跳过多少要写进提示。"""
    chosen = set(checked or ())
    running: list[str] = []
    idle: list[str] = []
    for row in rows:
        if row.session_id not in chosen:
            continue
        (running if row.running else idle).append(row.session_id)
    return running, idle


def switch_blocker(rows, checked) -> str:
    """批量换模型的前提：至少勾一个，且一个都没在跑。

    跑着的会话改的是「下一轮选择」，整批下去会有人立刻生效、有人等下一轮，
    与其让人以为全生效了，不如整批拒绝并点名是谁。
    """
    chosen = set(checked or ())
    if not chosen:
        return "先勾选至少一个会话。"
    for row in rows:
        if row.session_id in chosen and row.running:
            title = (row.title or row.session_id)[:20]
            return f"「{title}」还在跑：等这一轮结束再批量换（跑着改只对下一轮生效）。"
    return ""


def selection_line(rows, checked) -> str:
    """「已选 3 个 · 2 个在跑」——人扫一眼就知道按下去会发生什么。"""
    chosen = set(picked_ids(rows, checked))
    if not chosen:
        return "还没勾选（勾上才能批量操作）"
    running = sum(1 for row in rows if row.session_id in chosen and row.running)
    return f"已选 {len(chosen)} 个 · {running} 个在跑" if running else f"已选 {len(chosen)} 个"
