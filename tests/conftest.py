# -*- coding: utf-8 -*-
"""テスト全体の下敷き。

本物の output/ を見に行かせない。
原本キャッシュ（cache）と「続きから」（chunk）は実在するファイルで動くので、
実機で一度抽出したあとにテストを走らせると、キャッシュが当たって
リクエスト数の検査が落ちる。テスト中は置き場を作業用フォルダへ向ける。
settings.json も同じ理由で逃がす（保存系のテストが利用者の設定を書き換えてしまう）。

data/・output/・settings.json の置き場ごと分けるのは core/settings.py の _test_home（unittest でも効く）。
ここでは、1件ごとにまっさらにすることと、それでも本物に書こうとしたら落とすことをする。
"""

import os
import sys

import pytest

from core import cache, chunk, fields, jobs, store
from core import settings as settings_mod

_REAL = tuple(os.path.normcase(os.path.join(settings_mod.BASE_DIR, d)) + os.sep for d in ("data", "output"))
_REAL_CFG = os.path.normcase(os.path.join(settings_mod.BASE_DIR, "settings.json"))


def _guard(event, args):
    """本物の data/・output/・settings.json に書こうとしたら、書く前に落とす（KI-52）。"""
    if event == "open":
        path, _mode, flags = args
        if not isinstance(flags, int) or not flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            return
    elif event == "sqlite3.connect":
        path = args[0]
    else:
        return
    if not isinstance(path, (str, bytes, os.PathLike)):
        return
    p = os.path.normcase(os.path.abspath(os.fsdecode(path)))
    if p.startswith(_REAL) or p == _REAL_CFG:
        raise PermissionError(f"テストが本物のデータに書こうとしました: {p}")


sys.addaudithook(_guard)
store.init_db()                                  # 作業用の DB はまっさらなので、表を作っておく


@pytest.fixture(autouse=True)
def _isolate_output(tmp_path, monkeypatch):
    # 本物の settings.json を書き換えさせない（保存系のテストが利用者の設定を壊す）
    monkeypatch.setattr(settings_mod, "CFG_PATH", str(tmp_path / "settings.json"),
                        raising=False)
    monkeypatch.setattr(cache, "RAW_DIR", str(tmp_path / "raw"), raising=False)
    monkeypatch.setattr(chunk, "RESUME_DIR", str(tmp_path / "resume"), raising=False)
    monkeypatch.setattr(fields, "SEEN_PATH", str(tmp_path / "field_catalog.json"),
                        raising=False)
    # 積み上げ用のDB（空売り残高・日証協の貸借）も本物を書き換えさせない
    from core import lendstore, shortpos
    monkeypatch.setattr(lendstore, "DB_PATH", str(tmp_path / "jsda_lending.sqlite"), raising=False)
    monkeypatch.setattr(shortpos, "DB_PATH", str(tmp_path / "short_positions.sqlite"), raising=False)
    # 本物のデスクトップの T_N_E に写しを置かせない（core/tne.py）
    from core import tne
    monkeypatch.setattr(tne, "_DESKTOPS", (str(tmp_path / "desktop"),), raising=False)
    # 更新待ちの記録（data/stale_state.json）
    from core import freshness
    monkeypatch.setattr(freshness, "STATE_PATH", str(tmp_path / "stale_state.json"), raising=False)
    # 自動取得が動いたか・動かなかったかの記録（data/trigger_log.json）
    from core import triggerlog
    monkeypatch.setattr(triggerlog, "PATH", str(tmp_path / "trigger_log.json"), raising=False)
    # 取得の鍵（run/fetch.lock）。動いている本物のツールとぶつからないように
    from core import fetchlock
    monkeypatch.setattr(fetchlock, "ROOT", str(tmp_path), raising=False)
    yield
    # 前のテストの「待ち」のジョブが残ると、あとのテストが「取得中」と断られる（KI-43）
    with jobs.JOBS_LOCK:
        jobs.JOBS.clear()
