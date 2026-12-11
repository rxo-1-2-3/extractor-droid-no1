# -*- coding: utf-8 -*-
"""共通ユーティリティ。正規化・数値変換・日付・待機制御。"""

import random
import re
import unicodedata
import time
from datetime import date, datetime, timedelta, timezone

from .settings import SLEEP_FLOOR, WAF_MARKERS, load_settings


def excel_kind(data):
    """中身の先頭で Excel の種類を見分ける。拡張子は信用しない。

    "xlsx"（zip）/ "xls"（旧形式 OLE）/ None（どちらでもない）。
    """
    head = bytes(data[:8]) if data else b""
    if head[:4] == b"PK\x03\x04":
        return "xlsx"
    if head[:4] == b"\xd0\xcf\x11\xe0":
        return "xls"
    return None


def _xls_cell(cell, datemode):
    """xlrd のセルを pandas の read_excel と同じ形の値にする（日付は日時、整数は int）。"""
    import xlrd
    t, v = cell.ctype, cell.value
    if t in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR):
        return float("nan")                     # pandas と同じく空は NaN
    if t == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate.xldate_as_datetime(v, datemode)
        except Exception:
            return v
    if t == xlrd.XL_CELL_BOOLEAN:
        return bool(v)
    if t == xlrd.XL_CELL_NUMBER:
        return int(v) if float(v).is_integer() else v
    return v if v != "" else float("nan")


def read_excel_frames(data, sheet_name=None, header=None, dtype=None):
    """Excel の bytes を DataFrame にする（pd.read_excel の代わり）。

    **旧形式（.xls）は xlrd で直接開く。** pandas の read_excel は xlrd 2.0.1 以上を
    求めるので、xlrd 1.2.0 が入っている PC では .xls が1つも読めなかった
    （2026-12-12 の実行ログ：日証協の貸借アーカイブ約2,300ファイル、空売り残高・裁定取引の整形）。
    xlrd を直接使えば 1.2.0 でも 2.x でも読める。新形式（.xlsx）は openpyxl。

    sheet_name=None なら {シート名: 表}、番号か名前なら その1枚。
    header=None なら見出しなし、0 なら1行目を見出しに。dtype=str なら値を文字に。
    """
    import io

    import pandas as pd

    kind = excel_kind(data)
    if kind != "xls":
        return pd.read_excel(io.BytesIO(data), sheet_name=sheet_name, header=header,
                             dtype=dtype, engine="openpyxl" if kind == "xlsx" else None)
    import xlrd
    book = xlrd.open_workbook(file_contents=bytes(data))
    sheets = book.sheets()
    if sheet_name is None:
        pick = sheets
    elif isinstance(sheet_name, int):
        pick = [sheets[sheet_name]]
    else:
        pick = [book.sheet_by_name(sheet_name)]
    out = {}
    for sh in pick:
        rows = [[_xls_cell(sh.cell(r, c), book.datemode) for c in range(sh.ncols)]
                for r in range(sh.nrows)]
        if header is not None and rows:
            cols = ["" if v != v else str(v) for v in rows[header]]
            df = pd.DataFrame(rows[header + 1:], columns=cols)
        else:
            df = pd.DataFrame(rows)
        if dtype is str:
            conv = (lambda v: v if v != v else str(v))        # NaN はそのまま
            df = df.map(conv) if hasattr(df, "map") else df.applymap(conv)
        out[sh.name] = df
    return out if sheet_name is None else next(iter(out.values()))


def read_excel_bytes(data, filename="", header="infer"):
    """Excelのbytesを読む（先頭シートだけ・値は文字）。種類は中身の先頭で決める
    （.xls という名前で中身が xlsx、という取り違えがあるため）。
    .xls は xlrd で直接開く。.xlsx/.xlsm は openpyxl。"""
    import io

    import pandas as pd

    kind = excel_kind(data)
    if kind is None:
        kind = "xls" if (filename or "").lower().endswith(".xls") else "xlsx"
    if kind == "xls":
        import xlrd
        book = xlrd.open_workbook(file_contents=bytes(data))
        sh = book.sheet_by_index(0)
        rows = [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]
        df = pd.DataFrame(rows).astype(str)
        if header is not None and len(df) > 0:                   # 1行目を見出しにする
            df.columns = df.iloc[0]
            df = df.iloc[1:].reset_index(drop=True)
        return df
    hdr = None if header is None else 0
    return pd.read_excel(io.BytesIO(data), dtype=str, header=hdr, engine="openpyxl")


# 7203 / 130A（3桁数字+英字の新形式）/ 25935（優先株などの5桁）/ 9432.T / AAPL
JP_CODE_RE = re.compile(r"^(?:\d{3}[0-9A-Z]|\d{5})$")
TICKER_RE = re.compile(r"^[A-Za-z0-9.\-]{1,12}$")
DATE_RE = re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$")
KANA_RE = re.compile(r"[ぁ-んァ-ヶ一-龠]")

SKIP_WORDS = {"ticker", "code", "symbol", "証券コード", "銘柄コード", "コード", "銘柄"}

_UNITS = (("兆", 1_000_000_000_000), ("億", 100_000_000), ("万", 10_000))


def normalize_ticker(raw):
    """銘柄コードを正規化。無効なら None。4桁の日本株にのみ .T を付ける。"""
    s = str(raw).strip().upper().replace("　", "").replace(" ", "")
    if not s or s.lower() in SKIP_WORDS or KANA_RE.search(s):
        return None
    if not TICKER_RE.match(s):
        return None
    if "." in s:
        return s
    return s + ".T" if JP_CODE_RE.match(s) else s


def normalize_list(raw):
    """文字列・配列のどちらでも受け取り、重複を除いた正規化済みリストを返す。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        items = re.split(r"[\s,、;]+", raw.strip())
    elif isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        return None
    out, seen = [], set()
    for t in items:
        n = normalize_ticker(t)
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def bare_code(ticker):
    """7203.T -> 7203"""
    return str(ticker).split(".")[0].strip()


# 「数字が無い」ことを表す書き方。取得元ごとに違うので全部ここで受ける。
#   -       … JPX先物（1,607回）
#   *       … jpx 個別銘柄信用取引残高表（74回）
#   ー      … fse 福証_新規上場（カタカナの長音。56回）
#   なし    … jpx 注意喚起情報・立会外分売（28回）
# NFKC で全角数字「１２３，４５６」や全角マイナスも半角に落ちるので、
# 判定はすべて正規化したあとで行う（全角のまま float() に渡すと必ず失敗する）。
_MISSING = {"", "-", "--", "---", "ー", "−", "‐", "—", "―", "*", "**", "***",
            "N/A", "NA", "nan", "NaN", "None", "なし", "該当なし", "無し",
            "非該当", "―", "/", "...", "…"}


def to_num(v):
    """'1,234' -> 1234 / '2.5倍' -> 2.5 / '1,234億円' -> 123400000000 / '---' -> None

    全角数字（'１２３，４５６'）も読む。欠損の書き方（- * ー なし 等）は None。
    数値に見えないものは元の値をそのまま返す（情報を捨てない）。
    """
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = unicodedata.normalize("NFKC", str(v)).strip()
    s = s.replace(",", "").replace("+", "").replace(" ", "")
    if s in _MISSING or s.upper() in _MISSING:
        return None
    if s.startswith("△") or s.startswith("▲"):      # 会計表記の負数
        s = "-" + s[1:]
    mult = 1
    for mark, m in _UNITS:            # 単位を落とさず展開する
        if mark in s:
            mult = m
            s = s.replace(mark, "")
            break
    s = s.replace("円", "").replace("%", "").replace("倍", "").replace("株", "")
    try:
        n = float(s)
    except ValueError:
        return v
    n *= mult
    return int(n) if n == int(n) and abs(n) < 2**53 else n


def parse_jp_date(s):
    """'2026/9/21' / '2026-09-21' -> date"""
    t = str(s).strip().replace("-", "/")
    for fmt in ("%Y/%m/%d", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def iso(d):
    return d.isoformat() if isinstance(d, date) else (str(d) if d else None)


def jp_date_to_iso(s):
    d = parse_jp_date(s)
    return d.isoformat() if d else None


JST = timezone(timedelta(hours=9), "JST")


def jst_now():
    return datetime.now(JST)


# ── 国民の祝日と取引所の休業日 ───────────────────────────────────────────
# 祝日を見ていないと「昨日の株価がまだ出ていない」と誤判定して取り直しを繰り返すため、
# 祝日法（2020年以降）どおりに計算する。設定の holidays はこれに足す形で効く。

def _nth_weekday(year, month, weekday, nth):
    """その月の第 nth 曜日（weekday は月曜=0）。"""
    first = date(year, month, 1)
    shift = (weekday - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (nth - 1))


def _equinox(year, spring):
    """春分の日・秋分の日（1900〜2099年に使える近時式）。"""
    base = 20.8431 if spring else 23.2488
    day = base + 0.242194 * (year - 1980) - (year - 1980) // 4
    return date(year, 3 if spring else 9, int(day))


def _national_holidays(year):
    """その年の国民の祝日（振替休日・国民の休日を含む）。"""
    days = {
        date(year, 1, 1): "元日",
        _nth_weekday(year, 1, 0, 2): "成人の日",
        date(year, 2, 11): "建国記念の日",
        date(year, 2, 23): "天皇誕生日",
        _equinox(year, True): "春分の日",
        date(year, 4, 29): "昭和の日",
        date(year, 5, 3): "憲法記念日",
        date(year, 5, 4): "みどりの日",
        date(year, 5, 5): "こどもの日",
        _nth_weekday(year, 7, 0, 3): "海の日",
        date(year, 8, 11): "山の日",
        _nth_weekday(year, 9, 0, 3): "敬老の日",
        _equinox(year, False): "秋分の日",
        _nth_weekday(year, 10, 0, 2): "スポーツの日",
        date(year, 11, 3): "文化の日",
        date(year, 11, 23): "勤労感謝の日",
    }
    # 振替休日（祝日が日曜なら、その後の最初の平日）
    for day in sorted(days):
        if day.weekday() == 6:
            nxt = day + timedelta(days=1)
            while nxt in days:
                nxt += timedelta(days=1)
            days[nxt] = "振替休日"
    # 国民の休日（祝日に挟まれた平日。敬老の日と秋分の日の間など）
    for day in sorted(days):
        gap = day + timedelta(days=2)
        mid = day + timedelta(days=1)
        if gap in days and mid not in days and mid.weekday() < 5:
            days[mid] = "国民の休日"
    return days


_HOLIDAY_CACHE = {}


def jp_holidays(year):
    """その年の祝日（日付→名称）。何度も呼ばれるので年ごとに覚えておく。"""
    if year not in _HOLIDAY_CACHE:
        _HOLIDAY_CACHE[year] = _national_holidays(year)
    return _HOLIDAY_CACHE[year]


def exchange_holiday(d):
    """取引所の休業日なら名称を返す。祝日に加えて年末年始（12/31〜1/3）を休む。"""
    if (d.month, d.day) in {(12, 31), (1, 1), (1, 2), (1, 3)}:
        return "年末年始"
    return jp_holidays(d.year).get(d)


def is_business_day(d=None, holidays=None):
    """土日・祝日・年末年始と、設定ファイルの休業日リストを除外。"""
    d = d or date.today()
    if d.weekday() >= 5:
        return False
    hs = holidays if holidays is not None else load_settings().get("holidays", [])
    if d.isoformat() in set(hs):
        return False
    return exchange_holiday(d) is None


def prev_business_day(d, holidays=None):
    d = d - timedelta(days=1)
    while not is_business_day(d, holidays):
        d -= timedelta(days=1)
    return d


def expected_price_date(now=None, holidays=None, ready_hour=17):
    """今この時点でYahooに出ているはずの最新の株価の日付。
    営業日の ready_hour 時より前なら、前の営業日。"""
    now = now or datetime.now()
    d = now.date()
    if not (is_business_day(d, holidays) and now.hour >= ready_hour):
        d = prev_business_day(d, holidays)
    return d.isoformat()


def expected_margin_date(now=None, ready_hour=18):
    """今この時点で出ているはずの最新の信用残の日付（金曜時点・翌週火曜に更新）。
    祝日で1〜2日ずれることがあるので、比べる側で2日の余裕を持たせること。"""
    now = now or datetime.now()
    d = now.date()
    since_tue = (d.weekday() - 1) % 7            # 火曜=1
    tue = d - timedelta(days=since_tue)
    if since_tue == 0 and now.hour < ready_hour:
        tue -= timedelta(days=7)
    return (tue - timedelta(days=4)).isoformat()  # その前の金曜


def is_blocked(html):
    return any(m in (html or "") for m in WAF_MARKERS)


def guard_sleep(lo, hi):
    """理念1：下限を下回る待機は許さない。"""
    lo = max(float(lo or 0), SLEEP_FLOOR)
    hi = max(float(hi or 0), lo)
    return lo, hi


def jitter(opts, stop_flag=None):
    lo, hi = guard_sleep(opts.get("sleep_min", 2.0), opts.get("sleep_max", 4.0))
    total = random.uniform(lo, hi)
    end = time.time() + total
    while time.time() < end:
        if stop_flag is not None and stop_flag.is_set():
            return
        time.sleep(min(0.2, max(0.0, end - time.time())))


def sleep_interruptible(secs, stop_flag=None):
    for _ in range(int(secs)):
        if stop_flag is not None and stop_flag.is_set():
            return False
        time.sleep(1)
    return True


def safe_sheet_name(name, used=None):
    """Excelのシート名に使えない文字を除去し、31文字に収め、重複を避ける。"""
    s = re.sub(r"[\[\]\*\?\/\\:]", "_", str(name)).strip() or "Sheet"
    s = s[:31]
    if used is None:
        return s
    base, i = s, 2
    while s in used:
        suffix = f"_{i}"
        s = base[: 31 - len(suffix)] + suffix
        i += 1
    used.add(s)
    return s


# ファイル名に使えない文字と、名前が汚れる形
_FN_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_FN_EXTS = ("csv", "xls", "xlsx", "xlsm", "pdf", "json", "html", "htm", "txt", "zip", "dat")


def clean_file_stem(stem, ext=""):
    """保存ファイル名の「拡張子より前」を整える。

    直すもの（実際に出ていた形）:
      jpx_指数_topixyear_j.xls + .xls → 二重拡張子      → 末尾の同じ拡張子を落とす
      jsda_日次 債券関係…_csv.csv    → 元名の_csv残留  → 末尾の _csv / _xlsx 等を落とす
      pts_…_マーケットムーバー_.csv  → 末尾の_         → 落とす
      jsda_日次 債券関係（…）.csv    → 名前に空白      → _ にする
      …急成長10.pdf                  → 全角括弧が開いたまま → 対の無い括弧を落とす
    拡張子（ext）は ".csv" のように点付きで渡す。中身の意味は変えない。
    """
    s = str(stem or "").strip()
    s = _FN_BAD.sub("_", s)
    s = re.sub(r"[\s\u3000]+", "_", s)                       # 半角/全角スペース → _
    e = str(ext or "").lstrip(".").lower()
    for _ in range(3):                                       # .xls.xls.xls のような重なりも剥がす
        low = s.lower()
        if e and low.endswith("." + e):
            s = s[: -(len(e) + 1)]
            continue
        hit = next((x for x in _FN_EXTS if low.endswith("_" + x)), None)
        if hit:
            s = s[: -(len(hit) + 1)]
            continue
        break
    if s.count("（") > s.count("）"):                         # 閉じていない全角括弧
        s = s.rsplit("（", 1)[0]
    if s.count("(") > s.count(")"):
        s = s.rsplit("(", 1)[0]
    s = re.sub(r"_{2,}", "_", s).strip("_. ")
    return s or "data"


def row_cells(row):
    """Playwrightの<tr>からセル配列を取り出す。"""
    try:
        cells = [c.strip().replace("\n", " ") for c in row.locator("td, th").all_inner_texts()]
        if cells and any(cells):
            return cells
    except Exception:
        pass
    try:
        txt = row.inner_text().strip()
    except Exception:
        return []
    return [c for c in re.split(r"\s+", txt) if c]


def col(cells, i):
    return cells[i] if len(cells) > i else None
