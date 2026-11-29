# -*- coding: utf-8 -*-
"""統合マスター（master_unified）。

ローカルDBの全ソースを突き合わせ、意味の同じ項目を1列に統合した正準スキーマで
「全銘柄×全期間」を1枚に埋める。出力はExcelブック（年ごとにシートタブ）。

理念との整合：
  - 読むだけ（既存DB/テーブルは一切書き換えない・外部送信なし）。出力xlsxのみ。
  - 信用度はJPX最優先。JPX由来の値があれば非JPXで上書きしない（＝優先表で機械裁定）。
  - JPX由来セルはブックで色（JPX印）を付け、ひと目で分かるようにする。
  - 板情報(bid/ask/気配/VWAP)等、遅延公開値に存在しない列は「構造的に取得不可」として空のまま残す。
"""
import json
import datetime as _dt

import pandas as pd
from openpyxl.styles import PatternFill, Font, Alignment
from openpyxl.utils import get_column_letter

from . import store

# ── 情報源の信用度優先表（大きいほど信用）。JPXが最上位・上書き保護の実体 ───────
#   src タグ → 優先度。非JPX同士の食い違いはこの数値で機械裁定する。
SOURCE_PRIORITY = {
    "jpx":      100,   # JPX公式（jquote/jlist/jpx配布/jindex/jquants/jpxquote 等）
    "jsf":       92,   # 日本証券金融（貸借・品貸料）＝公式だがJPXではない
    "kabutan":   70,   # 株探（TDnet中継・ランキング）
    "japannext": 62,   # Japannext PTS
    "odx":       58,   # 大阪デジタルエクスチェンジ PTS
    "jax":       55,   # JapanAlternativeX PTS
    "tv":        50,   # TradingViewスクリーナー（公開値・時価総額/PER/配当利回り等）
    "yahoo":     45,   # Yahoo（四本値・週次信用残）
    "other":     30,   # その他・不明
}
# JPX印を付けるソース（厳密にJPX公式のみ）
_JPX_SRCS = {"jpx"}

# prices/indicators テーブルの source 列コード → 上の src タグ
_SRCCODE = {"J": "jpx", "Y": "yahoo", "T": "tv", None: "other", "": "other"}


def _src_tag(code):
    return _SRCCODE.get(code, "other")


def _better(a_src, b_src):
    """a_src の方が b_src 以上に信用できるなら True。JPXは常に勝つ。"""
    return SOURCE_PRIORITY.get(a_src, 0) >= SOURCE_PRIORITY.get(b_src, 0)


# ── 正準スキーマ（同義語は1列に統合）───────────────────────────────────────
#   (列名, 区分) 区分: key=主キー / attr=銘柄属性 / px=株価 / margin=信用 /
#                      ind=指標payload由来 / meta=メタ / na=構造的に取得不可
#   順序はRyo指定のリスト準拠（証券コード/銘柄コード/code → 「銘柄コード」に統合 等）。
CANON = [
    ("銘柄コード", "key"), ("日付", "key"),
    ("銘柄名", "attr"), ("市場区分", "attr"), ("業種", "attr"), ("ISINコード", "attr"),
    ("現在値", "ind"), ("始値", "px"), ("高値", "px"), ("安値", "px"), ("終値", "px"),
    ("前日終値", "ind"), ("前日比", "ind"), ("前日比率", "ind"),
    ("出来高", "px"), ("売買代金", "ind"), ("VWAP", "na"), ("時価総額", "ind"),
    ("年初来高値", "ind"), ("年初来安値", "ind"), ("52週高値", "ind"), ("52週安値", "ind"),
    ("買い気配", "na"), ("売り気配", "na"), ("買い注文数量", "na"), ("売り注文数量", "na"), ("スプレッド", "na"),
    ("信用買い残", "margin"), ("信用売り残", "margin"), ("信用倍率", "margin"),
    ("貸借倍率", "ind"), ("信用取引規制", "ind"), ("空売り残高", "ind"), ("空売り比率", "ind"),
    ("売買停止", "ind"), ("日々公表銘柄", "ind"),
    ("制限値幅", "ind"), ("制限値幅拡大", "ind"), ("ストップ高", "ind"), ("ストップ安", "ind"),
    ("新規上場", "ind"), ("上場廃止", "ind"), ("監理銘柄", "ind"), ("整理銘柄", "ind"),
    ("売上高", "ind"), ("営業利益", "ind"), ("経常利益", "ind"), ("純利益", "ind"),
    ("総資産", "ind"), ("純資産", "ind"), ("自己資本比率", "ind"),
    ("PER", "ind"), ("PBR", "ind"), ("EPS", "ind"), ("BPS", "ind"), ("ROE", "ind"), ("ROA", "ind"),
    ("配当金", "ind"), ("配当利回り", "ind"), ("株式分割", "ind"), ("自社株買い", "ind"),
    ("適時開示", "ind"), ("決算短信", "ind"), ("業績修正", "ind"),
    ("TOPIX", "ind"), ("日経平均", "ind"), ("業種別指数", "ind"), ("投資部門別売買", "ind"),
    ("市場営業日", "ind"), ("市場休業日", "ind"), ("取引時間", "ind"),
    ("データ更新日時", "meta"), ("データ取得日時", "meta"), ("データ取得元", "meta"),
]
CANON_NAMES = [c for c, _ in CANON]
_KIND = dict(CANON)

# 指標payload（JSON）のゆらぎキー → 正準列。英語/日本語どちらでも拾う。
SYN = {
    "現在値": ["現在値", "株価", "価格", "last", "lastPrice", "price", "current", "終値", "close"],
    "前日終値": ["前日終値", "previousClose", "prevClose", "前日", "prev_close"],
    "前日比": ["前日比", "change", "前日比(円)", "diff", "change_abs"],
    "前日比率": ["前日比率", "前日比(%)", "changePercent", "changePct", "騰落率", "pct", "change"],
    "売買代金": ["売買代金", "turnover", "代金"],
    "時価総額": ["時価総額", "marketCap", "時価総額(百万円)", "market_cap_basic"],
    "年初来高値": ["年初来高値", "ytdHigh", "年初来高"],
    "年初来安値": ["年初来安値", "ytdLow", "年初来安"],
    "52週高値": ["52週高値", "week52High", "52週高"],
    "52週安値": ["52週安値", "week52Low", "52週安"],
    "貸借倍率": ["貸借倍率", "loanRatio"],
    "信用取引規制": ["信用取引規制", "marginRestriction", "規制"],
    "空売り残高": ["空売り残高", "shortPosition"],
    "空売り比率": ["空売り比率", "shortSellingRatio", "空売り比率(%)"],
    "売買停止": ["売買停止", "tradingHalt", "停止"],
    "日々公表銘柄": ["日々公表銘柄", "dailyDisclosure", "日々公表"],
    "制限値幅": ["制限値幅", "priceLimit", "値幅"],
    "制限値幅拡大": ["制限値幅拡大", "expandedPriceLimit"],
    "ストップ高": ["ストップ高", "limitUp"],
    "ストップ安": ["ストップ安", "limitDown"],
    "新規上場": ["新規上場", "IPO"],
    "上場廃止": ["上場廃止", "delisting"],
    "監理銘柄": ["監理銘柄", "supervision"],
    "整理銘柄": ["整理銘柄", "delistingDesignation"],
    "売上高": ["売上高", "revenue"],
    "営業利益": ["営業利益", "operatingIncome"],
    "経常利益": ["経常利益", "ordinaryIncome"],
    "純利益": ["純利益", "netIncome", "当期純利益"],
    "総資産": ["総資産", "totalAssets"],
    "純資産": ["純資産", "netAssets"],
    "自己資本比率": ["自己資本比率", "equityRatio"],
    "PER": ["PER", "per", "株価収益率", "PER(倍)", "price_earnings_ttm"],
    "PBR": ["PBR", "pbr", "株価純資産倍率", "PBR(倍)", "price_book_fq"],
    "EPS": ["EPS", "eps", "1株当たり利益", "1株益", "earnings_per_share_basic_ttm"],
    "BPS": ["BPS", "bps", "1株当たり純資産"],
    "ROE": ["ROE", "roe", "自己資本利益率", "ROE(%)"],
    "ROA": ["ROA", "roa", "総資産利益率", "ROA(%)"],
    "配当金": ["配当金", "dividend", "配当"],
    "配当利回り": ["配当利回り", "dividendYield", "利回り", "配当利回り(%)", "dividends_yield_current"],
    "株式分割": ["株式分割", "stockSplit"],
    "自社株買い": ["自社株買い", "shareBuyback"],
    "適時開示": ["適時開示", "disclosure"],
    "決算短信": ["決算短信", "earningsReport"],
    "業績修正": ["業績修正", "forecastRevision"],
    "TOPIX": ["TOPIX", "topix"],
    "日経平均": ["日経平均", "Nikkei225", "nikkei"],
    "業種別指数": ["業種別指数", "sectorIndex"],
    "投資部門別売買": ["投資部門別売買", "investorTrading"],
    "市場営業日": ["市場営業日", "tradingCalendar"],
    "市場休業日": ["市場休業日", "marketHoliday"],
    "取引時間": ["取引時間", "tradingHours"],
    "銘柄名": ["銘柄名", "companyName", "会社名", "name", "symbolName", "description"],
    "市場区分": ["市場区分", "marketSegment", "市場", "market"],
    "業種": ["業種", "sector", "業種33", "33業種", "industry"],
    "出来高": ["出来高", "volume", "出来高(株)"],
}


# TradingViewスクリーナーで埋める正準列（指標系のみ。OHLC/出来高はpricesが所有し上書きしない）
_TV_FIELDS = [
    "銘柄名", "業種", "現在値", "前日比", "前日比率", "売買代金", "時価総額",
    "PER", "PBR", "EPS", "配当利回り",
]


def _pick_syn(payload, canon):
    for k in SYN.get(canon, [canon]):
        if k in payload and payload[k] not in (None, "", "-"):
            return payload[k]
    return None


def _cell():
    # value, src タグ。空は (None,None)。
    return [None, None]


def _offer(cells, col, value, src):
    """col に value(src)を提示。空なら埋める。既存より信用が高い時だけ上書き（JPX保護）。"""
    if value in (None, "", "-"):
        return
    cur_v, cur_s = cells[col]
    if cur_v in (None, "", "-"):
        cells[col] = [value, src]
    elif cur_s not in _JPX_SRCS and _better(src, cur_s) and src != cur_s:
        # 既存が非JPXで、新規がそれ以上に信用できる場合のみ差し替え。
        # 既存がJPXなら（_better がTrueでも）JPXは_JPX_SRCS判定で保護される。
        if cur_s in _JPX_SRCS:
            return
        cells[col] = [value, src]


def _bare(code):
    return str(code).strip().upper()


def build_rows(job, start=None, end=None):
    """DBを突き合わせて {(code,date): {列: [値, src]}} を返す（読むだけ）。"""
    con = store._conn()
    con.row_factory = __import__("sqlite3").Row
    rows = {}

    def R(code, date):
        k = (_bare(code), str(date))
        if k not in rows:
            rows[k] = {c: _cell() for c in CANON_NAMES}
            rows[k]["銘柄コード"] = [k[0], "jpx"]  # コードは区分キー
            rows[k]["日付"] = [k[1], "jpx"]
        return rows[k]

    def _range(sql, args=()):
        return con.execute(sql, args)

    cond = ""
    args = []
    if start:
        cond += " AND date>=?"; args.append(start)
    if end:
        cond += " AND date<=?"; args.append(end)

    # 株価（四本値・出来高）。source: J=JPX / Y=Yahoo
    for r in _range(f"SELECT code,date,open,high,low,close,volume,adj_close,updated_at,source "
                    f"FROM prices WHERE 1=1{cond}", args):
        src = _src_tag(r["source"])
        c = R(r["code"], r["date"])
        _offer(c, "始値", r["open"], src); _offer(c, "高値", r["high"], src)
        _offer(c, "安値", r["low"], src); _offer(c, "終値", r["close"], src)
        _offer(c, "出来高", r["volume"], src)
        _offer(c, "データ更新日時", r["updated_at"], src)

    # 信用残（買/売/倍率）。週次・Yahoo系が主
    for r in _range(f"SELECT code,date,sell,buy,ratio,updated_at FROM margins WHERE 1=1{cond}", args):
        c = R(r["code"], r["date"])
        _offer(c, "信用買い残", r["buy"], "yahoo")
        _offer(c, "信用売り残", r["sell"], "yahoo")
        _offer(c, "信用倍率", r["ratio"], "yahoo")
        _offer(c, "データ更新日時", r["updated_at"], "yahoo")

    # 指標payload（現在値/PER/PBR/ROE/財務… ソース依存のJSON）
    for r in _range(f"SELECT code,date,payload,source,updated_at FROM indicators WHERE 1=1{cond}", args):
        try:
            pl = json.loads(r["payload"] or "{}")
        except Exception:
            pl = {}
        if not isinstance(pl, dict):
            continue
        src = _src_tag(r["source"])
        c = R(r["code"], r["date"])
        for canon in CANON_NAMES:
            if _KIND[canon] in ("ind", "attr") and canon not in ("ISINコード",):
                v = _pick_syn(pl, canon)
                if v is not None:
                    _offer(c, canon, v, src)
        _offer(c, "データ更新日時", r["updated_at"], src)

    # TradingViewスクリーナー（tv_screener）→ 指標系の空列を補完（OHLC/出来高はpricesに任せ上書きしない）
    for r in _range(f"SELECT code,date,payload,updated_at FROM tv_screener WHERE 1=1{cond}", args):
        try:
            pl = json.loads(r["payload"] or "{}")
        except Exception:
            pl = {}
        if not isinstance(pl, dict):
            continue
        c = R(r["code"], r["date"])
        for canon in _TV_FIELDS:
            v = _pick_syn(pl, canon)
            if v is not None:
                _offer(c, canon, v, "tv")
        _offer(c, "データ更新日時", r["updated_at"], "tv")

    con.close()

    # 銘柄属性（JPX上場銘柄一覧＝公式）を全行へ付与。name/market/sector33。
    attr = {}
    con2 = store._conn(); con2.row_factory = __import__("sqlite3").Row
    for r in con2.execute("SELECT code,name,market,sector33,updated_at FROM stocks"):
        attr[_bare(r["code"])] = r
    con2.close()
    for (code, date), c in rows.items():
        a = attr.get(code)
        if not a:
            continue
        _offer(c, "銘柄名", a["name"], "jpx")
        _offer(c, "市場区分", a["market"], "jpx")
        _offer(c, "業種", a["sector33"], "jpx")
    return rows


def _to_frames(rows):
    """{(code,date): cells} → 年ごとの (値DataFrame, JPX印DataFrame) の辞書。"""
    now = _dt.datetime.now().isoformat(timespec="seconds")
    recs = []
    for (code, date), c in rows.items():
        c["データ取得日時"] = [now, "meta"]
        # データ取得元：その行にJPX由来セルが1つでもあれば「JPX」、無ければ最上位src
        srcs = [s for _, s in c.values() if s]
        has_jpx = any(s in _JPX_SRCS for s in srcs)
        c["データ取得元"] = ["JPX" if has_jpx else (max(srcs, key=lambda s: SOURCE_PRIORITY.get(s, 0)) if srcs else ""), "meta"]
        recs.append(((code, date), c))

    by_year = {}
    for (code, date), c in recs:
        yr = str(date)[:4] or "不明"
        by_year.setdefault(yr, []).append(c)

    out = {}
    for yr in sorted(by_year):
        vals, jpxm = [], []
        for c in by_year[yr]:
            vals.append({col: c[col][0] for col in CANON_NAMES})
            # JPX印は「値」にだけ付ける。キー列・メタ列は着色しない。
            jpxm.append({col: (c[col][1] in _JPX_SRCS and _KIND[col] not in ("key", "meta"))
                         for col in CANON_NAMES})
        dv = pd.DataFrame(vals, columns=CANON_NAMES).sort_values(["銘柄コード", "日付"]).reset_index(drop=True)
        dj = pd.DataFrame(jpxm, columns=CANON_NAMES).reindex(dv.index).reset_index(drop=True)
        out[yr] = (dv, dj)
    return out


# 構造的に取得不可の列（凡例に出す）
_NA_COLS = [c for c, k in CANON if k == "na"]
_JPX_FILL = PatternFill("solid", fgColor="D6E4FF")      # JPX印（淡い青）
_HEAD_FILL = PatternFill("solid", fgColor="1A2740")
_HEAD_FONT = Font(color="FFFFFF", bold=True)
_NA_FILL = PatternFill("solid", fgColor="F0F0F0")


def _write_xlsx(frames, path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    # 凡例シート
    leg = wb.create_sheet("_凡例")
    leg["A1"] = "統合マスター（全銘柄×全期間を1枚に）"; leg["A1"].font = Font(bold=True, size=13)
    legend = [
        ("", ""),
        ("シート構成", "年ごとに1タブ（例 2026）。行＝銘柄コード×日付。"),
        ("JPX印（淡い青セル）", "その値がJPX公式由来。JPX値は非JPXで上書きしません（信用度最優先）。"),
        ("信用度優先表", " ＞ ".join(f"{k}({v})" for k, v in sorted(SOURCE_PRIORITY.items(), key=lambda x: -x[1]))),
        ("空欄の方針", "どのサイトでも空欄なら他ソースで補完。ただし下記は構造的に取得不可。"),
        ("構造的に取得不可", "／".join(_NA_COLS) + "  ← 遅延公開値にリアルタイム板・VWAPは存在しないため常に空。"),
        ("列数", f"{len(CANON_NAMES)} 列（同義語は1列に統合：証券コード/銘柄コード/code→「銘柄コード」等）。"),
        ("理念", "読むだけ・外部送信なし・既存DB不変。出力xlsxのみ。"),
    ]
    for i, (k, v) in enumerate(legend, start=3):
        leg.cell(i, 1, k).font = Font(bold=True)
        leg.cell(i, 2, v)
    leg.column_dimensions["A"].width = 22
    leg.column_dimensions["B"].width = 120

    total = 0
    for yr, (dv, dj) in frames.items():
        ws = wb.create_sheet(yr[:31])
        # ヘッダ
        for j, col in enumerate(CANON_NAMES, start=1):
            cell = ws.cell(1, j, col)
            cell.fill = _HEAD_FILL; cell.font = _HEAD_FONT
            cell.alignment = Alignment(horizontal="center")
            if col in _NA_COLS:
                cell.fill = _NA_FILL; cell.font = Font(bold=True, color="999999")
        # 本体＋JPX印着色
        for i in range(len(dv)):
            for j, col in enumerate(CANON_NAMES, start=1):
                v = dv.iat[i, j - 1]
                if v is None or (isinstance(v, float) and pd.isna(v)):
                    v = None
                c = ws.cell(i + 2, j, v)
                if bool(dj.iat[i, j - 1]):
                    c.fill = _JPX_FILL
        ws.freeze_panes = "C2"
        # 列幅（ざっくり）
        for j, col in enumerate(CANON_NAMES, start=1):
            ws.column_dimensions[get_column_letter(j)].width = max(8, min(18, len(col) * 2 + 2))
        total += len(dv)
    wb.save(path)
    return total


def run(job, fmt="xlsx"):
    """runner.py の engine=="unified" から呼ばれる。ビルド→着色xlsx書き出し→job確定。"""
    import os
    from .settings import OUT_DIR

    start = job.opts.get("start_date") or None
    end = job.opts.get("end_date") or None
    job.log("info", "統合マスターを構築します（DBを読むだけ・外部送信なし）")
    rows = build_rows(job, start, end)
    if not rows:
        job.finish("error", "DBに対象データがありません（先に各モードで取得してください）")
        return
    frames = _to_frames(rows)
    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(OUT_DIR, f"統合マスター_{stamp}.xlsx")
    n = _write_xlsx(frames, path)
    job.rows = n
    job.file = path
    yrs = "／".join(sorted(frames))
    job.log("success", f"{n} 行を {len(frames)} 年分のシート（{yrs}）に出力しました → {path}")
    job.finish("done", f"統合マスター {n} 行（{len(frames)}シート）")
