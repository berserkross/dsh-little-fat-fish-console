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
import urllib.request
from dataclasses import dataclass
from pathlib import Path

#: 装到哪：随包的一个子目录，删了就等于卸载，不影响系统里的 node/npm。
PREFIX_NAME = "dsh-prefix"

#: 要装的包名。
NPM_PACKAGE = "@deepseek-ai/dsh"

#: Tailscale：手机访问要它，但装它必须提权 —— 这里只提供「怎么装」的命令，不假装能静默装。
WINGET_ID = "Tailscale.Tailscale"
TAILSCALE_MSI_URL = "https://pkgs.tailscale.com/stable/tailscale-setup-latest-amd64.msi"
TAILSCALE_MSI_NAME = "tailscale-setup-amd64.msi"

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


def winget() -> Path | None:
    """winget 在不在（Windows 10 1809+ 多半自带 App Installer）。"""
    found = shutil.which("winget")
    return Path(found) if found else None


def tailscale_args(winget_exe: Path) -> list[str]:
    """用 winget 装 Tailscale：装到系统里，所以要 UAC，弹窗由 winget/msiexec 自己带。"""
    return [str(winget_exe), "install", "--id", WINGET_ID, "-e",
            "--accept-package-agreements", "--accept-source-agreements"]


def tailscale_msi(root: Path) -> Path:
    """MSI 落在程序目录下（跟着程序走，不写 %TEMP%）。"""
    return Path(root) / "tools" / "tailscale" / TAILSCALE_MSI_NAME


def msi_args(msi: Path) -> list[str]:
    """装 MSI：/qb 是带进度条的基本界面，不是全静默 —— 用户得看得见自己在装什么。"""
    return ["msiexec", "/i", str(msi), "/qb"]


def download(url: str, dest: Path, *, opener=None) -> Path:
    """把 MSI 下下来；已经在就别重复下（重装时不会白等一遍）。"""
    dest = Path(dest)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    fetch = opener or urllib.request.urlopen
    with fetch(url, timeout=60) as response, open(dest, "wb") as handle:
        shutil.copyfileobj(response, handle)
    return dest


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
