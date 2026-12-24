# -*- coding: utf-8 -*-
"""エラーが出たファイルの説明と、代わりに使えるファイル（代替え）を探す（2026-12-24）。

出すもの（1件のエラーごと）
  ファイル名 …… 原本の名前（<取得先>_<シート名>.<拡張子>）と、表が入るファイル（抽出roid君1号_<モード>_<日時>）
  サイト名 …… URL のホストから（JPX・Japannext・株探 など）
  URL
  列のデータ内容 … 列（左から順）と、前に取れたときの1行目の値。前に取れていなければ docs/取得一覧.md の列
  代替えのファイル … 同じ意味の列を持つ、ほかの表（ほかのモード・ほかのサイト）。上位3つ。
      列の一致 … エラーの表の列のうち、代替えの表にも同じ意味の列がある割合（例 9/12＝75%）
      値の一致 … 両方とも前に取れた表が残っていれば、同じ証券コードの行で、同じ意味の列の値が
                 同じだった割合（数は0.5%までの違いは同じとみなす）。取った日が違えば、その日も出す

列の「同じ意味」は、画面「データ目録」で登録した同じ意味の項目（core/explore.py の組）と、
ここに書いた言いかえ（SYNONYMS）で見る。表の中身は読むだけで、取得先には出ない（通信しない）。
"""

import os
import re
import threading
from urllib.parse import urlsplit

from .settings import BASE_DIR, MODES

CATALOG_DOC = os.path.join(BASE_DIR, "docs", "取得一覧.md")
_LOCK = threading.RLock()
_CACHE = {"mtime": None, "rows": None}

SITES = [
    ("quote.jpx.co.jp", "JPX 株価検索"), ("www.release.tdnet.info", "TDnet（適時開示）"),
    ("jpx.co.jp", "JPX（日本取引所グループ）"), ("japannext.co.jp", "Japannext（PTS）"),
    ("japanalternativex.co.jp", "JapanAlternativeX（PTS）"), ("odx.co.jp", "ODX（大阪デジタルエクスチェンジ）"),
    ("taisyaku.jp", "日本証券金融"), ("kabutan.jp", "株探"), ("tradingview.com", "TradingView"),
    ("karauri.net", "karauri.net（空売り機関）"), ("jsda.or.jp", "日本証券業協会"), ("jscc.co.jp", "JSCC"),
    ("nse.or.jp", "名古屋証券取引所"), ("fse.or.jp", "福岡証券取引所"), ("sse.or.jp", "札幌証券取引所"),
    ("edinet-fsa.go.jp", "EDINET（金融庁）"), ("fsa.go.jp", "金融庁"), ("e-stat.go.jp", "e-Stat"),
    ("finance.yahoo", "Yahoo!ファイナンス"), ("jquants.com", "J-Quants"), ("hyperliquid.xyz", "Hyperliquid"),
    ("jasdec.com", "JASDEC"), ("boj.or.jp", "日本銀行"), ("off-exchange.jp", "立会外取引"),
    ("spglobal.com", "S&P Global"), ("nikkei225jp.com", "日経平均株価（nikkei225jp）"),
]
# モードから見たサイト（URL が無いときに使う）
MODE_SITES = {"jpx": "JPX（日本取引所グループ）", "jlist": "JPX（日本取引所グループ）", "jquote": "JPX 株価検索",
              "jquote_detail": "JPX 株価検索", "jpxquote": "JPX 株価検索", "jpxdetail": "JPX（日本取引所グループ）",
              "jindex": "JPX（日本取引所グループ）", "jfut": "JPX（日本取引所グループ）", "jpxnews": "JPX（日本取引所グループ）",
              "tdnet": "TDnet（適時開示）", "pts": "Japannext（PTS）", "jpts": "Japannext（PTS）",
              "jax": "JapanAlternativeX（PTS）", "odx": "ODX（大阪デジタルエクスチェンジ）", "taisyaku": "日本証券金融",
              "kabutan_night": "株探", "kabutan_warn": "株探", "kabutan_info": "株探", "tvscan": "TradingView",
              "karauri": "karauri.net（空売り機関）", "kabutaiw": "日本証券業協会", "regional": "地方取引所",
              "daily": "Yahoo!ファイナンス", "price_history": "Yahoo!ファイナンス", "margin_history": "Yahoo!ファイナンス",
              "edinet": "EDINET（金融庁）", "estat": "e-Stat", "hyperliquid": "Hyperliquid", "jquants": "J-Quants"}

# 言いかえ（同じ意味の列）。左が正式名。
SYNONYMS = {
    "証券コード": ["コード", "銘柄コード", "code", "Code", "銘柄ｺｰﾄﾞ", "ticker", "symbol", "銘柄",
              "seccode", "sec_code", "issuecode", "issue_code", "stock_code", "securitycode"],
    "銘柄名": ["名称", "会社名", "銘柄名称", "name", "Name", "銘柄略称", "上場会社名", "fullname", "issue_name",
            "company", "company_name"],
    "日付": ["date", "Date", "年月日", "基準日", "取引日", "売買日", "公表日", "日時"],
    "始値": ["open", "Open", "始値(円)"],
    "高値": ["high", "High", "高値(円)"],
    "安値": ["low", "Low", "安値(円)"],
    "終値": ["close", "Close", "現在値", "株価", "PTS株価", "最終値", "終値(円)", "直近値"],
    "出来高": ["volume", "Volume", "売買高", "売買高(株)", "出来高(株)", "vol", "trading_volume"],
    "売買代金": ["turnover", "value", "売買代金(円)", "代金"],
    "前日比": ["change", "前日比(円)", "通常取引終値比", "騰落"],
    "前日比率": ["change_pct", "騰落率", "前日比(%)", "変化率", "上昇率", "下落率", "値上がり率", "値下がり率"],
    "市場": ["市場区分", "市場・商品区分", "market", "上場市場"],
    "業種": ["33業種", "業種名", "33業種区分", "sector"],
    "信用買残": ["買残", "融資残高", "買い残", "信用買い残"],
    "信用売残": ["売残", "貸株残高", "売り残", "信用売り残"],
    "PER": ["per", "株価収益率", "PER(倍)"],
    "PBR": ["pbr", "株価純資産倍率", "PBR(倍)"],
    "配当利回り": ["利回り", "dividend_yield"],
    "時価総額": ["market_cap", "時価総額(百万円)", "時価総額(億円)"],
    "基準値段": ["基準価格", "制限値幅の基準値段"],
    "制限値幅": ["値幅制限", "値幅"],
}


# 決めてある代替え（同じものを別のサイト・別の配り方で出しているもの）。列の一致が低くても先に出す。
# (モード, シート名の正規表現, [(代替えのモード, 代替えのシート名（取得一覧の書き方）)])
CURATED = [
    ("kabutan_night", r"^PTS夜_", [("jpts", "Japannext_<日付>_相場情報_夜"), ("pts", "全銘柄")]),
    ("kabutan_night", r"^PTS昼_", [("jpts", "Japannext_<日付>_相場情報_昼"), ("pts", "全銘柄")]),
    ("pts", r".", [("jpts", "Japannext_<日付>_相場情報_昼"), ("jpts", "Japannext_<日付>_相場情報_夜"),
                   ("kabutan_night", "PTS昼_値上がり率")]),
    ("jpts", r"相場情報_夜", [("kabutan_night", "PTS夜_値上がり率"), ("pts", "全銘柄")]),
    ("jpts", r"相場情報_(昼|昼X|Uマーケット昼)$", [("kabutan_night", "PTS昼_値上がり率"), ("pts", "全銘柄")]),
    ("jquote_detail", r"_現在値$", [("jpxquote", "JPX株価_現在値"), ("jquote", "JPXクオート")]),
    ("jquote_detail", r"_時系列$", [("jpxquote", "JPX株価_日足")]),
    ("jquote_detail", r"_投資指標$", [("jpxquote", "JPX株価_投資指標")]),
    ("jpxquote", r"現在値", [("jquote_detail", "<証券コード>_現在値"), ("jquote", "JPXクオート")]),
    ("jpxquote", r"日足", [("jquote_detail", "<証券コード>_時系列")]),
    ("jpxquote", r"投資指標", [("jquote_detail", "<証券コード>_投資指標")]),
    ("jquote", r".", [("jpxquote", "JPX株価_現在値"), ("tvscan", "TradingView")]),
    ("tvscan", r".", [("jquote", "JPXクオート"), ("jpxquote", "JPX株価_現在値")]),
    ("karauri", r".", [("jpx", "空売り残高")]),
    ("tdnet", r".", [("jpxdetail", "JPX詳細_適時開示")]),
    ("jax", r"_デイ$", [("jax", "JAX_全銘柄_ナイト")]),
    ("jax", r"_ナイト$", [("jax", "JAX_全銘柄_デイ")]),
]
# 代替えにしないモード（取ったものを手元でまとめた表。取得先が止まっていれば中身も古い）
_DERIVED_ENGINES = ("local", "unified", "batch", "catalog", "custom")


def _nk(s):
    """表記ゆれ（全角半角・空白・かっこの中の単位）を落とした鍵。"""
    import unicodedata
    s = unicodedata.normalize("NFKC", str(s or "")).strip()
    s = re.sub(r"[\s　_]+", "", s)
    return s.lower()


def _canon_map():
    m = {}
    for head, names in SYNONYMS.items():
        for x in [head] + names:
            m[_nk(x)] = head
    try:
        from .explore import load_aliases
        for head, names in (load_aliases() or {}).items():
            for x in [head] + list(names):
                m.setdefault(_nk(x), head)
    except Exception:
        pass
    return m


def canon(col, cmap=None):
    """列の「同じ意味」の鍵。かっこの中の単位（(円)・(株)）も落として比べる。"""
    cmap = cmap if cmap is not None else _canon_map()
    k = _nk(col)
    if k in cmap:
        return cmap[k]
    k2 = re.sub(r"[（(][^）)]*[）)]", "", k)
    return cmap.get(k2) or k2


def pattern(sheet):
    """シート名を、取得一覧の書き方（<日付>・<証券コード>）にそろえる。"""
    from .freshness import norm_sheet
    s = norm_sheet(sheet)
    return re.sub(r"^\d{3}[0-9A-Z]_", "<証券コード>_", s)


def site_of(url="", mode=""):
    host = ""
    try:
        host = urlsplit(str(url or "")).hostname or ""
    except ValueError:
        host = ""
    for part, name in SITES:
        if host and (host == part or host.endswith("." + part) or part in host):
            return name
    return MODE_SITES.get(mode) or host or (MODES.get(mode, {}).get("label") or mode)


# ── 列の一覧（docs/取得一覧.md ＋ 実際に取れた表）──────────────────────────────
def _parse_doc(path):
    """docs/取得一覧.md の各モードの節から [(モード, シート名, [列…])] を作る。"""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().split("\n")
    except OSError:
        return rows
    cur = None
    for line in lines:
        m = re.match(r"^### (.+)（([a-z0-9_]+)）\s*$", line)
        if m:
            cur = m.group(2)
            continue
        if line.startswith("## ") or (line.startswith("### ") and not m):
            cur = None
            continue
        if cur is None or not line.startswith("| ") or line.startswith("|---") or line.startswith("| シート名"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not cells[0]:
            continue
        cols = [c.strip() for c in re.split(r"\s+/\s+", cells[1]) if c.strip() and c.strip() not in ("—", "-")]
        if cols:
            rows.append((cur, cells[0], cols))
    return rows


def catalog():
    """{(モード, シート): {"cols": [...], "from": "記録"|"取得一覧"}}。記録（実際に取れた列）を優先。"""
    with _LOCK:
        try:
            mt = os.path.getmtime(CATALOG_DOC)
        except OSError:
            mt = None
        if _CACHE["rows"] is None or _CACHE["mtime"] != mt:
            _CACHE["rows"], _CACHE["mtime"] = _parse_doc(CATALOG_DOC), mt
        doc = _CACHE["rows"]
    out = {(m, pattern(s)): {"cols": cols, "from": "取得一覧"} for m, s, cols in doc if m in MODES}
    try:
        from . import freshness
        for key, st in freshness.load_state().items():
            m, s = key.split("|", 1)
            if st.get("cols"):
                out[(m, pattern(s))] = {"cols": list(st["cols"]), "from": "記録", "day": st.get("day", ""),
                                        "example": st.get("example") or [], "name": st.get("name") or s}
    except Exception:
        pass
    return out


def _match_cols(src, dst, cmap):
    """src の列のうち、dst に同じ意味の列があるもの [(src列, dst列)]。"""
    dk = {}
    for c in dst:
        dk.setdefault(canon(c, cmap), c)
    out = []
    for c in src:
        k = canon(c, cmap)
        if k in dk:
            out.append((c, dk[k]))
    return out


def _num(v):
    s = str(v).replace(",", "").replace("円", "").replace("%", "").replace("％", "").strip()
    s = s.replace("+", "") if s.startswith("+") else s
    try:
        return float(s)
    except ValueError:
        return None


def _same(a, b):
    a, b = str(a).strip(), str(b).strip()
    if a == b:
        return True
    x, y = _num(a), _num(b)
    if x is not None and y is not None:
        return abs(x - y) <= max(abs(x), abs(y)) * 0.005 + 1e-9
    return _nk(a) == _nk(b)


def _code4(v):
    s = str(v).strip().upper()
    s = s.split(".")[0].split("/")[0]
    return s[:4] if len(s) >= 4 else s


def value_match(src_sample, dst_sample, pairs, cmap):
    """同じ証券コードの行で、同じ意味の列の値が同じだった割合。比べられなければ None。"""
    if not src_sample or not dst_sample:
        return None
    from .freshness import code_column
    sc, dc = code_column(src_sample["cols"]), code_column(dst_sample["cols"])
    if sc is None or dc is None:
        return None
    si = {c: i for i, c in enumerate(src_sample["cols"])}
    di = {c: i for i, c in enumerate(dst_sample["cols"])}
    drows = {}
    for r in dst_sample["rows"]:
        drows.setdefault(_code4(r[di[dc]]), r)
    pairs = [(a, b) for a, b in pairs if canon(a, cmap) != "証券コード" and a in si and b in di]
    same = total = codes = 0
    for r in src_sample["rows"]:
        d = drows.get(_code4(r[si[sc]]))
        if d is None:
            continue
        codes += 1
        for a, b in pairs:
            va, vb = r[si[a]], d[di[b]]
            if str(va).strip() in ("", "nan", "None", "-") or str(vb).strip() in ("", "nan", "None", "-"):
                continue
            total += 1
            same += _same(va, vb)
    if not total:
        return {"rate": None, "codes": codes, "values": 0}
    return {"rate": round(same * 100 / total), "codes": codes, "values": total}


def alternatives(mode, sheet, cols=None, top=3, cat=None):
    """代替えのファイルを列の一致の高い順に top 件。cols が無ければ一覧・記録から引く。"""
    cat = cat if cat is not None else catalog()
    cmap = _canon_map()
    sheet = pattern(sheet)
    cols = list(cols or (cat.get((mode, sheet)) or {}).get("cols") or [])
    if not cols:
        return []
    keyed = [c for c in cols if canon(c, cmap) not in ("証券コード", "銘柄名")]
    has_code = any(canon(c, cmap) == "証券コード" for c in cols)
    from . import freshness
    src_sample = freshness.load_sample(mode, sheet)
    found = []
    base = re.sub(r"_(デイ|ナイト|昼|夜|整形)$", "", sheet)
    curated = []
    for cm, rx, targets in CURATED:
        if cm == mode and re.search(rx, sheet):
            curated += [t for t in targets if t in cat and t not in curated and t != (mode, sheet)]
    for (m, s) in curated:
        dcols = cat[(m, s)].get("cols") or []
        pairs = _match_cols(cols, dcols, cmap)
        found.append((len(pairs) / len(cols), 99, m, s, pairs, cat[(m, s)]))
    for (m, s), info in cat.items():
        if ((m, s) == (mode, sheet) or (m, s) in curated or s.endswith("_整形")
                or MODES.get(m, {}).get("engine") in _DERIVED_ENGINES):
            continue
        if m == mode and re.sub(r"_(デイ|ナイト|昼|夜|整形)$", "", s) == base and m not in ("jax", "jpts", "kabutan_night"):
            continue                                    # 同じモードの同じ表の別名は代替えにしない
        dcols = info.get("cols") or []
        if has_code and not any(canon(c, cmap) == "証券コード" for c in dcols):
            continue                                    # 銘柄の表なら、銘柄で引ける表だけ
        pairs = _match_cols(cols, dcols, cmap)
        hit = [p for p in pairs if canon(p[0], cmap) not in ("証券コード", "銘柄名")]
        if len(hit) < 2 or len(pairs) * 100 < len(cols) * 34:
            continue
        found.append((len(pairs) / len(cols), len(hit), m, s, pairs, info))
    # 決めてある代替えを先に。あとは列の一致の高い順で、同じモードの別の表は最後
    found.sort(key=lambda x: (x[1] != 99, x[2] == mode, -x[0], -x[1],
                              MODES.get(x[2], {}).get("label", x[2]), x[3]))
    out = []
    for rate, _n, m, s, pairs, info in found[:top]:
        vm = value_match(src_sample, freshness.load_sample(m, info.get("name") or s), pairs, cmap)
        if vm is None:
            vtext = "値は比べられません（どちらかの表がまだ取れていません）"
        elif vm["rate"] is None:
            vtext = f"値は比べられません（同じ証券コードの行が {vm['codes']} 件で、比べる値がありません）"
        else:
            vtext = f"値の一致 {vm['rate']}%（同じ証券コード {vm['codes']} 件・比べた値 {vm['values']} 個）"
            sd = (src_sample or {}).get("day", "")
            dd = ((freshness.load_state().get(freshness.key_of(m, info.get("name") or s)) or {}).get("day") or "")
            if sd and dd and sd != dd:
                vtext += f"。取った日が違います（{sheet}：{sd}・{s}：{dd}）"
        out.append({
            "mode": m, "label": MODES.get(m, {}).get("label", m), "sheet": s, "site": site_of("", m),
            "col_rate": round(rate * 100), "col_hit": len(pairs), "col_all": len(cols),
            "cols": [f"{a}＝{b}" if a != b else a for a, b in pairs],
            "missing": [c for c in cols if c not in {a for a, _b in pairs}],
            "value": vm, "value_text": vtext, "curated": _n == 99,
            "text": (f"{MODES.get(m, {}).get('label', m)} の「{s}」（{site_of('', m)}）："
                     f"列の一致 {len(pairs)}/{len(cols)}（{round(rate * 100)}%）・{vtext}"),
        })
    return out


def describe(mode, sheet, source="", url="", reason="", cat=None):
    """エラー1件の説明（ファイル名・サイト名・URL・列のデータ内容・代替え）。"""
    from .utils import safe_sheet_name
    cat = cat if cat is not None else catalog()
    info = cat.get((mode, pattern(sheet))) or {}
    cols = list(info.get("cols") or [])
    example = list(info.get("example") or [])
    if example and len(example) >= len(cols):
        content = [f"{c}＝{v}" for c, v in zip(cols, example)]
        content_from = f"前に取れたとき（{info.get('day', '')}）の1行目"
    else:
        content = cols
        content_from = "docs/取得一覧.md の列" if info.get("from") == "取得一覧" else (
            "前に取れたときの列" if cols else "列が分かりません（前に取れたことが無く、取得一覧にもありません）")
    src = source or mode
    try:
        raw = f"{src}_{safe_sheet_name(sheet)}"
    except Exception:
        raw = f"{src}_{sheet}"
    alts = alternatives(mode, sheet, cols, cat=cat) if cols else []
    return {
        "mode": mode, "label": MODES.get(mode, {}).get("label", mode), "sheet": sheet,
        "file": f"原本 output/raw/<日付>/{raw}.<拡張子>・表 抽出roid君1号_{mode}_<日時>",
        "site": site_of(url, mode), "url": url, "reason": reason,
        "columns": content, "columns_from": content_from,
        "alternatives": alts,
        "alt_text": ("／".join(a["text"] for a in alts) if alts else "代わりになる表は見つかりませんでした"),
    }
