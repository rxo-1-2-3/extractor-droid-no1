# -*- coding: utf-8 -*-
"""出力。Excel（複数シート）/ CSV / Parquet。"""

import json
import os
import zipfile
from datetime import date, datetime, timedelta
from datetime import time as dtime

import pandas as pd

from .settings import OUT_DIR, OUTPUT_PREFIX, load_settings
from .utils import safe_sheet_name


XL_MAX_ROWS, XL_MAX_COLS = 1048576, 16384          # Excel(.xlsx)の上限
MANY_SHEETS = 100                                  # これより多い表は _write_many_sheets で書く
MANY_CELLS = 2_000_000                             # 行×列の合計がこれより多いときも同じ（KI-49）


def _autofit(ws):
    if ws.max_column > 512:                        # 極端に広いシートは幅調整を省略（重い・不要）
        return
    for column in ws.columns:
        cells = column[:2000]                      # 全行走査は重いので先頭だけ標本化
        w = max((len(str(c.value)) for c in cells if c.value is not None), default=6)
        ws.column_dimensions[column[0].column_letter].width = min(max(w + 2, 8), 40)


def _fit_excel(df):
    """Excelの行・列上限に収め、重複列名も解消する（上限超過で落ちないための防御）。"""
    if df.columns.duplicated().any():
        df = df.loc[:, ~df.columns.duplicated()]   # 同名列は最初だけ残す
    r, c = df.shape
    if c > XL_MAX_COLS:
        df = df.iloc[:, :XL_MAX_COLS - 1].copy()
        df["_切詰"] = f"列が{c}列あり{XL_MAX_COLS - 1}列に切り詰めました"
    if len(df) > XL_MAX_ROWS - 1:
        df = df.iloc[:XL_MAX_ROWS - 1]
    return df


def shrink_dtypes(df):
    """メモリ・ファイルサイズ削減（規格書3.3）。繰り返しの多い文字列列を Categorical 化する。
    表示値は変えない。Parquet 書き出しとインメモリ処理で効く。"""
    if df is None or getattr(df, "empty", True):
        return df
    out = df.copy()
    n = len(out)
    for c in out.columns:
        s = out[c]
        # pandas 2系は object、3系は str(StringDtype)。どちらの文字列列も対象にする
        is_text = s.dtype == object or str(s.dtype) in ("string", "str") \
            or isinstance(s.dtype, pd.StringDtype)
        if is_text and n > 0:
            try:
                nun = s.nunique(dropna=True)
            except TypeError:
                continue
            if 0 < nun <= max(1, n * 0.5):             # ユニーク率50%以下＝繰り返しが多い
                out[c] = s.astype("category")
    return out


def _frames(payload):
    """payload は {シート名: DataFrame|list[dict]} か list[dict]。"""
    if isinstance(payload, dict):
        out = {}
        for k, v in payload.items():
            df = v if isinstance(v, pd.DataFrame) else pd.DataFrame(v or [])
            out[k] = df if not df.empty else pd.DataFrame([{"結果": "データなし"}])
        if not out:                       # 空dict＝全スキップ等。シート0枚だとExcelが落ちる
            out["結果"] = pd.DataFrame([{"結果": "出力対象がありません（すべてスキップ/取得なし）"}])
        return out
    df = payload if isinstance(payload, pd.DataFrame) else pd.DataFrame(payload or [])
    return {"全データ": df if not df.empty else pd.DataFrame([{"結果": "データなし"}])}


_DATE_COLS = ("日付", "date", "Date", "約定成立日", "申込日", "基準日", "年月日", "約定成立日付")


def _split_by_period(df, years=1, threshold=100000):
    """日付列を持つ長い表を年単位のシートに割る（Excelの行上限・容量対策）。
    既定は1年ごと（years=2以上でまとめ可）。日付列が無い・短い表はそのまま。"""
    col = next((c for c in _DATE_COLS if c in df.columns), None)
    if col is None or len(df) <= threshold:
        return None
    yrs = pd.to_numeric(df[col].astype(str).str.slice(0, 4), errors="coerce")
    if yrs.notna().sum() < len(df) * 0.5:              # 日付らしくない＝分割しない
        return None
    if years <= 1:
        bucket = yrs.astype("Int64")
        name = lambda b: f"{int(b)}年"
    else:
        bucket = (yrs // years * years).astype("Int64")
        name = lambda b: f"{int(b)}年-{int(b) + years - 1}年"
    out = {}
    for b in sorted(bucket.dropna().unique()):
        out[name(b)] = df[bucket == b]
    return out or None


def _split_rows(name, df):
    """Excelの行上限を超える表を「続き」シートに分ける。

    _fit_excel は上限を超えた行を黙って捨てる（列は _切詰 列で知らせるのに、行は
    何も出ない）。集めたデータを落とさない（理念3）ため、ここで分けてから渡す。
    日足は _split_by_period で年ごとに分かれるが、銘柄数が増えると1年ぶんでも
    超える（約4,300銘柄×245営業日＝1,053,500行）ので、その先の受け皿が要る。
    """
    limit = XL_MAX_ROWS - 1
    if len(df) <= limit:
        return [(name, df)]
    out = []
    for i in range(0, len(df), limit):
        part = i // limit + 1
        out.append((name if part == 1 else f"{name}_続き{part}", df.iloc[i:i + limit]))
    return out


def _cell(v):
    """Excel に書ける値にする。空は空セル。書けない制御文字は落とす（1文字で表ごと失わないように）。"""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    if isinstance(v, str):
        return ILLEGAL_CHARACTERS_RE.sub("", v)
    if v is None:
        return None
    if hasattr(v, "to_pydatetime"):                    # Timestamp。NaT は下の isna で空にする
        return None if pd.isna(v) else v.to_pydatetime().replace(tzinfo=None)
    if hasattr(v, "item") and getattr(v, "ndim", 1) == 0:
        v = v.item()                                   # numpy の数
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None if v != v else ("inf" if v > 0 else "-inf")
    if isinstance(v, (bool, int, float, datetime, date, dtime, timedelta)):
        return None if v is pd.NaT else v
    if v is pd.NA or v is pd.NaT:
        return None
    return ILLEGAL_CHARACTERS_RE.sub("", str(v))


def _write_many_sheets(path, frames):
    """シートが多いときの書き出し。シート名・列・値・見出しの固定・列幅は、ふつうの書き出しと同じ。

    pandas の書き出しは、1枚書くたびにブックの全シートを並べ直すので、枚数が増えると急に遅くなる
    （JPXクオート詳細は1銘柄3枚。400銘柄で108秒、4,525銘柄では終わらず 0 バイトのままになった）。
    全部のセルをメモリに持つので、メモリも足りなくなる。ここでは1行ずつ書いて、すぐ手放す。

    シートが少なくても、大きい表（株価の全履歴を横に並べた時系列マスターなど）は同じ理由で
    ここを通す。1マス約300バイトなので、157万行×69列では30GBを超えて PC が固まった（KI-49）。
    """
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook(write_only=True)
    bold = Font(bold=int(pd.__version__.split(".")[0]) < 3)   # pandas 3 から見出しは太字でない
    used = set()

    def styled(ws, v):                                 # 日付の見せ方も pandas の書き出しと同じにする
        c = WriteOnlyCell(ws, value=v)
        c.number_format = "YYYY-MM-DD HH:MM:SS" if isinstance(v, datetime) else "YYYY-MM-DD"
        return c

    def put(name, df):
        df = _fit_excel(df)
        ws = wb.create_sheet(safe_sheet_name(name, used))
        ws.freeze_panes = "A2"
        # 表の大きさ（dimension）も、ふつうの書き出しと同じく書いておく（行数を見る読み手のため）
        size = f"A1:{get_column_letter(max(len(df.columns), 1))}{len(df) + 1}"
        ws.calculate_dimension = lambda: size
        if len(df.columns) <= 512:                     # _autofit と同じ決まり（先頭2,000行で決める）
            for i, col in enumerate(df.columns):
                vals = (_cell(v) for v in df.iloc[:1999, i])
                w = max([len(str(col))] + [len(str(v)) for v in vals if v is not None])
                ws.column_dimensions[get_column_letter(i + 1)].width = min(max(w + 2, 8), 40)
        head = []
        for col in df.columns:
            c = WriteOnlyCell(ws, value=_cell(col))
            c.font = bold
            head.append(c)
        try:
            ws.append(head)
            for row in df.itertuples(index=False, name=None):
                ws.append([styled(ws, v) if isinstance(v, date) else v for v in map(_cell, row)])
        finally:
            # 1枚ごとに一時ファイルを閉じる。保存まで開いたままだと、枚数ぶんのファイルが開き、
            # Windows では上限を超えて「Too many open files」で1枚も残らない（KI-50）
            ws.close()

    for name, df in frames.items():
        try:
            split = _split_by_period(df)
            for sname, sdf in (list(split.items()) if split else [(name, df)]):
                for pname, pdf in _split_rows(sname, sdf):
                    put(pname, pdf)
        except Exception as e:                         # 1シートの失敗で全体を落とさない
            put(f"{name}_err", pd.DataFrame([{"シート": str(name), "書き出しエラー": str(e)[:300]}]))
    wb.save(path)
    return path


def _prefix():
    """出力ファイル名の接頭辞。設定が空なら既定（抽出roid君1号）。"""
    try:
        v = str(load_settings().get("output_prefix") or "").strip()
    except Exception:
        v = ""
    from .utils import clean_file_stem
    return clean_file_stem(v) if v else OUTPUT_PREFIX


def export(mode, payload, fmt="xlsx"):
    """表を書き出して場所を返す。取得記録（core/manifest.py）にも1件残す。"""
    path = _export(mode, payload, fmt)
    try:
        from . import manifest
        manifest.record(path, kind="export", source=str(mode), sheet=",".join(
            str(k) for k in (payload.keys() if isinstance(payload, dict) else []))[:500])
    except Exception:
        pass
    return path


def _export(mode, payload, fmt="xlsx"):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    frames = _frames(payload)
    base = os.path.join(OUT_DIR, f"{_prefix()}_{mode}_{ts}")

    if fmt == "csv":
        if len(frames) == 1:
            path = base + ".csv"
            next(iter(frames.values())).to_csv(path, index=False, encoding="utf-8-sig")
            return path
        path = base + ".zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, df in frames.items():
                z.writestr(f"{safe_sheet_name(name)}.csv",
                           df.to_csv(index=False, encoding="utf-8-sig"))
        return path

    if fmt == "parquet":
        # 規格書2章：Parquet(PyArrow)＋zstd圧縮、型最適化（Categorical）でメモリ60%級の削減
        if len(frames) == 1:
            path = base + ".parquet"
            shrink_dtypes(next(iter(frames.values()))).to_parquet(
                path, index=False, compression="zstd")
            return path
        d = base
        os.makedirs(d, exist_ok=True)
        for name, df in frames.items():
            shrink_dtypes(df).to_parquet(
                os.path.join(d, f"{safe_sheet_name(name)}.parquet"),
                index=False, compression="zstd")
        return d

    path = base + ".xlsx"
    if len(frames) > MANY_SHEETS or sum(df.size for df in frames.values()) > MANY_CELLS:
        return _write_many_sheets(path, frames)
    used = set()
    wrote = 0
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, df in frames.items():
            try:
                split = _split_by_period(df)
                items = list(split.items()) if split else [(name, df)]
                items = [p for sname, sdf in items for p in _split_rows(sname, sdf)]
                for sname, sdf in items:
                    _fit_excel(sdf).to_excel(
                        xw, sheet_name=safe_sheet_name(sname, used), index=False)
                    wrote += 1
            except Exception as e:                 # 1シートの失敗で全体を落とさない
                try:
                    pd.DataFrame([{"シート": str(name), "書き出しエラー": str(e)[:300]}]).to_excel(
                        xw, sheet_name=safe_sheet_name(f"{name}_err", used), index=False)
                    wrote += 1
                except Exception:
                    pass
        if wrote == 0:                             # 1枚も書けないと「At least one sheet must be visible」で落ちる
            pd.DataFrame([{"結果": "出力できる表がありませんでした"}]).to_excel(
                xw, sheet_name="結果", index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            _autofit(ws)
    return path


def _market_rows(records):
    """market_record の行リストを、payload(JSON)を列展開した表(list[dict])にする。"""
    out = []
    for r in records:
        row = {k: r.get(k) for k in ("code", "trade_date", "session", "idx", "fetch_id", "recorded_at")
               if r.get(k) not in (None, "")}
        pl = r.get("payload")
        if isinstance(pl, dict):
            for k, v in pl.items():
                row[k] = v if not isinstance(v, (dict, list)) else json.dumps(v, ensure_ascii=False)
        elif pl not in (None, "", {}):
            row["payload"] = pl if not isinstance(pl, (dict, list)) else json.dumps(pl, ensure_ascii=False)
        out.append(row)
    return out


def export_market(summary, sources):
    """市場データ(nikkei225jp.com)を xlsx で書き出す。
    summary: market_datasets() の行（メタ情報）, sources: {source_id: [market_record...]}。
    先頭に _sources サマリーシート、以降ソースごとに1シート（payloadは列に展開）。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(OUT_DIR, f"{_prefix()}_market_{ts}.xlsx")
    used = set()
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        meta_cols = ["source_id", "region", "url_status", "enabled", "fetches",
                     "last_rows", "last_fetch", "note"]
        meta = pd.DataFrame(summary or [{"結果": "メタ情報なし"}])
        meta = meta[[c for c in meta_cols if c in meta.columns]] if summary else meta
        _fit_excel(meta).to_excel(xw, sheet_name=safe_sheet_name("_sources", used), index=False)
        for sid, recs in sources.items():
            try:
                rows = _market_rows(recs)
                df = pd.DataFrame(rows) if rows else pd.DataFrame([{"(レコードなし)": ""}])
                _fit_excel(df).to_excel(xw, sheet_name=safe_sheet_name(sid, used), index=False)
            except Exception as e:                 # 1シートの失敗で全体を落とさない
                pd.DataFrame([{"ソース": sid, "書き出しエラー": str(e)[:300]}]).to_excel(
                    xw, sheet_name=safe_sheet_name(f"{sid}_err", used), index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            _autofit(ws)
    return path
