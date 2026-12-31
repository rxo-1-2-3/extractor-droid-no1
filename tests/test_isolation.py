# -*- coding: utf-8 -*-
"""テストが本物の data/・output/・settings.json に書かないこと（KI-52）。

pytest でも unittest でも、このファイルだけを直接動かしても、書く先は作業用フォルダになる。
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

from core import (autoget, bysite, cache, chunk, explore, exporter, fetchlock, fields, freshness, jscc,
                  lendstore, manifest, settings, shortpos, store, tne, triggerlog)

ROOT = Path(__file__).resolve().parent.parent
SHOW = "from core import settings as s; print(s.DATA_DIR, s.OUT_DIR, s.DB_PATH, s.CFG_PATH, sep='\\n')"


def run(*args, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith("EDN1_TEST_")}
    e.update(env, PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, *args], cwd=ROOT, env=e, capture_output=True, text=True,
                       encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


class TestIsolation(unittest.TestCase):

    def test_書く先が本物ではない(self):
        paths = [settings.DATA_DIR, settings.OUT_DIR, settings.RAW_DIR, settings.DB_PATH, settings.CFG_PATH,
                 store.DB_PATH, store.backup_dir(), bysite.OUT_DIR, bysite.SNAPSHOT_DIR, cache.RAW_DIR,
                 chunk.RESUME_DIR, exporter.OUT_DIR, explore.CACHE_DIR, explore.ALIAS_FILE, fields.SEEN_PATH,
                 freshness.STATE_PATH, lendstore.DB_PATH, shortpos.DB_PATH, autoget.STATE_PATH,
                 triggerlog.PATH, manifest._out_dir(), jscc._save_dir(), fetchlock.ROOT]
        for p in paths:
            with self.subTest(str(p)):
                self.assertNotIn(ROOT, Path(p).resolve().parents)
        self.assertNotIn("~", "".join(tne._DESKTOPS))        # 本物のデスクトップの T_N_E にも置かない

    def test_ジョブの記録も本物に入らない(self):
        from core import jobs
        store.init_db()
        job = jobs.create("merge", ["BULK"], {})
        self.addCleanup(jobs.JOBS.pop, job.id, None)         # 残すと、あとのテストが「取得中」と断られる
        self.assertTrue(any(j["id"] == job.id for j in store.recent_jobs(50)))
        self.assertNotIn(ROOT, Path(store.DB_PATH).resolve().parents)

    def test_テストが起動した別のプロセスも同じ場所に書く(self):
        got = run("-c", SHOW, EDN1_TEST_HOME=os.environ["EDN1_TEST_HOME"], EDN1_TEST_FOR=str(settings.BASE_DIR))
        self.assertEqual(got.split("\n")[0], os.path.join(os.environ["EDN1_TEST_HOME"], "data"))

    def test_ふだんの起動では本物の場所を使う(self):
        real = [str(ROOT / "data"), str(ROOT / "output"), str(ROOT / "data" / "quantsniper.db"),
                str(ROOT / "settings.json")]
        self.assertEqual(run("-c", SHOW).split("\n")[:4], real)
        # ほかの場所の写しのテストから引き継いだ指定は効かない
        self.assertEqual(run("-c", SHOW, EDN1_TEST_HOME="x", EDN1_TEST_FOR="y").split("\n")[:4], real)

    def test_unittestで流しても効く(self):
        if os.environ.get("EDN1_ISO_CHILD"):
            self.skipTest("子の中")
        run("-m", "unittest", "discover", "-s", "tests", "-p", "test_isolation.py", EDN1_ISO_CHILD="1")
        run(os.path.join("tests", "test_isolation.py"), EDN1_ISO_CHILD="1", PYTHONPATH=str(ROOT))


if __name__ == "__main__":
    unittest.main()
