# -*- coding: utf-8 -*-
"""
仕様書（SPEC_PROMPT.md）とコードの食い違いを機械的に探す。
使い方：quant_sniper フォルダで  python tools/factcheck.py
本物の data/quantsniper.db には触れない（一時フォルダのDBで確かめる）。
仕様書かコードを直したら、必ずこれを実行して「不一致 0」を確認すること。
"""
import sys, re, os, json, subprocess, sqlite3, inspect, tempfile, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
DOC = open(os.environ.get("DOCPATH","SPEC_PROMPT.md"), encoding="utf-8").read()
R = []
def ck(cat, item, ok, detail=""):
    R.append((cat, item, bool(ok), detail))

def section(title_start, next_prefix="\n## 第"):
    i = DOC.index(title_start); j = DOC.find(next_prefix, i + 5)
    return DOC[i: j if j > 0 else None]

def table_rows(text):
    rows = []
    for line in text.splitlines():
        if line.startswith("|") and not re.match(r"^\|\s*-", line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows.append(cells)
    return rows[1:] if rows else []

# 1. ディレクトリツリー
tree = section("### 4-1", "### 4-2")
listed = set()
stack = []
for line in tree.splitlines():
    m = re.match(r"^([│ ]*)[├└]── (\S+)", line)
    if not m: continue
    depth = len(m.group(1)) // 4
    name = m.group(2)
    stack = stack[:depth] + [name.rstrip("/")]
    if not name.endswith("/"): listed.add("/".join(stack))
# 配布物（ZIPの中身）＝ Git で追跡しているファイル。Git が無い（ZIPで使っている）ときは
# フォルダを歩き、使っているうちにできるもの（第4-2章・.gitignore）を除く。
# 以前は歩いた結果をそのまま比べていたので、取得した原本・DBの控え・テストの一時ファイルまで
# 「仕様書に無い」と数えていた。
import fnmatch
def _git_files():
    try:
        # quotepath=false：日本語のファイル名を "\\346..." のように引用させない
        r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files"],
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return {f for f in r.stdout.splitlines() if f}
    except Exception:
        pass
    return None
_RUNTIME = ("data/quantsniper.db", "data/by_source/", "data/backups", "data/raw/", "output/",
            ".pytest_cache/", "settings.json", "data/explore_aliases.json", "data/field_catalog.json")
_ign = [l.strip() for l in open(".gitignore", encoding="utf-8") if l.strip() and not l.startswith(("#", "!"))]
def _ignored(rel):
    if rel in listed:                     # 仕様書に載せた配布物（output/.gitkeep など）は数える
        return False
    if rel.startswith(_RUNTIME):
        return True
    for pat in _ign:
        p = pat.rstrip("/")
        if fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(rel, p + "/*") or \
           any(fnmatch.fnmatch(part, p) for part in rel.split("/")):
            return True
    return False
actual = _git_files()
if actual is None:
    actual = set()
    for root, dirs, files in os.walk("."):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git", ".venv", "venv")]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), ".").replace("\\", "/")
            if not _ignored(rel):
                actual.add(rel)
actual.discard(".gitignore")
ck("ツリー", "記載ファイルが全部実在", listed <= actual, str(sorted(listed - actual)))
ck("ツリー", "実在ファイルが全部記載", actual <= listed | {"output/raw"}, str(sorted(actual - listed)))
py = [p for p in actual if p.endswith(".py")]
m = re.search(r"Pythonファイルは合計 \*\*(\d+)個\*\*.*?`core/` の(\d+)個", DOC)
ck("ツリー", "Pythonファイルの数（仕様書）", m and len(py) == int(m.group(1)), f"仕様{m and m.group(1)} 実際{len(py)}")
ck("ツリー", "core/ の数（仕様書）", m and len([q for q in py if q.startswith("core/")]) == int(m.group(2)))

# 2. API
api_doc = set()
for c in table_rows(section("## 第10章")):
    if len(c) >= 2 and c[0].startswith("`/"):
        api_doc.add((c[1], c[0].strip("`")))
src = open("app.py", encoding="utf-8").read()
api_code = {(m.group(1).upper(), m.group(2)) for m in re.finditer(r'@app\.(get|post)\("([^"]+)"\)', src)}
ck("API", "仕様書のAPI＝コードのAPI", api_doc == api_code,
   f"仕様のみ{sorted(api_doc-api_code)} コードのみ{sorted(api_code-api_doc)}")
# 第10章の見出しに書いた本数が実数と合っているか（見出しだけ古くなる事故を防ぐ）
_m = re.search(r"## 第10章 API一覧（`app\.py`、全(\d+)本）", DOC)
ck("API", "見出しの本数が実数と一致", bool(_m) and int(_m.group(1)) == len(api_code),
   f"見出し {_m.group(1) if _m else '不明'} / 実際 {len(api_code)}")
ck("API", "実行中は409", '), 409' in src)
ck("API", "検索は最大50件", "search_stocks(request.args.get(\"q\", \"\"), 50)" in src)
ck("API", "履歴は直近20件", "recent_jobs(20)" in src)

# 3. 設定
from core.settings import DEFAULT_SETTINGS, MODES, SLEEP_FLOOR, WAF_BACKOFF, WAF_MARKERS
doc_set = {}
for c in table_rows(section("## 第12章")):
    if len(c) >= 2 and re.match(r"^[a-z_]+$", c[0]): doc_set[c[0]] = c[1]
def parse(v):
    if v in ("true", "false"): return v == "true"
    if v == "null": return None
    if v.startswith(("[", "{")): return json.loads(v)
    try: return float(v) if "." in v else int(v)
    except ValueError: return v
ck("設定", "キーが一致", set(doc_set) == set(DEFAULT_SETTINGS),
   f"仕様のみ{set(doc_set)-set(DEFAULT_SETTINGS)} コードのみ{set(DEFAULT_SETTINGS)-set(doc_set)}")
bad = {k: (doc_set[k], DEFAULT_SETTINGS[k]) for k in doc_set if k in DEFAULT_SETTINGS and parse(doc_set[k]) != DEFAULT_SETTINGS[k]}
ck("設定", "初期値が一致", not bad, str(bad))
ui = open("templates/index.html", encoding="utf-8").read()
hidden = [k for k in ("freshness_skip","recycle_every","wait_timeout_ms","wait_switch_after","extract_switch_after") if k in ui]
ck("設定", "新設定5つは画面に無い（記述どおり）", not hidden, str(hidden))

# 4. モード
doc_modes = {}
for c in table_rows(section("## 第5章", "### モードを追加")):
    if c and c[0].startswith("`"): doc_modes[c[0].strip("`")] = c
ck("モード", "キーが一致", set(doc_modes) == set(MODES))
for k, c in doc_modes.items():
    m = MODES[k]
    ck("モード", f"{k} 名前・engine・銘柄・期間",
       c[1] == m["label"] and c[2] == m["engine"] and (c[3] == "必要") == m["tickers"]
       and ((c[4] == "あり") == m["period"]), f"{c[1:5]} vs {m['label']},{m['engine']},{m['tickers']},{m['period']}")

# 5. CLI
cli_doc = {}
for c in table_rows(section("## 第11章")):
    if c and c[0].startswith("`"):
        cli_doc[c[0].strip("`")] = set(re.findall(r"`(--[a-z0-9-]+)`", c[1]))
for sub, flags in cli_doc.items():
    out = subprocess.run([sys.executable, "cli.py", sub, "--help"], capture_output=True, text=True).stdout
    real = set(re.findall(r"(--[a-z0-9-]+)", out)) - {"--help"}
    ck("CLI", f"{sub} のオプション", flags == real, f"仕様のみ{flags-real} コードのみ{real-flags}")
out = subprocess.run([sys.executable, "cli.py", "--help"], capture_output=True, text=True).stdout
subs = set(re.findall(r"\{([a-z,-]+)\}", out)[0].split(","))
ck("CLI", "サブコマンドが一致", subs == set(cli_doc), f"仕様のみ{set(cli_doc)-subs} コードのみ{subs-set(cli_doc)}")
_m = re.search(r"## 第11章 コマンド（`cli\.py`、サブコマンド(\d+)つ）", DOC)
ck("CLI", "見出しの数が実数と一致", bool(_m) and int(_m.group(1)) == len(subs), f"見出し {_m and _m.group(1)} / 実際 {len(subs)}")

# 6. 定数・閾値
from core import browser, extract, utils
def doc_has(s): return s in DOC
ck("定数", "SLEEP_FLOOR（仕様書: 最低 1.5秒）", doc_has(f"最低 **{SLEEP_FLOOR}秒**"))
b1, b2, b3 = WAF_BACKOFF
ck("定数", "WAF_BACKOFF（仕様書: 60→180→600）", doc_has(f"**{b1}秒 → {b2}秒 → {b3}秒**"))
ck("定数", "WAF文言", all(("「" + m + "」") in DOC or m in DOC for m in WAF_MARKERS[:1]))
ck("定数", "固定待機（仕様書: FIXED_WAIT_MS）", doc_has(f"`FIXED_WAIT_MS = {browser.FIXED_WAIT_MS}`"))
for k, sel in browser.WAIT_SELECTORS.items():
    ck("定数", f"待ち条件 {k}（仕様書に `{sel}`）", doc_has(f"`{sel}`"))
order = inspect.signature(extract.Chain.__init__).parameters["order"].default
tbl = [c for c in table_rows(section("### 7-11", "\n### ") if False else DOC[DOC.index("### 7-11"):DOC.index("## 第8章")]) if c and c[0].isdigit()]
ck("定数", "抽出の順（仕様書の表）", tuple(c[1] for c in tbl) == order, str([c[1] for c in tbl]))
ph = inspect.signature(utils.expected_price_date).parameters["ready_hour"].default
mh = inspect.signature(utils.expected_margin_date).parameters["ready_hour"].default
ck("定数", f"株価の更新 {ph}時（仕様書）", doc_has(f"**{ph}時以降**"))
ck("定数", f"信用残の更新 火曜{mh}時（仕様書）", doc_has(f"**火曜{mh}時以降**"))
sc = open("core/scrapers.py", encoding="utf-8").read()
m = re.search(r"timedelta\(days=(\d+)\)", sc)
ck("定数", "信用残の余裕日数（仕様書）", m and doc_has(f"**{m.group(1)}日の余裕**"))
m = re.search(r"margin_empty_streak == (\d+)", sc)
ck("定数", "信用残の表が続けて無い警告の件数（仕様書）", m and doc_has(f"{m.group(1)}銘柄続けて見つからない"))
m = re.search(r"setInterval\(poll, (\d+)\)", ui)
ck("定数", "画面の問い合わせ間隔（仕様書）", m and doc_has(f"{int(m.group(1))/1000:g}秒ごと"))
ck("定数", "異常時の再試行は1銘柄1回", "crash_retried" in open("core/runner.py", encoding="utf-8").read() and doc_has("**同じ銘柄を1回だけ**"))
rx = r"(?:\d{3}[0-9A-Z]|\d{5})"
ck("定数", "コード正規表現が3か所にある",
   all(rx in open(f, encoding="utf-8").read().replace("0-9A-Za-z", "0-9A-Z") for f in ("core/utils.py", "core/merge.py", "templates/index.html")))

# 7. データベース
from core import store
_tmp = tempfile.mkdtemp()
shutil.copy("data/stocks_seed.xlsx", _tmp)
store.DB_PATH = os.path.join(_tmp, "quantsniper.db")     # 本物のDBに触れない
store.init_db()
con = sqlite3.connect(store.DB_PATH)
doc_db = {}
for c in table_rows(section("## 第8章")):
    if c and c[0].startswith("`"):
        cols = set(re.sub(r"（.*?）", "", c[1] + "," + c[2]).replace(" ", "").replace("なし", "").split(","))
        doc_db[c[0].strip("`")] = {x for x in cols if x}
real_tables = {r[0] for r in con.execute("select name from sqlite_master where type='table' and name!='sqlite_sequence'")}
ck("DB", "テーブルが一致", set(doc_db) == real_tables, str(real_tables ^ set(doc_db)))
for t, cols in doc_db.items():
    real = {r[1] for r in con.execute(f"pragma table_info({t})")}
    ck("DB", f"{t} の列", cols == real, f"仕様のみ{cols-real} コードのみ{real-cols}")
ck("DB", "ATTACHを使っていない", "ATTACH" not in open("core/store.py", encoding="utf-8").read().replace("ATTACH は使わない", ""))

# 8. requirements
req = [l.split("#")[0].strip() for l in open("requirements.txt", encoding="utf-8") if l.split("#")[0].strip()]
doc_req = [c[0].strip("*") for c in table_rows(section("### 3-2", "### 3-3")) if c]
ck("依存", "requirements と仕様書の表が一致", set(req) == set(doc_req), f"仕様のみ{set(doc_req)-set(req)} コードのみ{set(req)-set(doc_req)}")

# 9. JPX
from core import jpxsources as js
_file_rows = {c[0]: c for c in table_rows(section("配布ファイル（`JPX_FILE_TARGETS`", "automation JSON がファイル一覧を配信するページ（")) if c}
_pdf_rows2 = {c[0]: c for c in table_rows(section("PDF（`JPX_PDF_TARGETS`", "月間相場表は")) if c}
ck("JPX", "配布ファイル数が仕様書の表と一致", len(js.JPX_FILE_TARGETS) == len(_file_rows), f"コード{len(js.JPX_FILE_TARGETS)} 表{len(_file_rows)}")
_m = re.search(r"HTML表（`JPX_HTML_TARGETS`、(\d+)件）", DOC)
ck("JPX", "HTML表の数が仕様書と一致", bool(_m) and int(_m.group(1)) == len(js.JPX_HTML_TARGETS),
   f"仕様 {_m and _m.group(1)} / コード {len(js.JPX_HTML_TARGETS)}")
_m = re.search(r"配布ファイル（`JPX_FILE_TARGETS`、(\d+)件）", DOC)
ck("JPX", "配布ファイルの見出しの数", bool(_m) and int(_m.group(1)) == len(js.JPX_FILE_TARGETS))
_m = re.search(r"PDF（`JPX_PDF_TARGETS`、(\d+)件）", DOC)
ck("JPX", "PDFの見出しの数", bool(_m) and int(_m.group(1)) == len(js.JPX_PDF_TARGETS))
ck("JPX", "PDF数が仕様書の表と一致", len(js.JPX_PDF_TARGETS) == len(_pdf_rows2), f"コード{len(js.JPX_PDF_TARGETS)} 表{len(_pdf_rows2)}")
names = [t["sheet"] for t in js.JPX_HTML_TARGETS]
ck("JPX", "HTML表の名前が仕様書に全部ある", all(n in DOC for n in names), str([n for n in names if n not in DOC]))

# 9-6 更新見張り：ルールの数と「当てる語」が仕様書の表と一致するか
from core import watch as _watch
_wrows = [c for c in table_rows(section("### 9-6", "## 第10章")) if c]
ck("JPX", "見張りルール数が仕様書の表と一致", len(_watch.RULES) == len(_wrows),
   f"コード{len(_watch.RULES)} 表{len(_wrows)}")
_wdoc = [c[0].split("（")[0].strip() for c in _wrows]
_wcode = [r["match"] for r in _watch.RULES]
ck("JPX", "見張りルールの当てる語が仕様書と同じ順で一致", _wdoc == _wcode,
   f"仕様{_wdoc} コード{_wcode}")
ck("JPX", "見張りの間隔の下限は10分", _watch.WATCH_MIN_INTERVAL == 10)
jpx_rows = {c[0]: c for c in table_rows(section("配布ファイル（`JPX_FILE_TARGETS`", "automation JSON がファイル一覧を配信するページ（")) if c}
prev_page = None
for t in js.JPX_FILE_TARGETS:
    c = jpx_rows.get(t["sheet"])
    if not c:
        ck("JPX", f"{t['sheet']} が仕様書の表にある", False); continue
    page = c[1].strip("`") if c[1] != "同上" else prev_page
    prev_page = page
    # ファイル名の例は `…` で囲む。後ろに注記（例：`1030.csv`（MMDD。年が入らない））が
    # 付くことがあるので、最初のバッククォート内だけを取り出す。
    _m = re.search(r"`([^`]+)`", c[2])
    ex = _m.group(1) if _m else c[2].strip("`")
    # pattern の {year} は実行時に今年へ置き換わる（第9-3章「{year} の約束」）。
    # 仕様書の例は年を <年> と書く約束なので、同じ年を入れて突き合わせる。
    _yr = str(__import__("datetime").date.today().year)
    _pat = t["pattern"].replace("{year}", _yr)
    ex = ex.replace("<年>", _yr)
    ck("JPX", f"{t['sheet']} のページとファイル名の例（仕様書）",
       t["url"].endswith(page) and re.search(_pat, ex) is not None, f"仕様 {page} / {ex}")
pdf_rows = {c[0]: c for c in table_rows(section("PDF（`JPX_PDF_TARGETS`", "決まりごと：")) if c}
for t in js.JPX_PDF_TARGETS:
    c = pdf_rows.get(t["sheet"])
    if t.get("direct"):
        # 日付で直接URLを組み立てる日報PDFは pattern を持たない。parser だけ照合する
        ok = bool(c) and c[2].split("（")[0].strip() == t["parser"]
    else:
        ok = bool(c) and re.search(t["pattern"], c[1].strip("`")) is not None \
            and c[2].split("（")[0].strip() == t["parser"]
    ck("JPX", f"{t['sheet']} のファイル名の例と読み方（仕様書）", ok, str(c))
# automation JSON がファイル一覧を配信する取得先（JSON→最新1本）
_json_rows = {c[0]: c for c in table_rows(section("automation JSON がファイル一覧を配信するページ（`JPX_JSON_FILE_TARGETS`",
                                                 "JS描画ページのうち")) if c}
ck("JPX", "JSON取得先の数が仕様書の表と一致", len(js.JPX_JSON_FILE_TARGETS) == len(_json_rows),
   f"コード{len(js.JPX_JSON_FILE_TARGETS)} 表{len(_json_rows)}")
for t in js.JPX_JSON_FILE_TARGETS:
    c = _json_rows.get(t["sheet"])
    ok = bool(c) and t["json"].endswith(c[1].strip("`")) \
        and t["date"] in c[2] and t["file"] in c[2] and c[3].strip() == t["parser"]
    ck("JPX", f"{t['sheet']} のJSONとキー（仕様書）", ok, str(c))
ck("JPX", "JSONの後は間隔を空ける（理念1）",
   "sleep_interruptible(wait, job.stop_flag)" in open("core/bulk.py", encoding="utf-8").read())
# 日報PDFの専用パーサ（estset / boq）が存在し、登録されていること
from core.pdfparse import PARSERS as _P, BOQ_COLS as _BQ, ESTSET_COLS as _EC
ck("PDF", "パーサ estset / boq がある", "estset" in _P and "boq" in _P)
_dp = {t["sheet"]: t.get("parser") for t in js.JPX_PDF_TARGETS}
ck("PDF", "概算精算表は estset で読む", _dp.get("日報_概算精算表") == "estset", str(_dp.get("日報_概算精算表")))
ck("PDF", "債券相場表は boq で読む", _dp.get("日報_債券相場表") == "boq", str(_dp.get("日報_債券相場表")))
ck("PDF", "BOQ_COLS は22列", len(_BQ) == 22, f"実際 {len(_BQ)}")
ck("PDF", "ESTSET_COLS は13列", len(_EC) == 13, f"実際 {len(_EC)}")
ck("PDF", "estset/boq が仕様書に書かれている", "`estset`" in DOC and "`boq`" in DOC)
# 判定機能(C)の公式株価元：JPX日報stq
from core import stqbar as _sq
import inspect as _insp
ck("規格", "stqbar がある", hasattr(_sq, "load") and hasattr(_sq, "make_get_bar"))
ck("規格", "stqの日足は後場終値を終値にする", "pm[3] if pm[3] is not None else am[3]" in _insp.getsource(_sq.bars_from_frame))
ck("規格", "stqの高安は前場後場の最大最小", 'max(his)' in _insp.getsource(_sq.bars_from_frame)
   and 'min(los)' in _insp.getsource(_sq.bars_from_frame))
ck("規格", "stqは確定値として扱う（15:45以上）", _sq.FINAL_TIME >= "15:45:00")
_gb = _insp.getsource(_sq.make_get_bar)
ck("規格", "stqは日付が合う行だけに使う", "byday.get(date" in _gb)
from core import ledger as _lg
ck("規格", "前場後場の高安で立会を注記する", "_touch_session" in _insp.getsource(_lg.judge_one)
   and "前場高値" in _insp.getsource(_lg._touch_session))
ck("規格", "stqbar が仕様書に書かれている", "stqbar.py" in DOC)
ck("JPX", "urljoin を使っている", "urljoin(page_url" in open("core/bulk.py", encoding="utf-8").read())
ck("JPX", "見出し探索(_find_header)を結合で使う", "_find_header(df)" in open("core/bulk.py", encoding="utf-8").read())

# 10. PDF・PTS
from core import pdfparse
doc_cols = re.search(r"3行目の14個の値（この順番）：(.+)", DOC).group(1).strip().split(" / ")
ck("PDF", "14列の順番", pdfparse.QUOTE_COLS == doc_cols)
bsrc = open("core/bulk.py", encoding="utf-8").read()
pts_cols = re.search(r"- 出力列：(.+)", DOC).group(1).strip().split(" / ")
blk = bsrc[bsrc.index("rows.append({", bsrc.index("def fetch_pts")):]
blk = blk[:blk.index("})")]
code_cols = re.findall(r'"([^"]+)":', blk)
ck("PTS", "出力列（仕様書の順番どおり）", pts_cols == code_cols, f"仕様{pts_cols} 実際{code_cols}")
ck("PTS", "URL2本", "pts_info_execution_J.js" in bsrc and "pts_info_stock_ref_data.js" in bsrc)
ck("日証金", "download_info.json と既知4URL", "download_info.json" in bsrc and all(x in bsrc for x in ("zandaka.csv", "shina.csv", "meigara.csv", "seigenichiran.csv")))

# 11. 実行して確かめる（規格表の例）
from core.utils import normalize_ticker as nt, to_num as tn, expected_price_date as epd, expected_margin_date as emd
from datetime import datetime
for c in table_rows(section("### 7-1", "\n判定の正規表現")):
    inp = c[0].strip("`").split("`")[0]
    exp = None if "無効" in c[1] else c[1].strip("`")
    ck("規格", f"normalize_ticker({inp}) 仕様書どおり", nt(inp) == exp, f"仕様{exp} 実際{nt(inp)}")
for c in table_rows(section("### 7-2", "### 7-3")):
    inp = c[0].strip("`").split("`")[0]
    exp = None if c[1] == "None" else float(re.match(r"[\d.]+", c[1]).group(0))
    got = tn(inp)
    ck("規格", f"to_num({inp}) 仕様書どおり", (got is None and exp is None) or (got is not None and exp is not None and abs(got - exp) < 1e-9), f"仕様{exp} 実際{got}")
H = DEFAULT_SETTINGS["holidays"]
ck("規格", "9/22 10時 → 株価 9/18", epd(datetime(2026, 9, 22, 10), H) == "2026-09-18")
ck("規格", "9/22 10時 → 信用残 9/11", emd(datetime(2026, 9, 22, 10)) == "2026-09-11")
ck("規格", "9/22 19時 → 信用残 9/18", emd(datetime(2026, 9, 22, 19)) == "2026-09-18")
store.seed_stocks_if_empty()
ck("規格", "銘柄 4,441", store.stock_count() == 4441, str(store.stock_count()))
ck("規格", "内国株式 3,707", len(store.filter_stocks(domestic=True)) == 3707)
from core.utils import guard_sleep
ck("規格", "待ち時間は1.5秒未満にならない", guard_sleep(0.1, 0.2)[0] == 1.5)

# 結果
ng = [r for r in R if not r[2]]
print(f"チェック {len(R)} 件 / 合格 {len(R)-len(ng)} / 不一致 {len(ng)}")
cats = {}
for c, i, ok, d in R: cats.setdefault(c, [0, 0]); cats[c][0 if ok else 1] += 1
print("分類別:", {k: f"{v[0]}合格" + (f"・{v[1]}不一致" if v[1] else "") for k, v in cats.items()})
for c, i, ok, d in ng: print(f"  ✗ [{c}] {i}: {d}")
shutil.rmtree(_tmp, ignore_errors=True)
sys.exit(1 if ng else 0)
