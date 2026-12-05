"""拆分出去的界面部件共用的最小工具：字体。

字族与字号换算只在这里定义一次。拆出去的子窗口不能回头 import dsh_gui（主脚本会
import dshconsole，反过来 import 就成环），所以它们从这里取。
"""
from __future__ import annotations

import customtkinter as ctk

from dshconsole.ui_theme import FONT, MONO, type_size


def font(size: int, bold: bool = False) -> ctk.CTkFont:
    return ctk.CTkFont(family=FONT, size=type_size(size), weight="bold" if bold else "normal")


def mono(size: int) -> ctk.CTkFont:
    return ctk.CTkFont(family=MONO, size=type_size(size))
