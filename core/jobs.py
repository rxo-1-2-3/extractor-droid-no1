# -*- coding: utf-8 -*-
"""ジョブ管理。状態・ログ・進捗・失敗銘柄の保持。"""

import os
import threading
import time
import uuid
from datetime import datetime
from urllib.parse import quote, quote_plus

from . import store
from .preferences import SECRETS
from .settings import load_settings

JOBS = {}
JOBS_LOCK = threading.Lock()
_CURRENT = threading.local()            # いまこのスレッドで動いているジョブ（失敗URLの記録先）


def set_current(job):
    _CURRENT.job = job


def get_current():
    return getattr(_CURRENT, "job", None)


class BlockedError(Exception):
    """相手サイトからアクセス制限を受けた。理念1に従い即座に停止する。"""


class Job:
    def __init__(self, mode, tickers, opts):
        self.id = uuid.uuid4().hex[:12]
        self.mode = mode
        self.tickers = list(tickers)
        self.opts = dict(opts or {})
        self.state = "queued"        # queued/running/stopping/done/blocked/error
        self.done = 0
        self.total = len(tickers)
        self.current = ""
        self.rows = 0
        self.skipped = 0             # 差分取得でスキップした件数
        self.remaining = list(tickers)
        self.failures = []           # [{"code":..., "reason":...}]
        self.error_urls = []         # [{"url":.., "reason":.., "source":.., "t":..}] 失敗した実URL
        self.logs = []
        self.file = None
        self.note = ""
        self.started = time.time()
        self.finished = None
        self.stop_flag = threading.Event()
        self.child = None            # 一括抽出：いま実行中の子ジョブ（進捗をこの親に映す）
        self.is_child = False        # 一括抽出の内部ジョブか（running_job から除外する）

    # ── ログ ──────────────────────────────────────────────────────────
    def redact(self, message):
        text = str(message)
        for key in SECRETS:
            value = self.opts.get(key)
            if isinstance(value, str) and value:
                for variant in {value, quote(value, safe=""), quote_plus(value, safe="")}:
                    text = text.replace(variant, "[非表示]")
        return text

    def log(self, level, msg):
        self.logs.append({"t": datetime.now().strftime("%H:%M:%S"),
                          "level": level, "msg": self.redact(msg)})
        if len(self.logs) > 2000:
            del self.logs[:500]

    def fail(self, code, reason):
        self.failures.append({"code": code, "reason": self.redact(reason)[:200]})
        self.log("error", f"{code} — 取得失敗: {reason}")

    def note_error_url(self, url, reason, source=None):
        """失敗した実URLを控える（クリックして調査できる一覧用）。同じURLは最新の理由に更新。"""
        if not url:
            return
        url = self.redact(url)
        reason = self.redact(reason)[:300]
        for e in self.error_urls:
            if e["url"] == url:
                e["reason"], e["source"], e["t"] = reason, source, datetime.now().strftime("%H:%M:%S")
                break
        else:
            self.error_urls.append({"url": url, "reason": reason, "source": source,
                                    "t": datetime.now().strftime("%H:%M:%S")})
            if len(self.error_urls) > 500:
                del self.error_urls[:100]
        try:
            store.record_fetch_error(self.id, url, source, reason, self.mode)
        except Exception:
            pass

    # ── 進捗 ──────────────────────────────────────────────────────────
    def snapshot(self, full=False):
        # 一括抽出：いま実行中の子ジョブがあれば、その詳細進捗をこの親の進捗として返す
        # （＝単体でそのモードを動かしたときと同じ「3/120ページ」等の表示・ログになる）
        child = self.child
        if child is not None and self.state == "running" \
                and child.state in ("queued", "running", "stopping"):
            s = child.snapshot(full)
            s["id"], s["mode"], s["state"] = self.id, self.mode, self.state
            s["note"] = self.note
            s["logs"] = self.logs[-300:]
            s["batch"] = {"step": self.done + 1, "steps": self.total,
                          "label": self.current, "mode": child.mode}
            s["error_urls"] = (child.error_urls + self.error_urls)[-200:]
            return s

        elapsed = (self.finished or time.time()) - self.started
        rate = self.done / elapsed if elapsed > 0 and self.done else 0
        eta = int((self.total - self.done) / rate) if rate > 0 else None
        finished = self.state in ("done", "blocked", "error")
        s = {
            "id": self.id, "mode": self.mode, "state": self.state,
            "done": self.done, "total": self.total, "current": self.current,
            "rows": self.rows, "skipped": self.skipped,
            "elapsed": int(elapsed), "eta": eta,
            "remaining_n": len(self.remaining),
            "failed_n": len(self.failures),
            "file": os.path.basename(self.file) if self.file else None,
            "note": self.note,
            "logs": self.logs[-300:],
            "error_urls": self.error_urls[-200:],
        }
        # 大きな配列は完了時のみ返す（ポーリング帯域の節約）
        if finished or full:
            s["remaining"] = self.remaining
            s["failed"] = [f["code"] for f in self.failures]
        return s

    def finish(self, state, note=""):
        self.state = state
        self.note = self.redact(note) if note else self.note
        self.finished = time.time()
        self.current = ""
        store.record_job(self)
        store.record_failures(self.id, self.failures)


def create(mode, tickers, opts):
    job = Job(mode, tickers, opts)
    with JOBS_LOCK:
        JOBS[job.id] = job
    store.record_job(job)
    purge()
    return job


def get(job_id):
    with JOBS_LOCK:
        return JOBS.get(job_id)


def running_job():
    with JOBS_LOCK:
        for j in JOBS.values():
            if j.state in ("queued", "running", "stopping") and not j.is_child:
                return j
    return None


def purge():
    """完了から一定時間経ったジョブをメモリから落とす（履歴はDBに残る）。"""
    ttl = float(load_settings().get("job_ttl_hours", 24)) * 3600
    now = time.time()
    with JOBS_LOCK:
        for jid in [k for k, v in JOBS.items()
                    if v.finished and now - v.finished > ttl]:
            JOBS.pop(jid, None)
