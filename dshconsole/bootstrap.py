"""环境体检与"一键装 DSH"：先看清有什么，再只补缺的那一样。

两条底线：
1. 探测是只读的 —— 只问版本号，不装、不改 PATH、不写注册表。
2. 装 DSH 走"便携 node + 独立 prefix"：优先用包里自带的 node（离线可用），
   装进本程序自己的目录，不碰全局 npm 前缀，卸载＝删掉那个目录。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

#: 装到哪：随包的一个子目录，删了就等于卸载，不影响系统里的 node/npm。
PREFIX_NAME = "dsh-prefix"

#: 要装的包名。
NPM_PACKAGE = "@deepseek-ai/dsh"

#: 探测清单：(显示名, 命令, 问版本的参数, 说明)。
TOOLS = (
    ("Node.js", "node", "--version", "DSH 自己跑起来要它；包里带了便携版就用包里的"),
    ("npm", "npm", "--version", "装 DSH 用的，跟着 Node 一起来"),
    ("Python", "python", "--version", "只有构建/脚本用得到，跑控制台不需要"),
    ("Git", "git", "--version", "要拉源码或更新时才需要"),
)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class Tool:
    name: str
    where: str
    version: str
    hint: str

    @property
    def ok(self) -> bool:
        return bool(self.where)


def base_dir() -> Path:
    """本程序自己的目录：冻结后是 exe 所在目录，源码运行是仓库根。

    便携 node 和 dsh-prefix 都挂在这下面 —— 跟着程序走，不写用户目录、不碰全局。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def portable_node(root: Path) -> Path | None:
    """包里自带的 node.exe；没有就返回 None（那就用系统的）。"""
    exe = Path(root) / "tools" / "node" / "node.exe"
    return exe if exe.is_file() else None


def harness_dir(root: Path | None = None) -> Path:
    """装好的 DSH 就活在 prefix 里：<root>/dsh-prefix/node_modules/@deepseek-ai/dsh/lib/bin.js。

    控制台认「harness 目录」的判据正好是这个相对路径，于是装完直接把 prefix 交给它即可。
    """
    return Path(root if root is not None else base_dir()) / PREFIX_NAME


def npm_cli(root: Path) -> Path | None:
    """便携 node 里的 npm-cli.js —— 用它就不依赖系统 PATH 里的 npm。"""
    js = Path(root) / "tools" / "node" / "node_modules" / "npm" / "bin" / "npm-cli.js"
    return js if js.is_file() else None


def version_of(command: list[str], *, timeout: float = 5.0) -> str:
    """跑一条 --version，拿到第一行；拿不到就返回空串（不抛异常）。

    npm / dsh 这类命令在 Windows 上是 .cmd 包装，直接 CreateProcess 起不来，得走 cmd /c。
    """
    argv = list(command)
    if argv and Path(argv[0]).suffix.lower() in (".cmd", ".bat"):
        argv = ["cmd", "/c", *argv]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (done.stdout or done.stderr or "").strip().splitlines()
    return text[0].strip() if text else ""


def probe(*, root: Path, which=shutil.which, version=version_of) -> list[Tool]:
    """把清单逐条问一遍；node 优先认包里自带的那份。"""
    rows: list[Tool] = []
    local = portable_node(root)
    for name, command, flag, hint in TOOLS:
        path = str(local) if (command == "node" and local is not None) else ""
        path = path or (which(command) or "")
        rows.append(Tool(name, path, version([path, flag]) if path else "", hint))
    return rows


def install_args(root: Path, *, prefix: Path | None = None) -> list[str]:
    """装 DSH 的完整命令行：有便携 node 就用它跑 npm-cli.js，否则退回系统 npm。"""
    prefix = Path(prefix) if prefix is not None else Path(root) / PREFIX_NAME
    js = npm_cli(root)
    if js is not None:
        return [str(portable_node(root)), str(js), "install", "-g", NPM_PACKAGE,
                "--prefix", str(prefix), "--no-fund", "--no-audit"]
    return ["npm", "install", "-g", NPM_PACKAGE, "--prefix", str(prefix), "--no-fund", "--no-audit"]


def dsh_exe(root: Path, *, prefix: Path | None = None) -> Path:
    """装好之后 dsh 命令落在哪（Windows 上 npm 会生成 .cmd）。"""
    prefix = Path(prefix) if prefix is not None else Path(root) / PREFIX_NAME
    return prefix / "dsh.cmd"


def lines(rows: list[Tool], *, root: Path) -> list[str]:
    """给日志/对话框用的一句话摘要。"""
    out: list[str] = []
    for row in rows:
        state = row.version if row.version else "没找到"
        out.append(f"{row.name}：{state}（{row.where or '不在 PATH 里'}）")
    local = portable_node(root)
    out.append("便携 Node：" + (str(local) if local else "包里没带，装 DSH 会用系统 npm"))
    return out
