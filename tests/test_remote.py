# -*- coding: utf-8 -*-
"""遠隔の受け口（契約v2）。member_front(Apps Script) が送るのと同じ形で叩いて確かめる。

いちばん怖いのは「フロントの署名が通らず、全部のボタンが署名エラーになる」こと、
「受け取りで出力フォルダの外のファイルを渡してしまう」こと、
「トンネルで本体の画面や /api/* まで外に出てしまう」ことなので、そこを重点的に見る。
通信はしない。DB と出力フォルダは作業用フォルダに逃がす。
"""

import base64
import hashlib
import hmac
import os
import time
import uuid
import zipfile
from datetime import datetime, timedelta
from io import BytesIO

import pytest

from core import jobs as jobmod
from core import remote, store

SECRET = "test-secret-長い文字列"
EMAIL = "member@example.com"


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr("core.settings.OUT_DIR", str(out))
    monkeypatch.setenv("TRIGGER_SECRET", SECRET)
    monkeypatch.setenv("REMOTE_ALLOW_EMAILS", EMAIL + ", boss@example.com")
    for k in ("SHARED_SECRET", "REMOTE_DATASET_MAP", "REMOTE_PUBLIC_BASE", "REMOTE_DATA_MAX_MB",
              "REMOTE_RATE_MAX", "REMOTE_RATE_WIN"):
        monkeypatch.delenv(k, raising=False)
    remote._NONCES.clear()
    remote._RATE.clear()
    remote._URLS.clear()
    yield out


def gas_body(action, dataset="A", email=EMAIL, ts=None, secret=SECRET, **over):
    """Apps Script の callApi_ と同じ組み立て（Code.gs: [ts, action, dataset, email, nonce].join('.')）。"""
    ts = int(time.time()) if ts is None else ts
    nonce = str(uuid.uuid4())
    base = ".".join([str(ts), action, dataset, email, nonce])
    sig = base64.b64encode(hmac.new(secret.encode("utf-8"), base.encode("utf-8"),
                                    hashlib.sha256).digest()).decode()
    body = {"ts": ts, "action": action, "dataset": dataset, "email": email, "nonce": nonce,
            "device": {"ua": "UA", "platform": "Win32", "lang": "ja", "tz": "Asia/Tokyo",
                       "screen": "1920x1080", "fp": "ab" * 32, "devtools_suspect": False},
            "sig": sig}
    body.update(over)
    return body


def run_ok(mode):
    return "job123"


def last_audit():
    return store.recent_audit(1)[0]


def add_job(out, mode, name, state="done", started=None, finished=None, data=b"x", job_id=None):
    path = os.path.join(str(out), name)
    if data is not None:
        with open(path, "wb") as f:
            f.write(data)
    started = started or datetime(2026, 12, 11, 9, 0, 0)
    finished = finished or started + timedelta(minutes=1)

    class J:
        pass
    j = J()
    j.id, j.mode, j.state, j.total, j.done, j.rows = job_id or uuid.uuid4().hex[:12], mode, state, 1, 1, 1
    j.started, j.finished, j.file, j.note = started.timestamp(), finished.timestamp(), path, ""
    store.record_job(j)
    return j.id, path


# ── 署名・検証 ─────────────────────────────────────────────────────────────
class TestSignature:
    def test_フロントv2の署名が通る(self):
        code, res = remote.verify_and_enqueue(gas_body("run"), "1.2.3.4", run_ok)
        assert code == 200 and res == {"ok": True, "job_id": "job123", "accepted": True, "dataset": "A"}
        a = last_audit()
        assert (a["verdict"], a["action"], a["mode"], a["job_id"], a["ip"]) == \
            ("accepted", "run", "batch_jpx", "job123", "1.2.3.4")

    def test_v1の署名_actionなし_は通らない(self):
        b = gas_body("run")
        base = f"{b['ts']}.A.{EMAIL}.{b['nonce']}"
        b["sig"] = base64.b64encode(hmac.new(SECRET.encode(), base.encode(), hashlib.sha256).digest()).decode()
        code, res = remote.verify_and_enqueue(b, "", run_ok)
        assert (code, res["error"]) == (403, "bad signature")
        assert last_audit()["verdict"] == "bad_sig"

    def test_SHARED_SECRETという名前でも読む(self, monkeypatch):
        monkeypatch.delenv("TRIGGER_SECRET")
        monkeypatch.setenv("SHARED_SECRET", SECRET)
        assert remote.verify_and_enqueue(gas_body("run"), "", run_ok)[0] == 200

    def test_秘密が未設定なら誰も通らない(self, monkeypatch):
        monkeypatch.delenv("TRIGGER_SECRET")
        assert remote.verify_and_enqueue(gas_body("run"), "", run_ok)[1]["error"] == "bad signature"

    def test_日本語を含む値もUTF8で一致する(self):
        assert remote.sign(1, "run", "A", "a@b.jp", "n", "秘密") == base64.b64encode(
            hmac.new("秘密".encode(), b"1.run.A.a@b.jp.n", hashlib.sha256).digest()).decode()

    def test_改ざん_データセットを書き換え(self):
        b = gas_body("run", dataset="A")
        b["dataset"] = "B"
        assert remote.verify_and_enqueue(b, "", run_ok)[1]["error"] == "bad signature"

    def test_時刻ずれ(self):
        b = gas_body("run", ts=int(time.time()) - 301)
        assert remote.verify_and_enqueue(b, "", run_ok) == (400, {"ok": False, "error": "expired"})

    def test_時刻が数字でない(self):
        b = gas_body("run")
        b["ts"] = "abc"
        code, res = remote.verify_and_enqueue(b, "", run_ok)
        assert code == 400 and last_audit()["verdict"] == "bad_request"

    def test_本文がJSONの辞書でない(self):
        code, _ = remote.verify_and_enqueue(["x"], "", run_ok)
        assert code == 400

    def test_deviceが辞書でなくても落ちない(self):
        assert remote.verify_and_enqueue(gas_body("run", device="壊れた値"), "", run_ok)[0] == 200


class TestAction:
    def test_runの署名でdataを叩けない(self):
        code, res = remote.verify_and_fetch(gas_body("run"), "")
        assert (code, res["error"]) == (400, "bad_action")
        a = last_audit()
        assert (a["verdict"], a["action"]) == ("bad_action", "get")

    def test_getの署名でtriggerを叩けない(self):
        assert remote.verify_and_enqueue(gas_body("get"), "", run_ok)[1]["error"] == "bad_action"

    def test_知らないaction(self):
        assert remote.verify_and_enqueue(gas_body("delete"), "", run_ok)[1]["error"] == "bad_action"


class TestGuards:
    def test_同じnonceは二度通らない(self):
        b = gas_body("run")
        assert remote.verify_and_enqueue(b, "", run_ok)[0] == 200
        assert remote.verify_and_enqueue(b, "", run_ok) == (409, {"ok": False, "error": "replay"})

    def test_許可リストに無い人(self):
        b = gas_body("run", email="stranger@example.com")
        assert remote.verify_and_enqueue(b, "", run_ok) == (403, {"ok": False, "error": "forbidden"})

    def test_許可リストが空なら全員拒否(self, monkeypatch):
        monkeypatch.setenv("REMOTE_ALLOW_EMAILS", "")
        assert remote.verify_and_enqueue(gas_body("run"), "", run_ok)[1]["error"] == "forbidden"
        assert last_audit()["flags"] == "allowlist_empty"

    def test_許可リストは大文字小文字を区別しない(self, monkeypatch):
        monkeypatch.setenv("REMOTE_ALLOW_EMAILS", "Member@Example.COM")
        assert remote.verify_and_enqueue(gas_body("run"), "", run_ok)[0] == 200

    def test_レート制限はrunとgetの合計(self, monkeypatch):
        monkeypatch.setenv("REMOTE_RATE_MAX", "3")
        for _ in range(2):
            assert remote.verify_and_enqueue(gas_body("run"), "", run_ok)[0] == 200
        assert remote.verify_and_fetch(gas_body("get"), "")[1]["error"] == "not_ready"
        assert remote.verify_and_fetch(gas_body("get"), "") == (429, {"ok": False, "error": "rate_limited"})

    def test_未定義のデータセット(self):
        assert remote.verify_and_enqueue(gas_body("run", dataset="Z"), "", run_ok)[1]["error"] == "unknown_dataset"

    def test_対応表は環境変数で差し替えられる(self, monkeypatch):
        monkeypatch.setenv("REMOTE_DATASET_MAP", '{"A": "taisyaku"}')
        got = []
        remote.verify_and_enqueue(gas_body("run"), "", lambda m: got.append(m) or "j")
        assert got == ["taisyaku"]

    def test_devtoolsの疑いは監査に残る(self):
        b = gas_body("run")
        b["device"]["devtools_suspect"] = True
        remote.verify_and_enqueue(b, "", run_ok)
        assert last_audit()["flags"] == "devtools_suspect"


class TestRun:
    def test_実行中はbusy(self):
        def busy(mode):
            raise remote.Busy()
        assert remote.verify_and_enqueue(gas_body("run"), "", busy) == (409, {"ok": False, "error": "busy"})
        assert last_audit()["verdict"] == "busy"

    def test_動かせないモードはunknown_dataset(self):
        def bad(mode):
            raise remote.BadDataset("証券コードが必要")
        code, res = remote.verify_and_enqueue(gas_body("run"), "", bad)
        assert (code, res["error"]) == (400, "unknown_dataset")
        assert "証券コード" in last_audit()["flags"]

    def test_想定外の失敗は中身を外に出さない(self):
        def boom(mode):
            raise ValueError("C:\\Users\\secret\\path")
        code, res = remote.verify_and_enqueue(gas_body("run"), "", boom)
        assert (code, res) == (500, {"ok": False, "error": "internal"})


# ── get ───────────────────────────────────────────────────────────────────
class TestGet:
    def test_まだ無ければnot_ready(self):
        assert remote.verify_and_fetch(gas_body("get", dataset="B"), "") == \
            (404, {"ok": False, "error": "not_ready"})

    def test_最新の成果物を返す_名前は汎用(self, _env):
        add_job(_env, "taisyaku", "old.xlsx", data=b"OLD", started=datetime(2026, 12, 10, 9))
        jid, _ = add_job(_env, "taisyaku", "抽出roid君1号_taisyaku_20261211.xlsx", data=b"NEW",
                         started=datetime(2026, 12, 11, 17, 30))
        add_job(_env, "taisyaku", "broken.xlsx", state="error", started=datetime(2026, 12, 11, 18))
        code, res = remote.verify_and_fetch(gas_body("get", dataset="B"), "")
        assert code == 200 and res["ok"]
        assert base64.b64decode(res["content_b64"]) == b"NEW"
        assert res["filename"] == "dataset_B_20261211_1731.xlsx"     # 実モード名を出さない
        assert res["mime"].endswith("spreadsheetml.sheet")
        assert res["updated_at"] == "2026-12-11 17:31"
        assert "url" not in res and "path" not in res
        a = last_audit()
        assert (a["verdict"], a["action"], a["job_id"]) == ("accepted", "get", jid)

    def test_ファイルが消えていたら1つ前(self, _env):
        add_job(_env, "taisyaku", "keep.csv", data=b"KEEP", started=datetime(2026, 12, 10, 9))
        _, gone = add_job(_env, "taisyaku", "gone.csv", started=datetime(2026, 12, 11, 9))
        os.remove(gone)
        res = remote.verify_and_fetch(gas_body("get", dataset="B"), "")[1]
        assert base64.b64decode(res["content_b64"]) == b"KEEP" and res["mime"] == "text/csv"

    def test_出力フォルダの外は渡さない(self, _env, tmp_path):
        outside = tmp_path / "outside.xlsx"
        outside.write_bytes(b"SECRET")
        add_job(_env, "taisyaku", "../outside.xlsx", data=None)
        assert remote.verify_and_fetch(gas_body("get", dataset="B"), "")[1]["error"] == "not_ready"

    def test_一括は要約と各ステップを束ねる(self, _env):
        t0 = datetime(2026, 12, 11, 17, 30)
        pid, _ = add_job(_env, "batch_jpx", "summary.xlsx", data=b"SUM", started=t0,
                         finished=t0 + timedelta(minutes=20), state="blocked")
        add_job(_env, "jquote", "jquote.xlsx", data=b"Q", started=t0 + timedelta(minutes=1))
        add_job(_env, "merge", "merge.xlsx", data=b"M", started=t0 + timedelta(minutes=15))
        add_job(_env, "jpx", "before.xlsx", data=b"B", started=t0 - timedelta(minutes=5))   # 別の回
        add_job(_env, "jpx", "after.xlsx", data=b"A", started=t0 + timedelta(minutes=30))   # 別の回
        code, res = remote.verify_and_fetch(gas_body("get", dataset="A"), "")
        assert code == 200 and res["filename"] == "dataset_A_20261211_1750.zip"
        assert res["mime"] == "application/zip"
        z = zipfile.ZipFile(BytesIO(base64.b64decode(res["content_b64"])))
        assert sorted(z.namelist()) == ["jquote.xlsx", "merge.xlsx", "summary.xlsx"]
        assert last_audit()["job_id"] == pid

    def test_フォルダ出力は束ねる(self, _env):
        d = _env / "unified_dir"
        d.mkdir()
        (d / "a.csv").write_bytes(b"1")
        add_job(_env, "taisyaku", "unified_dir", data=None)
        res = remote.verify_and_fetch(gas_body("get", dataset="B"), "")[1]
        z = zipfile.ZipFile(BytesIO(base64.b64decode(res["content_b64"])))
        assert z.namelist() == ["unified_dir/a.csv"]

    def test_大きいときは公開URLが無ければtoo_large(self, _env, monkeypatch):
        monkeypatch.setenv("REMOTE_DATA_MAX_MB", "0.000001")
        add_job(_env, "taisyaku", "big.xlsx", data=b"x" * 100)
        assert remote.verify_and_fetch(gas_body("get", dataset="B"), "") == \
            (413, {"ok": False, "error": "too_large"})

    def test_大きいときは短命URL(self, _env, monkeypatch):
        monkeypatch.setenv("REMOTE_DATA_MAX_MB", "0.000001")
        monkeypatch.setenv("REMOTE_PUBLIC_BASE", "https://droid.example.com/")
        add_job(_env, "taisyaku", "big.xlsx", data=b"x" * 100)
        code, res = remote.verify_and_fetch(gas_body("get", dataset="B"), "")
        assert code == 200 and "content_b64" not in res
        assert res["url"].startswith("https://droid.example.com/api/data/file/")
        v = remote.url_target(res["url"].rsplit("/", 1)[1])
        assert v["name"] == "dataset_B_20261211_0901.xlsx"
        assert remote.url_target("nope") is None

    def test_短命URLは期限が来たら消え_束ねた一時ファイルも消える(self, _env, monkeypatch):
        monkeypatch.setenv("REMOTE_DATA_MAX_MB", "0.000001")
        monkeypatch.setenv("REMOTE_PUBLIC_BASE", "https://droid.example.com")
        d = _env / "dir"
        d.mkdir()
        (d / "a.csv").write_bytes(b"1" * 100)
        add_job(_env, "taisyaku", "dir", data=None)
        res = remote.verify_and_fetch(gas_body("get", dataset="B"), "")[1]
        token = res["url"].rsplit("/", 1)[1]
        tmp = remote._URLS[token]["path"]
        assert os.path.exists(tmp)
        remote._purge_urls(now=time.time() + 10_000)
        assert remote.url_target(token) is None and not os.path.exists(tmp)

    def test_httpでない公開ベースは使わない(self, _env, monkeypatch):
        monkeypatch.setenv("REMOTE_DATA_MAX_MB", "0.000001")
        monkeypatch.setenv("REMOTE_PUBLIC_BASE", "http://droid.example.com")
        add_job(_env, "taisyaku", "big.xlsx", data=b"x" * 100)
        assert remote.verify_and_fetch(gas_body("get", dataset="B"), "")[1]["error"] == "too_large"


# ── Flask 経由（ルートとトンネルの関所） ────────────────────────────────
@pytest.fixture
def client():
    from app import app
    return app.test_client()


CF = {"CF-Connecting-IP": "203.0.113.9"}


class TestRoutes:
    def test_triggerを通しで叩く_実行中ならbusy(self, client, monkeypatch):
        monkeypatch.setattr(jobmod, "running_job", lambda: object())
        r = client.post("/api/trigger", json=gas_body("run", dataset="B"), headers=CF)
        assert (r.status_code, r.get_json()) == (409, {"ok": False, "error": "busy"})
        assert last_audit()["ip"] == "203.0.113.9"

    def test_dataを通しで叩く(self, client, _env):
        add_job(_env, "taisyaku", "t.csv", data=b"c1,c2\n")
        r = client.post("/api/data", json=gas_body("get", dataset="B"), headers=CF)
        assert r.status_code == 200 and base64.b64decode(r.get_json()["content_b64"]) == b"c1,c2\n"

    def test_短命URLの中身を落とせる(self, client, _env, monkeypatch):
        monkeypatch.setenv("REMOTE_DATA_MAX_MB", "0.000001")
        monkeypatch.setenv("REMOTE_PUBLIC_BASE", "https://droid.example.com")
        add_job(_env, "taisyaku", "big.xlsx", data=b"y" * 100)
        url = client.post("/api/data", json=gas_body("get", dataset="B"), headers=CF).get_json()["url"]
        r = client.get(url.replace("https://droid.example.com", ""), headers=CF)
        assert r.status_code == 200 and r.data == b"y" * 100
        assert "dataset_B_" in r.headers["Content-Disposition"]
        assert client.get("/api/data/file/expired-token", headers=CF).status_code == 404

    @pytest.mark.parametrize("path", ["/", "/settings", "/api/audit", "/api/jobs", "/api/settings",
                                      "/api/outputs", "/manual"])
    def test_トンネル越しには本体を出さない(self, client, path):
        r = client.get(path, headers=CF)
        assert (r.status_code, r.get_json()) == (403, {"ok": False, "error": "forbidden"})

    def test_トンネル越しの_api_startも拒否(self, client):
        r = client.post("/api/start", json={"mode": "taisyaku", "tickers": ["BULK"]}, headers=CF)
        assert r.status_code == 403

    def test_手元のブラウザからは今までどおり(self, client):
        assert client.get("/api/audit").status_code == 200
        assert client.get("/api/jobs/active").status_code == 200
