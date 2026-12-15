"""表の選び方（core/bulk.py _usable_tables）。1行だけの日に表が落ちていた件（2026-12-15）。"""
import pandas as pd

from core import bulk


def _t(rows, cols):
    return pd.DataFrame(rows, columns=cols)


def test_2行以上の表があればそれだけを使う():
    many = _t([["a", 1], ["b", 2]], ["銘柄名", "コード"])
    one = _t([["c", 3]], ["銘柄名", "コード"])
    assert bulk._usable_tables([one, many]) == [many]


def test_1行だけの日は見出しのある1行の表を使う():
    one = _t([["（株）セレコーポレーション", "5078", "1:2"]], ["銘柄名", "コード", "分割比率"])
    layout = _t([["配当込み株価指数の期間投資収益率", None]], [0, 1])
    got = bulk._usable_tables([layout, one])
    assert len(got) == 1 and got[0] is one


def test_見出しの無い表と1列の表は使わない():
    assert bulk._usable_tables([_t([["x", "y"]], [0, 1]), _t([["x"], ["y"]], ["a"])]) == []


def test_お知らせの検索索引を1件1行にする():
    obj = {"business": {"kind": {"マーケットニュース": {"2026/12/14": 4, "2026/12/11": 10}}},
           "corporate": {"ir_category": {"適時開示": {"2026/11/27": 1}}}}
    df = bulk._news_index_rows(obj)
    assert list(df.columns) == ["区分", "分類", "名前", "日付", "件数"]
    assert df.values.tolist() == [["business", "kind", "マーケットニュース", "2026-12-14", 4],
                                  ["business", "kind", "マーケットニュース", "2026-12-11", 10],
                                  ["corporate", "ir_category", "適時開示", "2026-11-27", 1]]


def test_形の違うお知らせ索引は作らない():
    assert bulk._news_index_rows([{"a": 1}]) is None
    assert bulk._news_index_rows({"x": [1, 2]}) is None


class _J:
    def __init__(self):
        self.logs = []

    def log(self, lv, m):
        self.logs.append(m)


def test_1列だけのメニューの並びは表にしない():
    menu = _t([["月間", ""], ["年間", ""], ["年度", ""]], [0, 1])
    data = _t([["a", "1"], ["b", "2"]], ["銘柄", "値"])
    payload = {}
    bulk._store_html_tables(_J(), payload, "大阪_取引高・建玉", [menu, data])
    assert "大阪_取引高・建玉_1" not in payload
    assert list(payload) == ["大阪_取引高・建玉_2"]        # 番号は変わらない


def test_見出しのある1列の一覧は今までどおり出す():
    dates = _t([["2026/12/14", ""], ["2026/12/11", ""]], ["日付", "空"])
    payload = {}
    bulk._store_html_tables(_J(), payload, "大阪_取引参加者別取引高", [dates])
    assert list(payload) == ["大阪_取引参加者別取引高"]


def test_名証月報の年月の行を読む(monkeypatch):
    from core import pdfparse as P

    class _Page:
        def extract_text(self):
            return ("参考統計\n上 場 会 社 発 行 済 株 式 数 増 減 状 況\n"
                    "【名古屋周辺銘柄 Nagoya Local Issues】\n"
                    "2023 20 2,349 - - 2 850 17 507 - - - - 1 992 10 3,378,109 63 ▲ 37,188 93 3,343,270\n"
                    "2025 10 2 632 - - 1 630 1 2 - - - - - - 4 332,354 5 ▲ 3,642 11 329,344\n"
                    "11 - - - - - - - - - - - - - - - - 4 ▲ 9,127 4 ▲ 9,127\n")

    class _Pdf:
        pages = [_Page()]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    import pdfplumber
    monkeypatch.setattr(pdfplumber, "open", lambda *a, **k: _Pdf())
    df = P.parse_nse_rows(b"%PDF", "参考統計_発行済株式数増減")
    assert df[["区分", "年", "月"]].values.tolist() == [["名古屋周辺銘柄", "2023", ""],
                                                     ["名古屋周辺銘柄", "2025", "10"],
                                                     ["名古屋周辺銘柄", "2025", "11"]]
    assert df.iloc[0]["その他_千株"] == "-37,188"
    assert df.iloc[2]["合計_千株"] == "-9,127"
