"""启动器：读 current.txt，起对应版本的主程序。

它自己不含界面逻辑，只做三件事：找版本、起进程、起不来时说清楚为什么。
源码运行时没有意义（它依赖自己旁边的 current.txt），只在打包产物里出现。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _trace(message: str) -> None:
    """排障用：设了 DSH_LAUNCHER_LOG 才写，正常跑一个字都不落盘。"""
    path = os.environ.get("DSH_LAUNCHER_LOG", "")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(message + "\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    root = Path(sys.executable).resolve().parent
    _trace(f"start exe={sys.executable} root={root} argv={sys.argv[1:]}")
    sys.path.insert(0, str(root))          # 打包后 dshconsole 在 _internal 里，走 exe 目录即可
    try:
        from dshconsole import packaging
    except Exception as exc:                # noqa: BLE001 - 启动器自己必须能解释失败
        return _complain(f"启动器找不到 dshconsole 包：{exc}")
    target = packaging.resolve(root)
    if target is None or not target.is_file():
        return _complain(f"没找到可启动的版本：{root} 里没有可用的 {packaging.APP_PREFIX}* 目录。")
    try:
        proc = subprocess.Popen([str(target), *(argv if argv is not None else sys.argv[1:])],
                                cwd=str(target.parent), close_fds=True)
    except OSError as exc:
        _trace(f"popen failed: {exc}")
        return _complain(f"启动 {target.name} 失败：{exc}")
    _trace(f"started pid={proc.pid} target={target}")
    return 0


def _complain(message: str) -> int:
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("小肥鱼控制台", message)
        root.destroy()
    except Exception:                       # noqa: BLE001 - 没有 Tk 也要把话说出来
        print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
