# -*- coding: utf-8 -*-
"""
時系列表の抽出。読み込み済みの同じページに対して、3つの方法を順に試す。
方法を切り替えても追加のアクセスは発生しない（理念1）。

  table : ページHTMLの <table> を「見出しの名前」で特定して読む
          （Yahooの株価時系列はサーバー側でHTMLに入っている。実物で確認済み）
  json  : ページに埋め込まれたJSON（__PRELOADED_STATE__ / __NEXT_DATA__）と、
          読み込み中に流れたJSON通信（横取り）から読む
          （信用残の表はJavaScriptが後から出すため、こちらが効く場面がある）
  dom   : 画面に表示されている <table> を、見出しの位置に従って読む（最後の手段）

【重要】どの方法でも、見出しで「株価の表か、信用残の表か」を必ず確かめる。
Yahooの信用残ページ（?styl=margin）は、JavaScriptが切り替える前は株価の表を出している。
列の位置だけで読むと、株価を信用残として保存してしまう（売残＝始値のようにずれる）。

ある方法が続けて失敗したら、自動で次の方法を優先に切り替える。
JSONで取れた値は、表でも読める場合は突き合わせ、食い違えばJSONを使わなくする。
"""

import io
import json
import re
from datetime import datetime, timedelta, timezone

import pandas as pd

from .utils import jp_date_to_iso, row_cells, to_num


class ExtractError(Exception):
    """その方法ではこのページから正しい行を取り出せなかった。"""


# ── 見出しの対応表 ────────────────────────────────────────────────────────
# 見出しは空白・改行・括弧内を消してから「完全一致」で比べる。
# 「調整後終値」には「終値」が含まれるので、部分一致にすると取り違える。
PRICE_HEAD = {
    "date": ("日付",),
    "open": ("始値",),
    "high": ("高値",),
    "low": ("安値",),
    "close": ("終値",),
    "volume": ("出来高",),
    "adj_close": ("調整後終値",),
}
MARGIN_HEAD = {
    "date": ("日付",),
    "sell": ("売残", "信用売残", "売り残", "売残高"),
    "buy": ("買残", "信用買残", "買い残", "買残高"),
    "sell_wow": ("売残前週比", "売残増減", "売前週比"),
    "buy_wow": ("買残前週比", "買残増減", "買前週比"),
    "ratio": ("信用倍率", "貸借倍率", "倍率"),
}
WOW_WORDS = ("前週比", "前週差", "増減")
REQUIRED = {"price": ("date", "close"), "margin": ("date", "sell", "buy")}


def _head(x):
    s = " ".join(str(v) for v in x) if isinstance(x, tuple) else str(x)
    s = re.sub(r"\.\d+$", "", s)            # pandas が重複見出しに付ける「.1」を外す
    s = re.sub(r"[（(].*?[)）]", "", s)
    return re.sub(r"\s+", "", s)


def map_headers(headers, kind):
    """見出しの並びから {項目: 列番号} を作る。必須項目が無ければ None。"""
    heads = [_head(h) for h in headers]
    table = PRICE_HEAD if kind == "price" else MARGIN_HEAD
    idx = {}
    for field, names in table.items():
        for i, h in enumerate(heads):
            if h in names and i not in idx.values():
                idx[field] = i
                break
    if kind == "margin":
        # 「前週比」が単独で2回出る表：1つ目を売残、2つ目を買残に割り当てる
        # （売残,前週比,買残,前週比 でも 売残,買残,前週比,前週比 でも同じ結果になる）
        wows = [i for i, h in enumerate(heads)
                if i not in idx.values() and any(w == h or h.endswith(w) for w in WOW_WORDS)]
        if len(wows) >= 2:
            idx.setdefault("sell_wow", wows[0])
            idx.setdefault("buy_wow", wows[1])
    if not all(k in idx for k in REQUIRED[kind]):
        return None
    return idx


# ── 検証（列の取り違えを捕まえる）──────────────────────────────────────────
def validate(rows, kind):
    rows = [r for r in rows if r.get("date")]
    if not rows:
        raise ExtractError("有効な行がありません")
    if len({r["date"] for r in rows}) != len(rows):
        rows = list({r["date"]: r for r in rows}.values())
    ok = 0
    for r in rows:
        if kind == "price":
            c, o, h, l = r.get("close"), r.get("open"), r.get("high"), r.get("low")
            if c is None:
                continue
            if c <= 0:
                raise ExtractError("終値が0以下（列の取り違え）")
            if h is not None and l is not None:
                if h < l:
                    raise ExtractError("高値が安値より小さい（列の取り違え）")
                for v in (o, c):
                    if v is not None and not (l - 1e-9 <= v <= h + 1e-9):
                        raise ExtractError("始値・終値が高値〜安値の範囲外（列の取り違え）")
            ok += 1
        else:
            s, b = r.get("sell"), r.get("buy")
            if s is None and b is None:
                continue
            if (s is not None and s < 0) or (b is not None and b < 0):
                raise ExtractError("残高が負の値（列の取り違え）")
            ok += 1
    if ok == 0:
        raise ExtractError("数値の入った行がありません")
    return rows


def _num(v):
    n = to_num(v)
    return float(n) if isinstance(n, (int, float)) and not pd.isna(n) else None


def _rows_from_cells(cells_list, idx):
    out = []
    for cells in cells_list:
        if not cells or len(cells) <= idx["date"]:
            continue
        d = jp_date_to_iso(str(cells[idx["date"]]))
        if not d:
            continue
        r = {"date": d}
        for f, i in idx.items():
            if f != "date":
                r[f] = _num(cells[i]) if i < len(cells) else None
        out.append(r)
    return out


# ── 方法1: HTMLの表を見出しで読む ───────────────────────────────────────────
def from_table(html, kind):
    try:
        tables = pd.read_html(io.StringIO(html), flavor="lxml", thousands=",")
    except (ValueError, ImportError) as e:
        raise ExtractError(f"表がありません（{e.__class__.__name__}）")
    for t in tables:
        idx = map_headers(list(t.columns), kind)
        if not idx:
            continue
        cells = [[None if pd.isna(v) else v for v in row] for row in t.itertuples(index=False)]
        rows = _rows_from_cells(cells, idx)
        if rows:
            return validate(rows, kind)
    raise ExtractError("見出しの一致する表がありません")


# ── 方法2: JSON（埋め込み＋横取りした通信）────────────────────────────────
EMBED_PATTERNS = (
    re.compile(r"__PRELOADED_STATE__\s*=\s*(\{.*?\})\s*;?\s*</script>", re.S),
    re.compile(r'<script[^>]*id="__NEXT_DATA__"[^>]*>\s*(\{.*?\})\s*</script>', re.S),
)
DATE_KEYS = ("date", "basedatetime", "datetime", "day", "tradedate", "ymd", "targetdate")


def embedded_json(html):
    out = []
    for rx in EMBED_PATTERNS:
        m = rx.search(html or "")
        if m:
            try:
                out.append(json.loads(m.group(1)))
            except json.JSONDecodeError:
                pass
    return out


def _json_date(v):
    if isinstance(v, (int, float)) and v > 0:
        sec = v / 1000 if v > 1e11 else v
        try:
            return datetime.fromtimestamp(sec, tz=timezone(timedelta(hours=9))).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(v, str):
        s = v.strip()
        m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
        if m:
            return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        if re.fullmatch(r"\d{8}", s):
            return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return None


def _json_num(v):
    if isinstance(v, dict):                       # {"price": 3043} のような入れ子
        nums = [x for x in v.values() if isinstance(x, (int, float, str))]
        v = nums[0] if len(nums) == 1 else None
    return _num(v)


PRICE_RULES = (
    ("adj_close", lambda k: "adj" in k),
    ("open", lambda k: "open" in k),
    ("high", lambda k: "high" in k),
    ("low", lambda k: "low" in k),
    ("close", lambda k: "close" in k and "adj" not in k),
    ("volume", lambda k: "volume" in k),
)
_CHG = ("change", "diff", "previous", "compare", "wow", "ratio_prev")
MARGIN_RULES = (
    ("sell_wow", lambda k: "sell" in k and any(w in k for w in _CHG)),
    ("buy_wow", lambda k: "buy" in k and any(w in k for w in _CHG)),
    ("sell", lambda k: "sell" in k and "ratio" not in k),
    ("buy", lambda k: "buy" in k and "ratio" not in k),
    ("ratio", lambda k: "ratio" in k or "rate" in k),
)


def _lists_of_dicts(obj, depth=0):
    if depth > 12:
        return
    if isinstance(obj, list):
        if len(obj) >= 2 and all(isinstance(x, dict) for x in obj[:5]):
            yield obj
        for x in obj[:50]:
            yield from _lists_of_dicts(x, depth + 1)
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _lists_of_dicts(v, depth + 1)


def _map_json_keys(sample, kind):
    keys = {k: str(k).lower() for k in sample.keys()}
    dkey = next((k for k, lk in keys.items()
                 if lk in DATE_KEYS or lk.endswith("date") or lk.endswith("datetime")), None)
    if not dkey:
        # 名前で見つからなければ「値が日付に見える」キーを日付列とみなす（名前非依存の保険）
        dkey = next((k for k in sample.keys() if _json_date(sample.get(k)) is not None), None)
    if not dkey:
        return None
    rules = PRICE_RULES if kind == "price" else MARGIN_RULES
    used, idx = {dkey}, {"date": dkey}
    for field, rule in rules:
        for k, lk in keys.items():
            if k not in used and rule(lk):
                idx[field] = k
                used.add(k)
                break
    need = ("close",) if kind == "price" else ("sell", "buy")
    if not all(f in idx for f in need):
        return None
    if kind == "price" and not any(f in idx for f in ("open", "high", "low")):
        return None
    return idx


def from_json(payloads, kind):
    errors = []
    for obj in payloads:
        for lst in _lists_of_dicts(obj):
            idx = _map_json_keys(lst[0], kind)
            if not idx:
                continue
            rows = []
            for item in lst:
                d = _json_date(item.get(idx["date"]))
                if not d:
                    continue
                r = {"date": d}
                for f, k in idx.items():
                    if f != "date":
                        r[f] = _json_num(item.get(k))
                rows.append(r)
            try:
                return validate(rows, kind)
            except ExtractError as e:
                errors.append(str(e))
    raise ExtractError("JSONに該当データがありません" + (f"（{errors[0]}）" if errors else ""))


# ── 方法3: 表示中の表を見出しの位置で読む ───────────────────────────────────
def from_dom(page, kind):
    if page is None:
        raise ExtractError("ページがありません")
    for t in page.locator("table").all():
        try:
            heads = [h.strip() for h in t.locator("th").all_inner_texts()]
        except Exception:
            continue
        idx = map_headers(heads, kind)
        if not idx:
            continue
        cells = [row_cells(tr) for tr in t.locator("tr").all()]
        rows = _rows_from_cells(cells, idx)
        if rows:
            return validate(rows, kind)
    raise ExtractError("見出しの一致する表が画面にありません")


# ── 切り替えの管理 ────────────────────────────────────────────────────────
class Chain:
    """方法を順に試し、続けて失敗した方法は後ろに回す。ジョブごとに1つ持つ。"""

    def __init__(self, job, order=("table", "json", "dom"), switch_after=3):
        self.job = job
        self.order = {"price": list(order), "margin": list(order)}
        self.fails = {}
        self.switch_after = max(1, int(switch_after))
        self.json_disabled = {"price": False, "margin": False}
        self.json_checked = {"price": False, "margin": False}
        self.stats = {}

    def _call(self, name, kind, html, page, sniffed):
        if name == "table":
            return from_table(html, kind)
        if name == "json":
            if self.json_disabled[kind]:
                raise ExtractError("照合で食い違ったため使用停止中")
            return from_json(embedded_json(html) + list(sniffed or []), kind)
        return from_dom(page, kind)

    def _fail(self, name, kind):
        key = (kind, name)
        self.fails[key] = self.fails.get(key, 0) + 1
        order = self.order[kind]
        if self.fails[key] == self.switch_after and order[0] == name and len(order) > 1:
            order.remove(name)
            order.append(name)
            self.job.log("warn", f"抽出方式を自動切替（{kind}）: {name} が{self.switch_after}回続けて失敗"
                                 f" → 以後 {order[0]} を優先")

    def _cross_check(self, kind, rows, html):
        """JSONの結果を、読めるなら表の結果と突き合わせる。1回だけ行う。"""
        self.json_checked[kind] = True
        try:
            ref = {r["date"]: r for r in from_table(html, kind)}
        except ExtractError:
            return rows                           # 表で読めないときは確かめようがない
        key = "close" if kind == "price" else "buy"
        common = [r for r in rows if r["date"] in ref]
        bad = [r for r in common if r.get(key) is not None and ref[r["date"]].get(key) is not None
               and abs(r[key] - ref[r["date"]][key]) > 1e-6 * max(1.0, abs(ref[r["date"]][key]))]
        if common and bad:
            self.json_disabled[kind] = True
            self.job.log("warn", f"JSONの値が表と食い違ったため、以後JSONを使いません（{kind}）")
            return list(ref.values())
        return rows

    def run(self, kind, html, page=None, sniffed=None):
        errors = []
        for name in list(self.order[kind]):
            try:
                rows = self._call(name, kind, html, page, sniffed)
            except Exception as e:
                errors.append(f"{name}: {e}")
                self._fail(name, kind)
                continue
            self.fails[(kind, name)] = 0
            if name == "json" and not self.json_checked[kind]:
                rows = self._cross_check(kind, rows, html)
            self.stats[(kind, name)] = self.stats.get((kind, name), 0) + 1
            return rows, name
        raise ExtractError(" / ".join(errors))

    def summary(self):
        return {f"{k}:{n}": c for (k, n), c in self.stats.items()}
