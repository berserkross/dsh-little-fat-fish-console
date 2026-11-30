"""磁盘体检的单元测试：体积算法、临时目录白名单、删除只落在临时目录里。

本仓库的用例一律是模块级 `def test_*`（没有 pytest 配置来放宽类名规则）。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from dshconsole import health


def touch(path: Path, size: int = 10, age_hours: float = 48.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    stamp = time.time() - age_hours * 3600
    os.utime(path, (stamp, stamp))
    return path


def age(path: Path, hours: float = 48.0) -> Path:
    """把目录本身的修改时间也调旧 —— 白名单看的是目录 mtime。"""
    stamp = time.time() - hours * 3600
    os.utime(path, (stamp, stamp))
    return path


@pytest.mark.parametrize(
    "size, expected",
    [(0, "0 B"), (1023, "1023 B"), (1024, "1.0 KB"), (1536, "1.5 KB"),
     (1024 * 1024, "1.0 MB"), (int(2.5 * 1024 ** 3), "2.5 GB")],
)
def test_human_bytes_units(size: int, expected: str) -> None:
    assert health.human_bytes(size) == expected


def test_human_bytes_clamps_negative() -> None:
    assert health.human_bytes(-5) == "0 B"


def test_dir_stats_counts_nested_files(tmp_path: Path) -> None:
    touch(tmp_path / "a.txt", 100)
    touch(tmp_path / "sub" / "b.txt", 200)
    assert health.dir_stats(tmp_path) == (300, 2)


def test_dir_stats_missing_path_is_zero(tmp_path: Path) -> None:
    assert health.dir_stats(tmp_path / "nope") == (0, 0)


def test_temp_entries_pick_only_old_known_prefixes(tmp_path: Path) -> None:
    old_dsh = tmp_path / "dsh-abc"
    old_dsh.mkdir()
    old_mei = tmp_path / "_MEI1234"
    old_mei.mkdir()
    young = tmp_path / "dsh-young"
    young.mkdir()
    other = tmp_path / "chrome-scratch"
    other.mkdir()
    stamp = time.time() - 48 * 3600
    for path in (old_dsh, old_mei, other):
        os.utime(path, (stamp, stamp))

    assert {path.name for path in health.temp_entries(tmp_path)} == {"dsh-abc", "_MEI1234"}


def test_temp_entries_missing_temp_is_empty(tmp_path: Path) -> None:
    assert health.temp_entries(tmp_path / "nope") == []


def test_scan_without_home_reports_only_temp(tmp_path: Path) -> None:
    stale = tmp_path / "temp" / "dsh-old"
    stale.mkdir(parents=True)
    touch(stale / "log.txt", 64)
    age(stale)

    items = health.scan(home=None, temp=tmp_path / "temp")
    assert [item.key for item in items] == ["temp", "home"]
    assert items[0].safe is True
    assert items[0].size == 64
    assert items[1].safe is False


def test_scan_home_items_are_report_only(tmp_path: Path) -> None:
    home = tmp_path / ".dsh"
    touch(home / "attachments" / "a.png", 40)
    touch(home / "sessions" / "s.jsonl", 8)
    touch(home / "profiles" / "web" / "node_modules" / "pkg" / "index.js", 12)

    items = {item.key: item for item in health.scan(home=home, temp=tmp_path / "temp")}
    assert items["attachments"].size == 40
    assert items["attachments"].safe is False
    assert items["sessions"].safe is False
    assert items["node_modules"].size == 12
    assert all(not item.safe for key, item in items.items() if key != "temp")


def test_find_modules_walks_home_but_skips_noise(tmp_path: Path) -> None:
    deep = tmp_path / "profiles" / "web" / "node_modules"
    deep.mkdir(parents=True)
    noisy = tmp_path / "attachments" / "node_modules"
    noisy.mkdir(parents=True)
    assert health.find_modules(tmp_path) == [deep]


def test_lines_mention_both_classes(tmp_path: Path) -> None:
    stale = tmp_path / "temp" / "dsh-old"
    stale.mkdir(parents=True)
    touch(stale / "a.bin", 2048)
    age(stale)
    text = "\n".join(health.lines(health.scan(home=None, temp=tmp_path / "temp")))
    assert "可清理" in text
    assert "只报告" in text
    assert "2.0 KB" in text


def test_removable_refuses_item_that_is_not_safe(tmp_path: Path) -> None:
    item = health.Item("attachments", "附件", tmp_path, 0, 0, False, "")
    assert health.removable(item, tmp_path) == []


def test_remove_deletes_only_whitelisted_temp_dirs(tmp_path: Path) -> None:
    temp = tmp_path / "temp"
    doomed = temp / "dsh-old"
    doomed.mkdir(parents=True)
    touch(doomed / "a.bin", 100)
    keep = temp / "chrome-cache"
    keep.mkdir()
    outside = tmp_path / "dsh-outside"
    outside.mkdir()
    touch(outside / "b.bin", 50)

    freed, problems = health.remove([doomed, keep, outside], temp=temp)
    assert freed == 100
    assert "没删" in problems
    assert not doomed.exists()
    assert keep.exists() and outside.exists()


def test_remove_missing_path_is_silent_success(tmp_path: Path) -> None:
    """已经不在的临时目录（连点两次清理）不该报错。"""
    temp = tmp_path / "temp"
    temp.mkdir()
    freed, problems = health.remove([temp / "dsh-gone"], temp=temp)
    assert (freed, problems) == (0, "")
