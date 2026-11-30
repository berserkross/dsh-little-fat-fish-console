"""包形态：版本目录 + current.txt 指针。

一个版本的整套文件放在 `app-<版本>` 目录里，外面只有一个 `current.txt` 指针和一个
启动器。于是升级＝放一份新目录再改指针，回滚＝把指针改回上一版 —— 不需要卸载重装，
也不会出现"升级到一半旧版被覆盖、新版起不来"的半死状态。

这个模块只做**纯路径判断**，不碰界面、不启动进程，方便单元测试盯死规则。
"""

from __future__ import annotations

from pathlib import Path

#: 指针文件名。
CURRENT = "current.txt"

#: 版本目录前缀。
APP_PREFIX = "app-"

#: 每份版本目录里的主程序。
EXE_NAME = "DSHConsole.exe"

#: 外面的启动器（读指针，起对应版本）。
LAUNCHER_NAME = "DSHConsoleLauncher.exe"


def app_dir_name(version: str) -> str:
    return f"{APP_PREFIX}{version}"


def is_app_dir(path: Path) -> bool:
    """目录名是不是 `app-<版本>` 的形状（版本段要求有数字）。"""
    name = Path(path).name
    if not name.startswith(APP_PREFIX):
        return False
    rest = name[len(APP_PREFIX):]
    return bool(rest) and any(ch.isdigit() for ch in rest)


def exe_in(path: Path) -> Path:
    return Path(path) / EXE_NAME


def installed(root: Path) -> list[Path]:
    """所有装好的版本目录，按版本号从新到旧。"""
    try:
        children = [child for child in Path(root).iterdir() if child.is_dir() and is_app_dir(child)]
    except OSError:
        return []

    def key(path: Path) -> tuple:
        digits = tuple(int(part) for part in path.name[len(APP_PREFIX):].split(".") if part.isdigit())
        return digits

    return sorted(children, key=key, reverse=True)


def read_current(root: Path) -> str | None:
    """指针指向的目录名；文件缺失、为空、指向不存在的目录都算没有。"""
    root = Path(root)
    try:
        name = (root / CURRENT).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not name:
        return None
    target = root / name
    if not is_app_dir(target) or not exe_in(target).is_file():
        return None
    return name


def write_current(root: Path, name: str) -> Path:
    """原子地换指针（先写 .tmp 再替换），避免断电时留下半个文件名。"""
    root = Path(root)
    target = root / name
    if not is_app_dir(target) or not exe_in(target).is_file():
        raise FileNotFoundError(f"{name} 不是一个装好的版本目录")
    path = root / CURRENT
    tmp = root / (CURRENT + ".tmp")
    tmp.write_text(name + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def resolve(root: Path) -> Path | None:
    """启动器要跑的那个 exe：指针优先，指针坏了就退回最新的版本目录。"""
    root = Path(root)
    name = read_current(root)
    if name:
        return exe_in(root / name)
    versions = installed(root)
    return exe_in(versions[0]) if versions else None
