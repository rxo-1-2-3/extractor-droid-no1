"""Pine版との突き合わせ道具。

2026-12-10 に 7203 の1分足2,852本（Pineの判定1,985行）で測ったところ、
**一致率は最良でも5割前後**だった。忠実な移植になっていない。
食い違いは wave 13（C波）に偏っており、Pineが 3・4・14・12 と言う場面でも
こちらは 13 を出す。候補の選び方（best の決め方）が違うと見ている。

この道具は、設定を振って最良点を探し、食い違いの型を出すためのもの。
Pineの設定が分かれば、同じ設定で測り直せる。
"""
import csv
import io

from tools import ewave_vs_pine as T

HEAD = ("time,open,high,low,close,Volume,"
        '"Wave(1-5,A-E=11-15,W-Z=21-24)","Status(1進行,2直近確定,3確定)",'
        '"Pattern(1imp,2dia,3zz,4flat,5tri,6wxy)",Direction(+1/-1),Score(0-100),'
        '"Dow(1,-1,0,±2)",HTF Dow,HTF Aligned(1/0),Fractal Pass(1/0),'
        "Extension Wave(0/1/3/5),Truncation(1/0),Fib Hit(1/0),Fib Near(1/0),"
        '"Line(1割れ,2突破)",Query Match(1/0),Match Wave,Match Score(0-100)')


def _csv(rows):
    return HEAD + "\n" + "\n".join(rows) + "\n"


class TestLoad:
    def test_足と判定を読む(self, tmp_path):
        p = tmp_path / "x.csv"
        p.write_text(_csv([
            "1796696100,3551,3558,3550,3556,19100,13,1,4,1,69,0,,0,0,0,0,0,0,0,0,,",
            "1796696160,3557,3560,3553,3560,16900,,,,,,,,,,,,,,,,,",
        ]), encoding="utf-8")
        bars, pine = T.load(str(p))
        assert len(bars) == 2
        assert bars[0]["close"] == 3556
        assert len(pine) == 1 and pine[0]["wave"] == "13"
        assert pine[0]["dow"] == "0" and pine[0]["dir"] == "1"

    def test_指標が空なら判定ゼロ(self, tmp_path):
        # 実際に 4661 と 6522 のエクスポートがこれだった。
        # label や line で描いた値はエクスポートに乗らない
        p = tmp_path / "x.csv"
        p.write_text(_csv([
            "1796696100,3551,3558,3550,3556,19100,,,,,,,,,,,,,,,,,",
            "1796696160,3557,3560,3553,3560,16900,,,,,,,,,,,,,,,,,",
        ]), encoding="utf-8")
        bars, pine = T.load(str(p))
        assert len(bars) == 2 and pine == {}

    def test_列が足りないCSVでも落ちない(self, tmp_path):
        p = tmp_path / "x.csv"
        p.write_text("time,open,high,low,close,Volume\n1796696100,1,2,0,1,10\n",
                     encoding="utf-8")
        bars, pine = T.load(str(p))
        assert len(bars) == 1 and pine == {}

    def test_空のファイル(self, tmp_path):
        p = tmp_path / "x.csv"
        p.write_text("", encoding="utf-8")
        assert T.load(str(p)) == ([], {})

    def test_値段が読めない行は飛ばす(self, tmp_path):
        p = tmp_path / "x.csv"
        p.write_text(_csv([
            "1796696100,3551,3558,3550,3556,19100,13,1,4,1,69,0,,0,0,0,0,0,0,0,0,,",
            "1796696160,-,-,-,-,0,,,,,,,,,,,,,,,,,",
        ]), encoding="utf-8")
        bars, _pine = T.load(str(p))
        assert len(bars) == 1


class TestColumns:
    def test_Pineの列の位置(self):
        # エクスポートの並びは固定。ずれると全部が食い違って見える
        head = next(csv.reader(io.StringIO(HEAD)))
        assert head[T.COL["wave"]].startswith("Wave")
        assert head[T.COL["status"]].startswith("Status")
        assert head[T.COL["pat"]].startswith("Pattern")
        assert head[T.COL["dir"]].startswith("Direction")
        assert head[T.COL["dow"]].startswith("Dow")

    def test_比べる項目は5つ(self):
        assert set(T.KEYS) == {"wave", "status", "pat", "dir", "dow"}
        assert all(k in T.LABEL for k in T.KEYS)


class TestConfig:
    def test_ATRの倍率を渡す(self):
        cfg = T.config("atr", 6.0)
        assert cfg.method == "atr" and cfg.atr_mult == 6.0

    def test_zigzagのしきい値を渡す(self):
        cfg = T.config("zigzag", pct=0.5)
        assert cfg.method == "zigzag" and cfg.threshold_pct == 0.5


class TestCompare:
    def _bars(self, n=400):
        # 上げ下げを作る。判定の中身は問わない（突き合わせの仕組みを見る）
        import math
        out = []
        for i in range(n):
            base = 3500 + 120 * math.sin(i / 25)
            out.append({"date": str(i), "open": base, "high": base + 4,
                        "low": base - 4, "close": base + 1})
        return out

    def test_点数と一致数が出る(self):
        bars = self._bars()
        pine = {i: {"wave": "3", "status": "1", "pat": "1", "dir": "1", "dow": "1"}
                for i in range(200, 400, 10)}
        n, hit, conf = T.compare(bars, pine, T.config("atr", 6.0), step=1, skip=200)
        assert n > 0
        assert all(0 <= hit[k] <= n for k in T.KEYS)
        # 食い違いの表は (Pine, こちら) の組で数える
        assert sum(conf["wave"].values()) == n

    def test_skipより前は比べない(self):
        bars = self._bars()
        pine = {i: {"wave": "3", "status": "1", "pat": "1", "dir": "1", "dow": "1"}
                for i in range(10, 400, 10)}
        n, _hit, _conf = T.compare(bars, pine, T.config("atr", 6.0), step=1, skip=350)
        assert n <= 5, "助走ぶんを除いていない"

    def test_判定が出ない足は数えない(self):
        # 足が10本未満だと analyze が best を返さない
        bars = self._bars(8)
        pine = {i: {"wave": "3", "status": "1", "pat": "1", "dir": "1", "dow": "1"}
                for i in range(8)}
        n, _hit, _conf = T.compare(bars, pine, T.config("atr", 6.0), step=1, skip=0)
        assert n == 0


class TestMain:
    def test_指標が空なら1を返して理由を出す(self, tmp_path, capsys):
        p = tmp_path / "x.csv"
        p.write_text(_csv(["1796696100,3551,3558,3550,3556,19100,,,,,,,,,,,,,,,,,"]),
                     encoding="utf-8")
        assert T.main([str(p)]) == 1
        out = capsys.readouterr().out
        assert "指標の列が空" in out and "plot" in out

    def test_足が読めなければ1を返す(self, tmp_path, capsys):
        p = tmp_path / "x.csv"
        p.write_text("", encoding="utf-8")
        assert T.main([str(p)]) == 1
        assert "足が読めません" in capsys.readouterr().out
