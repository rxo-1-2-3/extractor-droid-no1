# -*- coding: utf-8 -*-
"""起動中の本体の「管理情報」（run/server.json）。

start_all.bat / stop_all.bat / health_check.bat が、動いている本体を
**ポート番号だけに頼らずに**特定するために使う。本体（app.py）が起動時に自分で書き、
正常に終わるときに自分で消す。ウィンドウを閉じて落とした場合は残るので、
次の start_all / stop_all が「そのPIDはもう居ない」と確かめてから片付ける。

中身
  pid         本体そのもののプロセス番号（.venv の python.exe は中継役で、
              本体はその子として動くため、本体が自分で書く）
  parent_pid  中継役（.venv の python.exe など）のプロセス番号
  port        待ち受けポート
  root        実行フォルダ
  started_at  起動時刻（ISO形式）
  started_ts  起動時刻（UNIX秒。PIDの使い回しを見分けるのに使う）
  token       終了要求の合言葉（毎回作り直す。/api/shutdown に必要）
  launched_by 誰が起動したか（start_all / 起動.bat など）

標準ライブラリだけで書く（setup 前の Python からも読めるように）。
"""

import json
import os
import secrets
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN_DIR_NAME = "run"
FILE_NAME = "server.json"
LOCK_NAME = "server.lock"


def run_dir(root=None):
    return os.path.join(root or ROOT, RUN_DIR_NAME)


def path(root=None):
    return os.path.join(run_dir(root), FILE_NAME)


def new_token():
    return secrets.token_urlsafe(24)


def write(port, token, root=None, launched_by=""):
    """本体が起動したときに呼ぶ。書いた内容を返す。"""
    root = root or ROOT
    now = time.time()
    info = {
        "pid": os.getpid(),
        "parent_pid": os.getppid(),
        "port": int(port),
        "root": root,
        "started_at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "started_ts": now,
        "token": token,
        "launched_by": launched_by or "直接（python app.py など）",
    }
    os.makedirs(run_dir(root), exist_ok=True)
    tmp = path(root) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path(root))
    return info


def read(root=None):
    """無ければ None。壊れていても None（壊れた管理情報は無いのと同じ扱い）。"""
    p = path(root)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("pid"), int):
        return None
    return data


def remove(root=None, pid=None):
    """消す。pid を渡したときは、その pid が書いたものだけを消す
    （後から起動した別の本体の管理情報を、古い方の終了処理で消さないため）。"""
    p = path(root)
    if pid is not None:
        cur = read(root)
        if cur is not None and cur.get("pid") != pid:
            return False
    try:
        os.remove(p)
        return True
    except OSError:
        return False


def acquire_lock(root=None, name=LOCK_NAME):
    """このフォルダで本体を1つだけにするための鍵を取る。取れたら開いたファイルを返す
    （本体が終わるまで持っておく）。ほかの本体が持っていれば None。

    ポートの確認だけだと、start_all.bat を素早く2回押したときに両方が「空いている」と
    見てしまう。OSのファイルロックは本体が落ちれば（ウィンドウを閉じても）OSが外すので、
    残りっぱなしにならない。取得の鍵（core/fetchlock.py）も name を変えて同じ作りを使う。"""
    os.makedirs(run_dir(root), exist_ok=True)
    fh = open(os.path.join(run_dir(root), name), "a+")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh
