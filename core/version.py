# -*- coding: utf-8 -*-
"""いま動いているコードがいつのものかを示す。

「更新したはずなのに直っていない」の切り分けに使う。原因はたいてい次のどれかで、
どれなのかを画面と起動時のログで分かるようにする。
  ・ファイルを入れ替えたがPythonを再起動していない（コードは起動時に読み込まれる）
  ・別のフォルダを起動している（ZIPを解凍した先と起動している先が違う）
  ・そもそも古いZIPを落としている

git があればコミットを、無ければ（ZIPで配った場合）ソースの最終更新時刻を出す。
起動した時点の値を固定して持つので、動かしたままファイルを入れ替えても
表示は変わらない。それが「再起動していない」の手がかりになる。
"""

import os
import subprocess
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

APP_NAME = "抽出ロイド君1号"
APP_VERSION = "1.0.0"

_ROOT = Path(__file__).resolve().parent.parent
_WATCH_DIRS = ("core", "tools")          # 最終更新を見る場所（app.py と cli.py も見る）


def _git(*args):
    try:
        out = subprocess.run(("git", "-C", str(_ROOT)) + args, capture_output=True,
                             text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


@lru_cache(maxsize=1)
def running_commit():
    """動いているコードのコミット（全部の桁）。ZIP で入れたとき・Git が無いときは None。"""
    return _git("rev-parse", "HEAD") or None


def _source_mtime():
    """ソースの最終更新時刻（最も新しいもの）とそのファイル名。"""
    newest, name = 0.0, ""
    for base in (_ROOT / f for f in ("app.py", "cli.py")):
        if base.exists():
            t = base.stat().st_mtime
            if t > newest:
                newest, name = t, base.name
    for d in _WATCH_DIRS:
        for p in (_ROOT / d).glob("*.py"):
            t = p.stat().st_mtime
            if t > newest:
                newest, name = t, f"{d}/{p.name}"
    return newest, name


def source_snapshot():
    """本体のソース（app.py と core/*.py）の大きさと更新時刻。

    「起動時刻より新しいか」だけで比べると、ZIP を解凍したときに中の時刻
    （GitHub でまとめた時刻）が付いて、起動より古い時刻になることがあり見逃す。
    ファイルごとに大きさと時刻を控えて、変わったかどうかで比べる。
    """
    snap = {}
    for p in [_ROOT / "app.py", *sorted((_ROOT / "core").glob("*.py"))]:
        try:
            st = p.stat()
        except OSError:
            continue
        snap[p.relative_to(_ROOT).as_posix()] = (st.st_size, int(st.st_mtime))
    return snap


# この取り込み（＝本体の起動）の時点のソース。動かしたまま入れ替えると、
# 読み込み済みの古いコードと、あとから読み込む新しいコードが混ざる
# （2026-12-16：古い chunk.py と新しい jpxdetail.py が混ざって JPX銘柄詳細が落ちた）。
_BOOT_SNAPSHOT = source_snapshot()


def changed_since_boot(snapshot=None):
    """起動したあとで入れ替わったソースの名前（無ければ空のリスト）。"""
    boot = _BOOT_SNAPSHOT if snapshot is None else snapshot
    now = source_snapshot()
    return sorted(k for k in set(boot) | set(now) if boot.get(k) != now.get(k))


def mixed_code_message(changed):
    """取得を止めるときの文。"""
    head = "・".join(changed[:3]) + (f" ほか{len(changed) - 3}個" if len(changed) > 3 else "")
    return (f"ツールのファイルが起動したあとで入れ替わっています（{head}）。"
            "このままだと古いコードと新しいコードが混ざるので、取得しません。"
            "いったんツールを閉じて、起動し直してから取得してください")


def build_info():
    """バージョン表示に使う一式。起動ごとに1回作れば足りる。"""
    mtime, newest_file = _source_mtime()
    commit = _git("rev-parse", "--short", "HEAD")
    info = {
        "name": APP_NAME,
        "version": APP_VERSION,
        "commit": commit,
        "commit_at": _git("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d %H:%M"),
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(_git("status", "--porcelain")) if commit else False,
        "source_at": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M") if mtime else "",
        "newest_file": newest_file,
        "root": str(_ROOT),
        "started_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "_started_ts": time.time(),
        "from_zip": not commit,
    }
    info["label"] = _label(info)
    return info


def _label(info):
    """1行で出す形。gitがあればコミット、無ければソースの更新時刻。"""
    if info["commit"]:
        s = f"{info['version']} ({info['commit']}"
        if info["commit_at"]:
            s += f" {info['commit_at']}"
        s += ")"
        if info["dirty"]:
            s += " ＋未コミットの変更あり"
        return s
    if info["source_at"]:
        return f"{info['version']}（ZIP配布・ソース更新 {info['source_at']}）"
    return info["version"]


def stale_hint(info, now=None):
    """起動してから中身が入れ替わっていたら、その旨を返す（無ければ空）。

    ファイルを上書きしても再起動していなければ、動いているのは古いコード。
    これが一番よくある「更新されていない」の原因なので、画面から見えるようにする。
    """
    changed = changed_since_boot()
    if changed:
        return (f"起動後にソースが更新されています（{changed[0]}"
                f"{f' ほか{len(changed) - 1}個' if len(changed) > 1 else ''}）。"
                f"Pythonを再起動すると新しいコードで動きます")
    mtime, name = _source_mtime()
    if not mtime:
        return ""
    started = info.get("_started_ts") or 0
    if started and mtime > started + 2:        # 2秒の余裕（起動中の書き込みを拾わない）
        when = datetime.fromtimestamp(mtime).strftime("%H:%M")
        return (f"起動後にソースが更新されています（{name} が {when}）。"
                f"Pythonを再起動すると新しいコードで動きます")
    return ""


def running_instance(port=5000, timeout=1.0):
    """すでに同じポートで動いている本体を調べる。

    「更新したのに直っていない」のもう一つの原因がこれ。二重に起動すると、
    後から起動した方はポートを取れずに落ち、ブラウザは先に動いている
    （古いフォルダの）方を開く。画面は何も変わらないので更新が効いていないように見える。

    返り値
      None                       … 誰も使っていない
      {"ours": True,  ...}       … 本体が動いている（root にそのフォルダ）
      {"ours": False, "port_busy": True} … 別のソフトがポートを使っている
    """
    import json
    import socket
    import urllib.error
    import urllib.request
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            pass
    except OSError:
        return None                                  # 誰もいない
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/version", timeout=timeout) as r:
            body = json.loads(r.read(64 * 1024).decode("utf-8", "replace"))
    except (OSError, ValueError, urllib.error.URLError):
        return {"ours": False, "port_busy": True, "port": port}
    if not isinstance(body, dict) or body.get("name") != APP_NAME:
        return {"ours": False, "port_busy": True, "port": port}
    return {"ours": True, "port": port, "root": body.get("root", ""),
            "label": body.get("label", ""), "started_at": body.get("started_at", "")}


def _same_folder(a, b):
    """同じフォルダか。Windows想定で大文字小文字と区切り文字の違いは同じ扱いにする
    （C:\\A と c:/a は同じ）。Linuxで動かしても判定を変えない。"""
    def norm(p):
        return os.path.abspath(str(p or "")).replace("\\", "/").rstrip("/").lower()
    return norm(a) == norm(b)


def already_running_message(found, root=None):
    """running_instance() の結果を、そのまま表示できる文にする。"""
    root = str(root or _ROOT)
    if not found:
        return ""
    port = found.get("port", 5000)
    if not found.get("ours"):
        return (f"ポート {port} が別のソフトに使われています。"
                f"そのソフトを終了してから、もう一度実行してください。")
    other = found.get("root", "")
    lines = [f"すでに起動しています（ポート {port}）。二重に起動はできません。"]
    if other and _same_folder(other, root) is False:
        lines += [
            f"  動いているのは: {other}",
            f"  いま実行したのは: {root}",
            "別のフォルダの方が動いています。画面を見ても更新が反映されません。",
            "動いている方のウィンドウを閉じてから、こちらをもう一度実行してください。",
        ]
    else:
        lines += [f"  フォルダ: {other or root}",
                  f"  起動: {found.get('started_at', '')}  版: {found.get('label', '')}",
                  "コードを入れ替えた場合は、そのウィンドウを閉じて開き直してください。"]
    return "\n".join(lines)


def console_banner(info):
    """起動時にコンソールへ出す行。"""
    lines = [f" {info['name']}  {info['label']}"]
    if info["from_zip"]:
        lines.append(" 更新の確認: この行の日時が落としたZIPと合っているかを見てください")
    lines.append(f" 実行フォルダ: {info['root']}")
    return lines
