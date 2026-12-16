# -*- coding: utf-8 -*-
"""EDINET（金融庁の電子開示）— 大量保有・公開買付（TOB）・自社株買いの書類を日付ごとに一覧にする（edinet モード）。

取得先（公式・無料。APIキーは金融庁のEDINETで登録して無料で取る）：
  - 書類一覧API v2：https://api.edinet-fsa.go.jp/api/v2/documents.json?date=YYYY-MM-DD&type=2&Subscription-Key=…
    その日に出た全書類の一覧（提出者・書類の種類・発行会社・対象会社など）。1日1回の呼び出し。
  - EDINETコードリスト：https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip
    EDINETコード → 証券コード・会社名の対応（キー不要。Shift_JIS の CSV）。

書類種別コード（docTypeCode。EDINET API 仕様書 Version 2）：
  220・230 自己株券買付状況報告書（と訂正）
  240〜280 公開買付届出書・訂正・撤回届出書・公開買付報告書・訂正
  290・300 意見表明報告書（と訂正）、310・320 対質問回答報告書（と訂正）、330・340 別途買付け禁止の特例の申出書
  350・360 大量保有報告書・変更報告書（と訂正）

注意：
  - 自社株買いや TOB を一番早く知らせるのは TDnet の適時開示（tdnet モード）。EDINET は法律で出す書類で、後から出る。
  - 当日の一覧は日本時間 8 時 30 分過ぎから約1分ごとに更新される（EDINET API 仕様書）。
  - APIキーは URL に入るが、ログ・取得記録・原本の来歴には書かない（キーを伏せた URL を残す）。
  - 1.5秒のホスト別ゲート・403/429 で停止・一時的なエラーは1回だけ取り直す（bulk.fetch_public_url）。
"""
import csv
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pandas as pd

from . import bulk, manifest

API = "https://api.edinet-fsa.go.jp/api/v2/documents.json"
CODELIST_URL = "https://disclosure2dl.edinet-fsa.go.jp/searchdocument/codelist/Edinetcode.zip"
JST = timezone(timedelta(hours=9))

DOC_TYPES = {
    "010": "有価証券通知書", "020": "変更通知書（有価証券通知書）", "030": "有価証券届出書",
    "040": "訂正有価証券届出書", "050": "届出の取下げ願い", "060": "発行登録通知書",
    "070": "変更通知書（発行登録通知書）", "080": "発行登録書", "090": "訂正発行登録書",
    "100": "発行登録追補書類", "110": "発行登録取下届出書", "120": "有価証券報告書",
    "130": "訂正有価証券報告書", "135": "確認書", "136": "訂正確認書", "140": "四半期報告書",
    "150": "訂正四半期報告書", "160": "半期報告書", "170": "訂正半期報告書", "180": "臨時報告書",
    "190": "訂正臨時報告書", "200": "親会社等状況報告書", "210": "訂正親会社等状況報告書",
    "220": "自己株券買付状況報告書", "230": "訂正自己株券買付状況報告書", "235": "内部統制報告書",
    "236": "訂正内部統制報告書", "240": "公開買付届出書", "250": "訂正公開買付届出書",
    "260": "公開買付撤回届出書", "270": "公開買付報告書", "280": "訂正公開買付報告書",
    "290": "意見表明報告書", "300": "訂正意見表明報告書", "310": "対質問回答報告書",
    "320": "訂正対質問回答報告書", "330": "別途買付け禁止の特例を受けるための申出書",
    "340": "訂正別途買付け禁止の特例を受けるための申出書", "350": "大量保有報告書",
    "360": "訂正大量保有報告書", "370": "基準日の届出書", "380": "変更の届出書",
}

# 種類ごとのシート（書類一覧から抜き出す）
GROUPS = (
    ("EDINET_大量保有", ("350", "360")),
    ("EDINET_公開買付", ("240", "250", "260", "270", "280", "290", "300", "310", "320", "330", "340")),
    ("EDINET_自己株買付", ("220", "230")),
)

_WITHDRAWAL = {"0": "", "1": "取下書", "2": "取り下げられた書類"}
_LEGAL = {"0": "閲覧期間満了", "1": "縦覧中", "2": "延長期間中"}

COLUMNS = (
    "提出日", "提出日時", "書類の種類", "書類種別コード", "提出書類", "証券コード", "関係する会社",
    "提出者", "提出者の証券コード", "提出者EDINETコード",
    "発行会社", "発行会社の証券コード", "発行会社EDINETコード",
    "対象会社", "対象会社の証券コード", "対象EDINETコード",
    "書類管理番号", "親書類の書類管理番号", "期間（自）", "期間（至）",
    "取下げ", "縦覧", "XBRLあり", "PDFあり", "CSVあり",
)


def _code4(code):
    """5桁の証券コード（末尾0）→ 4桁。英字入りコード（130A0）も同じ。空ならそのまま空。"""
    s = str(code or "").strip()
    if len(s) == 5 and s.endswith("0"):
        return s[:4]
    return s


def parse_codelist(raw):
    """EDINETコードリスト（zip の中の Shift_JIS CSV）→ {EDINETコード: (証券コード4桁, 提出者名)}。"""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        name = next((n for n in zf.namelist() if n.lower().endswith(".csv")), None)
        if not name:
            return {}
        text = zf.read(name).decode("cp932", errors="replace")
    lines = text.splitlines()
    # 1行目は「ダウンロード実行日,…」。見出しは「ＥＤＩＮＥＴコード」で始まる行
    start = next((i for i, ln in enumerate(lines[:5]) if "ＥＤＩＮＥＴコード" in ln or "EDINETコード" in ln), None)
    if start is None:
        return {}
    out = {}
    for row in csv.DictReader(lines[start:]):
        ec = (row.get("ＥＤＩＮＥＴコード") or row.get("EDINETコード") or "").strip()
        if ec:
            out[ec] = (_code4(row.get("証券コード")), (row.get("提出者名") or "").strip())
    return out


def _flag(v):
    return "あり" if str(v or "") == "1" else ""


def to_rows(results, codes, day):
    """書類一覧API の results → 行のリスト。"""
    rows = []
    for r in results or []:
        t = str(r.get("docTypeCode") or "")
        issuer = str(r.get("issuerEdinetCode") or "")
        subject = str(r.get("subjectEdinetCode") or "")
        filer_code = _code4(r.get("secCode"))
        i_code, i_name = codes.get(issuer, ("", "")) if issuer else ("", "")
        s_code, s_name = codes.get(subject, ("", "")) if subject else ("", "")
        # どの会社の話か：大量保有は発行会社、TOB は対象会社、自社株買いは提出者
        if i_code or issuer:
            key_code, key_name = i_code, i_name
        elif s_code or subject:
            key_code, key_name = s_code, s_name
        else:
            key_code, key_name = filer_code, str(r.get("filerName") or "")
        rows.append({
            "提出日": day,
            "提出日時": r.get("submitDateTime") or "",
            "書類の種類": DOC_TYPES.get(t, t),
            "書類種別コード": t,
            "提出書類": r.get("docDescription") or "",
            "証券コード": key_code,
            "関係する会社": key_name,
            "提出者": r.get("filerName") or "",
            "提出者の証券コード": filer_code,
            "提出者EDINETコード": r.get("edinetCode") or "",
            "発行会社": i_name,
            "発行会社の証券コード": i_code,
            "発行会社EDINETコード": issuer,
            "対象会社": s_name,
            "対象会社の証券コード": s_code,
            "対象EDINETコード": subject,
            "書類管理番号": r.get("docID") or "",
            "親書類の書類管理番号": r.get("parentDocID") or "",
            "期間（自）": r.get("periodStart") or "",
            "期間（至）": r.get("periodEnd") or "",
            "取下げ": _WITHDRAWAL.get(str(r.get("withdrawalStatus") or "0"), str(r.get("withdrawalStatus") or "")),
            "縦覧": _LEGAL.get(str(r.get("legalStatus") or ""), str(r.get("legalStatus") or "")),
            "XBRLあり": _flag(r.get("xbrlFlag")),
            "PDFあり": _flag(r.get("pdfFlag")),
            "CSVあり": _flag(r.get("csvFlag")),
        })
    return rows


def target_days(opts, now=None):
    """取りに行く日付（新しい順）。edinet_days 日ぶん（今日を含む）。"""
    now = now or datetime.now(JST)
    try:
        n = int((opts or {}).get("edinet_days", 3) or 3)
    except (TypeError, ValueError):
        n = 3
    n = max(1, min(n, 31))
    return [(now.date() - timedelta(days=i)).isoformat() for i in range(n)]


def _api_url(day, key):
    return f"{API}?date={day}&type=2&Subscription-Key={key}"


def _shown_url(day):
    """ログ・取得記録・原本の来歴に残す URL（キーを伏せる）。"""
    return f"{API}?date={day}&type=2"


def _check(obj):
    """書類一覧APIの応答の異常を文で返す（正常なら空）。"""
    if not isinstance(obj, dict):
        return "応答がJSONの形ではありません"
    if "StatusCode" in obj and str(obj.get("StatusCode")) != "200":    # キーが違う・無いとき
        return f"{obj.get('StatusCode')}: {str(obj.get('message') or '')[:200]}"
    meta = obj.get("metadata") or {}
    status = str(meta.get("status") or "200")
    if status != "200":
        return f"{status}: {str(meta.get('message') or '')[:200]}"
    return ""


def fetch_edinet(job):
    key = str(job.opts.get("edinet_api_key") or "").strip()
    if not key:
        msg = "EDINET の APIキー（edinet_api_key）が未設定です。EDINET の API 利用登録で無料で取れます"
        job.log("warn", msg)
        manifest.failed("EDINET", reason="APIキー未設定", source="EDINET")
        return {"EDINET": pd.DataFrame([{"結果": "APIキー未設定", "説明": msg}])}

    days = target_days(job.opts)
    job.total = len(days) + 1
    job.log("info", f"EDINET：{days[-1]}〜{days[0]} の {len(days)} 日ぶんの書類一覧を取ります"
                    "（公式API・1.5秒間隔・キーは記録に残しません）")

    # EDINETコード → 証券コード（キー不要）
    codes = {}
    try:
        raw = bulk.fetch_public_url(CODELIST_URL, timeout=60)
        codes = parse_codelist(raw)
        bulk._save_raw("edinet", "EDINETコードリスト", ".zip", raw, len(codes),
                       source_url=CODELIST_URL, job=job)
        job.log("info", f"EDINET：コードリスト {len(codes):,} 社")
    except bulk._PublicHTTPError as e:          # 404・5xx など（アクセス制限ではない）
        job.log("warn", f"EDINET：コードリストが取れませんでした（{e}）。証券コードの列は空になります")
        manifest.failed("EDINETコードリスト", reason=str(e), source="EDINET", url=CODELIST_URL)
    except RuntimeError as e:                   # 403・429：理念1で止める
        job.log("error", f"EDINET：コードリストでアクセス制限を検知（{e}）。取得を止めます")
        manifest.failed("EDINETコードリスト", reason=str(e), source="EDINET", url=CODELIST_URL)
        return {"EDINET": pd.DataFrame([{"結果": "停止", "説明": str(e)}])}
    except Exception as e:
        # 一覧は取れる。証券コードが空になるだけ
        job.log("warn", f"EDINET：コードリストが取れませんでした（{e}）。証券コードの列は空になります")
        manifest.failed("EDINETコードリスト", reason=str(e), source="EDINET", url=CODELIST_URL)
    job.done = 1

    rows = []
    for i, day in enumerate(days, 2):
        if job.stop_flag.is_set():
            break
        job.current = f"EDINET {day}"
        try:
            raw = bulk.fetch_public_url(_api_url(day, key), timeout=60)
        except bulk._PublicHTTPError as e:      # 401（キー違い）・404・5xx
            why = "APIキーが違います（401）" if e.status == 401 else job.redact(e)
            job.log("error" if e.status == 401 else "warn", f"EDINET：{day} の書類一覧が取れませんでした（{why}）")
            manifest.failed(f"書類一覧_{day}", reason=why, source="EDINET", url=_shown_url(day))
            if e.status == 401:                 # 残りの日も同じなので止める
                break
            job.done = i
            continue
        except RuntimeError as e:                # 403・429：理念1で止める
            job.log("error", f"EDINET：{day} でアクセス制限を検知（{job.redact(e)}）。取得を止めます")
            manifest.failed(f"書類一覧_{day}", reason=job.redact(e), source="EDINET", url=_shown_url(day))
            break
        except Exception as e:
            job.log("warn", f"EDINET：{day} の書類一覧が取れませんでした（{job.redact(e)}）")
            manifest.failed(f"書類一覧_{day}", reason=job.redact(e), source="EDINET", url=_shown_url(day))
            job.done = i
            continue
        try:
            obj = json.loads(raw.decode("utf-8-sig", errors="replace") or "{}")
        except Exception as e:
            obj, bad = None, f"JSONとして読めません（{e}）"
        else:
            bad = _check(obj)
        if bad:
            job.log("warn" if not bad.startswith("401") else "error", f"EDINET：{day}：{bad}")
            manifest.failed(f"書類一覧_{day}", reason=bad, source="EDINET", url=_shown_url(day))
            if bad.startswith("401"):            # キーが違う：残りの日も同じなので止める
                break
            job.done = i
            continue
        results = obj.get("results") or []
        bulk._save_raw("edinet", f"書類一覧_{day}", ".json", raw, len(results),
                       source_url=_shown_url(day), job=job)
        got = to_rows(results, codes, day)
        rows.extend(got)
        if not got:
            manifest.none_today(f"書類一覧_{day}", reason="この日の提出書類は0件（休日など）",
                                source="EDINET", url=_shown_url(day))
        job.log("info", f"EDINET：{day} {len(got)} 件")
        job.done = i
        job.rows = len(rows)

    if not rows:
        return {"EDINET": pd.DataFrame([{"結果": "該当なし", "説明": f"{days[-1]}〜{days[0]} の書類は0件"}])}
    df = pd.DataFrame(rows, columns=list(COLUMNS)).sort_values(
        ["提出日時", "書類管理番号"], ascending=[False, True]).reset_index(drop=True)
    sheets = {"EDINET_書類一覧": df}
    for name, types in GROUPS:
        part = df[df["書類種別コード"].isin(types)].reset_index(drop=True)
        if len(part):
            sheets[name] = part
    counts = "・".join(f"{n.replace('EDINET_', '')} {len(sheets[n])}" for n, _ in GROUPS if n in sheets)
    job.log("success", f"EDINET：書類 {len(df):,} 件" + (f"（{counts}）" if counts else ""))
    return sheets
