# -*- coding: utf-8 -*-
"""取得は「1度に1つ」。画面（app.py）とコマンド（cli.py）が別のプロセスでも守る。

これまでの確認（jobs.running_job）は同じプロセスの中だけだったので、画面で取得中に
cli.py run を呼ぶと2つ同時に動き、同じ取得先に間隔を空けずにつないでしまうことがあった。

run/fetch.lock … OS のファイルの鍵。取得が終わるまで持っておく。途中で強制終了しても OS が外すので、
                 残った鍵を人が消す必要は無い（run/server.lock と同じ作り）。
run/fetch.json … いま取得しているもの（pid・モード・どこから・始めた時刻）。画面と記録に出すためだけに使う。
                 鍵が取れた＝持ち主はもう居ない、なので、残っていた古い fetch.json は次の取得が書き直す。

設定 fetch_lock_enabled を false にすると、これまでどおり同じプロセスの中だけを見る。
"""

import json
import os
import threading
import time
from datetime import datetime

from . import runfile
from .settings import BASE_DIR, HOME_DIR

LOCK_NAME = "fetch.lock"
INFO_NAME = "fetch.json"
# 鍵を置く実行フォルダ（None＝このツールのフォルダ。テストの中では作業用フォルダ）
ROOT = None if HOME_DIR == BASE_DIR else HOME_DIR
BUSY_EXIT = 3                    # cli.py が「ほかの取得が動いているので始めなかった」ときの終了コード
MESSAGE = "ほかの取得が動いています"
_LOCAL = threading.Lock()
_held = None                     # このプロセスが鍵を持っている間の Lock


def enabled(cfg=None):
    if cfg is None:
        from .settings import load_settings
        cfg = load_settings()
    v = cfg.get("fetch_lock_enabled", True)
    return not (v is False or str(v).lower() in ("false", "0", "no", "off"))


def _info_path():
    return os.path.join(runfile.run_dir(ROOT), INFO_NAME)


def _open():
    """鍵を取れたら開いたファイル、ほかが持っていれば None。"""
    return runfile.acquire_lock(ROOT, LOCK_NAME)


class Lock:
    """取った鍵。release を呼ぶまで、ほかの取得は始まらない。"""

    def __init__(self, fh):
        self._fh = fh

    def release(self):
        global _held
        with _LOCAL:
            if self._fh is None:
                return
            try:
                os.remove(_info_path())
            except OSError:
                pass
            self._fh.close()             # 閉じると OS が鍵を外す
            self._fh = None
            if _held is self:
                _held = None


def acquire(mode, by, cfg=None, wait=0):
    """取得を始める前に呼ぶ。始めてよければ Lock、ほかの取得が動いていれば None。

    wait … 自分のプロセスの前の取得が片付けをしている間、待つ秒数。画面では「終わった」と出てから
           取得記録や写しを書き終えるまで少しかかるので、続けて始めたものを断らないために待つ。
    鍵のファイルを作れないとき（書き込み禁止など）は OSError のまま上げる。黙って始めない。"""
    global _held
    if not enabled(cfg):
        return Lock(None)
    until = time.monotonic() + wait
    while _held is not None and time.monotonic() < until:
        time.sleep(0.1)
    with _LOCAL:
        if _held is not None:
            return None
        fh = _open()
        for _ in range(5):               # other() が一瞬だけ取って確かめている最中かもしれない
            if fh is not None:
                break
            time.sleep(0.1)
            fh = _open()
        if fh is None:
            return None
        info = {"pid": os.getpid(), "mode": mode, "by": by,
                "started_at": datetime.now().isoformat(timespec="seconds")}
        try:
            tmp = _info_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(info, f, ensure_ascii=False)
            os.replace(tmp, _info_path())
        except OSError:
            pass                         # 表示用。書けなくても、鍵は取れている
        _held = Lock(fh)
        return _held


def other(cfg=None):
    """ほかのプロセスが取得していれば、その中身（pid・mode・by・started_at。読めなければ空）。いなければ None。"""
    if not enabled(cfg):
        return None
    with _LOCAL:
        if _held is not None:
            return None                  # 動いているのは自分
        if not os.path.exists(os.path.join(runfile.run_dir(ROOT), LOCK_NAME)):
            return None
        fh = _open()
        if fh is not None:
            fh.close()
            return None
    try:
        with open(_info_path(), encoding="utf-8") as f:
            info = json.load(f)
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def describe(info):
    """「ほかの取得が動いています（コマンド・JPX 一括DL・05:30:10 から）」"""
    from .settings import MODES
    info = info or {}
    mode = str(info.get("mode") or "")
    parts = [str(info.get("by") or ""), MODES.get(mode, {}).get("label", mode),
             f"{str(info['started_at'])[11:19]} から" if info.get("started_at") else ""]
    detail = "・".join(p for p in parts if p)
    return MESSAGE + (f"（{detail}）" if detail else "")
