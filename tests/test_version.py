"""版の表示（core/version.py）。

「更新したのに直っていない」の切り分けに使う。いちばん多い原因は
ファイルを入れ替えてPythonを再起動していないことなので、そこを検知できることを見る。
"""

import time
import unittest
from unittest import mock

from core import version


class TestBuildInfo(unittest.TestCase):

    def test_has_the_fields_the_screen_uses(self):
        info = version.build_info()
        for key in ("name", "version", "label", "root", "started_at", "from_zip",
                    "source_at", "newest_file"):
            self.assertIn(key, info)
        self.assertEqual(info["name"], "抽出ロイド君1号")

    def test_label_uses_the_commit_when_git_is_there(self):
        with mock.patch.object(version, "_git", lambda *a: {
                ("rev-parse", "--short", "HEAD"): "abc1234",
                ("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M"): "2026-12-08 10:00",
                ("rev-parse", "--abbrev-ref", "HEAD"): "main",
                ("status", "--porcelain"): "",
        }.get(a, "")):
            info = version.build_info()
        self.assertIn("abc1234", info["label"])
        self.assertIn("2026-12-08 10:00", info["label"])
        self.assertFalse(info["from_zip"])
        self.assertFalse(info["dirty"])

    def test_dirty_is_shown(self):
        with mock.patch.object(version, "_git", lambda *a: {
                ("rev-parse", "--short", "HEAD"): "abc1234",
                ("status", "--porcelain"): " M core/x.py",
        }.get(a, "")):
            info = version.build_info()
        self.assertTrue(info["dirty"])
        self.assertIn("未コミット", info["label"])

    def test_zip_install_falls_back_to_the_source_time(self):
        """gitが無い配り方（ZIP）では、ソースの更新時刻が手がかりになる。"""
        with mock.patch.object(version, "_git", lambda *a: ""):
            info = version.build_info()
        self.assertTrue(info["from_zip"])
        self.assertIn("ZIP配布", info["label"])
        self.assertIn(info["source_at"], info["label"])

    def test_git_failure_does_not_raise(self):
        with mock.patch.object(version.subprocess, "run", side_effect=OSError("no git")):
            self.assertEqual(version._git("rev-parse"), "")


class TestStaleHint(unittest.TestCase):

    def test_quiet_when_nothing_changed(self):
        info = version.build_info()
        self.assertEqual(version.stale_hint(info), "")

    def test_warns_when_the_source_changed_after_start(self):
        info = dict(version.build_info(), _started_ts=time.time() - 3600)
        with mock.patch.object(version, "_source_mtime",
                               lambda: (time.time(), "core/bulk.py")):
            hint = version.stale_hint(info)
        self.assertIn("起動後にソースが更新されています", hint)
        self.assertIn("core/bulk.py", hint)
        self.assertIn("再起動", hint)

    def test_small_clock_skew_is_ignored(self):
        """起動中の書き込みを拾って毎回警告しない。"""
        now = time.time()
        info = dict(version.build_info(), _started_ts=now)
        with mock.patch.object(version, "_source_mtime", lambda: (now + 1, "core/x.py")):
            self.assertEqual(version.stale_hint(info), "")


class TestBanner(unittest.TestCase):

    def test_includes_the_folder(self):
        info = version.build_info()
        lines = version.console_banner(info)
        self.assertTrue(any("実行フォルダ" in ln for ln in lines))
        self.assertTrue(any(info["label"] in ln for ln in lines))

    def test_zip_install_gets_a_hint_line(self):
        with mock.patch.object(version, "_git", lambda *a: ""):
            lines = version.console_banner(version.build_info())
        self.assertTrue(any("更新の確認" in ln for ln in lines))


class TestApi(unittest.TestCase):

    def test_api_version_shape(self):
        import app as appmod
        body = appmod.app.test_client().get("/api/version").get_json()
        self.assertEqual(body["name"], "抽出ロイド君1号")
        self.assertIn("stale", body)
        self.assertIn("next_run_at", body)
        for key in body:
            self.assertFalse(key.startswith("_"), key)   # 内部用の値は返さない


if __name__ == "__main__":
    unittest.main()
