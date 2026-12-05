"""环境与 DSH 窗口：只读体检清单 + 一键装 DSH / 装、登录 Tailscale。

从 dsh_gui.py 拆出来的是「长什么样、点了发什么」，探测与安装本身仍在
dshconsole.bootstrap / dshconsole.config 与主脚本的安装线程里。窗口只通过 app 上这几个
成员与外界打交道：clipboard_clear/clipboard_append、log_async、_submit、_install_dsh、
_install_tailscale、_tailscale_login。
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from dshconsole import bootstrap, config
from dshconsole.ui.kit import font
from dshconsole.ui_theme import (AMBER, BG, BORDER, CARD, CARD_RADIUS, CHIP, CHIP_HOVER, DIM,
                                 FAINT, PRIMARY, PRIMARY_HOVER, TEXT)


def build(app, rows: list, root: Path) -> None:
    win = ctk.CTkToplevel(app)
    win.title("环境与 DSH")
    win.geometry("640x560")
    win.configure(fg_color=BG)
    win.transient(app)
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(2, weight=1)
    ctk.CTkLabel(win, text="环境体检", font=font(14, True), text_color=TEXT,
                 anchor="w").grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 2))
    ctk.CTkLabel(win, text="只看不装：这里问一遍版本号，不改 PATH、不写注册表。"
                           "「一键装 DSH」会把 DSH 装进本程序目录下的 "
                           f"{bootstrap.PREFIX_NAME}，卸载就删这个目录，不动系统里已有的 node。",
                 font=font(10), text_color=DIM, anchor="w", justify="left",
                 wraplength=596).grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 10))
    holder = tk.Frame(win, height=300, bg=BG, highlightthickness=0)
    holder.grid(row=2, column=0, sticky="nsew", padx=18)
    holder.pack_propagate(False)
    body = ctk.CTkScrollableFrame(holder, fg_color=CARD, corner_radius=CARD_RADIUS)
    body.pack(fill="both", expand=True)
    for row in rows:
        line = ctk.CTkFrame(body, fg_color="transparent")
        line.pack(fill="x", padx=10, pady=(8, 0))
        ctk.CTkLabel(line, text=row.name, font=font(11, True), text_color=TEXT,
                     anchor="w").pack(side="left")
        shown = row.version or "没找到"
        ctk.CTkLabel(line, text=shown, font=font(10),
                     text_color=DIM if row.version else AMBER,
                     anchor="e").pack(side="right")
        ctk.CTkLabel(body, text=(row.where or "不在 PATH 里") + " · " + row.hint,
                     font=font(9), text_color=FAINT, anchor="w", justify="left",
                     wraplength=560).pack(anchor="w", padx=10)
    note = ctk.CTkLabel(body, text=bootstrap.lines(rows, root=root)[-1] + "。",
                        font=font(9), text_color=DIM, anchor="w", justify="left",
                        wraplength=560)
    note.pack(anchor="w", padx=10, pady=(10, 6))
    tail = config.detect_tailscale()
    ctk.CTkLabel(body, text="Tailscale：" + (f"已装（{tail}）" if tail else "没装 —— 手机访问要它"),
                 font=font(10, True), text_color=TEXT if tail else AMBER, anchor="w",
                 justify="left", wraplength=560).pack(anchor="w", padx=10, pady=(8, 0))
    ctk.CTkLabel(body, text="装它要提权：winget 或官方 MSI 会弹 UAC，点「是」；装完还要在本机登录一次"
                           "（会打开浏览器），手机上也装 Tailscale 并登录同一账号。",
                 font=font(9), text_color=FAINT, anchor="w", justify="left",
                 wraplength=560).pack(anchor="w", padx=10, pady=(2, 6))
    bar = ctk.CTkFrame(win, fg_color="transparent")
    bar.grid(row=3, column=0, sticky="ew", padx=18, pady=(10, 16))
    has_node = any(row.name == "Node.js" and row.ok for row in rows)
    has_npm = any(row.name == "npm" and row.ok for row in rows) or bootstrap.npm_cli(root) is not None
    ctk.CTkButton(bar, text="关闭", width=76, height=32, fg_color=CHIP,
                  hover_color=CHIP_HOVER, border_width=1, border_color=BORDER,
                  text_color=TEXT, font=font(11),
                  command=win.destroy).pack(side="right")

    def copy_command() -> None:
        command = " ".join(bootstrap.install_args(root))
        app.clipboard_clear()
        app.clipboard_append(command)
        app.log_async("安装命令已复制：" + command)

    def install() -> None:
        win.destroy()
        app._submit("装 DSH", lambda: app._install_dsh(root))

    def install_tailscale() -> None:
        win.destroy()
        app._submit("装 Tailscale", lambda: app._install_tailscale(root))

    def login_tailscale() -> None:
        win.destroy()
        app._submit("登录 Tailscale", app._tailscale_login)

    ctk.CTkButton(bar, text="复制安装命令", width=110, height=32, fg_color=CHIP,
                  hover_color=CHIP_HOVER, border_width=1, border_color=BORDER,
                  text_color=DIM, font=font(11), command=copy_command).pack(side="right", padx=(0, 8))
    install_btn = ctk.CTkButton(bar, text="一键装 DSH", width=104, height=32,
                                fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                                text_color="#ffffff", font=font(11, True), command=install)
    install_btn.pack(side="right", padx=(0, 8))
    if not (has_node and has_npm):
        install_btn.configure(state="disabled")
        ctk.CTkLabel(bar, text="先补 Node.js / npm 才能装", font=font(10),
                     text_color=AMBER).pack(side="left")

    tail_bar = ctk.CTkFrame(win, fg_color="transparent")
    tail_bar.grid(row=4, column=0, sticky="ew", padx=18, pady=(0, 16))
    ctk.CTkButton(tail_bar, text="装 Tailscale", width=104, height=32, fg_color=PRIMARY,
                  hover_color=PRIMARY_HOVER, text_color="#ffffff", font=font(11, True),
                  command=install_tailscale).pack(side="left")
    ctk.CTkButton(tail_bar, text="登录 Tailscale", width=104, height=32, fg_color=CHIP,
                  hover_color=CHIP_HOVER, border_width=1, border_color=BORDER,
                  text_color=TEXT, font=font(11),
                  command=login_tailscale).pack(side="left", padx=(8, 0))
    if not tail:
        ctk.CTkLabel(tail_bar, text="先装再登录；两条路都会弹 UAC", font=font(10),
                     text_color=DIM).pack(side="left", padx=(10, 0))
    win.grab_set()
