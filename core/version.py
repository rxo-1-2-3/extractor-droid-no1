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

import subprocess
import time
from datetime import datetime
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
    mtime, name = _source_mtime()
    if not mtime:
        return ""
    started = info.get("_started_ts") or 0
    if started and mtime > started + 2:        # 2秒の余裕（起動中の書き込みを拾わない）
        when = datetime.fromtimestamp(mtime).strftime("%H:%M")
        return (f"起動後にソースが更新されています（{name} が {when}）。"
                f"Pythonを再起動すると新しいコードで動きます")
    return ""


def console_banner(info):
    """起動時にコンソールへ出す行。"""
    lines = [f" {info['name']}  {info['label']}"]
    if info["from_zip"]:
        lines.append(" 更新の確認: この行の日時が落としたZIPと合っているかを見てください")
    lines.append(f" 実行フォルダ: {info['root']}")
    return lines
