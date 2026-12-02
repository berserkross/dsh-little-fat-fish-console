"""环境体检与一键装 DSH 的护栏。

重点是三件事：探测必须只读、装 DSH 必须落进自己的 prefix、便携 node 存在时必须用它
（否则"离线包"就是个摆设）。界面那层只做搬运，规则都在这几条纯函数里。
"""

import pathlib

from dshconsole import bootstrap


def _fake_tree(root: pathlib.Path, *, node: bool = True) -> pathlib.Path:
    if node:
        (root / "tools" / "node" / "node_modules" / "npm" / "bin").mkdir(parents=True)
        (root / "tools" / "node" / "node.exe").write_bytes(b"MZ")
        (root / "tools" / "node" / "node_modules" / "npm" / "bin" / "npm-cli.js").write_text("//")
    else:
        root.mkdir(parents=True, exist_ok=True)
    return root


def test_portable_node_only_when_the_file_is_there(tmp_path):
    assert bootstrap.portable_node(tmp_path) is None
    _fake_tree(tmp_path)
    assert bootstrap.portable_node(tmp_path) == tmp_path / "tools" / "node" / "node.exe"
    assert bootstrap.npm_cli(tmp_path) == tmp_path / "tools" / "node" / "node_modules" / "npm" / "bin" / "npm-cli.js"


def test_install_args_use_bundled_node_when_present(tmp_path):
    _fake_tree(tmp_path)
    args = bootstrap.install_args(tmp_path)
    assert args[0] == str(tmp_path / "tools" / "node" / "node.exe")
    assert args[1].endswith("npm-cli.js")
    assert args[2:5] == ["install", "-g", bootstrap.NPM_PACKAGE]
    assert args[5] == "--prefix"
    assert args[6] == str(tmp_path / bootstrap.PREFIX_NAME)
    assert "--no-fund" in args and "--no-audit" in args


def test_install_args_fall_back_to_system_npm(tmp_path):
    args = bootstrap.install_args(tmp_path, prefix=tmp_path / "p")
    assert args[:4] == ["npm", "install", "-g", bootstrap.NPM_PACKAGE]
    assert str(tmp_path / "p") in args


def test_dsh_exe_points_into_the_prefix(tmp_path):
    assert bootstrap.dsh_exe(tmp_path) == tmp_path / bootstrap.PREFIX_NAME / "dsh.cmd"


def test_probe_prefers_bundled_node_and_stays_read_only(tmp_path):
    _fake_tree(tmp_path)
    calls = []

    def fake_version(command, timeout=5.0):
        calls.append(tuple(command))
        return "v1.2.3"

    def fake_which(name):
        return {"npm": "C:/node/npm.cmd", "python": "C:/py/python.exe", "git": "C:/git/git.exe"}.get(name)

    rows = bootstrap.probe(root=tmp_path, which=fake_which, version=fake_version)
    names = [row.name for row in rows]
    assert names == [name for name, *_ in bootstrap.TOOLS]
    node = rows[0]
    assert node.where == str(tmp_path / "tools" / "node" / "node.exe")
    assert node.version == "v1.2.3"
    assert ("--version",) in [tuple(call[-1:]) for call in calls]
    assert all(row.ok for row in rows)


def test_probe_reports_missing_tools_without_raising(tmp_path):
    rows = bootstrap.probe(root=tmp_path, which=lambda name: None, version=lambda command, timeout=5.0: "")
    assert [row.ok for row in rows] == [False, False, False, False]
    assert all(row.version == "" for row in rows)


def test_lines_say_where_the_bundled_node_is(tmp_path):
    _fake_tree(tmp_path)
    rows = bootstrap.probe(root=tmp_path, which=lambda name: "/x/" + name, version=lambda command, timeout=5.0: "v9")
    text = "\n".join(bootstrap.lines(rows, root=tmp_path))
    assert str(tmp_path / "tools" / "node" / "node.exe") in text
    assert "便携 Node" in text


def test_lines_warn_when_no_bundled_node(tmp_path):
    rows = bootstrap.probe(root=tmp_path, which=lambda name: "/x/" + name, version=lambda command, timeout=5.0: "v9")
    assert "包里没带" in "\n".join(bootstrap.lines(rows, root=tmp_path))


def test_tailscale_args_accept_the_agreements_for_you(tmp_path):
    argv = bootstrap.tailscale_args(tmp_path / "winget.exe")
    assert argv[:4] == [str(tmp_path / "winget.exe"), "install", "--id", bootstrap.WINGET_ID]
    assert "-e" in argv
    assert "--accept-package-agreements" in argv and "--accept-source-agreements" in argv


def test_msi_args_keep_a_progress_bar(tmp_path):
    # /qb 不是全静默：用户得看得见进度，装完也不会自己弹到别的窗口里去。
    msi = bootstrap.tailscale_msi(tmp_path)
    assert msi == tmp_path / "tools" / "tailscale" / bootstrap.TAILSCALE_MSI_NAME
    assert bootstrap.msi_args(msi) == ["msiexec", "/i", str(msi), "/qb"]


def test_download_reuses_an_existing_msi(tmp_path):
    dest = tmp_path / "a.msi"
    dest.write_bytes(b"cached")

    def opener(url, timeout=0):
        raise AssertionError("已经有这个文件了，不该再下一遍")

    assert bootstrap.download("https://example.invalid/a.msi", dest, opener=opener) == dest
    assert dest.read_bytes() == b"cached"


def test_download_writes_what_the_server_sends(tmp_path):
    dest = tmp_path / "b.msi"

    class Response:
        left = b"payload"

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            chunk, self.left = self.left, b""
            return chunk

    bootstrap.download("https://example.invalid/b.msi", dest,
                       opener=lambda url, timeout=0: Response())
    assert dest.read_bytes() == b"payload"


def test_winget_is_reported_only_when_it_exists(monkeypatch):
    monkeypatch.setattr(bootstrap.shutil, "which", lambda name: r"C:\wg\winget.exe")
    assert bootstrap.winget() == pathlib.Path(r"C:\wg\winget.exe")
    monkeypatch.setattr(bootstrap.shutil, "which", lambda name: None)
    assert bootstrap.winget() is None
