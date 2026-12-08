# -*- coding: utf-8 -*-
"""大量抽出の分割保存と「続きから」（core/chunk.py）。"""

import json

import pytest

from core import chunk


class FakeJob:
    def __init__(self):
        self.logs = []

    def log(self, level, msg):
        self.logs.append((level, msg))

    def text(self):
        return "\n".join(m for _, m in self.logs)


@pytest.fixture()
def place(tmp_path, monkeypatch):
    """resume の置き場と出力先を作業用に差し替える。"""
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"))
    saved = []

    def fake_export(mode, sheets, fmt="xlsx"):
        p = tmp_path / f"{mode}.{fmt}"
        p.write_text("x", encoding="utf-8")
        saved.append((mode, {k: len(v) for k, v in sheets.items()}, fmt))
        return str(p)

    import core.exporter as exporter
    monkeypatch.setattr(exporter, "export", fake_export)
    return saved


class TestSettings:
    def test_既定の行数(self):
        assert chunk.chunk_rows({}) == chunk.DEFAULT_CHUNK_ROWS
        assert chunk.chunk_rows({"chunk_rows": None}) == chunk.DEFAULT_CHUNK_ROWS

    def test_0で無効(self):
        assert chunk.chunk_rows({"chunk_rows": 0}) == 0
        assert chunk.chunk_rows({"chunk_rows": -10}) == 0

    def test_指定できる(self):
        assert chunk.chunk_rows({"chunk_rows": 500}) == 500
        assert chunk.chunk_rows({"chunk_rows": "500"}) == 500

    def test_読めない値は既定(self):
        assert chunk.chunk_rows({"chunk_rows": "たくさん"}) == chunk.DEFAULT_CHUNK_ROWS

    def test_続きからは既定で有効(self):
        assert chunk.resume_enabled({}) is True
        for v in (False, "false", "0", "off"):
            assert chunk.resume_enabled({"resume_enabled": v}) is False


class TestFingerprint:
    def test_同じ条件なら同じ(self):
        a = chunk.fingerprint("m", ["1", "2"], {"range": "all"})
        b = chunk.fingerprint("m", ["1", "2"], {"range": "all"})
        assert a == b

    def test_銘柄が違えば違う(self):
        assert chunk.fingerprint("m", ["1"]) != chunk.fingerprint("m", ["1", "2"])

    def test_並びが違えば違う(self):
        assert chunk.fingerprint("m", ["1", "2"]) != chunk.fingerprint("m", ["2", "1"])

    def test_絞り込みが違えば違う(self):
        assert (chunk.fingerprint("m", ["1"], {"range": "all"})
                != chunk.fingerprint("m", ["1"], {"range": "latest"}))

    def test_モードが違えば違う(self):
        assert chunk.fingerprint("a", ["1"]) != chunk.fingerprint("b", ["1"])

    def test_辞書の並び順には影響されない(self):
        assert (chunk.fingerprint("m", ["1"], {"a": 1, "b": 2})
                == chunk.fingerprint("m", ["1"], {"b": 2, "a": 1}))


class TestResumeFile:
    def test_書いて読める(self, place):
        chunk.save("m", "fp1", ["1", "2"], ["out.xlsx"], 120)
        st = chunk.load("m", "fp1")
        assert st["done"] == ["1", "2"] and st["rows"] == 120

    def test_指紋が違えば使わない(self, place):
        chunk.save("m", "fp1", ["1"])
        assert chunk.load("m", "fp2") is None

    def test_無ければNone(self, place):
        assert chunk.load("m", "fp1") is None

    def test_壊れていてもNone(self, place):
        import os
        os.makedirs(chunk.RESUME_DIR, exist_ok=True)
        with open(chunk._path("m"), "w", encoding="utf-8") as f:
            f.write("{壊れている")
        assert chunk.load("m") is None

    def test_形が違えばNone(self, place):
        import os
        os.makedirs(chunk.RESUME_DIR, exist_ok=True)
        with open(chunk._path("m"), "w", encoding="utf-8") as f:
            json.dump({"done": "リストじゃない"}, f)
        assert chunk.load("m") is None

    def test_消せる(self, place):
        chunk.save("m", "fp1", ["1"])
        chunk.clear("m")
        assert chunk.load("m", "fp1") is None

    def test_無い物を消しても落ちない(self, place):
        chunk.clear("そんなモードは無い")

    def test_残りを出す(self):
        assert chunk.remaining(["1", "2", "3"], ["2"]) == ["1", "3"]
        assert chunk.remaining(["1", "2"], []) == ["1", "2"]
        assert chunk.remaining(["1"], ["1"]) == []

    def test_残りは元の並びを保つ(self):
        assert chunk.remaining(["3", "1", "2"], ["1"]) == ["3", "2"]


class TestSplitterResume:
    def test_記録が無ければ全部取る(self, place):
        sp = chunk.Splitter("m", FakeJob(), {}, ["1", "2"])
        assert sp.start(["1", "2"]) == ["1", "2"]
        assert sp.skipped == 0

    def test_続きから始まる(self, place):
        job = FakeJob()
        tickers = ["1", "2", "3"]
        fp = chunk.fingerprint("m", tickers, None)
        chunk.save("m", fp, ["1", "2"], [], 50)
        sp = chunk.Splitter("m", job, {}, tickers)
        assert sp.start(tickers) == ["3"]
        assert sp.skipped == 2
        assert sp.flushed_rows == 50
        assert "前回の続きから" in job.text()

    def test_条件が変わったら最初から(self, place):
        chunk.save("m", "べつの指紋", ["1", "2"])
        sp = chunk.Splitter("m", FakeJob(), {}, ["1", "2", "3"])
        assert sp.start(["1", "2", "3"]) == ["1", "2", "3"]
        assert sp.skipped == 0

    def test_続きからを切ると記録を消す(self, place):
        tickers = ["1", "2"]
        fp = chunk.fingerprint("m", tickers, None)
        chunk.save("m", fp, ["1"])
        sp = chunk.Splitter("m", FakeJob(), {"resume_enabled": False}, tickers)
        assert sp.start(tickers) == tickers
        assert chunk.load("m") is None

    def test_完了で記録が消える(self, place):
        sp = chunk.Splitter("m", FakeJob(), {}, ["1"])
        sp.start(["1"])
        sp.done("1", {"表": []})
        sp.finish(complete=True)
        assert chunk.load("m") is None

    def test_途中終了で記録が残る(self, place):
        job = FakeJob()
        sp = chunk.Splitter("m", job, {}, ["1", "2"])
        sp.start(["1", "2"])
        sp.done("1", {"表": []})
        sp.finish(complete=False)
        st = chunk.load("m", sp.fp)
        assert st["done"] == ["1"]
        assert "続きから取ります" in job.text()


class TestSplitterFlush:
    def test_上限で書き出してメモリが空になる(self, place):
        job = FakeJob()
        rows = []
        sp = chunk.Splitter("m", job, {"chunk_rows": 3}, ["1", "2", "3"], label="テスト")
        sp.add({"表": rows})
        for code in ("1", "2", "3"):
            rows.append({"a": 1})
            flushed = sp.done(code)
        assert flushed is True
        assert rows == []                       # 呼び出し側のリストが空になる
        assert len(sp.parts) == 1
        assert sp.flushed_rows == 3
        assert place[0][1] == {"表": 3}
        assert "ここまでの 3行を保存しました" in job.text()
        assert "続きを取ります" in job.text()

    def test_上限に届かなければ書き出さない(self, place):
        rows = [{"a": 1}]
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 10}, ["1"])
        sp.add({"表": rows})
        assert sp.done("1") is False
        assert rows == [{"a": 1}] and place == []

    def test_0なら分割しない(self, place):
        rows = [{"a": i} for i in range(100)]
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 0}, ["1"])
        sp.add({"表": rows})
        assert sp.done("1") is False
        assert place == []

    def test_2本目以降は番号が増える(self, place):
        rows = []
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 2}, list("1234"))
        sp.add({"表": rows})
        for code in "1234":
            rows.append({"a": 1})
            sp.done(code)
        assert len(sp.parts) == 2
        assert place[0][0].endswith("分割01") and place[1][0].endswith("分割02")
        assert sp.flushed_rows == 4

    def test_空なら書き出さない(self, place):
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 1}, ["1"])
        sp.add({"表": []})
        assert sp.flush() is False and place == []

    def test_複数の表をまとめて書き出す(self, place):
        a, b = [{"x": 1}], [{"y": 1}, {"y": 2}]
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 3}, ["1"])
        sp.add({"表A": a, "表B": b})
        assert sp.flush(reason="上限") is True
        assert place[0][1] == {"表A": 1, "表B": 2}
        assert a == [] and b == []

    def test_出力形式の設定に従う(self, place):
        rows = [{"a": 1}]
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 1, "export_format": "csv"}, ["1"])
        sp.add({"表": rows})
        sp.flush()
        assert place[0][2] == "csv"

    def test_保存に失敗してもデータを捨てない(self, place, monkeypatch):
        import core.exporter as exporter
        monkeypatch.setattr(exporter, "export",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("書けない")))
        job = FakeJob()
        rows = [{"a": 1}]
        sp = chunk.Splitter("m", job, {"chunk_rows": 1}, ["1"])
        sp.add({"表": rows})
        assert sp.flush() is False
        assert rows == [{"a": 1}]               # 消していない
        assert "分割保存に失敗" in job.text()

    def test_失敗した銘柄は済みにならない(self, place):
        # 抽出側が ok=False のとき done() を呼ばない、という約束の確認
        sp = chunk.Splitter("m", FakeJob(), {}, ["1", "2"])
        sp.start(["1", "2"])
        sp.done("1", {"表": []})
        sp.finish(complete=False)
        assert chunk.load("m", sp.fp)["done"] == ["1"]

    def test_分割したらログに本数を出す(self, place):
        rows = []
        sp = chunk.Splitter("m", FakeJob(), {"chunk_rows": 1}, ["1"], label="テスト")
        sp.add({"表": rows})
        rows.append({"a": 1})
        sp.done("1")
        assert "1本に分けて保存" in sp.note()

    def test_分割していなければnoteは空(self, place):
        sp = chunk.Splitter("m", FakeJob(), {}, ["1"])
        assert sp.note() == ""

    def test_jobが無くても落ちない(self, place):
        sp = chunk.Splitter("m", None, {"chunk_rows": 1}, ["1"])
        sp.add({"表": [{"a": 1}]})
        assert sp.flush() is True


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
