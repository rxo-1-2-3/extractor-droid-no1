"""抽出先台帳の画面（/source-ledger）。

台帳CSVを読んで出すだけで、ここから通信はしない。
「予想台帳」(/ledger-dl) とは別物。
"""
import json
import sys

import pytest

sys.path.insert(0, ".")
from core import srcledger as S          # noqa: E402

HEAD = ("グループ,モード,取得内容,URL,正規のファイル名,サイト名,取得API,"
        "取得時のファイル形式,解析方法,分析方法,取得ページのURL,スクレイピング手法,"
        "行数,列数,コード列,ヘッダー項目すべて,概要,確認済み,UI側で使えるのか,"
        "抽出ロイド君で使えるページ名\n")


def write(tmp_path, *rows):
    d = tmp_path / "docs"
    d.mkdir(exist_ok=True)
    p = d / "抽出先台帳_2026-12-11.csv"
    p.write_text(HEAD + "".join(rows), encoding="utf-8-sig")
    return p


ROW_OK = ("odx,odx,ODX日報_株券,https://www.odx.co.jp/a.xlsx,a.xlsx,大阪デジタル,"
          "なし,xlsx,Excelを読む,証券コードで横結合できる,直リンク,直取り,"
          "3690,10,コード,コード / 銘柄名 / 始値,ずれは見つからなかった,はい,はい,ODX 日報\n")
ROW_NG = ("odx,odx,ODX信用残高,https://www.odx.co.jp/b.xlsx,b.xlsx,大阪デジタル,"
          "なし,xlsx,Excelを読む,コード列が無いので単独シート,直リンク,直取り,"
          "8442,16,,0 / 1 / 2,見出しが取れていない列が16個,はい,はい,ODX 日報\n")


class TestLoad:
    def test_台帳が無ければokがFalse(self, tmp_path, monkeypatch):
        monkeypatch.setattr(S, "DOCS", str(tmp_path / "からっぽ"))
        d = S.load()
        assert d["ok"] is False
        assert "audit_sources" in d["error"]      # 作り方を案内する

    def test_読める(self, tmp_path, monkeypatch):
        write(tmp_path, ROW_OK, ROW_NG)
        monkeypatch.setattr(S, "DOCS", str(tmp_path / "docs"))
        d = S.load()
        assert d["ok"] and d["date"] == "2026-12-11"
        assert len(d["rows"]) == 2

    def test_集計する(self, tmp_path, monkeypatch):
        write(tmp_path, ROW_OK, ROW_NG)
        monkeypatch.setattr(S, "DOCS", str(tmp_path / "docs"))
        s = S.load()["summary"]
        assert s["シート"] == 2
        assert s["行合計"] == 3690 + 8442
        assert s["取得できた"] == 2

    def test_いちばん新しい台帳を使う(self, tmp_path, monkeypatch):
        d = tmp_path / "docs"
        d.mkdir()
        (d / "抽出先台帳_2026-12-10.csv").write_text(HEAD + ROW_OK, encoding="utf-8-sig")
        (d / "抽出先台帳_2026-12-11.csv").write_text(HEAD + ROW_NG, encoding="utf-8-sig")
        monkeypatch.setattr(S, "DOCS", str(d))
        assert S.load()["date"] == "2026-12-11"

    def test_日付の無いファイルは拾わない(self, tmp_path, monkeypatch):
        d = tmp_path / "docs"
        d.mkdir()
        (d / "抽出先台帳_メモ.csv").write_text(HEAD + ROW_OK, encoding="utf-8-sig")
        monkeypatch.setattr(S, "DOCS", str(d))
        assert S.load()["ok"] is False

    def test_長いセルは切る(self, tmp_path, monkeypatch):
        long = "あ" * 2000
        row = ROW_OK.replace("コード / 銘柄名 / 始値", long)
        write(tmp_path, row)
        monkeypatch.setattr(S, "DOCS", str(tmp_path / "docs"))
        v = S.load()["rows"][0]["ヘッダー項目すべて"]
        assert len(v) < 800 and "CSVで落とすと全文" in v

    def test_落とすときは切らない(self, tmp_path, monkeypatch):
        long = "あ" * 2000
        write(tmp_path, ROW_OK.replace("コード / 銘柄名 / 始値", long))
        monkeypatch.setattr(S, "DOCS", str(tmp_path / "docs"))
        assert S.load(clip=False)["rows"][0]["ヘッダー項目すべて"] == long


class TestHeaderState:
    @pytest.mark.parametrize("cols,note,want", [
        ("コード / 銘柄名", "", "きれい"),
        ("0 / 1 / 2", "", "丸ごと番号"),
        ("コード / Unnamed: 3", "", "一部が番号・nan"),
        ("市場 / nan / コード", "", "一部が番号・nan"),
        ("Market / Date", "先頭の覚え書き行を見出しに採っている", "覚え書き行を見出しに採っている"),
        ("始値（円） / 売買高(株)", "列名で全角括弧（）と半角括弧()が混在", "全角半角の混在"),
        ("前日比 / 前日比", "同名の列: 前日比", "同名の列"),
        ("", "", "列が無い"),
    ])
    def test_状態を決める(self, cols, note, want):
        assert S._header_state({"ヘッダー項目すべて": cols, "概要": note}) == want

    def test_改行は改行として数える(self):
        assert S._header_state({"ヘッダー項目すべて": "日付\nDate / 銘柄",
                                "概要": ""}) == "列名に改行"


class TestEmbed:
    def test_日本語をそのまま出す(self):
        """\\uXXXX に直すと4倍に膨らむ（282KB→1.3MB）。"""
        got = S.embed({"取得内容": "ODX日報"})
        assert "ODX日報" in got and "\\u" not in got.replace("\\u003c", "")

    def test_スクリプトを早閉じさせない(self):
        got = S.embed({"x": "</script><b>"})
        assert "</script>" not in got and "\\u003c" in got

    def test_行区切り文字を逃がす(self):
        assert "\\u2028" in S.embed({"x": "a b"})


class TestCsv:
    def test_見出しと行が出る(self):
        out = S.to_csv([{"a": "1", "b": "2"}], ["a", "b"])
        assert out.splitlines()[0] == "a,b"
        assert out.splitlines()[1] == "1,2"

    def test_知らない列は捨てる(self):
        out = S.to_csv([{"a": "1", "z": "9"}], ["a"])
        assert "9" not in out


class TestPage:
    @pytest.fixture
    def client(self):
        import app as A
        A.app.config["TESTING"] = True
        return A.app.test_client()

    def test_画面が開く(self, client):
        r = client.get("/source-ledger")
        assert r.status_code == 200
        h = r.data.decode("utf-8")
        assert "抽出先台帳" in h and 'id="lgTable"' in h

    def test_サブタブに出る(self, client):
        """「データの状態」の並びから行ける。"""
        for url in ("/operations", "/errors", "/health"):
            assert "/source-ledger" in client.get(url).data.decode("utf-8"), url

    def test_APIがJSONを返す(self, client):
        j = json.loads(client.get("/api/source-ledger").data)
        assert j["ok"] and j["rows"] and j["summary"]["シート"] > 0

    def test_CSVで落とせる(self, client):
        r = client.get("/api/source-ledger.csv")
        assert r.status_code == 200
        assert r.data.decode("utf-8").startswith("﻿")   # Excel向けBOM
        # ファイル名はRFC5987でパーセント符号化される（日本語のまま置くと壊れる）
        from urllib.parse import unquote
        assert "抽出先台帳" in unquote(r.headers["Content-Disposition"])

    def test_15項目が詳細に出る(self, client):
        """依頼された15項目が、行を開いたときに全部出る。"""
        h = client.get("/source-ledger").data.decode("utf-8")
        need = ("URL 正規のファイル名 サイト名 取得内容 ヘッダー項目すべて 取得API "
                "取得時のファイル形式 解析方法 分析方法 取得ページのURL "
                "スクレイピング手法 概要 確認済み UI側で使えるのか "
                "抽出ロイド君で使えるページ名").split()
        i = h.index("const DETAIL =")
        seg = h[i:i + 1200]
        for c in need:
            assert c in seg, c

    def test_予想台帳とは別の行き先(self, client):
        """/ledger-dl（予想台帳）を壊していない。"""
        assert client.get("/ledger-dl").status_code == 200
