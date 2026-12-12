# -*- coding: utf-8 -*-
"""抽出ロイド君1号の 起動・終了・点検（start_all.bat / stop_all.bat / health_check.bat の中身）。

  python tools/launcher.py start    … 本体を起動してブラウザを開く（二重起動はしない）
  python tools/launcher.py stop     … 本体を安全に終了する（取得中なら保存してから）
  python tools/launcher.py health   … 稼働状況・ライブラリ・設定・DB・ポートを点検する
  python tools/launcher.py check    … 準備ができているか（setup.bat の最後に使う）

終了コード
  0 … うまくいった（health/check は NG なし）
  1 … 失敗（原因と対処を画面に出す）
  2 … 注意（失敗ではないが、読んでほしいことがある）
  3 … ライブラリが足りない（start_all.bat はこれを見て setup を続けて実行する）

守っていること
  ・本体を止める相手は「run/server.json に書かれた PID」で、しかもそのプロセスが
    このフォルダの app.py であると確かめられたものだけ。ポート番号だけで止めない
  ・別のソフトや、別のフォルダの抽出ロイド君は止めない
  ・取得が動いているときは、保存と取得記録の書き出しが終わるまで待つ。強制終了は
    利用者が「はい」と答えたときだけ（stop_all.bat --force を付けたときも）
  ・APIキーなどの値はログにも画面にも出さない（名前だけ）
  ・取得先のサイトには一切アクセスしない（点検も手元とこの端末の本体だけ）

標準ライブラリだけで動く（psutil が無いときは、プロセスの確認だけ省いて続ける）。
"""

import argparse
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core import consolelog, runfile          # noqa: E402  （どちらも標準ライブラリだけ）

APP_NAME = "抽出ロイド君1号"
DEFAULT_PORT = 5000
PY_MIN, PY_MAX = (3, 10), (3, 14)             # setup/launch.ps1 と同じ範囲
LOG_NAME = "launcher.log"
LOG_MAX_BYTES = 1_000_000                    # これを超えたら launcher.1.log … に回す
LOG_BACKUPS = 5
SETUP_LOG_KEEP = 10                          # setup_*.log を何本残すか
NEEDED_FILES = ("app.py", "cli.py", "core", "templates", "static", "requirements-core.txt")
WORK_DIRS = ("data", "output", "logs", runfile.RUN_DIR_NAME)
# requirements の配布名 → import するときの名前（違うものだけ）
IMPORT_NAME = {"beautifulsoup4": "bs4", "scikit-learn": "sklearn", "pymupdf": "fitz",
               "camelot-py": "camelot", "paddlepaddle": "paddle"}

try:                                          # 無くても動く（プロセスの確認だけ省く）
    import psutil
except Exception:                             # pragma: no cover - setup 前の Python
    psutil = None


# ── 表示とログ ───────────────────────────────────────────────────────────
class Reporter:
    """画面に出して、同じ内容を logs/launcher.log にも残す。"""

    MARK = {"ok": "OK  ", "warn": "注意", "ng": "NG  ", "info": "    "}

    def __init__(self, root, title):
        self.root = root
        self.counts = {"ok": 0, "warn": 0, "ng": 0}
        self.ng_lines = []
        self.warn_lines = []
        self.log_dir = os.path.join(root, "logs")
        self.log_path = os.path.join(self.log_dir, LOG_NAME)
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            rotate(self.log_path)
        except OSError:
            pass
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._log(f"===== {title} {stamp} =====")
        self.say(f"== {APP_NAME} {title}  {stamp} ==")

    def _log(self, line):
        try:
            with open(self.log_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
        except OSError:
            pass

    def say(self, text=""):
        try:
            print(text, flush=True)
        except UnicodeEncodeError:            # 古いコンソールでも落ちない
            print(text.encode("ascii", "replace").decode(), flush=True)

    def head(self, text):
        self.say("")
        self.say(f"[{text}]")
        self._log(f"[{text}]")

    def _mark(self, kind, text, fix=""):
        if kind in self.counts:
            self.counts[kind] += 1
        line = f"  {self.MARK[kind]}  {text}"
        self.say(line)
        self._log(line)
        if fix:
            for part in fix.split("\n"):
                self.say(f"          → {part}")
                self._log(f"          → {part}")
        if kind == "ng":
            self.ng_lines.append(text)
        elif kind == "warn":
            self.warn_lines.append(text)

    def ok(self, text, fix=""):
        self._mark("ok", text, fix)

    def warn(self, text, fix=""):
        self._mark("warn", text, fix)

    def ng(self, text, fix=""):
        self._mark("ng", text, fix)

    def info(self, text):
        self._mark("info", text)

    def summary(self):
        c = self.counts
        line = f"== 結果: OK {c['ok']} / 注意 {c['warn']} / NG {c['ng']} =="
        self.say("")
        self.say(line)
        self._log(line)
        self.say(f"   記録: {self.log_path}")
        return c


def rotate(path, max_bytes=LOG_MAX_BYTES, backups=LOG_BACKUPS):
    """大きくなったログを launcher.1.log … に回す（古いものから消える）。"""
    try:
        if os.path.getsize(path) <= max_bytes:
            return False
    except OSError:
        return False
    base, ext = os.path.splitext(path)
    for i in range(backups, 0, -1):
        src = f"{base}.{i - 1}{ext}" if i > 1 else path
        dst = f"{base}.{i}{ext}"
        try:
            if os.path.exists(dst):
                os.remove(dst)
            if os.path.exists(src):
                os.replace(src, dst)
        except OSError:
            pass
    return True


def prune_logs(root):
    """日付ごとのログを、決めた本数だけ残して消す。"""
    log_dir = os.path.join(root, "logs")
    gone = consolelog.prune(log_dir, consolelog.PREFIX, consolelog.KEEP_FILES)
    gone += consolelog.prune(log_dir, "setup_", SETUP_LOG_KEEP)
    return gone


def tail(path, n=30):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()[-n:]
    except OSError:
        return []


# ── この端末の本体への問い合わせ（取得先のサイトには出ない） ───────────────
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # プロキシを通さない


def http(port, path, method="GET", body=None, headers=None, timeout=3.0):
    """(状態コード, JSONまたは文字列) を返す。つながらなければ (None, 理由)。"""
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            status, raw, ctype = r.status, r.read(2 * 1024 * 1024), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        status, raw, ctype = e.code, e.read(2 * 1024 * 1024), e.headers.get("Content-Type", "")
    except (OSError, urllib.error.URLError, ValueError) as e:
        return None, str(getattr(e, "reason", e))
    text = raw.decode("utf-8", "replace")
    if "json" in ctype:
        try:
            return status, json.loads(text)
        except ValueError:
            pass
    return status, text


def port_open(port, timeout=0.7):
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def same_folder(a, b):
    def norm(p):
        return os.path.normcase(os.path.abspath(str(p or ""))).rstrip("\\/")
    return bool(a) and bool(b) and norm(a) == norm(b)


def probe(port):
    """ポートの持ち主を調べる。
      None                                   … 誰も使っていない
      {"ours": True, "pid", "root", ...}     … 抽出ロイド君の本体（/api/version の中身）
      {"ours": False}                        … 別のソフト
    本体が重い処理で返事に時間がかかっているときは、待ち受けているプロセスを見て
    app.py なら本体とみなす（"busy": True）。別のソフトと取り違えないため。
    """
    if not port_open(port):
        return None
    status, body = http(port, "/api/version", timeout=10.0)
    if status == 200 and isinstance(body, dict) and body.get("name") == APP_NAME:
        return {"ours": True, **body}
    if status is None:
        _, pid = port_owner(port)
        p = proc_of(pid)
        path = _app_py_of(p) if p is not None else None
        if path:
            return {"ours": True, "busy": True, "pid": pid, "root": os.path.dirname(path)}
    return {"ours": False, "status": status}


# ── プロセス（psutil があるときだけ） ──────────────────────────────────────
def proc_of(pid):
    if psutil is None or not pid:
        return None
    try:
        p = psutil.Process(int(pid))
        if p.status() == getattr(psutil, "STATUS_ZOMBIE", "zombie"):
            return None
        return p
    except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
        return None


def _app_py_of(p):
    """そのプロセスが動かしている app.py の絶対パス（app.py でなければ None）。"""
    try:
        cmd = p.cmdline()
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        return None
    for arg in cmd[1:]:
        if os.path.basename(arg).lower() == "app.py":
            if os.path.isabs(arg):
                return arg
            try:
                return os.path.join(p.cwd(), arg)
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                return None
    return None


def is_our_server(p, root):
    """このフォルダの app.py を動かしているプロセスか。"""
    path = _app_py_of(p) if p is not None else None
    return bool(path) and same_folder(os.path.dirname(path), root)


def runfile_alive(info, root):
    """run/server.json の PID が、まだこのフォルダの本体として生きているか。
    PIDの使い回し（別のプロセスが同じ番号になる）を、作られた時刻で見分ける。"""
    if not info:
        return False
    p = proc_of(info.get("pid"))
    if p is None:
        if psutil is None:                    # 確かめられない。ポートで見る
            found = probe(int(info.get("port") or DEFAULT_PORT))
            return bool(found and found.get("ours") and found.get("pid") == info.get("pid"))
        return False
    try:
        created = p.create_time()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
    started = float(info.get("started_ts") or 0)
    if started and created > started + 2:     # 管理情報より後に生まれた＝別のプロセス
        return False
    return is_our_server(p, root)


def app_processes(root=None):
    """app.py を動かしている Python を全部。root を渡すとそのフォルダのものだけ。
    .venv の python.exe は中継役で、本体はその子になる。中継役は除いて本体だけ返す。"""
    if psutil is None:
        return []
    found = {}
    for p in psutil.process_iter(["pid", "ppid"]):
        path = _app_py_of(p)
        if not path:
            continue
        folder = os.path.dirname(path)
        if root and not same_folder(folder, root):
            continue
        found[p.pid] = (p, folder)
    servers = []
    for pid, (p, folder) in found.items():
        try:
            kids = {c.pid for c in p.children()}
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            kids = set()
        if kids & set(found):                 # 子に app.py がいる＝中継役
            continue
        servers.append((p, folder))
    return servers


def port_owner(port):
    """ポートを待ち受けているプロセス（名前, PID）。分からなければ (None, None)。"""
    if psutil is None:
        return None, None
    try:
        conns = psutil.net_connections(kind="tcp")
    except (psutil.AccessDenied, OSError):
        return None, None
    for c in conns:
        if c.laddr and c.laddr.port == port and c.status == psutil.CONN_LISTEN and c.pid:
            try:
                return psutil.Process(c.pid).name(), c.pid
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return None, c.pid
    return None, None


def family(p, root):
    """終了後に残っていないか確かめる相手：本体の子・孫（ブラウザ部品など）と、
    このフォルダの .venv の中継役（本体の親）。(pid, 作られた時刻, 名前) の並び。"""
    out = []
    if p is None:
        return out
    try:
        for c in p.children(recursive=True):
            try:
                out.append((c.pid, c.create_time(), c.name()))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        parent = p.parent()
        if parent is not None:
            exe = ""
            try:
                exe = parent.exe()
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                pass
            venv = os.path.join(root, ".venv")
            if exe and os.path.normcase(os.path.abspath(exe)).startswith(
                    os.path.normcase(os.path.abspath(venv)) + os.sep) and _app_py_of(parent):
                out.append((parent.pid, parent.create_time(), parent.name()))
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    return out


def still_there(entries):
    """family() で控えたもののうち、まだ同じものが生きているもの。"""
    left = []
    for pid, created, name in entries:
        p = proc_of(pid)
        if p is None:
            continue
        try:
            if abs(p.create_time() - created) < 1.0:
                left.append((p, name))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return left


# ── 準備の確認 ──────────────────────────────────────────────────────────
_REQ_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*([^#;]*)")


def parse_requirements(path):
    """[(配布名, [(比較, 版), ...]), ...]。コメントと空行は飛ばす。"""
    out = []
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = _REQ_RE.match(line)
        if not m:
            continue
        specs = []
        for part in (m.group(3) or "").split(","):
            part = part.strip()
            sm = re.match(r"(==|>=|<=|!=|<|>|~=)\s*([0-9][0-9A-Za-z.\-]*)", part)
            if sm:
                specs.append((sm.group(1), sm.group(2)))
        out.append((m.group(1), specs))
    return out


def _vtuple(v):
    nums = []
    for part in str(v).split("."):
        m = re.match(r"\d+", part)
        if not m:
            break
        nums.append(int(m.group()))
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def version_ok(have, specs):
    h = _vtuple(have)
    for op, want in specs:
        w = _vtuple(want)
        good = {"==": h == w, ">=": h >= w, "<=": h <= w, "<": h < w, ">": h > w,
                "!=": h != w, "~=": h >= w and h[:len(want.split(".")) - 1] ==
                w[:len(want.split(".")) - 1]}[op]
        if not good:
            return False
    return True


def check_packages(req_path, do_import=False):
    """必要なライブラリの有無と版。[(配布名, 版 or None, 合っているか, 理由)]。"""
    from importlib import metadata, util
    rows = []
    for dist, specs in parse_requirements(req_path):
        mod = IMPORT_NAME.get(dist.lower(), dist.replace("-", "_"))
        try:
            have = metadata.version(dist)
        except metadata.PackageNotFoundError:
            have = None
        found = util.find_spec(mod) is not None if have else False
        reason = ""
        if not have or not found:
            rows.append((dist, None, False, "入っていません"))
            continue
        ok = version_ok(have, specs)
        if not ok:
            reason = "版が合いません（必要: " + ",".join(o + v for o, v in specs) + "）"
        if ok and do_import:
            try:
                __import__(mod)
            except Exception as e:            # 入っているが壊れている
                ok, reason = False, f"読み込めません（{type(e).__name__}: {str(e)[:80]}）"
        rows.append((dist, have, ok, reason))
    return rows


def python_ok():
    v = sys.version_info[:2]
    return PY_MIN <= v <= PY_MAX


def in_venv():
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def read_settings(root):
    """(状態, 中身)。状態は "none" / "ok" / "broken"。"""
    p = os.path.join(root, "settings.json")
    if not os.path.exists(p):
        return "none", {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        return ("ok", data) if isinstance(data, dict) else ("broken", {})
    except (OSError, ValueError):
        return "broken", {}


def secret_names():
    try:
        from core.preferences import SECRETS
        return sorted(SECRETS)
    except Exception:
        return []


def writable(folder):
    try:
        os.makedirs(folder, exist_ok=True)
        probe_file = os.path.join(folder, f".write_test_{os.getpid()}")
        with open(probe_file, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe_file)
        return True
    except OSError:
        return False


def chromium_check(timeout=90):
    """Playwright のブラウザ部品が実際に起動できるか（画面は出さない）。(ok, 説明)"""
    code = ("from playwright.sync_api import sync_playwright\n"
            "p = sync_playwright().start()\n"
            "b = p.chromium.launch(headless=True)\n"
            "print(b.version)\n"
            "b.close(); p.stop()\n")
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return False, f"{timeout}秒で起動しませんでした"
    except OSError as e:
        return False, str(e)
    if r.returncode == 0:
        return True, (r.stdout.strip().splitlines() or ["?"])[-1]
    last = (r.stderr or r.stdout).strip().splitlines()
    return False, (last[-1] if last else f"終了コード {r.returncode}")[:160]


# ── 共通の確認（start / check / health） ───────────────────────────────────
def section_python(rep):
    rep.head("Python・仮想環境")
    v = platform.python_version()
    if python_ok():
        rep.ok(f"Python {v}（{sys.executable}）")
    else:
        rep.ng(f"Python {v} は対象外です（{PY_MIN[0]}.{PY_MIN[1]}〜{PY_MAX[0]}.{PY_MAX[1]}）",
               "setup.bat を実行すると、合う版を探して .venv を作り直します")
    if in_venv():
        rep.ok("仮想環境（.venv）で動いています")
    else:
        rep.warn("仮想環境（.venv）の外の Python で動いています",
                 "setup.bat を実行すると .venv を用意します")
    rep.info(f"OS: {platform.platform()}")


def section_files(rep, root, create=True):
    rep.head("ファイル・フォルダ")
    missing = [n for n in NEEDED_FILES if not os.path.exists(os.path.join(root, n))]
    if missing:
        rep.ng("起動に要るファイルがありません: " + "、".join(missing),
               "GitHub の ZIP をもう一度展開し直してください（data・output・settings.json は残してください）")
    else:
        rep.ok("起動に要るファイルがそろっています")
    made, bad = [], []
    for d in WORK_DIRS:
        path = os.path.join(root, d)
        if not os.path.isdir(path):
            if not create:
                rep.warn(f"{d}/ がありません（起動時に作ります）")
                continue
            made.append(d)
        if not writable(path):
            bad.append(d)
    if made:
        rep.info("フォルダを作りました: " + "、".join(f"{d}/" for d in made))
    if bad:
        rep.ng("書き込めないフォルダがあります: " + "、".join(f"{d}/" for d in bad),
               "フォルダの読み取り専用を外すか、デスクトップなど書き込める場所に置き直してください")
    else:
        rep.ok("data/・output/・logs/・run/ に書き込めます")
    return not missing and not bad


def section_packages(rep, root, do_import=False):
    rep.head("ライブラリ（必須: requirements-core.txt）")
    rows = check_packages(os.path.join(root, "requirements-core.txt"), do_import=do_import)
    missing = []
    for dist, have, ok, reason in rows:
        if ok:
            rep.ok(f"{dist} {have}")
        else:
            missing.append(dist)
            rep.ng(f"{dist}: {reason}" + (f"（いまは {have}）" if have else ""))
    if missing:
        rep.say("          → setup.bat を実行すると足りないものだけを入れます（入っているものは上げません）")
    return missing


def section_settings(rep, root):
    rep.head("設定（settings.json）")
    state, cfg = read_settings(root)
    if state == "none":
        rep.ok("settings.json はまだありません（初期設定で動きます。APIキーは設定画面で入れられます）")
    elif state == "broken":
        rep.ng("settings.json が壊れていて読めません",
               "このままだと初期設定で動き、設定画面で保存したときに中身が上書きされます。\n"
               "settings.json をメモ帳で開いて直すか、名前を変えて退避してから起動してください")
        return False
    else:
        rep.ok("settings.json を読めました")
    names = secret_names()
    if names:
        have = [n for n in names if str(cfg.get(n) or "").strip()]
        rep.info(f"APIキー・パスワード類: 設定あり {len(have)} / 未設定 {len(names) - len(have)}"
                 "（値は表示しません。未設定でも、そのキーを使うモード以外は動きます）")
        if have:
            rep.info("設定あり: " + "、".join(have))
    return True


def section_db(rep, root):
    rep.head("データベース")
    any_db = False
    for name, label in (("quantsniper.db", "本体DB"), ("jsda_lending.sqlite", "貸借アーカイブDB"),
                        ("short_positions.sqlite", "空売り残高DB")):
        p = os.path.join(root, "data", name)
        if not os.path.exists(p):
            if name == "quantsniper.db":
                rep.info(f"{label}（data/{name}）はまだありません。初回起動時に作られます")
            continue
        any_db = True
        size = os.path.getsize(p) / 1024 / 1024
        try:
            uri = "file:" + urllib.request.pathname2url(os.path.abspath(p)) + "?mode=ro"
            con = sqlite3.connect(uri, uri=True, timeout=5)
            try:
                n = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            finally:
                con.close()
            rep.ok(f"{label}（data/{name}） {size:,.1f} MB・表 {n} 個を読めました")
        except sqlite3.Error as e:
            rep.ng(f"{label}（data/{name}）を開けません: {e}",
                   "本体を止めてから、DBのバックアップから戻すか、相談してください（消さないでください）")
    return any_db


def section_disk(rep, root):
    rep.head("ディスクの空き")
    try:
        free = shutil.disk_usage(root).free / 1024 ** 3
    except OSError:
        rep.warn("空き容量を調べられませんでした")
        return
    if free < 0.5:
        rep.ng(f"空きが {free:.1f} GB しかありません", "不要なファイルを消して空きを作ってください")
    elif free < 2:
        rep.warn(f"空きが {free:.1f} GB です（貸借アーカイブなどで足りなくなるおそれ）")
    else:
        rep.ok(f"空き {free:,.1f} GB")


# ── start ──────────────────────────────────────────────────────────────
def cmd_start(args):
    root, port = args.root, args.port
    url = f"http://127.0.0.1:{port}"
    rep = Reporter(root, "起動")
    prune_logs(root)
    rep.info(f"フォルダ: {root}")

    section_python(rep)
    if not python_ok():
        return finish(rep, 1)
    if not section_files(rep, root):
        return finish(rep, 1)
    missing = section_packages(rep, root)
    if missing:
        rep.say("")
        rep.say("  ライブラリが足りないので、続けて準備（setup）を実行します…")
        return finish(rep, 3)
    if not section_settings(rep, root):
        return finish(rep, 1)

    rep.head("二重起動の確認")
    info = runfile.read(root)
    if info and not runfile_alive(info, root):
        runfile.remove(root)
        rep.info("前回の管理情報が残っていたので片付けました（ウィンドウを閉じて終えた場合に残ります）")
    found = probe(port)
    if found and found.get("ours") and same_folder(found.get("root"), root):
        rep.ok(f"すでに起動しています（PID {found.get('pid', '?')}・起動 {found.get('started_at', '?')}）。"
               "二重には起動しません")
        open_browser(rep, url, args)
        return finish(rep, 0)
    if found and found.get("ours"):
        rep.ng(f"別のフォルダの抽出ロイド君がポート {port} で動いています: {found.get('root')}",
               "そちらのフォルダの stop_all.bat で止めてから、もう一度 start_all.bat を実行してください")
        return finish(rep, 1)
    if found:
        name, pid = port_owner(port)
        who = f"{name}（PID {pid}）" if name else (f"PID {pid}" if pid else "不明なソフト")
        rep.ng(f"ポート {port} を別のソフトが使っています: {who}",
               "こちらからは止めません。そのソフトを終了してから、もう一度実行してください")
        return finish(rep, 1)
    starting = [p for p, _ in app_processes(root)]
    if starting:
        rep.warn(f"このフォルダの本体が応答しないまま動いています（PID {starting[0].pid}）",
                 "起動の途中か、止まっています。少し待って health_check.bat で確かめるか、"
                 "stop_all.bat で止めてから起動し直してください")
        return finish(rep, 2)
    rep.ok(f"ポート {port} は空いています")

    rep.head("本体の起動")
    log_dir = os.path.join(root, "logs")
    env = dict(os.environ)
    env.update({"EDN1_LOG_DIR": log_dir, "EDN1_LAUNCHED_BY": "start_all",
                "EDN1_PORT": str(port), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    cmd = [sys.executable, "-X", "utf8", os.path.join(root, "app.py")]
    kw = {"cwd": root, "env": env}
    if os.name == "nt":                       # 本体は自分のウィンドウで動く（これまでと同じ見た目）
        kw["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    else:
        kw.update(start_new_session=True, stdin=subprocess.DEVNULL,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        child = subprocess.Popen(cmd, **kw)
    except OSError as e:
        rep.ng(f"本体を起動できませんでした: {e}")
        return finish(rep, 1)
    rep.info(f"起動しました（{os.path.basename(sys.executable)}・PID {child.pid}）。応答を待っています…")
    server_log = os.path.join(log_dir, f"{consolelog.PREFIX}{datetime.now():%Y%m%d}.log")

    t0 = time.time()
    ready = None
    last_note = t0
    while time.time() - t0 < args.wait:
        code = child.poll() if child is not None else None
        if code is not None:
            if app_processes(root):
                # start_all.bat が続けて押され、もう一方が先に鍵を取った。そちらの応答を待つ
                rep.info("同時に起動されたもう一方の本体が動いています。二重には起動せず、そちらを待ちます")
                child = None
                continue
            rep.ng(f"本体が起動の途中で終了しました（終了コード {code}）", "下のログの最後の方が原因です")
            show_tail(rep, server_log)
            return finish(rep, 1)
        found = probe(port)
        if found and found.get("ours") and same_folder(found.get("root"), root):
            ready = found
            break
        if found and not found.get("ours"):
            rep.ng(f"起動中にポート {port} を別のソフトに取られました")
            return finish(rep, 1)
        if time.time() - last_note >= 5:
            rep.say(f"          … {int(time.time() - t0)}秒")
            last_note = time.time()
        time.sleep(0.5)
    if not ready:
        rep.ng(f"{args.wait}秒待っても応答がありません",
               "起動に時間がかかっているか、止まっています。health_check.bat で確かめるか、"
               "stop_all.bat で止めてから起動し直してください")
        show_tail(rep, server_log)
        return finish(rep, 1)
    took = time.time() - t0
    rep.ok(f"本体が応答しました（{took:.1f}秒・PID {ready.get('pid')}）")

    time.sleep(2)                             # 起動直後に落ちていないか
    again = probe(port)
    if not (again and again.get("ours") and again.get("pid") == ready.get("pid")):
        rep.ng("起動した直後に本体が止まりました", "下のログの最後の方が原因です")
        show_tail(rep, server_log)
        return finish(rep, 1)
    info = runfile.read(root)
    if info and info.get("pid") == ready.get("pid"):
        rep.ok("管理情報（run/server.json）を確認しました")
    else:
        rep.warn("管理情報（run/server.json）が見当たりません",
                 "stop_all.bat はポートの持ち主を確かめて止めます（動作に支障はありません）")

    rep.head("画面とAPIの応答")
    check_pages(rep, port)

    rep.head("ブラウザ")
    open_browser(rep, url, args)

    rep.say("")
    rep.say(f"  本体: {url}")
    rep.say(f"  本体のログ: {server_log}")
    rep.say("  止めるとき: stop_all.bat（本体のウィンドウで Ctrl+C でも止まります）")
    return finish(rep, 0)


def check_pages(rep, port):
    ok = True
    for path, label in (("/", "メイン画面"), ("/api/jobs", "取得の履歴"),
                        ("/api/db/summary", "DBの集計")):
        t = time.time()
        status, body = http(port, path, timeout=20)
        ms = (time.time() - t) * 1000
        if status == 200:
            rep.ok(f"{label}（{path}）200・{ms:,.0f}ミリ秒")
        else:
            ok = False
            rep.ng(f"{label}（{path}）が開けません（{status or body}）",
                   "logs/ の server_日付.log の最後の方に原因が出ています")
    return ok


def open_browser(rep, url, args):
    if args.no_browser:
        rep.info(f"ブラウザは開きません（--no-browser）。URL: {url}")
        return True
    import webbrowser
    try:
        opened = webbrowser.open(url, new=2)
    except Exception:
        opened = False
    if opened:
        rep.ok(f"ブラウザで開きました: {url}")
    else:
        rep.warn("ブラウザを開けませんでした", f"ブラウザを起動して、このURLを開いてください: {url}")
    return opened


def show_tail(rep, path, n=25):
    lines = tail(path, n)
    if not lines:
        rep.say(f"          （ログがありません: {path}）")
        return
    rep.say(f"          ---- {os.path.basename(path)} の最後 {len(lines)} 行 ----")
    for line in lines:
        rep.say(f"          {line}")
    rep.say("          ----")


def finish(rep, code):
    rep.summary()
    rep._log(f"終了コード {code}")
    return code


# ── stop ───────────────────────────────────────────────────────────────
def ask(question, default, assume):
    """y/n を聞く。assume が True/False ならそれを使う。画面が無いときは default。"""
    if assume is not None:
        return assume
    if not sys.stdin or not sys.stdin.isatty():
        return default
    try:
        ans = input(f"  {question} [y/n]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    return ans in ("y", "yes", "はい")


def cmd_stop(args):
    root, port = args.root, args.port
    rep = Reporter(root, "終了")
    rep.info(f"フォルダ: {root}")
    if psutil is None:
        rep.warn("psutil が無いので、プロセスの確認を省きます（setup.bat で入ります）")

    rep.head("止める相手の確認")
    info = runfile.read(root)
    found = probe(port)
    target_pid, token = None, None
    if found and found.get("ours") and same_folder(found.get("root"), root):
        target_pid = found.get("pid")
        if info and info.get("pid") == target_pid:
            token = info.get("token")
    elif found and found.get("ours"):
        rep.warn(f"ポート {port} で動いているのは別のフォルダの抽出ロイド君です: {found.get('root')}",
                 "このフォルダの stop_all.bat からは止めません。そちらのフォルダの stop_all.bat を使ってください")
    elif found:
        name, pid = port_owner(port)
        who = f"{name}（PID {pid}）" if name else "別のソフト"
        rep.info(f"ポート {port} は {who} が使っています。抽出ロイド君ではないので止めません")

    if target_pid is None and info and runfile_alive(info, root):
        target_pid, token = info.get("pid"), info.get("token")
        rep.info("本体は応答していませんが、管理情報のプロセスが生きています")
    if target_pid is None:
        procs = app_processes(root)
        if procs:
            target_pid = procs[0][0].pid
            rep.info(f"管理情報はありませんが、このフォルダの本体が動いています（PID {target_pid}）")

    if target_pid is None:
        if info:
            runfile.remove(root)
            rep.info("残っていた管理情報（run/server.json）を片付けました")
        rep.ok("このフォルダの本体は動いていません（止めるものはありません）")
        return finish(rep, 2 if (found and found.get("ours")) else 0)

    proc = proc_of(target_pid)
    if psutil is not None:
        if proc is None or not is_our_server(proc, root):
            rep.ng(f"PID {target_pid} はこのフォルダの本体ではありません。止めません",
                   "health_check.bat で状況を確かめてください")
            return finish(rep, 1)
        rep.ok(f"本体を特定しました: PID {target_pid}（このフォルダの app.py）")
    else:
        rep.ok(f"本体を特定しました: PID {target_pid}（ポートの応答で確認）")
    kin = family(proc, root) if proc is not None else []
    if kin:
        rep.info("関連するプロセス: " + "、".join(f"{n}（{pid}）" for pid, _, n in kin))

    rep.head("終了の手続き")
    answering = bool(found and found.get("ours") and found.get("pid") == target_pid)
    wait_http = 30 if (found or {}).get("busy") else 10      # 重い処理中は返事が遅い
    if answering and token:
        hdr = {"X-EDN1-Token": token}
        status, body = http(port, "/api/shutdown", "POST", {}, hdr, timeout=wait_http)
        if status == 409 and isinstance(body, dict):
            jobs = body.get("jobs") or []
            names = "、".join(f"{j.get('label')}（{j.get('state')}）" for j in jobs) or "取得"
            rep.warn(f"取得が動いています: {names}")
            if not ask("取得を止めて（集めた分は保存してから）終了しますか", False, args.yes):
                rep.info("終了をやめました。本体はそのまま動いています")
                return finish(rep, 2)
            status, body = http(port, "/api/shutdown", "POST", {"stop_jobs": True}, hdr,
                                timeout=wait_http)
        if status == 202:
            rep.ok("本体が終了の要求を受け付けました（取得中なら保存してから止まります）")
        else:
            rep.warn(f"本体が終了の要求を受け付けませんでした（{status or body}）")
            if status is None:
                answering = False
            token = None
    if not token:
        job_id = None
        if answering:
            status, act = http(port, "/api/jobs/active", timeout=wait_http)
            if status != 200 or not isinstance(act, dict):
                answering = False
            else:
                job_id = act.get("job_id")
        if job_id:
            rep.warn(f"取得が動いています（{act.get('mode')}）")
            if not ask("取得を止めて（集めた分は保存してから）終了しますか", False, args.yes):
                rep.info("終了をやめました。本体はそのまま動いています")
                return finish(rep, 2)
            http(port, f"/api/stop/{job_id}", "POST", {}, timeout=wait_http)
            rep.info("取得に停止を伝えました。保存が済むのを待ちます")
            t0 = time.time()
            while time.time() - t0 < args.wait:
                _, act = http(port, "/api/jobs/active", timeout=wait_http)
                if not (isinstance(act, dict) and act.get("job_id")):
                    break
                time.sleep(1)
            else:
                rep.warn(f"{args.wait}秒待っても取得が終わりません")
                if not ask("強制終了しますか（いま取得中の分は保存されません）", False,
                           True if args.force else None):
                    rep.info("待つのをやめました。本体はそのまま動いています")
                    return finish(rep, 2)
            time.sleep(3)                     # 取得記録の書き出しの分
        if proc is None:
            rep.ng("この本体には、ここから安全に止める仕組みがありません",
                   "本体のウィンドウで Ctrl+C を押して止めてください（psutil が入ると、ここから止められます）")
            return finish(rep, 1)
        if not answering and not ask("本体が応答していません。強制終了しますか", False,
                                     True if args.force else None):
            rep.warn("本体が応答しないため、止めませんでした",
                     "少し待ってからもう一度 stop_all.bat を実行してください。\n"
                     "止まったままなら、stop_all.bat を開いて「y」と答えるか、--force を付けると強制終了します"
                     "（取得中の分は保存されません）")
            return finish(rep, 2)
        rep.info("本体に終了を指示します")
        _terminate(proc)

    rep.head("終了の確認")
    gone = wait_gone(rep, target_pid, port, args.wait)
    if not gone:
        why = "（取得の保存を待っています）" if token else ""
        rep.warn(f"{args.wait}秒待ってもまだ終わっていません{why}")
        if ask("強制終了しますか（いま取得中の分は保存されません）", False,
               True if args.force else None):
            p = proc_of(target_pid)
            if p is not None and is_our_server(p, root):
                _kill(p)
            gone = wait_gone(rep, target_pid, port, 15)
        else:
            rep.info("待つのをやめました。取得が止まり次第、本体は自分で終了します")
            return finish(rep, 2)
    if not gone:
        rep.ng(f"本体（PID {target_pid}）を止められませんでした",
               "本体のウィンドウを閉じるか、タスクマネージャーで python.exe（このPID）を終了してください")
        return finish(rep, 1)
    rep.ok(f"本体（PID {target_pid}）は終了しました")

    time.sleep(1)                             # 中継役（.venv の python.exe）が自分で閉じる分
    left = still_there(kin) if kin else []
    for p, name in left:
        rep.info(f"残っていた関連プロセスを終了します: {name}（{p.pid}）")
        _terminate(p)
    if left:
        time.sleep(3)
        for p, _ in left:
            try:
                if p.is_running():
                    _kill(p)
            except Exception:
                pass
        time.sleep(1)
    rest = still_there(kin) if kin else []
    if rest:
        rep.ng("関連プロセスが残っています: " + "、".join(f"{n}（{p.pid}）" for p, n in rest),
               "タスクマネージャーで終了してください")
    elif psutil is not None:
        rep.ok("関連するプロセスは残っていません" + ("" if kin else "（もともとありません）"))

    if runfile.read(root) is not None:
        cur = runfile.read(root)
        if cur.get("pid") == target_pid or not runfile_alive(cur, root):
            runfile.remove(root)
            rep.info("管理情報（run/server.json）を片付けました")
    else:
        rep.ok("管理情報（run/server.json）は片付いています")
    again = probe(port)
    if again and again.get("ours") and same_folder(again.get("root"), root):
        rep.ng(f"まだポート {port} で本体が応答しています")
        return finish(rep, 1)
    others = app_processes(root)
    if others:
        rep.ng("このフォルダの app.py がまだ動いています: " + "、".join(str(p.pid) for p, _ in others))
        return finish(rep, 1)
    rep.ok(f"ポート {port} は空きました")
    return finish(rep, 0)


def _terminate(p):
    try:
        p.terminate()
    except Exception:
        pass


def _kill(p):
    try:
        p.kill()
    except Exception:
        pass


def wait_gone(rep, pid, port, limit):
    t0 = time.time()
    last = t0
    while time.time() - t0 < limit:
        if psutil is not None:
            if proc_of(pid) is None:
                return True
        else:
            found = probe(port)
            if not (found and found.get("ours") and found.get("pid") == pid):
                return True
        if time.time() - last >= 5:
            _, act = http(port, "/api/jobs/active", timeout=3)
            what = f"（取得中: {act.get('mode')}）" if isinstance(act, dict) and act.get("job_id") else ""
            rep.say(f"          … {int(time.time() - t0)}秒{what}")
            last = time.time()
        time.sleep(0.5)
    return False


# ── health / check ─────────────────────────────────────────────────────
def cmd_check(args):
    """準備ができているか（本体は起動しない）。setup.bat の最後に使う。"""
    root = args.root
    rep = Reporter(root, "準備の確認")
    prune_logs(root)
    section_python(rep)
    section_files(rep, root)
    missing = section_packages(rep, root, do_import=True)
    section_optional(rep, root)
    if not missing:
        section_chromium(rep)
    section_settings(rep, root)
    section_db(rep, root)
    section_disk(rep, root)
    c = rep.summary()
    if c["ng"]:
        rep.say("  NG の行の「→」に対処が書いてあります。")
        return 1
    rep.say("  準備はできています。start_all.bat で起動できます。")
    return 0


def section_optional(rep, root):
    core = {d.lower() for d, _ in parse_requirements(os.path.join(root, "requirements-core.txt"))}
    extra = [(d, s) for d, s in parse_requirements(os.path.join(root, "requirements.txt"))
             if d.lower() not in core]
    if not extra:
        return
    from importlib import metadata
    have, lack = [], []
    for dist, _ in extra:
        try:
            have.append(f"{dist} {metadata.version(dist)}")
        except metadata.PackageNotFoundError:
            lack.append(dist)
    rep.head("ライブラリ（任意: requirements.txt）")
    rep.info("入っている: " + ("、".join(have) if have else "なし"))
    if lack:
        rep.info("入っていない（無くても本体は動きます。その手法だけ飛ばします）: " + "、".join(lack))


def section_chromium(rep):
    rep.head("ブラウザ部品（Chromium）")
    ok, what = chromium_check()
    if ok:
        rep.ok(f"起動できます（{what}）")
    else:
        rep.warn(f"起動できません: {what}",
                 "ブラウザで取るモードだけが使えません。setup.bat を実行すると入れ直します")


def cmd_health(args):
    root, port = args.root, args.port
    rep = Reporter(root, "点検")
    rep.info(f"フォルダ: {root}")
    section_python(rep)
    section_files(rep, root, create=False)
    missing = section_packages(rep, root, do_import=True)
    if psutil is None and "psutil" not in missing:
        rep.warn("psutil が読み込めません（プロセスの確認を省きます）")
    section_optional(rep, root)
    if not args.quick and not missing:
        section_chromium(rep)
    section_settings(rep, root)
    section_db(rep, root)
    section_server(rep, root, port)
    section_conflicts(rep, root, port)
    section_disk(rep, root)
    rep.head("ログ")
    log_dir = os.path.join(root, "logs")
    try:
        files = [f for f in os.listdir(log_dir) if f.endswith(".log")]
        size = sum(os.path.getsize(os.path.join(log_dir, f)) for f in files) / 1024 / 1024
        rep.ok(f"logs/ に {len(files)} 本・{size:,.1f} MB（古いものは自動で消えます）")
    except OSError:
        rep.warn("logs/ がありません（start_all.bat で作られます）")
    rep.info("取得先のサイトへの接続は調べていません（余計なアクセスをしないため）")
    c = rep.summary()
    if c["ng"]:
        rep.say("  NG の行の「→」に対処が書いてあります。")
        return 1
    return 0


def section_server(rep, root, port):
    rep.head(f"本体（http://127.0.0.1:{port}）")
    info = runfile.read(root)
    found = probe(port)
    ours_here = bool(found and found.get("ours") and same_folder(found.get("root"), root))
    if not found:
        if info and runfile_alive(info, root):
            rep.ng(f"本体のプロセス（PID {info.get('pid')}）は生きていますが、ポート {port} で応答しません",
                   "起動の途中か、止まっています。stop_all.bat で止めてから start_all.bat で起動し直してください")
        elif info:
            rep.warn("止まっていますが、前回の管理情報（run/server.json）が残っています",
                     "次の start_all.bat か stop_all.bat で自動で片付きます")
        else:
            rep.info("本体は止まっています（start_all.bat で起動します）")
        return
    if not ours_here:
        rep.info("このフォルダの本体は動いていません（ポートを使っている相手は次の欄）")
        return
    pid = found.get("pid")
    rep.ok(f"本体が動いています（PID {pid}・起動 {found.get('started_at')}・版 {found.get('label')}）")
    p = proc_of(pid)
    if psutil is not None:
        if p is not None and is_our_server(p, root):
            try:
                mem = p.memory_info().rss / 1024 / 1024
                rep.ok(f"プロセスを確認しました（メモリ {mem:,.0f} MB）")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                rep.ok("プロセスを確認しました")
        else:
            rep.ng(f"応答した本体の PID {pid} を、このフォルダの app.py として確かめられません")
    if info and info.get("pid") == pid:
        rep.ok("管理情報（run/server.json）と一致しています")
    elif info:
        rep.warn("管理情報（run/server.json）が動いている本体と違います",
                 "次の stop_all.bat で片付きます")
    else:
        rep.warn("管理情報（run/server.json）がありません（古い版で起動した本体です）",
                 "一度 stop_all.bat で止めてから start_all.bat で起動し直すと、記録されるようになります")
    if found.get("stale"):
        rep.warn(found["stale"])
    if found.get("closing"):
        rep.warn("終了処理の途中です（取得の保存を待っています）")
    check_pages(rep, port)
    status, act = http(port, "/api/jobs/active", timeout=5)
    if isinstance(act, dict) and act.get("job_id"):
        rep.info(f"いま取得中: {act.get('mode')}（ジョブ {act.get('job_id')}）")
    else:
        rep.info("いま動いている取得はありません")
    if found.get("next_run_at"):
        rep.info(f"自動トリガーの次の予定: {found['next_run_at']}")


def section_conflicts(rep, root, port):
    rep.head("ほかのソフトとの競合")
    found = probe(port)
    clean = True
    if found and not found.get("ours"):
        clean = False
        name, pid = port_owner(port)
        who = f"{name}（PID {pid}）" if name else "不明なソフト"
        rep.ng(f"ポート {port} を別のソフトが使っています: {who}",
               "そのソフトを終了しないと本体を起動できません（こちらからは止めません）")
    elif found and found.get("ours") and not same_folder(found.get("root"), root):
        clean = False
        rep.warn(f"別のフォルダの抽出ロイド君がポート {port} を使っています: {found.get('root')}",
                 "ブラウザはそちらを開きます。そちらの stop_all.bat で止めてから、このフォルダで起動してください")
    owner = (found or {}).get("pid")
    others = [(p, f) for p, f in app_processes()
              if not same_folder(f, root) and p.pid != owner]   # 上で伝えたものは重ねない
    for p, folder in others:
        clean = False
        rep.warn(f"別のフォルダの app.py が動いています: {folder}（PID {p.pid}）")
    dup = app_processes(root)
    if len(dup) > 1:
        clean = False
        rep.ng(f"このフォルダの本体が {len(dup)} 個動いています: " + "、".join(str(p.pid) for p, _ in dup),
               "stop_all.bat で止めてから、start_all.bat で1つだけ起動してください")
    if clean:
        rep.ok("競合はありません")


# ── 入口 ────────────────────────────────────────────────────────────────
def default_port():
    try:
        p = int(os.environ.get("EDN1_PORT", "") or DEFAULT_PORT)
    except ValueError:
        p = DEFAULT_PORT
    return p if 1 <= p <= 65535 else DEFAULT_PORT


def main(argv=None):
    ap = argparse.ArgumentParser(description=f"{APP_NAME} の起動・終了・点検")
    ap.add_argument("command", choices=["start", "stop", "health", "check"])
    ap.add_argument("--root", default=ROOT, help="本体のフォルダ（既定はこのファイルの1つ上）")
    ap.add_argument("--port", type=int, default=default_port(), help="待ち受けポート（既定5000）")
    ap.add_argument("--wait", type=int, default=None,
                    help="待つ秒数（start は応答待ち、stop は終了待ち）")
    ap.add_argument("--no-browser", action="store_true", help="start でブラウザを開かない")
    ap.add_argument("--yes", action="store_true", default=None,
                    help="stop で取得中でも止める（保存してから）")
    ap.add_argument("--force", action="store_true",
                    help="stop で待っても終わらないとき強制終了する")
    ap.add_argument("--quick", action="store_true", help="health でブラウザ部品の起動確認を省く")
    args = ap.parse_args(argv)
    args.root = os.path.abspath(args.root)
    if args.wait is None:
        args.wait = 120 if args.command == "start" else 180
    if not args.yes:
        args.yes = None
    try:
        return {"start": cmd_start, "stop": cmd_stop, "health": cmd_health,
                "check": cmd_check}[args.command](args)
    except KeyboardInterrupt:
        print("\n  中断しました", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
