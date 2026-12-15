"""崩れた見出しの組み直し（core/headers.py）。2026-12-16。

実物の形を小さく写した表で確かめる。どれも元のシートは変えず、整形版だけに使う。
"""
import pandas as pd

from core import headers as H
from core import twolevel as T


def _grid(rows):
    return pd.DataFrame(rows)


def test_英訳の行と題の行と注記を除いて2段の見出しをつなぐ():
    # JAX の日々公表信用取引残高の形（題・日付の行／日本語の見出し／英訳と小見出しの行／中身／注記）
    g = _grid([
        ["日々公表信用取引残高", None, None, None, None, None, None],
        [None, None, "2026/12/10", None, None, "Japan Alternative Market Co., Ltd.", "(単位：一株)"],
        [None, None, "市場", "コード", "売残高 Outstanding Sales", None, None],
        [None, None, "Section", "Code", None, "前日比\nDaily change", "発行済比\nRatio"],
        ["B", "規", "グロース", "281A0", "2,700", "2,700", "0.0"],
        ["J", "日", "スタンダード", "45860", "0", "0", "0.0"],
        ["B", "日", "プライム", "13010", "100", "-50", "0.1"],
        ["1 銘柄欄:", None, None, None, None, None, None],
        ["「規」は東証規制銘柄。「日」は東証日々公表銘柄。", None, None, None, None, None, None],
    ])
    out = H.rebuild(g)
    assert list(out.columns) == ["売買単位の記号", "東証の規制・日々公表", "市場", "コード",
                                 "売残高", "売残高_前日比", "売残高_発行済比"]
    assert len(out) == 3                                   # 注記の行は落ちる
    assert out.iloc[0]["コード"] == "281A0"                # コードは文字のまま


def test_4段の見出しは親の組の切れ目で引き伸ばしを止める():
    # 日証協の貸借の時系列：取引所上場銘柄/その他/合計 → 有担保/無担保 → 貸付残高/借入残高 → 数量/金額
    g = _grid([
        ["株券等貸借取引状況表"] + [None] * 8,
        [None, "取引所上場銘柄", None, None, None, "合計", None, None, None],
        [None, "有担保", None, "無担保", None, None, None, None, None],
        [None, "貸付残高", None, "貸付残高", None, "貸付残高", None, "借入残高", None],
        [None, "数量", "金額", "数量", "金額", "数量", "金額", "数量", "金額"],
        ["平成23年1月7日報告分", "1", "2", "3", "4", "5", "6", "7", "8"],
        ["平成23年1月14日報告分", "1", "2", "3", "4", "5", "6", "7", "8"],
    ])
    out = H.rebuild(g)
    cols = list(out.columns)
    assert cols[1] == "取引所上場銘柄_有担保_貸付残高_数量"
    assert cols[3] == "取引所上場銘柄_無担保_貸付残高_数量"
    assert cols[5] == "合計_貸付残高_数量"                 # 「無担保」は「合計」の下に伸びない
    assert cols[8] == "合計_借入残高_金額"


def test_年が横に並ぶ表は値の右の列を百分率にする():
    g = _grid([
        [None, "1-5 地方別単元株主数", None, None, None],
        [None, None, None, None, "人, %"],
        [None, "年度 Survey Year", "2022.0", None, "2023.0"],
        [None, "合 計", "71,401,186", "100.0", "76,092,201"],
        [None, "北海道", "1,303,428", "1.8", "1,416,187"],
        [None, "東北", "2,000,000", "2.8", "2,100,000"],
    ])
    out = H.rebuild(g)
    assert list(out.columns)[:3] == ["年度", "2022", "2022_%"]


def test_1銘柄2行の株数と金額を1行にする():
    g = _grid([
        ["銘柄", "コード", None, "売残高"],
        ["極洋", "13010", "株数", "900"],
        ["KYOKUYO", "13010", "金額", "4,264,950"],
        ["ニッスイ", "13320", "株数", "100"],
        ["NISSUI", "13320", "金額", "80,000"],
    ])
    out = H.rebuild(g)
    assert list(out.columns) == ["銘柄", "コード", "売残高_株数", "売残高_金額"]
    assert out.iloc[0].tolist() == ["極洋", "13010", "900", "4,264,950"]
    assert len(out) == 2


def test_切れ端の名前は名前が無いのと同じに数える():
    assert H.score(["、", "or Month", "R"]) == H.score(["列1", "列2", "列3"])
    assert H.score(["売残高", "前日比", "2022_%"]) == 0
    assert H.better(["列1", "銘柄"], ["番号", "銘柄"])
    assert not H.better(["列1", "銘柄"], ["、", "銘柄"])


def test_整形版は前の作り方より良いときだけ組み直しを使う():
    # 見出しが中にあり、名前の無い列が残る表。組み直しのほうが良い
    df = pd.DataFrame([[None, None, "市場", "コード", "売残高", None],
                       [None, None, "Section", "Code", None, "前日比"],
                       ["B", "規", "グロース", "281A0", "2700", "100"],
                       ["J", "日", "プライム", "13010", "0", "-5"]],
                      columns=["Unnamed: 0", "Unnamed: 1", "市場", "コード", "売残高", "Unnamed: 5"])
    out = T.tidy_frame(df)
    assert "売買単位の記号" in out.columns and "売残高_前日比" in out.columns
    # 見出しがきれいな表は、組み直しで悪くしない
    ok = pd.DataFrame({"銘柄": ["a", "b"], "Unnamed: 1": ["1", "2"]})
    assert list(T.tidy_frame(ok).columns)[0] == "銘柄"


def test_罫線から読んだ表に読み直した版があるときは整形版を作らない():
    df = pd.DataFrame({"Unnamed: 0": ["1", "2"], "上": ["a", "b"]})
    df.attrs["no_tidy"] = True
    p = {"名証_月報株式投信_表1": df}
    assert T.tidy_payload(None, p) == 0


def test_見出しの無い表は中身から名前を推す():
    # 空売り規制_翌日適用（列名が col_1…）と、指数のお知らせ（日付と件名だけの表）
    df = pd.DataFrame([["657A", "ＨｉＪｏＪｏ　Ｐａｒｔｎｅｒｓ　普通株式", "HiJoJo Partners Inc."],
                       ["660A", "ＲＥＣＥＰＴＩＯＮＩＳＴ　普通株式", "RECEPTIONIST,Inc."],
                       ["676A", "スマートニュース　普通株式", "SmartNews,Inc."]],
                      columns=["col_1", "col_2", "col_3"])
    assert list(T.tidy_frame(df).columns) == ["コード", "銘柄名", "銘柄名_英語"]
    news = pd.DataFrame([["2026/11/9", "TOPIXの構成銘柄への追加について"],
                         ["2026/10/7", "TOPIX等の株価指数における構成銘柄の定期入替等について"],
                         ["2026/9/3", "株価指数算出上の取扱いについて（ＮＯＫ Ｇｒｏｕｐ等）"]], columns=[0, 1])
    assert list(T.tidy_frame(news).columns) == ["日付", "件名"]
    kv = pd.DataFrame([["名称", "TOPIX（東証株価指数、Tokyo Stock Price Index）"],
                       ["算出開始", "1969年7月1日（基準日は1968年1月4日）"]], columns=[0, 1])
    assert list(T.tidy_frame(kv).columns) == ["項目", "内容"]


def test_左端の行の見出しは区分にして下へ引き継ぐ():
    # JAX・JPXの信用取引現在高（週次）の形
    g = _grid([
        [None, None, None, None, "売残高・貸株残高\nSales", "前週比\nWeekly change",
         "買残高・融資残高\nPurchases", "前週比\nWeekly change"],
        [None, "制度信用取引残高", "自己", "株数Shs.", "0", "0", "0", "0"],
        [None, None, None, "金額Val.", "0", "0", "0", "0"],
        [None, None, "委託", "株数Shs.", "3169", "278", "29788", "185"],
        [None, None, None, "金額Val.", "11194", "1671", "90733", "144"],
    ])
    out = H.rebuild(g)
    assert list(out.columns)[:2] == ["区分", "区分_2"]
    assert out["区分"].tolist() == ["制度信用取引残高", "制度信用取引残高"]       # 下へ引き継ぐ
    assert "売残高・貸株残高_株数" in out.columns and "売残高・貸株残高_金額" in out.columns
    assert "買残高・融資残高_前週比_株数" in out.columns          # 前週比は左の列のもの


def test_期間の記号の列と西暦の列():
    df = pd.DataFrame([["金標準先物", "2026-02-27 00:00:00", "", "", "25", "1950"],
                       ["金標準先物", "2026-04-30 00:00:00", "～", "2026-05-29 00:00:00", "26", "1951"],
                       ["白金", "2026-06-30 00:00:00", "～", "2026-07-30 00:00:00", "27", "1952"]],
                      columns=["商品", "受渡決済期日", "Unnamed: 2", "Unnamed: 3", "年", "Unnamed: 5"])
    cols = list(T.tidy_frame(df).columns)
    assert cols[2:4] == ["受渡決済期日_～", "受渡決済期日_まで"]
    assert cols[5] == "西暦"


def test_列名が切れ端ばかりの整形版は作らない():
    df = pd.DataFrame([["1", "2", "3", "4"]] * 3, columns=["、", "(", "1.6)", "or Month"])
    p = {"ファクトシート": df}
    assert T.tidy_payload(None, p) == 0


# ── 2026-12-16 の追加（KI-21 の残り）──────────────────────────────────

def test_1つのセルに2つの値が入った列を分ける():
    # 福証の月次取引状況「売買高 前年度比」の見出しの下に「9,696,800 23.5」
    g = _grid([
        ["区分", "累計", "累計"],
        [None, "売買高 前年度比", "売買代金 前年度比"],
        ["2026年度", "11,383,700 17.4", "12,352,090,000 10.4"],
        ["2025年度", "9,696,800 23.5", "11,191,440,000 34.2"],
        ["2024年度", "7,850,000 -3.1", "8,338,000,000 2.0"],
    ])
    out = H.rebuild(g)
    assert list(out.columns)[1:] == ["累計_売買高", "累計_前年度比", "累計_売買代金", "累計_前年度比_2"]
    assert out.iloc[1]["累計_売買高"] == "9,696,800" and out.iloc[1]["累計_前年度比"] == "23.5"


def test_最高最低の日と全角の記号と名称の英語():
    body = pd.DataFrame({
        0: ["福証株価指数", "福証単純平均", "日経平均"], 1: ["1,758.98", "657.71", "63,081.86"],
        2: ["11日", "13日", "2日"], 3: ["Ｃ", "Ｃ", "Ｄ"],
    })
    names = H.infer(body, ["区分", "最高", "", ""])
    assert names[2] == "最高_日"
    assert names[3] == "売買単位の記号"                    # 札証の「Ｃ」は全角
    body = pd.DataFrame({0: ["東証プライム市場指数", "東証スタンダード市場指数", "TOPIX"],
                         1: ["Tokyo Stock Exchange Prime Market Index", "Standard Market Index", "TOPIX"],
                         2: ["1999.1", "1596.73", "3878.66"]})
    assert H.infer(body, ["", "", "指数値"])[:2] == ["名称", "名称_英語"]


def test_題と日付の行が中身に見えても下の見出しを探す():
    # ODX の日報 概算表（題｜｜日付 の行が「数のある行」に見えていた）
    df = pd.DataFrame([
        ["大阪デジタルエクスチェンジ（株式PTS）　日報", None, "2026/12/15"],
        ["概算表", None, None], [None, None, None],
        [None, "売買高(株/口)", "売買代金(円)"],
        ["株券", "53646700", "208856640930"], ["投資信託受益証券", "1464420", "3601716752"],
        ["投資証券", "9536", "929520551"], ["その他", "1754", "28415404"],
    ], columns=["0", "1", "2"])
    out = T.tidy_frame(df)
    assert list(out.columns) == ["区分", "売買高(株/口)", "売買代金(円)"]
    assert len(out) == 4


def test_出所ごとに見出しがある表は出所ごとに組み直す():
    # 福証の月次取引状況：転換社債・ETF・REIT の小さな表を縦に積んだもの
    df = pd.DataFrame([
        ["p4_t1", None, "売買高（額面）", "売買代金", "売買高（額面）", "売買代金"],
        ["p4_t1", "２０２６年１１月", "万円", "円", "万円", "円"],
        ["p4_t1", "２０２６年１０月", None, None, None, None],
        ["p4_t2", None, "数 量", "売買代金", "数 量", "売買代金"],
        ["p4_t2", "２０２６年１１月", "0 口", "0 円", "0 口", "0 円"],
        ["p4_t2", "２０２６年１０月", "12", "3,400", "1", "170"],
        ["p4_t2", "２０２５年１１月", "0", "0", "0", "0"],
    ], columns=["出所", "区 分", "総合計", "列3", "一日平均", "列5"])
    out = T.rebuilt(df)
    assert "総合計_数量" in out.columns and "総合計_売買高（額面）" in out.columns
    row = out[(out["出所"] == "p4_t2") & (out["区分"] == "２０２６年１０月")].iloc[0]
    assert row["総合計_売買代金"] == 3400
    assert T.to_number("0 口") == 0 and T.to_number("1,200 株") == 1200


def test_日本語の見出しのあとの英訳を落とす():
    assert T.tidy_columns(["指数値（配当なし）Index Level(Price Return)", "日付 Date", "東証REIT", "JPX日経400"]) == \
        ["指数値(配当なし)", "日付", "東証REIT", "JPX日経400"]


def test_年の見出しと単位の行のあいだに中身の行があっても見出しをつなぐ():
    # 株式分布状況調査の資料集 表1（年度 2024 2025 増減 / 会社数 4022 3975 / 人 ％ 人 ％ …）
    g = _grid([
        ["表１　所有者別株主数"] + [None] * 7,
        [None, "年　度", "2024", None, "2025", None, "増減[増減率]", None],
        [None, "会社数 (社)", "4022", None, "3975", None, "-47", None],
        [None, None, "人", "％", "人", "％", "人", "％"],
        ["①", "政府・地方公共団体", "1275", "0", "1572", "0", "297", "23.3"],
        ["②", "金融機関", "67477", "0.1", "62398", "0.1", "-5079", "-7.5"],
        ["③", "証券会社", "88182", "0.1", "84652", "0.1", "-3530", "-4.0"],
    ])
    out = H.rebuild(g)
    assert list(out.columns) == ["番号", "年度", "2024_人", "2024_％", "2025_人", "2025_％",
                                 "増減[増減率]_人", "増減[増減率]_％"]
    assert out.iloc[0]["年度"].startswith("会社数")          # 越えた中身の行は残る


def test_1枚に表が横と縦に並ぶシートは表ごとに組み直す():
    g = _grid([
        ["表５　海外投資家の売買動向", None, "表６　外国法人等の保有比率", None, None],
        ["＜５－１＞", None, "業種", "2024年度", "2025年度"],
        ["年度", "差引金額（億円）", "石油・石炭製品", "26.1", "33.9"],
        ["2023", "76906", "非鉄金属", "29.5", "37.1"],
        ["2024", "-48736", "空運業", "14.8", "20.5"],
        ["＜５－２＞", None, "建設業", "23.7", "26.7"],
        ["年月", "差引金額（億円）", None, None, None],
        ["2025-04", "11978", None, None, None],
        ["2025-05", "22764", None, None, None],
    ])
    got = dict(H.split_blocks(g))
    assert set(got) == {"表５海外投資家の売買動向_＜５－１＞", "表５海外投資家の売買動向_＜５－２＞",
                        "表６外国法人等の保有比率"}
    assert list(got["表５海外投資家の売買動向_＜５－１＞"].columns) == ["年度", "差引金額（億円）"]
    assert len(got["表６外国法人等の保有比率"]) == 4


def test_同じ形のシートは列名をそろえる():
    a = pd.DataFrame([[1, 2, 3, 4]], columns=["業種", "会社数", "合計", "合計_%"])
    b = pd.DataFrame([[1, 2, 3, 4]], columns=["業種", "会社数", "合計", "列4"])
    c = pd.DataFrame([[1, 2, 3, 4]], columns=["全社_業種", "全社_会社数", "全社_合計", "全社_合計_%"])
    out = T._same_names([a, b, c])
    assert list(out[1].columns) == list(out[2].columns) == ["業種", "会社数", "合計", "合計_%"]
