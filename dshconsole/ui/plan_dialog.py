"""定时启停面板：一个时间点 + 一个动作，管的是 DSH 服务本体的在线/离线。

只通过 app 上这几个成员与外界打交道：log_async、_autostart（自启状态的回调由主脚本给）。
规则存在 dshconsole.plan 的 JSON 里，界面每次改动都「重新读、改一条、整份写回」——
主脚本的分钟闹钟同时也在写同一份文件，谁都不缓存，就不会互相盖掉。
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from dshconsole import autostart, plan
from dshconsole.ui.kit import font
from dshconsole.ui_theme import (AMBER, BG, BORDER, CARD, CARD_RADIUS, CHIP, CHIP_HOVER, DIM,
                                 FAINT, PRIMARY, PRIMARY_HOVER, TEXT)


def _label(parent, text, size=11, color=TEXT, bold=False, **kwargs):
    return ctk.CTkLabel(parent, text=text, font=font(size, bold), text_color=color,
                        anchor="w", justify="left", **kwargs)


def build(app, *, path: str | Path | None = None) -> None:
    """打开面板。path 只给测试用，正常走 plan.store_path()。"""
    win = ctk.CTkToplevel(app)
    win.title("定时启停")
    win.geometry("760x680")
    win.configure(fg_color=BG)
    win.transient(app)
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(3, weight=1)

    _label(win, "定时启停", 14, TEXT, True).grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 2))
    _label(win, "规则只对这台机器上的 DSH 生效：控制台不在线时，谁都不会替你执行它们。"
                "一个时间点配一个动作；一次性规则跑完会自己暂停。",
           10, DIM, wraplength=712).grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 10))

    # ---- 自启 ----
    boot = ctk.CTkFrame(win, fg_color=CARD, corner_radius=CARD_RADIUS)
    boot.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 10))
    boot.grid_columnconfigure(1, weight=1)
    _label(boot, "自启", 11, FAINT, True).grid(row=0, column=0, columnspan=2, sticky="w",
                                              padx=12, pady=(9, 4))
    app_boot = tk.BooleanVar(value=False)
    try:
        app_boot.set(bool(autostart.available() and autostart.enabled()))
    except Exception:      # noqa: BLE001 - 注册表读不到就当没开
        app_boot.set(False)

    def on_app_boot():
        want = bool(app_boot.get())
        try:
            autostart.set_enabled(want)
        except Exception as exc:      # noqa: BLE001
            app.log_async(f"开机自启没能写进启动项：{exc}（本次不生效）")
            app_boot.set(not want)
            return
        app.log_async("开机自启：已打开（登录后自动拉起控制台）。" if want else "开机自启：已关闭。")
        refresh_app_boot()

    def refresh_app_boot():
        try:
            real = bool(autostart.available() and autostart.enabled())
        except Exception:      # noqa: BLE001
            real = False
        app_boot.set(real)

    ctk.CTkCheckBox(boot, text="控制台开机自启（登录 Windows 后自动拉起这个窗口）",
                    font=font(11), text_color=TEXT, checkbox_width=18, checkbox_height=18,
                    border_color=BORDER, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                    variable=app_boot, command=on_app_boot).grid(
        row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))

    dsh_boot = tk.BooleanVar(value=plan.load(path).dsh_autostart)

    def on_dsh_boot():
        state = plan.load(path)
        state.dsh_autostart = bool(dsh_boot.get())
        plan.save(state, path)
        app.log_async("控制台启动时会顺手拉起 DSH。" if state.dsh_autostart
                      else "控制台启动时不再自动拉起 DSH。")

    ctk.CTkCheckBox(boot, text="随控制台启动拉起 DSH（发现没在跑才拉，已在跑就不动）",
                    font=font(11), text_color=TEXT, checkbox_width=18, checkbox_height=18,
                    border_color=BORDER, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                    variable=dsh_boot, command=on_dsh_boot).grid(
        row=2, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 10))

    # ---- 规则列表 ----
    holder = ctk.CTkFrame(win, fg_color=CARD, corner_radius=CARD_RADIUS)
    holder.grid(row=3, column=0, sticky="nsew", padx=18)
    holder.grid_columnconfigure(0, weight=1)
    holder.grid_rowconfigure(1, weight=1)
    _label(holder, "规则", 11, FAINT, True).grid(row=0, column=0, sticky="w", padx=12, pady=(9, 4))
    body = ctk.CTkScrollableFrame(holder, fg_color="transparent")
    body.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 8))

    def save_rule(rule: plan.Rule) -> None:
        state = plan.load(path)
        for index, old in enumerate(state.rules):
            if old.id == rule.id:
                state.rules[index] = rule
                break
        else:
            state.rules.append(rule)
        plan.save(state, path)
        render()

    def drop_rule(rule_id: str) -> None:
        state = plan.load(path)
        state.rules = [item for item in state.rules if item.id != rule_id]
        plan.save(state, path)
        app.log_async(f"已删除规则 {rule_id}。")
        render()

    def render() -> None:
        state = plan.load(path)
        dsh_boot.set(state.dsh_autostart)
        for child in body.winfo_children():
            child.destroy()
        if not state.rules:
            _label(body, "还没有规则。在下面加一条：几点、做什么。", 11, DIM).pack(
                anchor="w", padx=12, pady=(6, 10))
            return
        for rule in state.rules:
            line = ctk.CTkFrame(body, fg_color="transparent")
            line.pack(fill="x", padx=6, pady=(4, 0))
            on = tk.BooleanVar(value=rule.enabled)

            def make_toggle(item: plan.Rule, var) -> None:
                def handler():
                    item.enabled = bool(var.get())
                    save_rule(item)
                return handler

            ctk.CTkCheckBox(line, text="", width=24, checkbox_width=18, checkbox_height=18,
                            border_color=BORDER, fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                            variable=on, command=make_toggle(rule, on)).pack(side="left")
            text = plan.describe(rule)
            if rule.last_fired:
                text += f"　（上次 {rule.last_fired}）"
            _label(line, text, 11, TEXT if rule.enabled else DIM).pack(side="left", padx=(8, 6))
            ctk.CTkButton(line, text="删除", width=54, height=26, corner_radius=8,
                          font=font(10), fg_color=CHIP, hover_color=CHIP_HOVER,
                          text_color=DIM, border_width=1, border_color=BORDER,
                          command=lambda item=rule: drop_rule(item.id)).pack(side="right")

    # ---- 新规则 ----
    form = ctk.CTkFrame(win, fg_color=CARD, corner_radius=CARD_RADIUS)
    form.grid(row=4, column=0, sticky="ew", padx=18, pady=(10, 6))
    for column in range(6):
        form.grid_columnconfigure(column, weight=1 if column in (1, 3, 5) else 0)
    _label(form, "新规则", 11, FAINT, True).grid(row=0, column=0, columnspan=6, sticky="w",
                                              padx=12, pady=(9, 6))

    action = ctk.CTkOptionMenu(form, values=["停止", "启动"], width=90, font=font(11),
                               fg_color=CHIP, button_color=CHIP, text_color=TEXT,
                               dropdown_font=font(11))
    action.set("停止")
    action.grid(row=1, column=0, sticky="w", padx=(12, 4))
    at_entry = ctk.CTkEntry(form, width=80, height=28, font=font(11), fg_color=CHIP,
                            border_color=BORDER, text_color=TEXT)
    at_entry.insert(0, "23:00")
    at_entry.grid(row=1, column=1, sticky="w", padx=4)
    kind = ctk.CTkOptionMenu(form, values=["每日", "一次性"], width=100, font=font(11),
                             fg_color=CHIP, button_color=CHIP, text_color=TEXT,
                             dropdown_font=font(11))
    kind.set("每日")
    kind.grid(row=1, column=2, sticky="w", padx=4)
    mode = ctk.CTkOptionMenu(form, values=["等跑完再停", "直接中断"], width=120, font=font(11),
                             fg_color=CHIP, button_color=CHIP, text_color=TEXT,
                             dropdown_font=font(11))
    mode.set("等跑完再停")
    mode.grid(row=1, column=3, sticky="w", padx=4)
    cap_entry = ctk.CTkEntry(form, width=64, height=28, font=font(11), fg_color=CHIP,
                             border_color=BORDER, text_color=TEXT)
    cap_entry.insert(0, "120")
    cap_entry.grid(row=1, column=4, sticky="w", padx=4)
    _label(form, "分钟上限", 10, DIM).grid(row=1, column=5, sticky="w", padx=(0, 12))

    remind = tk.BooleanVar(value=False)
    countdown_entry = ctk.CTkEntry(form, width=64, height=28, font=font(11), fg_color=CHIP,
                                   border_color=BORDER, text_color=TEXT)
    countdown_entry.insert(0, "30")
    countdown_entry.configure(state="disabled")

    def on_remind():
        countdown_entry.configure(state="normal" if remind.get() else "disabled")

    ctk.CTkCheckBox(form, text="停止前弹出提醒", font=font(11), text_color=TEXT,
                    checkbox_width=18, checkbox_height=18, border_color=BORDER,
                    fg_color=PRIMARY, hover_color=PRIMARY_HOVER,
                    variable=remind, command=on_remind).grid(
        row=2, column=0, columnspan=2, sticky="w", padx=(12, 4), pady=(8, 10))
    countdown_entry.grid(row=2, column=2, sticky="w", padx=4, pady=(8, 10))
    _label(form, "秒倒计时（到点就按上面的策略执行）", 10, DIM).grid(
        row=2, column=3, columnspan=2, sticky="w", padx=4, pady=(8, 10))

    def add_rule() -> None:
        rule = plan.Rule(id=plan.new_id(), enabled=True)
        rule.action = "start" if action.get() == "启动" else "stop"
        rule.at = at_entry.get().strip()
        rule.kind = "once" if kind.get() == "一次性" else "daily"
        rule.mode = "cut" if mode.get() == "直接中断" else "wait"
        rule.remind = bool(remind.get())
        try:
            rule.countdown = int(countdown_entry.get().strip() or 30)
            rule.cap_min = int(cap_entry.get().strip() or 120)
        except ValueError:
            app.log_async("倒计时和分钟上限要填数字，按默认值来（30 秒 / 120 分钟）。")
        plan.normalize(rule)
        save_rule(rule)
        app.log_async(f"已加规则：{plan.describe(rule)}。")

    ctk.CTkButton(form, text="添加规则", height=30, corner_radius=10, font=font(11, True),
                  fg_color=PRIMARY, hover_color=PRIMARY_HOVER, text_color="#0b1020",
                  command=add_rule).grid(row=2, column=5, sticky="e", padx=(0, 12), pady=(8, 10))

    # ---- 底部 ----
    foot = ctk.CTkFrame(win, fg_color="transparent")
    foot.grid(row=5, column=0, sticky="ew", padx=18, pady=(0, 14))
    _label(foot, "关机前会先看一眼 DSH 自己的定时任务：有临近的就写在提醒里（只提醒，不顺延）。",
           10, DIM).pack(side="left")
    ctk.CTkButton(foot, text="关闭", width=90, height=30, corner_radius=10, font=font(11),
                  fg_color=CHIP, hover_color=CHIP_HOVER, text_color=TEXT,
                  border_width=1, border_color=BORDER,
                  command=win.destroy).pack(side="right")

    render()
    refresh_app_boot()
    win.lift()
    win.focus_force()


def countdown_window(app, *, at: str, seconds: int, notice: str, on_fire, on_cancel=None) -> None:
    """到点前的提醒窗：抢前台、可取消，倒计时归零就按规则里的策略执行。"""
    win = ctk.CTkToplevel(app)
    win.title("DSH 即将停止")
    win.geometry("520x300")
    win.configure(fg_color=BG)
    win.transient(app)
    win.attributes("-topmost", True)
    win.grid_columnconfigure(0, weight=1)
    win.grid_rowconfigure(2, weight=1)
    left = int(seconds)
    fired = {"done": False}
    job = {"id": None}

    _label(win, f"{at} 到点，将停止 DSH", 15, TEXT, True).grid(
        row=0, column=0, sticky="w", padx=20, pady=(18, 4))
    big = _label(win, str(left), 40, AMBER, True)
    big.grid(row=1, column=0, sticky="w", padx=20)
    body = _label(win, notice or "", 11, DIM, wraplength=470)
    body.grid(row=2, column=0, sticky="new", padx=20, pady=(6, 0))

    def stop_clock():
        current = job.get("id")
        if current is not None:
            try:
                win.after_cancel(current)
            except Exception:      # noqa: BLE001
                pass
            job["id"] = None

    def close():
        stop_clock()
        try:
            win.destroy()
        except Exception:      # noqa: BLE001
            pass

    def fire():
        if fired["done"]:
            return
        fired["done"] = True
        close()
        on_fire()

    def cancel():
        if fired["done"]:
            return
        fired["done"] = True
        close()
        app.log_async(f"{at} 的停止已被取消。")
        if on_cancel is not None:
            on_cancel()

    def tick():
        job["id"] = None
        if fired["done"]:
            return
        nonlocal left
        left -= 1
        big.configure(text=str(max(0, left)))
        if left <= 0:
            fire()
            return
        job["id"] = win.after(1000, tick)

    ctk.CTkButton(win, text="取消停止", width=110, height=32, corner_radius=10, font=font(11),
                  fg_color=CHIP, hover_color=CHIP_HOVER, text_color=TEXT,
                  border_width=1, border_color=BORDER, command=cancel).grid(
        row=3, column=0, sticky="w", padx=20, pady=(10, 16))
    ctk.CTkButton(win, text="现在就停", width=110, height=32, corner_radius=10, font=font(11, True),
                  fg_color=PRIMARY, hover_color=PRIMARY_HOVER, text_color="#0b1020",
                  command=fire).grid(row=3, column=0, sticky="e", padx=20, pady=(10, 16))
    win.protocol("WM_DELETE_WINDOW", cancel)
    win.lift()
    try:
        win.focus_force()
    except Exception:      # noqa: BLE001
        pass
    job["id"] = win.after(1000, tick)
