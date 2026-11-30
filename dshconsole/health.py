"""磁盘体检：只算出体积和能不能动，不界面上不替任何人做决定。

这里的规矩来自 2.8.0 的方案：**保守**只动可再生产物。所以每个条目都带一个
`safe` 标记，只有 `safe` 的才会被真的删掉，其余只报体积和一句"为什么不动"。

为什么写得这么小心：磁盘上全是"看着像垃圾其实不是"的东西 ——
`attachments` 是对话里的图片和文件、`sessions` 是会话记录、`node_modules`
删了 DSH 直接起不来。这些一律只读报告，不提供删除入口。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

#: 临时目录里认作"DSH 自己留下的"前缀。
TEMP_PREFIXES = ("dsh-", "_MEI")

#: 超过这个岁数的临时目录才算可清（刚起的那个可能是正在跑的实例）。
MIN_AGE_HOURS = 24.0

#: 统计时最多走这么多条目，防止在巨型目录上卡住界面。
STAT_COUNT_CAP = 50_000


@dataclass(frozen=True)
class Item:
    """体检报告里的一行。"""

    key: str
    label: str
    path: Path | None
    size: int
    files: int
    safe: bool
    note: str


def human_bytes(size: int) -> str:
    """把字节数写成人话（1024 进制，最多一位小数）。"""
    value = float(max(0, int(size)))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def dir_stats(path: Path, *, cap: int = STAT_COUNT_CAP) -> tuple[int, int]:
    """返回 (字节数, 文件数)。路径不存在或读不动就返回 0。"""
    total = 0
    count = 0
    stack = [Path(path)]
    while stack and count < cap:
        current = stack.pop()
        try:
            if current.is_file():
                total += current.stat().st_size
                count += 1
                continue
            for child in current.iterdir():
                if child.is_dir() and not child.is_symlink():
                    stack.append(child)
                else:
                    try:
                        total += child.stat().st_size
                        count += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total, count


def _age_hours(path: Path, now: float) -> float | None:
    try:
        return (now - path.stat().st_mtime) / 3600.0
    except OSError:
        return None


def temp_entries(temp: Path, *, now: float | None = None, min_age_hours: float = MIN_AGE_HOURS) -> list[Path]:
    """临时目录里够旧、认得出是 DSH 自己留下的那些目录。"""
    stamp = time.time() if now is None else now
    found: list[Path] = []
    try:
        children = list(Path(temp).iterdir())
    except OSError:
        return []
    for child in children:
        if not child.name.startswith(TEMP_PREFIXES):
            continue
        age = _age_hours(child, stamp)
        if age is None or age < min_age_hours:
            continue
        found.append(child)
    return sorted(found)


#: 找 node_modules 时不往里钻的目录：它们要么没有依赖，要么大得没必要走。
SKIP_WALK = {"attachments", "sessions", "cache", "node_modules", ".git"}


def find_modules(home: Path, *, max_depth: int = 6) -> list[Path]:
    """在 DSH_HOME 里找 node_modules（有界深度，跳过明显无关的大目录）。"""
    root = Path(home)
    found: list[Path] = []
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        current, depth = stack.pop()
        try:
            children = list(current.iterdir())
        except OSError:
            continue
        for child in children:
            try:
                if not child.is_dir() or child.is_symlink():
                    continue
            except OSError:
                continue
            if child.name == "node_modules":
                found.append(child)
                continue
            if child.name in SKIP_WALK or depth + 1 >= max_depth:
                continue
            stack.append((child, depth + 1))
    return sorted(found)


def scan(
    *,
    home: Path | None,
    temp: Path,
    now: float | None = None,
    min_age_hours: float = MIN_AGE_HOURS,
) -> list[Item]:
    """扫一遍，给出"能清的"和"只能看的"两类条目。"""
    stamp = time.time() if now is None else now
    items: list[Item] = []

    stale = temp_entries(temp, now=stamp, min_age_hours=min_age_hours)
    size = 0
    files = 0
    for path in stale:
        one_size, one_files = dir_stats(path)
        size += one_size
        files += one_files
    items.append(
        Item(
            key="temp",
            label=f"临时运行目录（{len(stale)} 个）",
            path=Path(temp) if stale else None,
            size=size,
            files=files,
            safe=bool(stale),
            note=("超过 %.0f 小时的 dsh-* / _MEI* 目录，删了不影响下次启动" % min_age_hours)
            if stale
            else "没有超过 %.0f 小时的临时目录" % min_age_hours,
        )
    )

    if home is None:
        items.append(Item("home", "DSH 数据目录", None, 0, 0, False, "没探测到 DSH_HOME，跳过"))
        return items

    home = Path(home)
    for key, label, why in (
        ("attachments", "附件（对话里的图片与文件）", "删了对话里的图就打不开了，只能你自己在界面里清理"),
        ("sessions", "会话记录", "所有历史对话都在这儿，永远不要整目录删"),
        ("cache", "缓存目录", "DSH 自己管理，删了会重建但可能丢状态"),
    ):
        target = home / key
        one_size, one_files = dir_stats(target) if target.is_dir() else (0, 0)
        items.append(
            Item(
                key=key,
                label=label,
                path=target if target.is_dir() else None,
                size=one_size,
                files=one_files,
                safe=False,
                note=why if target.is_dir() else "目录不存在",
            )
        )

    modules = {}
    for name in find_modules(home):
        one_size, one_files = dir_stats(name)
        if one_files:
            modules[name] = (one_size, one_files)
    total = sum(size for size, _ in modules.values())
    items.append(
        Item(
            key="node_modules",
            label=f"依赖目录（{len(modules)} 处）",
            path=None,
            size=total,
            files=sum(files for _, files in modules.values()),
            safe=False,
            note="删掉 DSH 就起不来；要瘦身请用 npm/pnpm 的命令自己收拾"
            if modules
            else "没扫到 node_modules",
        )
    )
    return items


def lines(items: list[Item]) -> list[str]:
    """把体检结果写成一行一条的文本（日志和窗口共用）。"""
    out = []
    for item in items:
        head = "可清理" if item.safe else "只报告"
        out.append(f"[{head}] {item.label}：{human_bytes(item.size)}，{item.files} 个文件")
        if item.note:
            out.append(f"    {item.note}")
    total = sum(item.size for item in items)
    freeable = sum(item.size for item in items if item.safe)
    out.append(f"合计 {human_bytes(total)}，其中可清理 {human_bytes(freeable)}。")
    return out


def removable(item: Item, temp: Path, *, min_age_hours: float = MIN_AGE_HOURS, now: float | None = None) -> list[Path]:
    """这一条真正允许删的路径；不满足白名单就返回空列表。"""
    if not item.safe or item.key != "temp":
        return []
    return temp_entries(temp, now=now, min_age_hours=min_age_hours)


def remove(paths: list[Path], *, temp: Path) -> tuple[int, str]:
    """删掉这些临时目录，返回 (释放字节数, 出错说明)。

    只接受落在临时目录里、名字认得出的路径 —— 每一条都先 resolve 再比对，
    防止 `dsh-../..` 这种拼法跑到别处去。
    """
    root = Path(temp).resolve()
    freed = 0
    problems: list[str] = []
    for path in paths:
        try:
            real = Path(path).resolve()
        except OSError as exc:
            problems.append(f"{path}：{exc}")
            continue
        if real.parent != root or not real.name.startswith(TEMP_PREFIXES):
            problems.append(f"{path}：不在白名单里，没删")
            continue
        size, _ = dir_stats(real)
        try:
            _remove_tree(real)
        except OSError as exc:
            problems.append(f"{real.name}：{exc}")
            continue
        freed += size
    return freed, "；".join(problems)


def _remove_tree(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        for child in path.iterdir():
            _remove_tree(child)
        path.rmdir()
    else:
        path.unlink(missing_ok=True)
