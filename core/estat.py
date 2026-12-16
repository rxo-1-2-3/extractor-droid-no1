# -*- coding: utf-8 -*-
"""e-Stat（政府統計の総合窓口）— 国の統計を API で取る（estat モード）。

取得先（公式・無料。アプリケーションID は e-Stat の API 利用登録で無料で取る）：
  統計データ取得 API 3.0（JSON）
  https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData?appId=…&statsDataId=…&（絞り込み）

何を取るかは estat_queries に1行ずつ書く（`名前=statsDataId=統計表ID&絞り込み…`。`#` はコメント）。
既定は 2025年基準 消費者物価指数（統計表ID 0004052037。e-Stat の API お知らせ 2026-07-10）の全国。
統計表ID は基準改定で変わる（例：2020年基準の 0003427113 は 2026年12月分まで）。

応答の読み方（API 仕様 3.0）：
  RESULT.STATUS 0＝正常、1＝該当データなし、100以上＝エラー（100 は認証失敗）
  STATISTICAL_DATA.RESULT_INF.NEXT_KEY があれば続きがある（次は startPosition に入れる）
  CLASS_INF.CLASS_OBJ（@id・@name・CLASS[@code・@name・@unit]）で、VALUE の @tab・@cat01…・@area・@time を名前にする
  VALUE の値は "$"、NOTE（@char）は「-」「…」など記号の意味

注意：
  - アプリケーションID は URL に入るが、ログ・取得記録・原本の来歴には書かない（伏せた URL を残す）。
  - 1回で最大 10万件。estat_max_pages（既定5）ページで打ち切る（打ち切ったらログと取得記録に残す）。
  - 1.5秒のホスト別ゲート・403/429 で停止・一時的なエラーは1回だけ取り直す（bulk.fetch_public_url）。
"""
import json
import urllib.parse

import pandas as pd

from . import bulk, manifest
from .chunk import ServerHTTPError
from .utils import safe_sheet_name

API = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData"

DEFAULT_QUERIES = "消費者物価指数_全国=statsDataId=0004052037&cdArea=00000"

# VALUE の属性の並び（あるものだけ使う）
_DIMS = ["tab"] + [f"cat{i:02d}" for i in range(1, 16)] + ["area", "time"]


def parse_queries(text):
    """`名前=statsDataId=…&…` の行 → [(名前, {パラメータ})]。appId・limit などは足さない（こちらで付ける）。"""
    out = []
    for line in str(text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        label, query = s.split("=", 1)
        params = dict(urllib.parse.parse_qsl(query.strip(), keep_blank_values=False))
        for drop in ("appId", "startPosition", "limit"):
            params.pop(drop, None)
        if not params.get("statsDataId"):
            continue
        out.append((label.strip() or params["statsDataId"], params))
    return out


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _text(v):
    """{"@code":…, "$": "文字"} でも "文字" でも文字にする。"""
    if isinstance(v, dict):
        return str(v.get("$", "") or "")
    return "" if v is None else str(v)


def class_maps(stat):
    """CLASS_INF → {次元: (名前, {コード: (名前, 単位)})}。"""
    maps = {}
    objs = _as_list(((stat.get("CLASS_INF") or {}).get("CLASS_OBJ")))
    for obj in objs:
        dim = obj.get("@id")
        if not dim:
            continue
        codes = {}
        for c in _as_list(obj.get("CLASS")):
            codes[str(c.get("@code"))] = (str(c.get("@name") or ""), str(c.get("@unit") or ""))
        maps[dim] = (str(obj.get("@name") or dim), codes)
    return maps


def to_rows(stat, maps):
    """DATA_INF.VALUE → 行のリスト（次元はコードと名前の2列ずつ）。"""
    data = stat.get("DATA_INF") or {}
    notes = {str(n.get("@char")): _text(n) for n in _as_list(data.get("NOTE")) if isinstance(n, dict)}
    rows = []
    for v in _as_list(data.get("VALUE")):
        if not isinstance(v, dict):
            continue
        r = {}
        unit = v.get("@unit") or ""
        for dim in _DIMS:
            code = v.get(f"@{dim}")
            if code is None:
                continue
            name, codes = maps.get(dim, (dim, {}))
            label, cunit = codes.get(str(code), ("", ""))
            r[f"{name}_コード"] = code
            r[name] = label
            unit = unit or cunit
        value = v.get("$")
        r["単位"] = unit
        r["値"] = bulk.to_num(value) if value not in notes else None
        r["値の記号"] = notes.get(str(value), "") if value in notes else ""
        if v.get("@annotation"):
            r["注釈"] = v.get("@annotation")
        rows.append(r)
    return rows


def table_info(stat, label, total, pages, cut):
    t = stat.get("TABLE_INF") or {}
    return {
        "名前": label,
        "統計表ID": t.get("@id", ""),
        "統計名": _text(t.get("STAT_NAME")),
        "作成機関": _text(t.get("GOV_ORG")),
        "提供統計名": _text(t.get("STATISTICS_NAME")),
        "表題": _text(t.get("TITLE")),
        "周期": _text(t.get("CYCLE")),
        "調査年月": _text(t.get("SURVEY_DATE")),
        "公開日": _text(t.get("OPEN_DATE")),
        "更新日": _text(t.get("UPDATED_DATE")),
        "該当件数": total,
        "取ったページ数": pages,
        "打ち切り": "あり（estat_max_pages）" if cut else "",
    }


def _url(params, app_id, start):
    q = dict(params)
    q.update({"limit": 100000, "startPosition": start, "metaGetFlg": "Y", "cntGetFlg": "N",
              "explanationGetFlg": "N", "annotationGetFlg": "Y", "replaceSpChars": 0})
    shown = f"{API}?{urllib.parse.urlencode(q)}"
    q["appId"] = app_id
    return f"{API}?{urllib.parse.urlencode(q)}", shown


def _get(url):
    try:
        return bulk.fetch_public_url(url, timeout=90)
    except bulk._PublicHTTPError as e:          # 5xx・404 はアクセス制限ではない
        raise ServerHTTPError(e.status) from e


def fetch_estat(job):
    app_id = str(job.opts.get("estat_app_id") or "").strip()
    if not app_id:
        msg = "e-Stat のアプリケーションID（estat_app_id）が未設定です。e-Stat の API 利用登録で無料で取れます"
        job.log("warn", msg)
        manifest.failed("e-Stat", reason="アプリケーションID未設定", source="e-Stat")
        return {"e-Stat": pd.DataFrame([{"結果": "アプリケーションID未設定", "説明": msg}])}
    queries = parse_queries(job.opts.get("estat_queries") or DEFAULT_QUERIES)
    if not queries:
        job.log("warn", "e-Stat：estat_queries に取る統計が1行もありません（例：" + DEFAULT_QUERIES + "）")
        return {"e-Stat": pd.DataFrame([{"結果": "取る統計なし", "説明": "estat_queries を書いてください"}])}
    try:
        max_pages = max(1, int(job.opts.get("estat_max_pages", 5) or 5))
    except (TypeError, ValueError):
        max_pages = 5

    job.total = len(queries)
    job.log("info", f"e-Stat：{len(queries)} 件の統計を取ります（公式API・1.5秒間隔・IDは記録に残しません）")
    sheets, infos = {}, []
    for i, (label, params) in enumerate(queries, 1):
        if job.stop_flag.is_set():
            break
        job.current = f"e-Stat {label}"
        rows, maps, stat0, start, pages, total, cut = [], {}, {}, 1, 0, 0, False
        problem = ""
        while True:
            url, shown = _url(params, app_id, start)
            try:
                raw = _get(url)
            except RuntimeError as e:                    # 403・429：理念1で全部止める
                job.log("error", f"e-Stat：{label} でアクセス制限を検知（{job.redact(e)}）。取得を止めます")
                manifest.failed(label, reason=job.redact(e), source="e-Stat", url=shown)
                job.done = i
                if infos or sheets:
                    sheets["e-Stat_統計表"] = pd.DataFrame(infos)
                return sheets or {"e-Stat": pd.DataFrame([{"結果": "停止", "説明": job.redact(e)}])}
            except Exception as e:
                problem = job.redact(e)
                break
            try:
                obj = json.loads(raw.decode("utf-8-sig", errors="replace") or "{}")
            except Exception as e:
                problem = f"JSONとして読めません（{e}）"
                break
            body = obj.get("GET_STATS_DATA") or {}
            result = body.get("RESULT") or {}
            status = int(result.get("STATUS", 999) if str(result.get("STATUS", "")).isdigit() else 999)
            if status == 1:                              # 該当データなし（異常ではない）
                break
            if status >= 100:
                problem = f"STATUS {status}：{result.get('ERROR_MSG', '')}"
                break
            stat = body.get("STATISTICAL_DATA") or {}
            if not stat0:
                stat0 = stat
                maps = class_maps(stat)
            bulk._save_raw("estat", f"{label}_{pages + 1:02d}", ".json", raw,
                           len(_as_list((stat.get("DATA_INF") or {}).get("VALUE"))),
                           source_url=shown, job=job)
            rows.extend(to_rows(stat, maps))
            pages += 1
            info = stat.get("RESULT_INF") or {}
            total = int(info.get("TOTAL_NUMBER") or len(rows) or 0)
            nxt = info.get("NEXT_KEY")
            if not nxt:
                break
            if pages >= max_pages:
                cut = True
                break
            start = int(nxt)
        if problem:
            job.log("warn", f"e-Stat：{label} が取れませんでした（{problem}）")
            manifest.failed(label, reason=problem, source="e-Stat", url=_url(params, "", 1)[1])
        elif not rows:
            job.log("warn", f"e-Stat：{label} は該当データなし（統計表IDや絞り込みのコードを確かめてください）")
            manifest.none_today(label, reason="該当データなし", source="e-Stat", url=_url(params, "", 1)[1])
        else:
            if cut:
                job.log("warn", f"e-Stat：{label} は {pages} ページ（{len(rows):,} 件）で打ち切りました"
                                f"（全 {total:,} 件。estat_max_pages で増やせます）")
                manifest.failed(f"{label}_続き", reason=f"{pages}ページで打ち切り（全{total}件）",
                                source="e-Stat", url=_url(params, "", 1)[1])
            sheets[safe_sheet_name(f"e-Stat_{label}")] = pd.DataFrame(rows)
            job.log("info", f"e-Stat：{label} {len(rows):,} 件")
        infos.append(table_info(stat0, label, total, pages, cut) if stat0 else
                     {"名前": label, "統計表ID": params.get("statsDataId", ""),
                      "結果": problem or "該当データなし"})
        job.done = i
        job.rows = sum(len(d) for d in sheets.values())
    sheets["e-Stat_統計表"] = pd.DataFrame(infos)
    return sheets
