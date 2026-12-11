# -*- coding: utf-8 -*-
"""JPX ファイルカタログ（配布ファイル一覧）を使った「日付指定ダウンロード」。

カタログ core/data/jpx_catalog.csv は www.jpx.co.jp が配布するファイルの目録
（ファイル名・URL・更新日時・サイズ・種別・日本語の内容説明）。これを索引として

  * ほしい日付（または範囲）の配布ファイルが「あれば」取得する
  * 内容説明から「なんのデータか」を分類名で示す
  * 種類（分類）ごとに必要／不要をチェックで選ばせる

を行う。ダウンロードは原則「カタログに実在が確認できている正確なURL」を叩くため確実。
JPX は多くのファイルを公開のたびに別の -att ハッシュ階層へ置くため（日付でURLを
組み立てても別フォルダになり外れる）、カタログに無い日付のURL“推測”は、フォルダが
全期間一定の種類に限って「試行」として提供する。
理念1：公式(jpx.co.jp)のみ・取得間隔はSLEEP_FLOOR厳守・取得済みはスキップ。
"""

import csv
import os
import re
from datetime import date, timedelta
from urllib.parse import urlsplit

from .settings import BASE_DIR

CATALOG_CSV = os.path.join(BASE_DIR, "core", "data", "jpx_catalog.csv")

# ファイル名に埋め込まれる日付パターン
_D8 = r"20\d{2}(?:0\d|1[0-2])(?:[0-2]\d|3[01])"          # YYYYMMDD
_D8_RE = re.compile(r"(?<!\d)(" + _D8 + r")(?!\d)")
_RANGE_RE = re.compile(r"(?<!\d)(" + _D8 + r")[-_]?(" + _D8 + r")(?!\d)")
_YYYYMM_RE = re.compile(r"(?<!\d)(20\d{2})(0\d|1[0-2])(?!\d)")
_YYMM_RE = re.compile(r"(?<!\d)(\d{2})(0\d|1[0-2])(?!\d)")
# 6桁の年月日（YYMMDD）。安定操作届出書 8103-260303.pdf・空売り集計 261211-m.pdf・
#  裁定取引 261209.xls など。これが無いと 4桁の証券コード（8103）を YYMM と読み、
#  「2081年3月」になっていた（2026-12-12に直した）。
_YYMMDD_RE = re.compile(r"(?<!\d)(\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")

_CACHE = {}


def _iso(d8):
    return f"{d8[0:4]}-{d8[4:6]}-{d8[6:8]}"


def _short_cat(desc):
    """内容説明の先頭（丸括弧より前）を分類名として使う。"""
    return re.sub(r"[（(].*$", "", str(desc)).strip() or "その他"


def _month_end(y, mo):
    nxt = date(y + (mo == 12), (mo % 12) + 1, 1)
    return (nxt - timedelta(days=1)).isoformat()


def _tokenize(name):
    """ファイル名から日付を取り除いてテンプレート化する。
    返り値: (template, kind, dates)  kind: range / single / monthly / none。"""
    m = _RANGE_RE.search(name)
    if m:
        tmpl = name[:m.start()] + "{d}" + name[m.end(1):m.start(2)] + "{d2}" + name[m.end():]
        return tmpl, "range", [_iso(m.group(1)), _iso(m.group(2))]
    m = _D8_RE.search(name)
    if m:
        return name[:m.start()] + "{d}" + name[m.end():], "single", [_iso(m.group(1))]
    m = _YYYYMM_RE.search(name)
    if m:
        return (name[:m.start()] + "{ym}" + name[m.end():], "monthly",
                [_month_end(int(m.group(1)), int(m.group(2)))])
    m = _YYMMDD_RE.search(name)
    if m:
        return (name[:m.start()] + "{d6}" + name[m.end():], "single",
                [f"20{m.group(1)}-{m.group(2)}-{m.group(3)}"])
    m = _YYMM_RE.search(name)
    if m:
        return (name[:m.start()] + "{ym2}" + name[m.end():], "monthly",
                [_month_end(2000 + int(m.group(1)), int(m.group(2)))])
    return name, "none", []


def _ext(name):
    b = os.path.basename(name)
    return b[b.rfind("."):].lower() if "." in b else ""


def load_catalog():
    """カタログを読み、公式(jpx.co.jp)でURLを持つ行だけ返す。日付を付与して返す。"""
    if _CACHE.get("rows") is not None:
        return _CACHE["rows"]
    rows = []
    if os.path.exists(CATALOG_CSV):
        with open(CATALOG_CSV, encoding="utf-8", newline="") as f:
            rd = csv.reader(f)
            next(rd, None)
            for r in rd:
                if len(r) < 2:
                    continue
                name, url = (r[0] or "").strip(), (r[1] or "").strip()
                if not url.lower().startswith("http"):
                    continue
                if urlsplit(url).netloc != "www.jpx.co.jp":     # 理念1：公式のみ
                    continue
                tmpl, kind, dates = _tokenize(name)
                rows.append({
                    "name": name, "url": url,
                    "updated": r[2].strip() if len(r) > 2 else "",
                    "size": r[3].strip() if len(r) > 3 else "",
                    "ftype": r[4].strip() if len(r) > 4 else "",
                    "desc": r[5].strip() if len(r) > 5 else "",
                    "ext": _ext(name), "tmpl": tmpl, "kind": kind,
                    "date": dates[0] if dates else "",
                    "date_to": dates[1] if len(dates) > 1 else "",
                    "category": _short_cat(r[5] if len(r) > 5 else ""),
                })
    _CACHE["rows"] = rows
    return rows


def _stable_templates():
    """全期間を通じて -att フォルダが1つだけ＝日付差し替えで組み立てても当たる種類。"""
    if _CACHE.get("stable") is not None:
        return _CACHE["stable"]
    from collections import defaultdict
    g = defaultdict(lambda: {"dirs": set(), "dates": set()})
    for r in load_catalog():
        if r["kind"] in ("none", "range"):
            continue
        g[r["tmpl"]]["dirs"].add(os.path.dirname(r["url"]))
        g[r["tmpl"]]["dates"].add(r["date"])
    stable = {k for k, v in g.items() if len(v["dirs"]) == 1 and len(v["dates"]) >= 2}
    _CACHE["stable"] = stable
    return stable


def list_categories():
    """分類（＝なんのデータか）ごとに件数・拡張子・日付範囲をまとめて返す。
    UIの「必要／不要」チェックリスト用。"""
    from collections import defaultdict
    agg = defaultdict(lambda: {"count": 0, "exts": set(), "dmin": "", "dmax": "",
                               "desc": "", "dated": 0})
    for r in load_catalog():
        a = agg[r["category"]]
        a["count"] += 1
        if r["ext"]:
            a["exts"].add(r["ext"])
        if r["date"]:
            a["dated"] += 1
            a["dmin"] = r["date"] if not a["dmin"] else min(a["dmin"], r["date"])
            a["dmax"] = max(a["dmax"], r["date"])
        if not a["desc"]:
            a["desc"] = r["desc"]
    out = [{"category": k, "count": v["count"], "dated": v["dated"],
            "exts": sorted(v["exts"]), "dmin": v["dmin"], "dmax": v["dmax"],
            "desc": v["desc"]} for k, v in agg.items()]
    out.sort(key=lambda x: (-x["count"], x["category"]))
    return out


def search_catalog(dfrom=None, dto=None, query="", categories=None, limit=4000):
    """カタログに実在が確認できているファイルを、日付範囲・分類・語で絞って返す（通信なし）。
    これがダウンロード計画そのもの（正確なURLを持つ）。"""
    q = (query or "").strip().lower()
    cats = set(categories) if categories else None
    hits = []
    for r in load_catalog():
        if cats and r["category"] not in cats:
            continue
        if dfrom or dto:
            if not r["date"]:
                continue
            if dfrom and r["date"] < dfrom:
                continue
            if dto and r["date"] > dto:
                continue
        if q and q not in r["desc"].lower() and q not in r["name"].lower():
            continue
        hits.append({"name": r["name"], "url": r["url"], "date": r["date"],
                     "category": r["category"], "desc": r["desc"],
                     "ext": r["ext"], "ftype": r["ftype"], "size": r["size"],
                     "updated": r["updated"], "mode": "catalog"})
        if len(hits) >= limit:
            break
    hits.sort(key=lambda r: (r["date"], r["category"]), reverse=True)
    return hits


def _fill(url_template, d):
    return (url_template.replace("{d}", d.strftime("%Y%m%d"))
            .replace("{d6}", d.strftime("%y%m%d"))
            .replace("{ym}", d.strftime("%Y%m"))
            .replace("{ym2}", d.strftime("%y%m")))


def construct_plan(dfrom, dto, categories=None, business_only=True):
    """カタログに無い日付向け：-attフォルダが一定の種類だけ、日付を差し替えてURLを作る。
    当たるとは限らないため mode='試行'。range/none やフォルダ変動型は対象外。"""
    from .utils import is_business_day

    stable = _stable_templates()
    cats = set(categories) if categories else None
    d0, d1 = date.fromisoformat(dfrom), date.fromisoformat(dto)
    if d1 < d0:
        d0, d1 = d1, d0

    # 種類ごとの URLテンプレート（フォルダ＋ファイル名テンプレ）と既知日付
    reps = {}
    for r in load_catalog():
        if r["tmpl"] not in stable:
            continue
        if cats and r["category"] not in cats:
            continue
        base = os.path.basename(r["url"])
        if not r["url"].endswith(base):
            continue
        ut = r["url"][: len(r["url"]) - len(base)] + r["tmpl"]
        reps.setdefault(r["tmpl"], {"ut": ut, "kind": r["kind"],
                                    "cat": r["category"], "desc": r["desc"],
                                    "known": set()})
        reps[r["tmpl"]]["known"].add(r["date"])

    plan, seen_m = [], set()
    for info in reps.values():
        d = d0
        while d <= d1:
            if info["kind"] == "monthly":
                me = _month_end(d.year, d.month)
                if me in seen_m or me in info["known"]:
                    d += timedelta(days=1)
                    continue
                seen_m.add(me)
                url, when = _fill(info["ut"], date.fromisoformat(me)), me
            else:
                if business_only and not is_business_day(d):
                    d += timedelta(days=1)
                    continue
                if d.isoformat() in info["known"]:
                    d += timedelta(days=1)
                    continue
                url, when = _fill(info["ut"], d), d.isoformat()
            plan.append({"name": os.path.basename(url), "url": url, "date": when,
                         "category": info["cat"], "desc": info["desc"],
                         "ext": _ext(url), "ftype": "", "size": "",
                         "updated": "", "mode": "試行"})
            d += timedelta(days=1)
    plan.sort(key=lambda p: (p["date"], p["category"]))
    return plan
