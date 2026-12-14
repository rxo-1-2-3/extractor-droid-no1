# -*- coding: utf-8 -*-
"""抽出する項目の選択（core/fields.py）。"""

import pandas as pd
import pytest

from core import fields


class TestPick:
    COLS = ["証券コード", "日付", "始値", "高値", "安値", "終値", "売買高"]

    def test_未設定なら全部そのまま(self):
        assert fields.pick({}, "jpxquote", "日足", self.COLS) == self.COLS

    def test_設定が無いモードは全部そのまま(self):
        opts = {"fields": {"ほかのモード": {"日足": ["高値"]}}}
        assert fields.pick(opts, "jpxquote", "日足", self.COLS) == self.COLS

    def test_選んだ項目だけになる(self):
        opts = {"fields": {"jpxquote": {"日足": ["高値", "安値"]}}}
        got = fields.pick(opts, "jpxquote", "日足", self.COLS)
        assert got == ["証券コード", "日付", "高値", "安値"]

    def test_キー列は選ばなくても残る(self):
        opts = {"fields": {"jpxquote": {"日足": ["終値"]}}}
        got = fields.pick(opts, "jpxquote", "日足", self.COLS)
        assert got[:2] == ["証券コード", "日付"]
        assert "終値" in got

    def test_選んだ順に並ぶ(self):
        opts = {"fields": {"jpxquote": {"日足": ["売買高", "高値"]}}}
        got = fields.pick(opts, "jpxquote", "日足", self.COLS)
        assert got == ["証券コード", "日付", "売買高", "高値"]

    def test_無い列を指定しても落ちない(self):
        opts = {"fields": {"jpxquote": {"日足": ["高値", "そんな列はない"]}}}
        assert fields.pick(opts, "jpxquote", "日足", self.COLS) == ["証券コード", "日付", "高値"]

    def test_キー列以外を全部外した指定は無効(self):
        # 空の表を作らない。全部外す指定は「設定なし」と同じ扱い。
        opts = {"fields": {"jpxquote": {"日足": ["そんな列はない"]}}}
        assert fields.pick(opts, "jpxquote", "日足", self.COLS) == self.COLS

    def test_空リストは全部そのまま(self):
        opts = {"fields": {"jpxquote": {"日足": []}}}
        assert fields.pick(opts, "jpxquote", "日足", self.COLS) == self.COLS

    def test_設定が辞書でなくても落ちない(self):
        for bad in (None, "x", 5, [1, 2]):
            assert fields.pick({"fields": bad}, "jpxquote", "日足", self.COLS) == self.COLS

    def test_外した列が分かる(self):
        opts = {"fields": {"jpxquote": {"日足": ["高値"]}}}
        assert fields.dropped(opts, "jpxquote", "日足", self.COLS) == [
            "始値", "安値", "終値", "売買高"]

    def test_未設定なら外す列は無い(self):
        assert fields.dropped({}, "jpxquote", "日足", self.COLS) == []


class TestApplyFrames:
    def test_表の列が絞られる(self):
        df = pd.DataFrame([{"証券コード": "1301", "高値": 1, "安値": 2, "終値": 3}])
        opts = {"fields": {"m": {"表": ["高値"]}}}
        out = fields.apply_frames(opts, "m", {"表": df})
        assert list(out["表"].columns) == ["証券コード", "高値"]
        assert len(out["表"]) == 1

    def test_未設定なら同じ物が返る(self):
        df = pd.DataFrame([{"a": 1}])
        out = fields.apply_frames({}, "m", {"表": df})
        assert out["表"] is df

    def test_空の辞書でも落ちない(self):
        assert fields.apply_frames({}, "m", {}) == {}
        assert fields.apply_frames({}, "m", None) == {}


class TestCollectKeys:
    def test_キーと値の例を拾う(self):
        seen = {}
        fields.collect_keys(seen, {"DPP": "1234", "DHP": "1250"}, mapped_keys=["DPP"])
        assert seen["DPP"]["表に出している"] == "はい"
        assert seen["DHP"]["表に出している"] == "いいえ"
        assert seen["DHP"]["値の例"] == "1250"

    def test_件数が増える(self):
        seen = {}
        for _ in range(3):
            fields.collect_keys(seen, {"DPP": "1"})
        assert seen["DPP"]["件数"] == 3

    def test_入れ子は拾わない(self):
        seen = {}
        fields.collect_keys(seen, {"A_HISTDAYL": {"x": 1}, "LIST": [1], "DPP": "1"})
        assert set(seen) == {"DPP"}

    def test_辞書でなければ何もしない(self):
        assert fields.collect_keys({}, "文字列") == {}

    def test_空の値では例を埋めない(self):
        seen = {}
        fields.collect_keys(seen, {"DHP": ""})
        fields.collect_keys(seen, {"DHP": "99"})
        assert seen["DHP"]["値の例"] == "99"

    def test_表にする(self):
        seen = {}
        fields.collect_keys(seen, {"DPP": "1", "DHP": "2"}, mapped_keys=["DPP"])
        df = fields.keys_frame(seen)
        # 未マップ（いいえ）が上に来る
        assert df.iloc[0]["キー"] == "DHP"
        assert list(df.columns) == ["キー", "表に出している", "件数", "値の例"]

    def test_空なら表を作らない(self):
        assert fields.keys_frame({}) is None


class TestCatalog:
    def test_jpxquoteの選べる項目に高値安値がある(self):
        cat = fields.catalog()
        assert "高値" in cat["jpxquote"]["JPX株価_現在値"]
        assert "安値" in cat["jpxquote"]["JPX株価_日足"]
        assert cat["jpxquote"]["JPX株価_日足"][0] == "証券コード"

    def test_jquoteの選べる項目(self):
        cat = fields.catalog()
        assert "現在値" in cat["jquote"]["JPXクオート"]

    def test_jquoteの表の名前は出力のシート名と同じ(self, tmp_path, monkeypatch):
        # 画面に出す表の名前と、core/jquote.py が出すシート名がずれると、選んだ項目が効かない
        monkeypatch.setattr(fields, "SEEN_PATH", str(tmp_path / "c.json"))
        from core.utils import safe_sheet_name
        assert list(fields.catalog()["jquote"]) == [safe_sheet_name("JPXクオート")]


class TestJquoteSelection:
    """JPXクオート一括（jquote）の項目選択が出力に効くこと。"""

    def _frame(self):
        from core.jquote import JQUOTE_COLS
        return {"JPXクオート": pd.DataFrame([[None] * len(JQUOTE_COLS)], columns=list(JQUOTE_COLS))}

    def test_今の名前で選んだ項目が効く(self):
        # キー列（証券コード・銘柄名・日付）は選ばなくても先頭に残る
        opts = {"fields": {"jquote": {"JPXクオート": ["現在値"]}}}
        out = fields.apply_frames(opts, "jquote", self._frame())
        assert list(out["JPXクオート"].columns) == ["証券コード", "銘柄名", "日付", "現在値"]

    def test_以前の名前で保存した選択も効く(self):
        opts = {"fields": {"jquote": {"JPXクオート一括": ["現在値"]}}}
        out = fields.apply_frames(opts, "jquote", self._frame())
        assert list(out["JPXクオート"].columns) == ["証券コード", "銘柄名", "日付", "現在値"]

    def test_両方あれば今の名前を使う(self):
        opts = {"fields": {"jquote": {"JPXクオート": ["現在値"], "JPXクオート一括": ["前日比"]}}}
        out = fields.apply_frames(opts, "jquote", self._frame())
        assert list(out["JPXクオート"].columns) == ["証券コード", "銘柄名", "日付", "現在値"]

    def test_選んでいなければ全部(self):
        from core.jquote import JQUOTE_COLS
        out = fields.apply_frames({}, "jquote", self._frame())
        assert list(out["JPXクオート"].columns) == list(JQUOTE_COLS)

    def test_覚えた列が足される(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fields, "SEEN_PATH", str(tmp_path / "c.json"))
        fields.remember("なにかのモード", {"表": pd.DataFrame([{"列A": 1, "列B": 2}])})
        cat = fields.catalog()
        assert cat["なにかのモード"]["表"] == ["列A", "列B"]

    def test_覚える処理は失敗しても落ちない(self, monkeypatch):
        monkeypatch.setattr(fields, "SEEN_PATH", "/そんな場所は無い/c.json")
        fields.remember("m", {"表": pd.DataFrame([{"a": 1}])})      # 例外が出ないこと

    def test_モードや表が空なら何もしない(self, tmp_path, monkeypatch):
        path = tmp_path / "c.json"
        monkeypatch.setattr(fields, "SEEN_PATH", str(path))
        fields.remember("", {"表": pd.DataFrame([{"a": 1}])})
        fields.remember("m", {})
        assert not path.exists()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
