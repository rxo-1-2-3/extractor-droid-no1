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


class TestRunningInstance(unittest.TestCase):
    """二重起動の検知。先に動いている（古いフォルダの）方をブラウザが開くと、
    画面が変わらないので「更新が反映されない」ように見える。"""

    def test_nobody_there(self):
        with mock.patch.object(version.socket if hasattr(version, "socket") else version,
                               "socket", create=True):
            pass
        with mock.patch("socket.create_connection", side_effect=OSError("refused")):
            self.assertIsNone(version.running_instance(port=59999))

    def test_our_app(self):
        body = ('{"name": "抽出ロイド君1号", "root": "C:/a", "label": "1.0.0",'
                ' "started_at": "17:00"}').encode("utf-8")
        with mock.patch("socket.create_connection"), \
             mock.patch("urllib.request.urlopen", _fake_url(body)):
            got = version.running_instance(port=5000)
        self.assertTrue(got["ours"])
        self.assertEqual(got["root"], "C:/a")

    def test_some_other_software_on_the_port(self):
        with mock.patch("socket.create_connection"), \
             mock.patch("urllib.request.urlopen", _fake_url(b"<html>nginx</html>")):
            got = version.running_instance(port=5000)
        self.assertFalse(got["ours"])
        self.assertTrue(got["port_busy"])

    def test_port_open_but_no_answer(self):
        with mock.patch("socket.create_connection"), \
             mock.patch("urllib.request.urlopen", side_effect=OSError("timeout")):
            got = version.running_instance(port=5000)
        self.assertFalse(got["ours"])


class TestAlreadyRunningMessage(unittest.TestCase):

    FOUND = {"ours": True, "port": 5000, "root": r"C:\a\extractor-droid-no1-main",
             "label": "1.0.0", "started_at": "17:00"}

    def test_other_folder_is_called_out(self):
        msg = version.already_running_message(self.FOUND, root=r"C:\a\extractor-droid-no1")
        self.assertIn("別のフォルダ", msg)
        self.assertIn("extractor-droid-no1-main", msg)
        self.assertIn("更新が反映されません", msg)

    def test_same_folder_says_restart(self):
        msg = version.already_running_message(dict(self.FOUND, root=r"C:\a"), root=r"C:\a")
        self.assertNotIn("別のフォルダ", msg)
        self.assertIn("開き直して", msg)

    def test_case_differences_are_the_same_folder(self):
        msg = version.already_running_message(dict(self.FOUND, root=r"C:\A"), root=r"c:\a")
        self.assertNotIn("別のフォルダ", msg)

    def test_other_software(self):
        msg = version.already_running_message({"ours": False, "port_busy": True, "port": 5000})
        self.assertIn("別のソフト", msg)

    def test_nothing_found(self):
        self.assertEqual(version.already_running_message(None), "")


def _fake_url(body):
    class _Resp:
        def read(self, *_a):
            return body

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False
    return lambda *a, **k: _Resp()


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


class TestMixedCode(unittest.TestCase):
    """起動したあとでファイルを入れ替えたら、取得を始めない。

    2026-12-16 の実機：動かしたまま ZIP を上書きし、読み込み済みの古い chunk.py と、
    あとから読み込んだ新しい jpxdetail.py が混ざって JPX銘柄詳細が TypeError で落ちた。
    """

    def test_nothing_changed(self):
        self.assertEqual(version.changed_since_boot(version.source_snapshot()), [])

    def test_changed_added_and_removed_files_are_listed(self):
        boot = dict(version.source_snapshot())
        boot["core/chunk.py"] = (1, 1)                 # 中身が違う
        boot["core/old_module.py"] = (10, 10)          # 今は無い
        del boot["core/jpxdetail.py"]                  # 起動のあとで増えた
        self.assertEqual(version.changed_since_boot(boot),
                         ["core/chunk.py", "core/jpxdetail.py", "core/old_module.py"])

    def test_zip_time_older_than_start_is_still_caught(self):
        """解凍したファイルの時刻が起動より古くても、変わったことは分かる。"""
        boot = dict(version.source_snapshot())
        size, mtime = boot["core/chunk.py"]
        boot["core/chunk.py"] = (size, mtime + 3600)    # 起動時はもっと新しい時刻だった
        self.assertEqual(version.changed_since_boot(boot), ["core/chunk.py"])

    def test_banner_hint(self):
        with mock.patch.object(version, "changed_since_boot", lambda: ["core/chunk.py"]):
            hint = version.stale_hint(version.build_info())
        self.assertIn("core/chunk.py", hint)
        self.assertIn("再起動", hint)

    def test_message(self):
        msg = version.mixed_code_message(["a.py", "b.py", "c.py", "d.py", "e.py"])
        self.assertIn("a.py・b.py・c.py ほか2個", msg)
        self.assertIn("起動し直して", msg)

    def test_job_does_not_start(self):
        import threading
        from core import bulk, runner
        from core import jobs as jobmod
        called = []
        job = jobmod.Job("jpxdetail", ["5938"], {})
        job.stop_flag = threading.Event()
        with mock.patch.object(version, "changed_since_boot", lambda: ["core/chunk.py"]), \
             mock.patch.dict(bulk.BULK, {"jpxdetail": lambda j: called.append(1) or {}}), \
             mock.patch.object(jobmod.store, "record_job", lambda *a, **k: None), \
             mock.patch.object(jobmod.store, "record_failures", lambda *a, **k: None), \
             mock.patch.object(jobmod.store, "save_job_log", lambda *a, **k: None, create=True), \
             mock.patch.object(runner, "_write_lineage", lambda j: None):
            runner._run_job_impl(job)
        self.assertEqual(called, [])
        self.assertEqual(job.state, "error")
        self.assertIn("起動し直してください", job.note)
        self.assertTrue(any("core/chunk.py" in x["msg"] for x in job.logs))
