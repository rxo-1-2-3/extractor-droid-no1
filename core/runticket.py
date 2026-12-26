# -*- coding: utf-8 -*-
"""統合運転の札（T_N_E/連携/運転の札.json）を読む。書くのは統合コントローラーだけ。

統合運転の日は、コントローラーが取得・予想・配信を順に頼む。このツールの予約（時刻の自動取得・
見張り・更新待ち）まで動くと同じものを2回取るので、札が有効な間は見送る。

    {"schema_version": "tool-link/1", "data_type": "run.ticket",
     "run_id": "20261228-morning-01",
     "target_date": "2026-12-28",                   … 対象日（日本の日付）
     "session": "morning",                          … 時間帯（morning／night）
     "started_at": "2026-12-28T05:30:00+09:00",     … 始めた時刻
     "expires_at": "2026-12-28T08:55:00+09:00"}     … 期限（この時刻を過ぎたら効かない）

  札が無い・別の日・期限切れ … 今までどおり動く
  今日の札が期限内           … 見送る
  札が壊れていて読めない     … 見送って知らせる（二重に取るより、取らないほうを選ぶ）

画面とコマンド（cli.py run）は札を見ない。人の操作とコントローラーの依頼は通し、重なりは fetchlock で防ぐ。
設定 run_ticket_enabled を false にすると、札を見ない。
"""

import json
import os
import time
from datetime import date, datetime

from . import tne
from .utils import JST, jst_now

LINK_DIR, NAME = "連携", "運転の札.json"
OFF, ACTIVE, BROKEN = "", "active", "broken"
SESSIONS = {"morning": "朝", "night": "夜"}


def path(cfg=None):
    return os.path.join(tne.root(cfg), LINK_DIR, NAME)


def _when(value):
    """ISO の日時。時差が書いてなければ日本時間とみなす。"""
    d = datetime.fromisoformat(value)
    return d if d.tzinfo else d.replace(tzinfo=JST)


def _load(p):
    for left in (2, 1, 0):
        try:
            with open(p, encoding="utf-8-sig") as f:
                return json.load(f)
        except FileNotFoundError:
            raise
        except (OSError, ValueError):
            if not left:
                raise
            time.sleep(0.2)              # 書き換えの最中かもしれない


def check(cfg, now=None):
    """(状態, 理由)。状態は OFF（今までどおり動く）・ACTIVE（見送る）・BROKEN（見送って知らせる）。例外は出さない。"""
    v = cfg.get("run_ticket_enabled", True)
    if v is False or str(v).lower() in ("false", "0", "no", "off"):
        return OFF, ""
    now = now or jst_now()
    try:
        t = _load(path(cfg))
        day = date.fromisoformat(t["target_date"])
        if day != now.astimezone(JST).date():
            return OFF, ""
        until = _when(t["expires_at"])
        if now >= until:
            return OFF, ""
        session = SESSIONS.get(t.get("session"), "")
    except FileNotFoundError:
        return OFF, ""
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
        return BROKEN, f"運転の札が読めません（{path(cfg)}: {type(e).__name__}）。直すか消すまで、予約の取得をしません"
    return ACTIVE, f"統合運転の実行中（{session}{'・' if session else ''}{until.astimezone(JST):%H:%M} まで）"
