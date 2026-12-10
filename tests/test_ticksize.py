"""呼値の単位と、ストップ値段の丸め。

東証の公式表（https://www.jpx.co.jp/equities/trading/domestic/07.html）と、
実際に出た告示で検算する。ここが間違うとストップ値段そのものがずれる。
"""
import pytest

from core import limitexpand as L
from core import ticksize as T


class TestTable:
    """公式表どおりか。"""

    # (値段, TOPIX500, 1口ETF等, その他)
    CASES = [
        (500, 0.1, 1, 1),
        (1_000, 0.1, 1, 1),
        (1_001, 0.5, 1, 1),
        (3_000, 0.5, 1, 1),
        (3_001, 1, 1, 5),
        (5_000, 1, 1, 5),
        (5_001, 1, 1, 10),
        (10_000, 1, 1, 10),
        (10_001, 5, 5, 10),
        (30_000, 5, 5, 10),
        (30_001, 10, 10, 50),
        (50_000, 10, 10, 50),
        (50_001, 10, 10, 100),
        (100_000, 10, 10, 100),
        (100_001, 50, 50, 100),
        (300_000, 50, 50, 100),
    ]

    @pytest.mark.parametrize("price,t500,etf1,other", CASES)
    def test_値段の水準ごとの刻み(self, price, t500, etf1, other):
        assert T.tick(price, T.KIND_TOPIX500) == t500, price
        assert T.tick(price, T.KIND_ETF1) == etf1, price
        assert T.tick(price, T.KIND_OTHER) == other, price

    def test_区分を省くとその他になる(self):
        assert T.tick(4_027) == T.tick(4_027, T.KIND_OTHER) == 5

    def test_表の上限を超えても刻みが出る(self):
        assert T.tick(99_000_000, T.KIND_OTHER) == 100_000
        assert T.tick(99_000_000, T.KIND_TOPIX500) == 10_000

    def test_読めない値段や0以下はNone(self):
        for bad in (None, "たかい", 0, -5):
            assert T.tick(bad) is None

    def test_境界は以下(self):
        # 「3,000円以下」なので3,000はその帯、3,001は次の帯
        assert T.tick(3_000, T.KIND_OTHER) == 1
        assert T.tick(3_001, T.KIND_OTHER) == 5


class TestRounding:
    def test_切り上げと切り下げ(self):
        assert T.round_up(4_027, T.KIND_OTHER) == 4_030
        assert T.round_down(4_027, T.KIND_OTHER) == 4_025

    def test_すでに刻みに乗っていれば動かさない(self):
        for p, k in ((4_030, T.KIND_OTHER), (9_023, T.KIND_TOPIX500), (100, T.KIND_OTHER)):
            assert T.round_up(p, k) == p
            assert T.round_down(p, k) == p
            assert T.is_on_tick(p, k)

    def test_小数の刻みでもずれない(self):
        # 0.5円・0.1円刻みは浮動小数の端数が出やすい
        assert T.round_up(1_500.3, T.KIND_TOPIX500) == 1_500.5
        assert T.round_down(1_500.3, T.KIND_TOPIX500) == 1_500.0
        assert T.round_up(999.95, T.KIND_TOPIX500) == 1_000.0
        assert T.is_on_tick(1_500.5, T.KIND_TOPIX500)

    def test_読めない値段はNone(self):
        assert T.round_up(None, T.KIND_OTHER) is None
        assert T.round_down("やすい", T.KIND_OTHER) is None


class TestSegments:
    CSV = ("日付,銘柄名,コード,業種,TOPIXに占める個別銘柄のウエイト,ニューインデックス区分\n"
           "20261030,極洋,1301,水産・農林業,0.0041%,TOPIX Small 1\n"
           "20261030,日本新薬,4516,医薬品,0.05%,TOPIX Mid400\n"
           "20261030,トヨタ,7203,輸送用機器,3.5%,TOPIX Core30\n"
           "20261030,どこか,9999,その他,0.01%,TOPIX Large70\n").encode("cp932")

    def test_区分表を読む(self):
        got = T.parse_topix_weight(self.CSV)
        assert got["4516"] == "TOPIX Mid400"
        assert got["1301"] == "TOPIX Small 1"
        assert len(got) == 4

    def test_TOPIX500はCore30とLarge70とMid400(self):
        segs = T.parse_topix_weight(self.CSV)
        assert T.kind_of("4516", segs) == T.KIND_TOPIX500   # Mid400
        assert T.kind_of("7203", segs) == T.KIND_TOPIX500   # Core30
        assert T.kind_of("9999", segs) == T.KIND_TOPIX500   # Large70
        assert T.kind_of("1301", segs) == T.KIND_OTHER      # Small 1

    def test_表にない銘柄はその他(self):
        segs = T.parse_topix_weight(self.CSV)
        assert T.kind_of("3441", segs) == T.KIND_OTHER

    def test_区分表が無ければNone(self):
        # 分からないときは丸めない方に倒す
        assert T.kind_of("3441", None) is None
        assert T.kind_of("3441", {}) is None

    def test_売買単位1口のETFは専用の区分(self):
        segs = T.parse_topix_weight(self.CSV)
        assert T.kind_of("1570", segs, lot_size=1, is_etf=True) == T.KIND_ETF1
        assert T.kind_of("1570", segs, lot_size=10, is_etf=True) == T.KIND_OTHER
        assert T.kind_of("1570", segs, lot_size="1", is_etf=True) == T.KIND_ETF1

    def test_壊れた中身でも落ちない(self):
        for bad in (b"", b"not a csv", b"a,b,c\n1,2,3\n", None):
            assert T.parse_topix_weight(bad) == {}

    def test_取得に失敗しても空で返る(self):
        def boom(*_a, **_k):
            raise RuntimeError("通信できません")
        assert T.fetch_segments(fetch=boom) == {}


class TestAgainstOfficialNotices:
    """告示の実例。丸めの有無が区分で決まることを示す。

    以前は丸めをしておらず、13件のうち2件で数円ずれていた。
    一律に丸めると今度は 4516 を 9,030 にしてしまうので、区分が要る。
    """

    # (コード, 基準値段, 側, 区分, 告示のストップ値段)
    CASES = [
        ("3441", 2027, "up", T.KIND_OTHER, 4030),       # 計算4,027 → 5円刻みで切り上げ
        ("7133", 2041, "up", T.KIND_OTHER, 4045),       # 計算4,041 → 5円刻みで切り上げ
        ("4516", 5023, "up", T.KIND_TOPIX500, 9023),    # 1円刻み＝丸め不要
    ]

    @pytest.mark.parametrize("code,base,side,kind,official", CASES)
    def test_告示と一致する(self, code, base, side, kind, official):
        got = L.expanded(base, side, kind)
        assert got["ストップ高"] == official, f"{code} {got['ストップ高']} != {official}"

    def test_区分を渡さなければ丸めない(self):
        # 誤った丸めより、丸めないほうが害が小さい
        got = L.expanded(2027, "up")
        assert got["ストップ高"] == 4027
        assert got["呼値の区分"] == "不明（丸めなし）"

    def test_一律に丸めるとTOPIX500で外れる(self):
        # 「その他」のつもりで丸めると 4516 は 9,030 になり告示から離れる
        wrong = L.expanded(5023, "up", T.KIND_OTHER)["ストップ高"]
        right = L.expanded(5023, "up", T.KIND_TOPIX500)["ストップ高"]
        assert wrong == 9030 and right == 9023

    def test_ストップ安は切り下げる(self):
        # 上に丸めると値幅が規定より広くなってしまう
        got = L.expanded(3100, "down", T.KIND_OTHER)
        assert got["ストップ安"] <= 3100 - got["拡大後の制限値幅"] + 5
        assert T.is_on_tick(got["ストップ安"], T.KIND_OTHER)

    def test_区分名が出力に入る(self):
        got = L.expanded(2027, "up", T.KIND_TOPIX500)
        assert got["呼値の区分"] == "TOPIX500構成銘柄"

    def test_0円以下にはしない(self):
        from core.pricerange import STOP_LOW_FLOOR
        for base in (20, 2000, 20000, 100000):
            assert L.expanded(base, "down", T.KIND_OTHER)["ストップ安"] >= STOP_LOW_FLOOR

    def test_丸めても反対側は通常のまま(self):
        got = L.expanded(2027, "up", T.KIND_OTHER)
        assert got["通常の制限値幅"] == 500
        assert got["拡大後の制限値幅"] == 2000
        # 下側は通常の500円のまま（呼値に乗る値なので動かない）
        assert got["ストップ安"] == 1527


class TestJudgeWiring:
    def test_区分表を渡すと注記に出る(self):
        segs = T.parse_topix_weight(TestSegments.CSV)
        _s, _e, notes = L.judge(segments=segs)
        assert any("呼値の単位に合わせています" in n for n in notes)

    def test_区分表が無いとその旨が注記に出る(self):
        _s, _e, notes = L.judge()
        assert any("丸めていません" in n for n in notes)
