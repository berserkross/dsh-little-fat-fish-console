"""开机自启动：只碰 HKCU 的 Run 键，读不到当没开，撤销不存在的值也算成功。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from dshconsole import autostart


class FakeKey:
    """winreg 的键对象本身就支持 with —— 假货也得支持，否则测的不是同一条路径。"""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeReg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self, values=None, unreadable=False):
        self.values = dict(values or {})
        self.unreadable = unreadable
        self.writes = []

    def OpenKey(self, _root, _path, *_access):
        if self.unreadable:
            raise OSError("拒绝访问")
        return FakeKey()

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, _key, name, _reserved, _kind, value):
        self.values[name] = value
        self.writes.append((name, value))

    def DeleteValue(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


class AutostartTests(unittest.TestCase):
    def test_missing_value_reads_as_off(self):
        self.assertFalse(autostart.enabled(FakeReg()))

    def test_registered_value_reads_as_on(self):
        reg = FakeReg({autostart.VALUE_NAME: '"C:\\x\\DSHConsole.exe"'})
        self.assertTrue(autostart.enabled(reg))

    def test_unreadable_run_key_reads_as_off(self):
        """读注册表炸了绝不能让窗口起不来，也不能谎报「已开」。"""
        self.assertFalse(autostart.enabled(FakeReg(unreadable=True)))

    def test_enabling_writes_one_quoted_command(self):
        reg = FakeReg()
        autostart.set_enabled(True, reg)
        self.assertEqual(len(reg.writes), 1)
        name, command = reg.writes[0]
        self.assertEqual(name, autostart.VALUE_NAME)
        self.assertTrue(command.startswith('"'), command)
        self.assertIn("DSHConsole.exe" if getattr(sys, "frozen", False) else "dsh_gui.py", command)
        self.assertTrue(autostart.enabled(reg))

    def test_disabling_removes_the_value(self):
        reg = FakeReg({autostart.VALUE_NAME: '"x"'})
        autostart.set_enabled(False, reg)
        self.assertFalse(autostart.enabled(reg))

    def test_disabling_an_absent_value_is_not_an_error(self):
        reg = FakeReg()
        autostart.set_enabled(False, reg)      # 不该抛
        self.assertFalse(autostart.enabled(reg))

    def test_command_quotes_the_interpreter(self):
        self.assertTrue(autostart.target_command().startswith('"'))

    def test_available_follows_the_platform(self):
        self.assertEqual(autostart.available(), sys.platform.startswith("win"))


if __name__ == "__main__":
    unittest.main()

class LauncherBesideTests(unittest.TestCase):
    """自启动登记启动器而不是版本目录里的 exe —— 换版本后不会指向被删掉的路径。"""

    def test_registers_launcher_when_layout_has_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "app-2.8.0"
            app.mkdir()
            exe = app / "DSHConsole.exe"
            exe.write_bytes(b"MZ")
            (root / "DSHConsoleLauncher.exe").write_bytes(b"MZ")
            self.assertEqual(autostart.launcher_beside(exe), root / "DSHConsoleLauncher.exe")
            old_frozen, old_exe = getattr(sys, "frozen", None), sys.executable
            sys.frozen, sys.executable = True, str(exe)
            try:
                self.assertEqual(autostart.target_command(), f'"{root / "DSHConsoleLauncher.exe"}"')
            finally:
                sys.executable = old_exe
                if old_frozen is None:
                    delattr(sys, "frozen")
                else:
                    sys.frozen = old_frozen

    def test_falls_back_to_exe_without_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app-2.8.0"
            app.mkdir()
            exe = app / "DSHConsole.exe"
            exe.write_bytes(b"MZ")
            self.assertIsNone(autostart.launcher_beside(exe))

    def test_plain_directory_is_not_a_version_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "DSHConsole.exe"
            exe.write_bytes(b"MZ")
            self.assertIsNone(autostart.launcher_beside(exe))
