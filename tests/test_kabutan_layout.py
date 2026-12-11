"""株探の表で列がずれないこと（2026-12-12 利用者のPCでの実行結果から）。

実物：コードは td、**銘柄名は th（行見出し）**、市場から先は td。
td だけ拾っていたので銘柄名が抜け、市場（東Ｐ等）が「銘柄名」の列に入り、
残りが1つずつずれて「列09」「列10」が出ていた。
"""
from core import bulk
from core.twolevel import tidy_name, tidy_payload, TIDY_SUFFIX
import pandas as pd


def _pts_page(rows, name_tag="th"):
    head = ("<tr><th rowspan='2'>コード</th><th rowspan='2'>銘柄名</th><th rowspan='2'>市場</th>"
            "<th colspan='2' rowspan='2'>チャート</th><th rowspan='2'>株価</th>"
            "<th colspan='3'>通常取引11日終値比</th><th rowspan='2'>出来高</th>"
            "<th rowspan='2'>ＰＥＲ</th><th rowspan='2'>ＰＢＲ</th><th rowspan='2'>利回り</th></tr>"
            "<tr><th>PTS株価</th><th>前日比</th></tr>")
    body = "".join(
        f"<tr><td class='tac'><a href='/stock/?code={c}'>{c}</a></td>"
        f"<{name_tag} scope='row'>{n}</{name_tag}><td>{m}</td>"
        f"<td class='gaiyou_icon'><a href='#'><img src='x.png'></a></td><td class='chart_icon'></td>"
        + "".join(f"<td>{v}</td>" for v in vals) + "</tr>"
        for c, n, m, vals in rows)
    return f"<html><body><table class='stock_table'>{head}{body}</table></body></html>"


ROWS = [
    ("8918", "ランド", "東Ｓ", ["9", "8.2", "-0.8", "-8.89%", "59,772,200", "9.3", "1.29", "－"]),
    ("9432", "ＮＴＴ", "東Ｐ", ["175.7", "175.7", "0", "0.00%", "289,200", "14.3", "1.43", "3.07"]),
    ("285A", "キオクシアＨＤ", "東Ｐ", ["8750", "9140", "+390", "+4.46%", "521,700", "－", "4.99", "－"]),
]


class TestPts:
    def test_銘柄名がthでも列がずれない(self):
        rows = bulk._kabutan_parse_page(_pts_page(ROWS), bulk._PTS_PRICE)
        assert len(rows) == 3
        r = rows[0]
        assert list(r) == bulk._PTS_PRICE
        assert r["証券コード"] == "8918"
        assert r["銘柄名"] == "ランド"
        assert r["市場"] == "東Ｓ"
        assert r["通常取引終値"] == 9 and r["PTS株価"] == 8.2
        assert r["前日比"] == -0.8 and r["前日比(%)"] == -8.89
        assert r["出来高"] == 59772200
        assert r["PER"] == 9.3 and r["PBR"] == 1.29 and r["利回り"] == "－"
        assert rows[2]["証券コード"] == "285A" and rows[2]["銘柄名"] == "キオクシアＨＤ"

    def test_銘柄名がtdの古い形も読める(self):
        rows = bulk._kabutan_parse_page(_pts_page(ROWS, "td"), bulk._PTS_PRICE)
        assert rows[1]["銘柄名"] == "ＮＴＴ" and rows[1]["市場"] == "東Ｐ"
        assert rows[1]["利回り"] == 3.07

    def test_銘柄名の列に市場が入らない(self):
        for schema in (bulk._PTS_PRICE, None):
            rows = bulk._kabutan_parse_page(_pts_page(ROWS), schema)
            assert not any(bulk._KABUTAN_MARKET.match(str(r["銘柄名"])) for r in rows)
            assert not any(k.startswith("列") for r in rows for k in r)

    def test_銘柄名が無い行は空にして揃える(self):
        html = _pts_page(ROWS).replace("<th scope='row'>ランド</th>", "")
        stats = {}
        rows = bulk._kabutan_parse_page(html, bulk._PTS_PRICE, stats)
        assert rows[0]["銘柄名"] == "" and rows[0]["市場"] == "東Ｓ" and rows[0]["出来高"] == 59772200
        assert stats["銘柄名なし"] == 1
        assert rows[1]["銘柄名"] == "ＮＴＴ"


class TestDynamic:
    def _page(self, head, rows):
        body = "".join(
            f"<tr><td>{c}</td><th>{n}</th>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>"
            for c, n, vals in rows)
        return f"<table><tr>{head}</tr>{body}</table>"

    def test_前日比のcolspanを数える(self):
        head = ("<th>コード</th><th>銘柄名</th><th>市場</th><th colspan='2'>チャート</th>"
                "<th>株価</th><th colspan='2'>前日比</th><th>売買代金</th><th>ＰＥＲ</th>")
        html = self._page(head, [("7203", "トヨタ自動車", ["東Ｐ", "", "", "3,365", "+30", "+0.89%", "51,480", "11.2"])])
        r = bulk._kabutan_parse_page(html)[0]
        assert r["銘柄名"] == "トヨタ自動車" and r["市場"] == "東Ｐ"
        assert r["株価"] == 3365 and r["前日比"] == 30 and r["前日比(%)"] == 0.89
        assert r["売買代金"] == 51480 and r["ＰＥＲ"] == 11.2

    def test_市場の見出しが無くても市場の列にする(self):
        head = "<th>コード</th><th>銘柄名</th><th>株価</th><th>出来高</th>"
        html = self._page(head, [("6758", "ソニーＧ", ["東Ｐ", "4,091", "8,200"])])
        r = bulk._kabutan_parse_page(html)[0]
        assert r["市場"] == "東Ｐ" and r["株価"] == 4091 and r["出来高"] == 8200

    def test_コードの前の順位は落とす(self):
        html = ("<table><tr><th>順位</th><th>コード</th><th>銘柄名</th><th>市場</th><th>株価</th></tr>"
                "<tr><td>1</td><td>6758</td><th>ソニーＧ</th><td>東Ｐ</td><td>4,091</td></tr></table>")
        r = bulk._kabutan_parse_page(html)[0]
        assert r["証券コード"] == "6758" and r["銘柄名"] == "ソニーＧ" and r["株価"] == 4091


class TestTidyName:
    def test_長い名前でも末尾の整形は残す(self):
        for s in ("注意報_本日のゴールデンクロス銘柄（5日と25日移動平均線）",
                  "注意報_株価にインパクトがある開示情報（15時30分以降）"):
            t = tidy_name(s)
            assert len(t) <= 31 and t.endswith(TIDY_SUFFIX)

    def test_重なったら番号を挟む(self):
        used = {"ODX信用残高_整形"}
        assert tidy_name("ODX信用残高", used) == "ODX信用残高_2_整形"

    def test_長い名前の整形版を二重に足さない(self):
        name = "注意報_本日のゴールデンクロス銘柄（5日と25日移動平均線）"
        df = pd.DataFrame({"証券コード": ["7203"], "ＰＥＲ": [1], "PBR": [2]})
        payload = {name: df}
        tidy_payload(None, payload)
        n = len(payload)
        assert n == 2 and tidy_name(name) in payload
        tidy_payload(None, payload)
        assert len(payload) == n
