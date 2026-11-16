# -*- coding: utf-8 -*-
"""データ目録（ファイル名・シートタブ名・ヘッダー項目の一覧と選択抽出）と銘柄別ステータス。

読む対象（すべて読み取りのみ。本番DBにも原本にも書き込まない）:
  - bulk_files に登録された一括DLの原本（output/raw/<取得日>/<取得元>_<シート名>.<拡張子>）
      ファイル名   = 原本のファイル名。同じ配布物を別の日に取ったものは1つにまとめ、取得日で分ける
                     （内容違いの版に付く「__時分秒_ハッシュ」も同じファイルとして扱う）
      シートタブ名 = bulk_files.sheet（一括抽出の出力xlsxのシートタブ名と同じ）
      ヘッダー項目 = 原本の見出し行（上から20行を見て、証券コード等がある行／文字の多い行を見出しとする）
  - quantsniper.db の prices / margins / indicators / margin_detail（DBの表も「quantsniper.db」という
    1ファイルの4シートとして並べる。indicators・margin_detail は payload の項目名をヘッダーにする）

期間（全期間 / 開始〜終了 / 単日）は、原本は取得日（fetched_on）、DBの表は日付列で絞る。
抽出結果は output に新しいxlsxとして保存する（元は変えない）。

速度: 300前後のシートを毎回全部読むと遅いので、
  - 一覧のヘッダーは原本の先頭25行だけ読む（output/.explore_cache/headers.json に記録）
  - 本文を読んだ原本は output/.explore_cache/*.pkl に表として残す（原本の更新時刻・サイズが変われば読み直す）
  - 一覧・銘柄別ステータスは1回の呼び出しの時間に上限を設け、続きは画面が自動で取りに来る
キャッシュは output 配下なので消してよい（次回に作り直すだけ）。
"""

import csv
import hashlib
import io
import json
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict

import pandas as pd

from . import store
from .merge import CODE_KEYS, _canon_code, _clean, _read_bulk_file
from .settings import DATA_DIR, OUT_DIR

DB_FILE = "quantsniper.db"
DB_SHEETS = OrderedDict([
    ("prices", "株価（日足）"),
    ("margins", "信用残高"),
    ("indicators", "指標"),
    ("margin_detail", "信用残高（内訳）"),
])
_BASE_JP = {"code": "証券コード", "date": "日付", "name": "銘柄名", "source": "取得元",
            "updated_at": "更新日時"}
_TABLE_JP = {
    "prices": {"open": "始値", "high": "高値", "low": "安値", "close": "終値",
               "volume": "出来高", "adj_close": "調整後終値"},
    "margins": {"sell": "信用売残", "buy": "信用買残", "sell_wow": "売残前週比",
                "buy_wow": "買残前週比", "ratio": "信用倍率"},
    "indicators": {},
    "margin_detail": {},
}
_SRC_JP = {"J": "JPX公式", "Y": "Yahoo"}
_VER_RE = re.compile(r"__\d{6}_[0-9a-f]{8}(?=\.[^.]+$)")
_DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_CODE_RE = re.compile(r"^(?:\d{3}[0-9A-Z]|\d{5})$")
_CODE_COLS = set(CODE_KEYS) | {"証券コード"}

CACHE_DIR = os.path.join(OUT_DIR, ".explore_cache")
_HDR_FILE = os.path.join(CACHE_DIR, "headers.json")
_MEM = OrderedDict()                   # 本文の表（メモリ上の直近ぶん）
_MEM_MAX = 48
_LOCK = threading.Lock()
_HDR = None                            # 見出しキャッシュ {キー: {"cols": [...], "table": bool}}
_HDR_DIRTY = False


# ── 期間 ────────────────────────────────────────────────────────────────────
def _norm_date(s, label):
    s = str(s or "").strip()
    if not s:
        return None
    m = _DATE_RE.match(s)
    if not m:
        raise ValueError(f"{label}の日付が読めません: {s}（YYYY/MM/DD の形で入れてください）")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    import datetime as _dt
    try:
        return _dt.date(y, mo, d).isoformat()
    except ValueError:
        raise ValueError(f"{label}の日付がありえない日です: {s}") from None


def parse_period(p):
    """{"mode": "all"|"range"|"day", "from", "to", "day"} → (開始, 終了)。全期間は (None, None)。"""
    p = p or {}
    mode = str(p.get("mode") or "all").lower()
    if mode == "day":
        d = _norm_date(p.get("day") or p.get("from"), "単日")
        if not d:
            raise ValueError("単日の日付を入れてください")
        return d, d
    if mode == "range":
        a, b = _norm_date(p.get("from"), "開始"), _norm_date(p.get("to"), "終了")
        if not a and not b:
            raise ValueError("期間の開始日か終了日を入れてください")
        if a and b and a > b:
            a, b = b, a
        return a, b
    return None, None


def _in(d, start, end):
    d = str(d or "")
    return (not start or d >= start) and (not end or d <= end)


def period_label(start, end):
    if not start and not end:
        return "全期間"
    if start == end:
        return start
    return f"{start or '最初'} 〜 {end or '最新'}"


# ── 見出しの判定 ────────────────────────────────────────────────────────────
def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v != v:
        return ""
    s = _clean(v)
    return "" if s.lower() in ("nan", "none", "nat") else s


def _num_like(s):
    s = str(s).replace(",", "").replace("%", "").strip()
    if not s:
        return False
    try:
        float(s)
        return True
    except ValueError:
        return False


def _header_index(rows, scan=20):
    """先頭の行（値のリストのリスト）から見出し行の位置を返す。
    証券コード等の列名がある行を最優先。無ければ「数字でない文字が一番多い行」（同点は上）。"""
    best, best_score = 0, -1
    for i, row in enumerate(rows[:scan]):
        vals = [_cell(v) for v in row]
        vals = [v for v in vals if v]
        if any(v in CODE_KEYS for v in vals):
            return i
        score = sum(1 for v in vals if not _num_like(v))
        if score > best_score:
            best, best_score = i, score
    return best


def _columns(row):
    cols, seen = [], {}
    for j, v in enumerate(row):
        c = _cell(v) or f"列{j + 1}"
        if c in seen:
            seen[c] += 1
            c = f"{c}__{seen[c]}"
        else:
            seen[c] = 1
        cols.append(c)
    return cols


def _code_col(df):
    for c in df.columns:
        if str(c) in _CODE_COLS:
            return c
    return None


# ── 取引日の読み取り ──────────────────────────────────────────────────────
_Z2H = str.maketrans("０１２３４５６７８９．／－", "0123456789./-")
_ERA_BASE = {"令和": 2018, "令": 2018, "R": 2018, "平成": 1988, "平": 1988, "H": 1988}
_RE_ERA = re.compile(r"(令和|令|平成|平|R|H)\s*(\d{1,2}|元)\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})")
_RE_YMD = re.compile(r"(20\d{2}|19\d{2})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})")
_RE_8 = re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)")


def _mkdate(y, m, d):
    import datetime as _dt
    try:
        return _dt.date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return None


def find_date(v, serial=False):
    """文字列の中の最初の日付を YYYY-MM-DD で返す（西暦・和暦・YYYYMMDD）。無ければ None。
    serial=True なら Excelの日付シリアル値（例 46000）も日付とみなす（日付列の値に限って使う）。"""
    if v is None:
        return None
    t = unicodedata.normalize("NFKC", str(v)).translate(_Z2H).strip()
    if not t or t.lower() in ("nan", "none", "nat"):
        return None
    m = _RE_ERA.search(t)
    if m:
        y = 1 if m.group(2) == "元" else int(m.group(2))
        r = _mkdate(_ERA_BASE[m.group(1)] + y, m.group(3), m.group(4))
        if r:
            return r
    m = _RE_YMD.search(t)
    if m:
        r = _mkdate(m.group(1), m.group(2), m.group(3))
        if r:
            return r
    m = _RE_8.search(t)
    if m:
        r = _mkdate(m.group(1), m.group(2), m.group(3))
        if r:
            return r
    if serial and re.fullmatch(r"\d{5}(\.0+)?", t) and 30000 <= float(t) <= 80000:
        import datetime as _dt
        return (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(float(t)))).isoformat()
    return None


def _trade_dates(f, path, fetched_on, title_date, amap):
    """原本の各行の取引日と、その根拠。優先順：日付の列 → 見出しの上の日付 → ファイル名の日付 → 取得日で代用。"""
    from collections import Counter
    from .bulk import _date_from_name
    dkey = _gkey("日付", amap)
    col = next((c for c in f.columns if _gkey(c, amap) == dkey), None)
    by_col = f[col].map(lambda x: find_date(x, serial=True)) if col is not None else pd.Series([None] * len(f), index=f.index)
    whole, why = None, None
    if title_date:
        whole, why = title_date, "見出しの上の日付"
    else:
        n = _date_from_name(os.path.basename(path))
        if n:
            whole, why = n, "ファイル名の日付"
    if whole is None:
        whole, why = fetched_on, "取得日で代用"
    out = by_col.where(by_col.notna(), whole)
    basis = Counter()
    k = int(by_col.notna().sum())
    if k:
        basis[f"列「{col}」"] += k
    if len(f) - k:
        basis[why] += len(f) - k
    return out, basis


# ── 同じ意味の項目名をまとめる（例 コード／銘柄コード／証券コード → 証券コード）─────
ALIAS_FILE = os.path.join(DATA_DIR, "explore_aliases.json")
DEFAULT_ALIASES = OrderedDict([
    ("証券コード", ["コード", "銘柄コード", "コード番号", "銘柄CD", "Code", "Local Code"]),
    ("銘柄名", ["銘柄名称", "会社名", "銘柄名(漢字)", "Name"]),
    ("日付", ["年月日", "基準日", "対象日", "取引日", "Date"]),
])


def _nk(s):
    """項目名の比較用キー（全角半角・大文字小文字・空白の違いは同じとみなす）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(s or ""))).lower()


def load_aliases():
    """まとめ方 {正式名: [別名, ...]}。保存が無ければ既定。"""
    try:
        with open(ALIAS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return OrderedDict((str(k), [str(x) for x in v]) for k, v in d.items() if isinstance(v, list))
    except Exception:
        pass
    return OrderedDict((k, list(v)) for k, v in DEFAULT_ALIASES.items())


def alias_text(groups=None):
    return "\n".join(f"{k} = {', '.join(v)}" for k, v in (groups or load_aliases()).items())


def save_aliases(text):
    """「正式名 = 別名, 別名」を1行1組で受け取り保存する。同じ別名を2つの組に入れたらエラー。"""
    groups, seen = OrderedDict(), {}
    for n, line in enumerate(str(text or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"{n}行目: 「正式名 = 別名, 別名」の形にしてください")
        head, rest = line.split("=", 1)
        head = head.strip()
        names = [x.strip() for x in re.split(r"[,、，]", rest) if x.strip()]
        if not head:
            raise ValueError(f"{n}行目: 正式名が空です")
        for x in [head] + names:
            k = _nk(x)
            if k in seen and seen[k] != head:
                raise ValueError(f"{n}行目: 「{x}」は「{seen[k]}」の組にも入っています")
            seen[k] = head
        groups.setdefault(head, [])
        groups[head] += [x for x in names if x not in groups[head] and _nk(x) != _nk(head)]
    os.makedirs(os.path.dirname(ALIAS_FILE), exist_ok=True)
    tmp = ALIAS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(groups, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ALIAS_FILE)
    return groups


def _alias_map(groups=None):
    m = {}
    for head, names in (groups or load_aliases()).items():
        for x in [head] + list(names):
            m[_nk(x)] = head
    return m


def _gkey(name, amap):
    """まとめるときの鍵。登録した組なら正式名、それ以外は表記ゆれ（全角半角・空白）だけ同一視。"""
    return amap.get(_nk(name)) or _nk(name)


def _match(cols, headers, merge, amap):
    """列名のリストから、選んだ項目に当たる列を [(元の列名, 出力名)] で返す（選んだ順）。"""
    out = []
    if not merge:
        cs = set(cols)
        return [(h, h) for h in headers if h in cs]
    used = set()
    for h in headers:
        k = _gkey(h, amap)
        n = 0
        for c in cols:
            if c in used or _gkey(c, amap) != k:
                continue
            used.add(c)
            n += 1
            out.append((c, h if n == 1 else f"{h}__{n}"))
    return out


# ── キャッシュ ──────────────────────────────────────────────────────────────
def _key(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}"


def _hdr_cache():
    global _HDR
    if _HDR is None:
        try:
            with open(_HDR_FILE, encoding="utf-8") as f:
                _HDR = json.load(f)
        except Exception:
            _HDR = {}
    return _HDR


def _hdr_save():
    global _HDR_DIRTY
    if not _HDR_DIRTY:
        return
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = _HDR_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_HDR, f, ensure_ascii=False)
        os.replace(tmp, _HDR_FILE)
        _HDR_DIRTY = False
    except Exception:
        pass                                    # キャッシュは補助。保存できなくても動く


def _peek_rows(path, n=25):
    """原本の先頭n行だけを読む（見出しの判定用。重い本文は読まない）。読めない形式は None。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        for enc in ("cp932", "utf-8-sig", "utf-8"):
            try:
                with open(path, encoding=enc, newline="") as f:
                    out = []
                    for i, row in enumerate(csv.reader(f)):
                        if i >= n:
                            break
                        out.append(row)
                    return out
            except UnicodeDecodeError:
                continue
        return None
    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            try:
                ws = wb.worksheets[0]
                return [list(r) for r in ws.iter_rows(max_row=n, values_only=True)]
            finally:
                wb.close()
        except Exception:
            return None
    if ext == ".xls":
        try:
            import xlrd
            book = xlrd.open_workbook(path, on_demand=True)
            sh = book.sheet_by_index(0)
            return [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(min(n, sh.nrows))]
        except Exception:
            return None                         # 実体がHTMLのxls等は本文の読み込みで判定する
    return None


def headers_of(path):
    """原本の見出し（列名のリスト）と、表として読めるか。結果はキャッシュする。
    戻り値: {"cols": [...], "table": bool, "exists": bool}"""
    global _HDR_DIRTY
    k = _key(path)
    if k is None:
        return {"cols": [], "table": False, "exists": False}
    cache = _hdr_cache()
    if k in cache and "title_date" in cache[k]:
        return {**cache[k], "exists": True}
    ext = os.path.splitext(path)[1].lower()
    rec = {"cols": [], "table": False, "title_date": None}
    if ext in (".csv", ".xls", ".xlsx", ".xlsm"):
        rows = _peek_rows(path)
        if rows:
            i = _header_index(rows)
            if i < len(rows):
                title = None
                for r in rows[:i]:                      # 見出しより上（表題・「○年○月○日現在」等）の日付
                    title = find_date(" ".join(_cell(v) for v in r))
                    if title:
                        break
                rec = {"cols": _columns(rows[i]), "table": True, "title_date": title}
        else:
            f = frame(path)                     # 先頭だけでは読めない形式（HTMLのxls等）は本文から
            if f is not None:
                rec = {"cols": [str(c) for c in f.columns], "table": True, "title_date": None}
    with _LOCK:
        cache[k] = rec
        _HDR_DIRTY = True
    return {**rec, "exists": True}


def frame(path):
    """原本を「見出しつきの表」にする（全部の値は文字列。空行は除く）。表でない・無いときは None。"""
    k = _key(path)
    if k is None:
        return None
    with _LOCK:
        if k in _MEM:
            _MEM.move_to_end(k)
            return _MEM[k]
    pk = os.path.join(CACHE_DIR, hashlib.sha1(k.encode("utf-8")).hexdigest() + ".pkl")
    df = None
    if os.path.exists(pk):
        try:
            df = pd.read_pickle(pk)
        except Exception:
            df = None
    if df is None:
        try:
            frames = _read_bulk_file(path)
        except Exception:
            frames = []
        raw = frames[0] if frames else None
        if raw is None or raw.empty:
            df = pd.DataFrame()
        else:
            raw = raw.fillna("").astype(str)
            rows = raw.head(20).values.tolist()
            i = _header_index(rows)
            df = raw.iloc[i + 1:].reset_index(drop=True)
            df.columns = _columns(raw.iloc[i].values)
            df = df.apply(lambda s: s.map(_cell))
            df = df[(df != "").any(axis=1)].reset_index(drop=True)
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            df.to_pickle(pk)
        except Exception:
            pass
    out = None if df.empty and len(df.columns) == 0 else df
    with _LOCK:
        _MEM[k] = out
        while len(_MEM) > _MEM_MAX:
            _MEM.popitem(last=False)
    return out


# ── データセット（ファイル×シート）の一覧 ───────────────────────────────────
def _group_name(path):
    return _VER_RE.sub("", os.path.basename(path or ""))


def _datasets():
    """一括DL原本とDBの表を「ファイル×シート」単位に並べる（見出しはまだ読まない）。"""
    groups = OrderedDict()
    for r in store.all_bulk_files():
        if not r.get("path"):
            continue
        fname = _group_name(r["path"])
        sheet = r.get("sheet") or os.path.splitext(fname)[0]
        key = (fname, sheet)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "kind": "raw", "file": fname, "file_id": "raw:" + fname,
                "sheet": sheet, "sheet_id": f"{r.get('source') or ''}|{sheet}",
                "source": r.get("source") or "", "versions": [],
            }
        g["versions"].append(r)
    out = []
    for g in groups.values():
        g["versions"].sort(key=lambda v: (str(v.get("fetched_on") or ""), v.get("id") or 0))
        out.append(g)
    for table, label in DB_SHEETS.items():
        out.append({"kind": "db", "file": DB_FILE, "file_id": "db:" + DB_FILE, "table": table,
                    "sheet": label, "sheet_id": "db|" + table, "source": "db", "versions": []})
    return out


def _db_columns(table):
    base = ["証券コード", "日付"]
    if table == "indicators":
        base += ["銘柄名", "取得元"]
    elif table == "prices":
        base += ["取得元"]
    cols = base + list(_TABLE_JP[table].values())
    if table in ("indicators", "margin_detail"):
        cols += [k for k in store.payload_keys(table) if k not in cols]
    return cols


def _version_info(v):
    return {"id": v.get("id"), "date": v.get("fetched_on"), "rows": v.get("rows"),
            "name": os.path.basename(v.get("path") or ""), "exists": os.path.exists(v.get("path") or "")}


def catalog(budget=15.0):
    """ファイル名・シートタブ名・ヘッダー項目の一覧。
    見出しは各シートの最新の原本から読む（時間の上限 budget 秒。終わらなかった分は pending に数え、
    画面がもう一度呼ぶとキャッシュ済みの分は即座に返り、続きを読む）。"""
    t0 = time.time()
    files, sheets, headers = OrderedDict(), [], OrderedDict()
    pending = 0
    for d in _datasets():
        if d["kind"] == "db":
            ov = store.table_overview(d["table"])
            cols = _db_columns(d["table"]) if ov["rows"] else []
            info = {"first": ov["first"], "last": ov["last"], "n_dates": ov["n_dates"], "rows": ov["rows"],
                    "codes": ov["codes"], "table": bool(ov["rows"]), "exists": True, "state": "ok" if ov["rows"] else "empty"}
        else:
            vers = d["versions"]
            live = [v for v in vers if os.path.exists(v.get("path") or "")]
            latest = live[-1] if live else None
            cols, table, state = [], False, "missing"
            if latest is not None:
                k = _key(latest["path"])
                cached = _hdr_cache().get(k) if k else None
                if cached is None and time.time() - t0 > budget:
                    state = "pending"
                    pending += 1
                else:
                    h = cached if cached is not None else headers_of(latest["path"])
                    cols, table = h["cols"], h["table"]
                    state = "ok" if table else "notable"
            dates = sorted({str(v.get("fetched_on") or "") for v in vers if v.get("fetched_on")})
            info = {"first": dates[0] if dates else None, "last": dates[-1] if dates else None,
                    "n_dates": len(dates), "rows": latest.get("rows") if latest else None,
                    "codes": None, "table": table, "exists": latest is not None, "state": state,
                    "missing_versions": len(vers) - len(live)}
        f = files.get(d["file_id"])
        if f is None:
            f = files[d["file_id"]] = {"id": d["file_id"], "name": d["file"], "kind": d["kind"],
                                       "source": d["source"], "sheets": [], "first": None, "last": None,
                                       "n_dates": 0, "state": info["state"]}
        f["sheets"].append(d["sheet_id"])
        for k2, fn in (("first", min), ("last", max)):
            if info[k2]:
                f[k2] = info[k2] if not f[k2] else fn(f[k2], info[k2])
        f["n_dates"] = max(f["n_dates"], info.get("n_dates") or 0)
        if info["state"] == "ok":
            f["state"] = "ok"
        sheets.append({"id": d["sheet_id"], "name": d["sheet"], "file_id": d["file_id"],
                       "file": d["file"], "source": d["source"], "kind": d["kind"],
                       "headers": cols, **info})
        for c in cols:
            h = headers.setdefault(c, {"name": c, "sheets": []})
            h["sheets"].append(d["sheet_id"])
    _hdr_save()
    hl = sorted(headers.values(), key=lambda h: (-len(h["sheets"]), h["name"]))
    groups_def = load_aliases()
    amap = _alias_map(groups_def)
    grp = OrderedDict()
    for h in hl:
        k = _gkey(h["name"], amap)
        g = grp.get(k)
        if g is None:
            g = grp[k] = {"name": amap.get(_nk(h["name"])) or h["name"], "members": [], "sheets": []}
        g["members"].append(h["name"])
        g["sheets"] += [x for x in h["sheets"] if x not in g["sheets"]]
    gl = sorted(grp.values(), key=lambda g: (-len(g["sheets"]), g["name"]))
    return {"files": list(files.values()), "sheets": sheets, "headers": hl, "header_groups": gl,
            "aliases": alias_text(groups_def),
            "pending": pending, "elapsed": round(time.time() - t0, 2)}


# ── 抽出 ────────────────────────────────────────────────────────────────────
def _db_frame(table, codes=None, start=None, end=None):
    rows = store.explore_rows(table, codes, start, end)
    if not rows:
        return None
    jp = {**_BASE_JP, **_TABLE_JP[table]}
    out = []
    for r in rows:
        pl = r.pop("_payload", None) or {}
        d = {}
        for k, v in r.items():
            if k == "updated_at":
                d["取得日"] = str(v or "")[:10] or None     # DBに入れた（最後に更新した）日
                continue
            if k == "source":
                v = _SRC_JP.get(str(v or "").upper(), v)
            d[jp.get(k, k)] = v
        for k, v in pl.items():
            if k not in d:                       # 本体の列（証券コード・日付等）と同名の項目は本体を優先
                d[k] = v
        out.append(d)
    df = pd.DataFrame(out)
    if "取得元" in df.columns and df["取得元"].isna().all():
        df["取得元"] = "不明（取得元の記録なし）"
    return df


def _numify(df, keep_text=()):
    """全部が数字の列だけ数値に直す（証券コード・日付・ファイル名等の列は文字のまま）。"""
    df = df.copy()
    for c in df.columns:
        if c in keep_text or str(c) in _CODE_COLS or pd.api.types.is_numeric_dtype(df[c]):
            continue
        s = df[c].astype(str).str.replace(",", "", regex=False).str.strip()
        nonempty = s[s != ""]
        if nonempty.empty:
            continue
        num = pd.to_numeric(nonempty, errors="coerce")
        if num.notna().all():
            df[c] = pd.to_numeric(s.where(s != "", None), errors="coerce")
    return df


def _json_rows(df, limit):
    if df is None or df.empty:
        return []
    return json.loads(df.head(limit).to_json(orient="records", force_ascii=False, date_format="iso"))


def extract(files=None, sheets=None, headers=None, period=None, preview=100, save=True,
            merge_alias=True, wide=False, date_basis="trade"):
    """選んだファイル名・シートタブ名・ヘッダー項目のデータを抽出する（選択どうしは AND）。
    - ファイル名だけ: そのファイル（の全取得日のうち期間内）の全列
    - シートタブ名: そのシートだけ
    - ヘッダー項目: その列を持つシートから、その列（＋証券コード・取得日）だけ
    merge_alias: 同じ意味の項目名（load_aliases の組＋全角半角・空白の違い）を同じ項目として拾い、
                 出力の列名を選んだ名前にそろえる
    wide: シートごとの表に加えて「銘柄×日付」で横に並べた1つの表も作る
    date_basis: 横並びの日付。"trade"＝取引日（原本は日付の列→見出しの上の日付→ファイル名→取得日の順。
                DBは日付列）／"fetch"＝取得日（原本は取得日、DBは入れた日＝updated_at）
    戻り値: {"datasets": [...], "wide": {...}, "skipped": [...], "file": 保存したxlsx名, ...}"""
    start, end = parse_period(period)
    files, sheets = set(files or []), set(sheets or [])
    headers = [h for h in (headers or []) if h]
    if not (files or sheets or headers):
        raise ValueError("ファイル名・シートタブ名・ヘッダー項目のどれかを1つ以上選んでください")
    t0 = time.time()
    hset = set(headers)
    amap = _alias_map() if merge_alias else {}
    amap_date = _alias_map()                          # 取引日の列探しは、まとめる設定に関係なく使う
    code_key = _gkey("証券コード", amap) if merge_alias else None
    wide_src = []
    targets = [d for d in _datasets()
               if (not files or d["file_id"] in files) and (not sheets or d["sheet_id"] in sheets)]
    explicit = bool(files or sheets)
    results, skipped, payload = [], [], OrderedDict()
    toc = []
    for d in targets:
        where = f"{d['file']} / {d['sheet']}"
        if d["kind"] == "db":
            if hset and not _match(_db_columns(d["table"]), headers, merge_alias, amap):
                if explicit:
                    skipped.append({"target": where, "reason": "選んだヘッダー項目がこのシートにありません"})
                continue
            df = _db_frame(d["table"], None, start, end)
            if df is None:
                skipped.append({"target": where, "reason": f"期間（{period_label(start, end)}）のデータがありません"})
                continue
            front = ["証券コード", "日付", "取得日"]
            basis = {"DBの日付列": len(df)}
            dates = sorted(df["日付"].dropna().astype(str).unique().tolist()) if "日付" in df.columns else []
        else:
            vers = [v for v in d["versions"] if _in(v.get("fetched_on"), start, end)]
            if not vers:
                if explicit:
                    skipped.append({"target": where, "reason": f"期間（{period_label(start, end)}）に取得した原本がありません"})
                continue
            parts, miss, notable, nohdr = [], 0, 0, 0
            from collections import Counter
            basis = Counter()
            for v in vers:
                path = v.get("path") or ""
                if not os.path.exists(path):
                    miss += 1
                    continue
                if hset:
                    h = headers_of(path)
                    if h["table"] and not _match(h["cols"], headers, merge_alias, amap):
                        nohdr += 1
                        continue
                f = frame(path)
                if f is None:
                    notable += 1
                    continue
                f = f.copy()
                td, b = _trade_dates(f, path, v.get("fetched_on"), headers_of(path).get("title_date"), amap_date)
                basis.update(b)
                f.insert(0, "取得日", v.get("fetched_on"))
                f.insert(1, "取引日", td.values)
                f.insert(2, "ファイル", os.path.basename(path))
                parts.append(f)
            if not parts:
                why = []
                if miss:
                    why.append(f"原本が見つからない {miss}件")
                if notable:
                    why.append(f"表ではない（PDF等） {notable}件")
                if nohdr:
                    why.append(f"選んだヘッダー項目が無い {nohdr}件")
                if explicit or miss or notable:      # ヘッダーだけで選んだときの「列が無い」は黙って外す
                    skipped.append({"target": where, "reason": "／".join(why) or "抽出できる行がありません"})
                continue
            df = pd.concat(parts, ignore_index=True, sort=False).fillna("")
            if miss or notable:
                skipped.append({"target": where, "reason": f"一部除外：原本なし {miss}件／表でない {notable}件",
                                "partial": True})
            front = ["取得日", "取引日", "ファイル"]
            dates = sorted({str(v.get("fetched_on")) for v in vers})
        cc = _code_col(df)
        if cc is None and merge_alias:
            cc = next((c for c in df.columns if _gkey(c, amap) == code_key), None)
        if hset:
            pairs = [(c, o) for c, o in _match([str(c) for c in df.columns], headers, merge_alias, amap)
                     if c not in front]
            if not pairs:
                if explicit:
                    skipped.append({"target": where, "reason": "選んだヘッダー項目がこのシートにありません"})
                continue
            keep = [c for c in front if c in df.columns]
            if cc and cc not in keep and cc not in [c for c, _ in pairs]:
                keep.append(cc)
            df = df[keep + [c for c, _ in pairs]]
            ren = {c: o for c, o in pairs if c != o}
            if merge_alias and cc and cc in keep and cc != "証券コード" and "証券コード" not in df.columns:
                ren[cc] = "証券コード"
            if ren:
                df = df.rename(columns=ren)
                cc = ren.get(cc, cc)
        df = _numify(df, keep_text=front)
        name = d["sheet"] if d["kind"] == "raw" else f"DB_{d['sheet']}"
        if wide:
            wide_src.append((name, df, cc, "日付" if d["kind"] == "db" else "取引日", "取得日"))
        payload[name] = df
        toc.append({"シート": name, "ファイル": d["file"], "取得元": d["source"],
                    "行数": len(df), "列数": len(df.columns),
                    "日付": (f"{dates[0]}〜{dates[-1]}（{len(dates)}日）" if dates else "")})
        results.append({"file": d["file"], "sheet": d["sheet"], "sheet_id": d["sheet_id"],
                        "source": d["source"], "kind": d["kind"], "rows": len(df),
                        "columns": [str(c) for c in df.columns], "dates": [dates[0], dates[-1]] if dates else [],
                        "n_dates": len(dates), "trade_basis": dict(basis),
                        "preview": _json_rows(df, preview)})
    wide_res, wide_df = None, None
    if wide:
        wide_df, wide_res = _widen(wide_src, date_basis)
        if wide_df is not None:
            wide_res["preview"] = _json_rows(wide_df, preview)
    saved = None
    if save and payload:
        from .exporter import export
        book = OrderedDict([("目次", pd.DataFrame(toc))])
        if wide_df is not None:
            book["横並び（銘柄×" + ("取引日" if date_basis != "fetch" else "取得日") + "）"] = wide_df
        book.update(payload)
        saved = os.path.basename(export("データ目録抽出", book, "xlsx"))
    return {"datasets": results, "wide": wide_res, "skipped": skipped, "file": saved,
            "period": period_label(start, end), "total_rows": sum(r["rows"] for r in results),
            "elapsed": round(time.time() - t0, 2)}


def _widen(srcs, basis="trade"):
    """シートごとの表を「証券コード×日付」の1つの表に横に並べる。
    basis="trade"＝取引日（原本の取引日列・DBの日付列）／"fetch"＝取得日。同じ銘柄・日付が1シートに複数あれば後の行。
    同じ列名が複数のシートにあるときは「列名｜シート名」にする。コード列が無いシートは入れない。"""
    from collections import Counter
    skip = []
    use = []
    fetch = basis == "fetch"
    label = "取得日" if fetch else "取引日"
    for name, df, cc, tc, fc in srcs:
        dc = fc if fetch else tc
        if cc is None or cc not in df.columns or dc not in df.columns:
            skip.append(name)
            continue
        vals = [c for c in df.columns if c not in (cc, "ファイル", "取得日", "取引日", "日付", "証券コード")]
        if vals:
            use.append((name, df, cc, dc, vals))
    if not use:
        return None, {"rows": 0, "columns": [], "skipped": skip,
                      "note": "証券コードの列を持つシートが無いため、横に並べられませんでした"}
    cnt = Counter(v for _, _, _, _, vals in use for v in vals)
    frames = []
    for name, df, cc, dc, vals in use:
        t = df[[cc, dc] + vals].copy()
        t.columns = ["証券コード", label] + [v if cnt[v] == 1 else f"{v}｜{name}" for v in vals]
        t["証券コード"] = t["証券コード"].map(lambda x: _canon_code(str(x)) if str(x).strip() else "")
        t[label] = t[label].astype(str).str[:10]
        t = t[t["証券コード"] != ""].drop_duplicates(["証券コード", label], keep="last")
        frames.append(t.set_index(["証券コード", label]))
    w = pd.concat(frames, axis=1, sort=False).reset_index().sort_values(["証券コード", label])
    w = w.reset_index(drop=True)
    return w, {"rows": len(w), "columns": [str(c) for c in w.columns], "skipped": skip,
               "sheets": [n for n, *_ in use],
               "basis": basis,
               "note": ("取得日で並べています（原本＝取得した日、DB＝DBに入れた／最後に更新した日）" if fetch else
                        "取引日で並べています（原本＝日付の列→見出しの上の日付→ファイル名の日付→無ければ取得日で代用。"
                        "DB＝日付列）。代用した件数はシートごとの「取引日の根拠」に出ます")}


# ── 銘柄別ステータス ────────────────────────────────────────────────────────
def norm_code(code):
    c = _canon_code(str(code or "").strip().upper())
    if not _CODE_RE.match(c):
        raise ValueError(f"証券コードが読めません: {code}（例 7203 / 130A）")
    return c


def _history(code):
    """取得先別の履歴（data/by_source/*.db）から、同じ日付で値が変わった記録を拾う。"""
    from .bysite import OUT_DIR as BYSITE_DIR
    import sqlite3
    out = []
    if not os.path.isdir(BYSITE_DIR):
        return out
    for fn in sorted(os.listdir(BYSITE_DIR)):
        if not fn.endswith(".db"):
            continue
        try:
            conn = sqlite3.connect(f"file:{os.path.join(BYSITE_DIR, fn)}?mode=ro", uri=True)
        except sqlite3.Error:
            continue
        try:
            rows = conn.execute(
                "SELECT date, close, updated_at FROM prices WHERE code IN (?,?) AND date IN ("
                " SELECT date FROM prices WHERE code IN (?,?) GROUP BY date HAVING COUNT(*)>1)"
                " ORDER BY date, updated_at", (code, code + ".T", code, code + ".T")).fetchall()
            for d, cl, u in rows:
                out.append({"取得先": fn[:-3], "日付": d, "終値": cl, "記録時刻": u})
        except sqlite3.Error:
            pass
        finally:
            conn.close()
    return out


def stock_status(code, period=None, scope="latest", offset=0, budget=20.0, preview=None):
    """銘柄が持っている情報をDBと一括DL原本から全部集める。
    scope: "latest"＝各シートの最新の原本だけ（速い）／"period"＝期間内の全取得日。
    原本は時間の上限 budget 秒ごとに区切って読み、続きは next_offset から（画面が自動で呼ぶ）。
    DB・銘柄マスター・履歴は offset=0 のときだけ返す。"""
    t0 = time.time()
    c = norm_code(code)
    start, end = parse_period(period)
    codes = [c, c + ".T"]
    out = {"code": c, "period": period_label(start, end), "scope": scope}
    if not offset:
        attrs = store.stock_attrs([c]).get(c) or {}
        out["master"] = {"証券コード": c, **attrs} if attrs else {"証券コード": c, "銘柄名": store.stock_name(c)}
        db = OrderedDict()
        for table, label in DB_SHEETS.items():
            df = _db_frame(table, codes, start, end)
            if df is None:
                db[table] = {"label": label, "rows": 0, "columns": [], "data": []}
                continue
            if "証券コード" in df.columns:
                df = df.drop(columns=["証券コード"])
            if "日付" in df.columns:
                df = df.sort_values("日付", ascending=False)
            dates = df["日付"].dropna().astype(str) if "日付" in df.columns else pd.Series(dtype=str)
            db[table] = {"label": label, "rows": len(df), "columns": [str(x) for x in df.columns],
                         "first": dates.min() if len(dates) else None,
                         "last": dates.max() if len(dates) else None,
                         "data": _json_rows(df, preview or len(df))}
        out["db"] = db
        out["history"] = _history(c)
        out["failures"] = store.failures_for(codes)
    # 一括DL原本：コード列を持つシートから、この銘柄の行を拾う
    versions = []
    for d in _datasets():
        if d["kind"] != "raw":
            continue
        vers = [v for v in d["versions"] if _in(v.get("fetched_on"), start, end)
                and os.path.exists(v.get("path") or "")]
        if not vers:
            continue
        for v in (vers[-1:] if scope == "latest" else vers):
            versions.append((d, v))
    hits, nocode, notable = [], 0, 0
    i = int(offset or 0)
    while i < len(versions):
        if time.time() - t0 > budget and i > int(offset or 0):
            break
        d, v = versions[i]
        i += 1
        h = headers_of(v["path"])
        if not h["table"]:
            notable += 1
            continue
        if not any(col in _CODE_COLS for col in h["cols"]):
            nocode += 1                          # 先頭で見てコード列が無いシートは本文を読まない
            continue
        f = frame(v["path"])
        if f is None:
            notable += 1
            continue
        cc = _code_col(f)
        if cc is None:
            nocode += 1
            continue
        m = f[f[cc].map(lambda x: _canon_code(x) if x else "") == c]
        if len(m):
            hits.append({"file": os.path.basename(v["path"]), "sheet": d["sheet"], "source": d["source"],
                         "date": v.get("fetched_on"), "columns": [str(x) for x in m.columns],
                         "data": _json_rows(m, 500)})
    _hdr_save()
    out.update({"files": hits, "scanned": i - int(offset or 0), "total_files": len(versions),
                "next_offset": i if i < len(versions) else None,
                "no_code_sheets": nocode, "not_table": notable,
                "elapsed": round(time.time() - t0, 2)})
    return out


def stock_export(code, period=None, scope="latest"):
    """銘柄別ステータスをxlsxに保存（DBの表＋ヒットした原本のシート）。output に新規保存。"""
    st = stock_status(code, period, scope, offset=0, budget=10 ** 9)
    book = OrderedDict()
    m = st.get("master") or {}
    book["銘柄情報"] = pd.DataFrame([m])
    for table, x in (st.get("db") or {}).items():
        if x["rows"]:
            book[f"DB_{x['label']}"] = pd.DataFrame(x["data"], columns=x["columns"])
    for h in st["files"]:
        book[f"{h['sheet'][:20]}_{str(h['date'] or '')[2:]}"] = pd.DataFrame(h["data"], columns=h["columns"])
    if st.get("history"):
        book["値の変更履歴"] = pd.DataFrame(st["history"])
    from .exporter import export
    return os.path.basename(export(f"銘柄_{st['code']}", book, "xlsx")), st
