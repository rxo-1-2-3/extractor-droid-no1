# -*- coding: utf-8 -*-
"""抽出する項目と途中から再開のAPI（/api/fields・/api/resume）。"""

import json

import pytest

from core import chunk
from core.preferences import validate_preferences


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import app as appmod
    # settings.json の逃がしは conftest の autouse フィクスチャが済ませている
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
    monkeypatch.setattr(appmod.chunkmod, "RESUME_DIR", str(tmp_path / "resume"))
    appmod.app.config["TESTING"] = True
    with appmod.app.test_client() as c:
        yield c


class TestCleanFields:
    def test_重複と空白を落とす(self):
        got = validate_preferences({"fields": {"m": {"s": ["高値", "高値", " 安値 ", ""]}}})
        assert got["fields"] == {"m": {"s": ["高値", "安値"]}}

    def test_空の枝は残さない(self):
        # 空＝全項目という意味なので、空のまま持たない
        assert validate_preferences({"fields": {"m": {"s": []}}})["fields"] == {}

    def test_形が違えば弾く(self):
        for bad in ("x", {"m": "x"}, {"m": {"s": "x"}}, {"m": {"s": [1]}}, {"": {"s": ["a"]}}):
            with pytest.raises((ValueError, TypeError)):
                validate_preferences({"fields": bad})

    def test_多すぎる列は弾く(self):
        with pytest.raises(ValueError):
            validate_preferences({"fields": {"m": {"s": [f"c{i}" for i in range(401)]}}})

    def test_長い名前は切る(self):
        got = validate_preferences({"fields": {"m": {"s": ["あ" * 300]}}})
        assert len(got["fields"]["m"]["s"][0]) == 120


class TestFieldsApi:
    def test_一覧が取れる(self, client):
        d = client.get("/api/fields").get_json()
        assert "高値" in d["catalog"]["jpxquote"]["JPX株価_日足"]
        assert d["selected"] == {}
        assert d["labels"]["jpxquote"]

    def test_保存して読み直せる(self, client):
        body = {"fields": {"jpxquote": {"JPX株価_日足": ["高値", "安値"]}}}
        res = client.post("/api/fields", json=body)
        assert res.status_code == 200
        assert res.get_json()["selected"] == body["fields"]
        assert client.get("/api/fields").get_json()["selected"] == body["fields"]

    def test_空で全項目に戻せる(self, client):
        client.post("/api/fields", json={"fields": {"jpxquote": {"JPX株価_日足": ["高値"]}}})
        res = client.post("/api/fields", json={"fields": {}})
        assert res.get_json()["selected"] == {}

    def test_形が違えば400(self, client):
        for bad in ({}, {"fields": "x"}, {"fields": {"m": "x"}}, None):
            res = client.post("/api/fields", json=bad)
            assert res.status_code == 400
            assert "error" in res.get_json()

    def test_他の設定を壊さない(self, client):
        from core.settings import load_settings
        before = load_settings().get("sleep_min")
        client.post("/api/fields", json={"fields": {"jpxquote": {"JPX株価_日足": ["高値"]}}})
        assert load_settings().get("sleep_min") == before


class TestResumeApi:
    def test_記録が無ければ空(self, client):
        assert client.get("/api/resume").get_json()["items"] == []

    def test_記録が一覧に出る(self, client):
        chunk.save("jpxquote", "fp", ["1301", "1332"], ["out.xlsx"], 500)
        items = client.get("/api/resume").get_json()["items"]
        assert len(items) == 1
        assert items[0]["mode"] == "jpxquote"
        assert items[0]["done"] == 2 and items[0]["parts"] == 1 and items[0]["rows"] == 500
        assert items[0]["label"]          # モードの表示名が付く

    def test_消せる(self, client):
        chunk.save("jpxquote", "fp", ["1301"])
        assert client.post("/api/resume/clear/jpxquote").status_code == 200
        assert client.get("/api/resume").get_json()["items"] == []

    def test_変なモード名は弾く(self, client):
        for bad in ("../../etc/passwd", "a/b", "あ", "x" * 50):
            res = client.post(f"/api/resume/clear/{bad}")
            assert res.status_code in (400, 404), bad

    def test_無い記録を消しても200(self, client):
        assert client.post("/api/resume/clear/jpxdetail").status_code == 200


class TestIsolation:
    """テストが利用者の settings.json を書き換えないこと（一度やってしまったので固定する）。"""

    def test_設定の保存先が本物ではない(self):
        from core import settings as settings_mod
        assert not settings_mod.CFG_PATH.endswith("extractor-droid-no1/settings.json")

    def test_保存しても本物のファイルは増えない(self, client, tmp_path):
        import json
        import os
        from core import settings as settings_mod
        client.post("/api/fields", json={"fields": {"jpxquote": {"JPX株価_日足": ["高値"]}}})
        assert os.path.dirname(settings_mod.CFG_PATH) == str(tmp_path)
        with open(settings_mod.CFG_PATH, encoding="utf-8") as f:
            assert json.load(f)["fields"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
