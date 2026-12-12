"""カスタム一括と、一括の見直し（2026-12-12）。"""
import pytest

from core import jobs, runner, store
from core.settings import MODES

SIX = ["jasdec_fol", "jpx_regs", "jpx_rules", "kabutaiw", "kabutan_chart", "kabutan_info"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    ran = []

    def fake_run(child):
        ran.append((child.mode, dict(child.opts)))
        child.state, child.rows = "done", 1

    monkeypatch.setattr(runner, "run_job", fake_run)
    monkeypatch.setattr(runner, "export", lambda mode, payload, fmt="xlsx": f"/tmp/{mode}.xlsx")
    return ran


class TestDefinition:
    def test_例の6つを選べる(self):
        for k in SIX:
            assert k in MODES["batch_custom"]["batch_modes"]

    def test_一括そのものや条件の要るものは選べない(self):
        got = set(MODES["batch_custom"]["batch_modes"])
        assert not any(k.startswith("batch") for k in got)
        assert not ({"catalog", "sitescan", "feedfind", "fibo"} & got)

    def test_保存できる(self):
        from core.acquisition_presets import validate
        name, conf = validate({"name": "6つまとめて", "mode": "batch_custom",
                               "options": {"export_format": "xlsx", "batch_include": SIX}})
        assert conf["options"]["batch_include"] == SIX


class TestRun:
    def test_選んだ順に動かす(self, env):
        order = ["kabutan_info", "jasdec_fol", "jpx_rules"]
        job = jobs.Job("batch_custom", ["BULK"], {"batch_include": order})
        runner.run_batch(job, "xlsx")
        assert [m for m, _ in env] == order
        assert job.total == 3                       # DBの書き出しは無い

    def test_何も選ばなければ何も取らない(self, env):
        job = jobs.Job("batch_custom", ["BULK"], {})
        runner.run_batch(job, "xlsx")
        assert env == [] and job.state == "error"

    def test_選んだモードのゲートは一括の中でオン(self, env):
        job = jobs.Job("batch_custom", ["BULK"], {"batch_include": ["kabutan_info"]})
        runner.run_batch(job, "xlsx")
        assert env[0][1].get("kabutan_info_enabled") is True

    def test_証券コードの要るモードは入れていなければ飛ばす(self, env):
        job = jobs.Job("batch_custom", ["BULK"], {"batch_include": ["jquote_detail", "jasdec_fol"]})
        runner.run_batch(job, "xlsx")
        assert [m for m, _ in env] == ["jasdec_fol"]
        assert any("証券コード欄" in e["msg"] for e in job.logs)


class TestReview:
    def test_一括抽出は銘柄一覧から始めTDnetと株券等貸借も取る(self):
        mods = MODES["batch"]["batch_modes"]
        assert mods[0] == "jlist" and "tdnet" in mods and "kabutaiw" in mods
        assert mods.index("kabutaiw") < mods.index("merge_margin")   # まとめより前
        assert mods[-1] == "features"

    def test_DB書き出しは一括抽出とJPX系だけ(self):
        for k in ("batch", "batch_jpx"):
            assert MODES[k].get("batch_db_export", True)
        for k in ("batch_pts", "batch_stop", "batch_stop_pre", "batch_custom"):
            assert MODES[k].get("batch_db_export") is False

    def test_ストップ予想は書き出しを省いて時間を使わない(self, env):
        job = jobs.Job("batch_stop_pre", ["BULK"], {})
        runner.run_batch(job, "xlsx")
        assert job.total == len(MODES["batch_stop_pre"]["batch_modes"])


def test_チェックした順番の番号を出す():
    from pathlib import Path
    html = (Path(__file__).resolve().parents[1] / "templates" / "index.html").read_text(encoding="utf-8")
    assert 'class="bord"' in html and "customOn.indexOf(b.dataset.k)" in html


def test_カスタム一括は画面の証券コードを子モードに渡す(monkeypatch):
    import app as A
    made = []

    class _J:
        id = "x"
    monkeypatch.setattr(A.jobmod, "running_job", lambda: None)
    monkeypatch.setattr(A.jobmod, "create", lambda m, t, o: made.append((m, t)) or _J())
    monkeypatch.setattr(A.threading, "Thread", lambda **k: type("T", (), {"start": lambda s: None})())
    c = A.app.test_client()
    r = c.post("/api/start", json={"mode": "batch_custom", "tickers": ["7203.T"],
                                   "options": {"batch_include": ["jquote_detail"]}})
    assert r.status_code == 200, r.get_json()
    assert made[-1] == ("batch_custom", ["7203.T"])
    r = c.post("/api/start", json={"mode": "batch_custom", "tickers": [],
                                   "options": {"batch_include": ["jasdec_fol"]}})
    assert made[-1] == ("batch_custom", ["BULK"])
