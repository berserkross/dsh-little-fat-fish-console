"""打包形态的护栏：onedir 不许悄悄退回 onefile。

为什么要有这层：onefile 每次启动都要把整包解到 %TEMP%\\_MEIxxxx，本机（腾讯电脑管家在岗）
2026-11-22 起那一步稳定失败，PyInstaller 引导层弹「Could not create temporary directory!」，
双击毫无反应且不写任何日志 —— 这种失效只有真双击才会暴露，单元测试碰不到，所以盯 spec 文本。
"""

import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

from dshconsole import packaging  # noqa: E402 - 路径先定好再导入


class SpecShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = (ROOT / "DSHConsole.spec").read_text(encoding="utf-8")

    def test_exe_excludes_binaries(self):
        self.assertIn("exclude_binaries=True", self.spec,
                      "EXE 少了 exclude_binaries=True 就成了 onefile，会把 _MEI 解包失败带回来")

    def test_collect_step_exists(self):
        self.assertIn("COLLECT(", self.spec, "onedir 必须有 COLLECT 步骤")

    def test_no_runtime_tmpdir(self):
        self.assertNotIn("runtime_tmpdir=", self.spec.replace("runtime_tmpdir=None", ""),
                         "指定 runtime_tmpdir 等于换了个落点继续写临时目录，问题没解决")

    def test_version_resource_still_wired(self):
        self.assertIn("version='version_info.txt'", self.spec)


class ArtifactPathTests(unittest.TestCase):
    def test_ci_checks_the_onedir_exe(self):
        ci = (ROOT / ".github" / "workflows" / "check.yml").read_text(encoding="utf-8")
        self.assertIn("dist\\DSHConsole\\DSHConsole.exe", ci)

    def test_build_doc_points_at_onedir(self):
        doc = (ROOT / "docs" / "build-and-signing.md").read_text(encoding="utf-8")
        self.assertIn("onedir", doc)




class VersionPointerTests(unittest.TestCase):
    """版本目录 + current.txt 指针：升级换目录，回滚换指针。"""

    def _root(self, tmp):
        root = pathlib.Path(tmp)
        for version in ("2.7.0", "2.8.0", "2.10.0"):
            folder = root / packaging.app_dir_name(version)
            folder.mkdir(parents=True)
            (folder / packaging.EXE_NAME).write_bytes(b"MZ")
        return root

    def test_app_dir_name_and_shape(self):
        self.assertEqual(packaging.app_dir_name("2.8.0"), "app-2.8.0")
        self.assertTrue(packaging.is_app_dir(pathlib.Path("app-2.8.0")))
        self.assertFalse(packaging.is_app_dir(pathlib.Path("app-")))
        self.assertFalse(packaging.is_app_dir(pathlib.Path("DSHConsole")))
        self.assertFalse(packaging.is_app_dir(pathlib.Path("app-next")))

    def test_installed_sorts_by_version_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            (root / "app-9.0.0").mkdir()          # 没有 exe 的空目录也算"装过"，但不能被选中
            names = [path.name for path in packaging.installed(root)]
            self.assertEqual(names, ["app-9.0.0", "app-2.10.0", "app-2.8.0", "app-2.7.0"])

    def test_installed_on_missing_root_is_empty(self):
        self.assertEqual(packaging.installed(pathlib.Path("C:/definitely/not/here")), [])

    def test_read_current_rejects_broken_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            self.assertIsNone(packaging.read_current(root))
            (root / packaging.CURRENT).write_text("", encoding="utf-8")
            self.assertIsNone(packaging.read_current(root))
            (root / packaging.CURRENT).write_text("app-2.8.0\n", encoding="utf-8")
            self.assertEqual(packaging.read_current(root), "app-2.8.0")
            (root / packaging.CURRENT).write_text("../escaped", encoding="utf-8")
            self.assertIsNone(packaging.read_current(root))
            (root / "app-3.0.0").mkdir()          # 目录在但没有 exe
            (root / packaging.CURRENT).write_text("app-3.0.0", encoding="utf-8")
            self.assertIsNone(packaging.read_current(root))

    def test_write_current_refuses_unknown_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            with self.assertRaises(FileNotFoundError):
                packaging.write_current(root, "app-4.0.0")
            packaging.write_current(root, "app-2.7.0")
            self.assertEqual((root / packaging.CURRENT).read_text(encoding="utf-8").strip(),
                             "app-2.7.0")
            self.assertFalse((root / (packaging.CURRENT + ".tmp")).exists())

    def test_resolve_falls_back_to_newest_when_pointer_is_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            self.assertEqual(packaging.resolve(root).parent.name, "app-2.10.0")
            packaging.write_current(root, "app-2.7.0")
            self.assertEqual(packaging.resolve(root).parent.name, "app-2.7.0")
            (root / packaging.CURRENT).write_text("app-2.7.0", encoding="utf-8")
            (root / "app-2.7.0" / packaging.EXE_NAME).unlink()
            self.assertEqual(packaging.resolve(root).parent.name, "app-2.10.0")

    def test_resolve_on_empty_root_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(packaging.resolve(pathlib.Path(tmp)))


if __name__ == "__main__":
    unittest.main()