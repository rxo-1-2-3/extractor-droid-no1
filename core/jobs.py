# -*- coding: utf-8 -*-
"""ジョブ管理。状態・ログ・進捗・失敗銘柄の保持。"""

import os
import threading
from urllib.parse import quote, quote_plus
import time
import uuid
from datetime import datetime

from . import store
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
        # 一括抽出の各ステップの実績。[{"label","mode","seconds","rows","state"}]
        # 子ジョブに切り替わっても全体の時間が分かるようにするため、親が持つ。
        self.steps = []
        self.step_started = None     # いまのステップを始めた時刻（サイト別タイマーの起点）

    # ── 秘密情報の伏せ字 ───────────────────────────────────────────────
    def _secret_patterns(self):
        """ログに出してはいけない文字列（APIキー等）を、URLに入る形も含めて並べる。
        ログもエラーURL一覧も画面に出て保存もされるので、必ず通す。"""
        if getattr(self, "_secrets_cache", None) is not None:
            return self._secrets_cache
        try:
            from .preferences import SECRETS
            keys = set(SECRETS)
        except Exception:                                  # 取れなくても名前から拾う
            keys = set()
        hints = ("key", "password", "token", "cookie", "secret", "webhook", "mailaddress")
        values = []
        for name, value in (self.opts or {}).items():
            if name not in keys and not any(h in name.lower() for h in hints):
                continue
            text = str(value or "")
            if len(text) < 4:                              # 短すぎる値は巻き添えが大きい
                continue
            values.append(text)
        patterns = set()
        for text in values:
            patterns.update({text, quote(text, safe=""), quote_plus(text),
                             text.replace(" ", "+"), text.replace(" ", "%20")})
        # 長いものから消さないと、短い断片が先に消えて残りが露出する
        self._secrets_cache = sorted((p for p in patterns if p), key=len, reverse=True)
        return self._secrets_cache

    def redact(self, text):
        """秘密情報を伏せ字にした文字列を返す。"""
        out = str(text)
        for pattern in self._secret_patterns():
            if pattern in out:
                out = out.replace(pattern, "***")
        return out

    # ── ログ ──────────────────────────────────────────────────────────
    def log(self, level, msg):
        self.logs.append({"t": datetime.now().strftime("%H:%M:%S"),
                          "level": level, "msg": self.redact(msg)})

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
    def batch_progress(self, child=None):
        """一括抽出の全体の進み具合。子ジョブに切り替わってもリセットしない。

        サイト別のタイマー（snapshot の elapsed）はそのまま残し、こちらは
        一括を始めてからの合計を持つ。待機・リトライ・保存の時間も含まれる
        （開始時刻と現在時刻の差なので、内訳を問わず全部入る）。
        """
        now = time.time()
        total_elapsed = (self.finished or now) - self.started
        done_steps = len(self.steps)
        step_elapsed = (now - self.step_started) if (self.step_started and not self.finished) \
            else None
        return {
            "started_at": time.strftime("%H:%M:%S", time.localtime(self.started)),
            "finished_at": (time.strftime("%H:%M:%S", time.localtime(self.finished))
                            if self.finished else None),
            "elapsed": int(total_elapsed),            # 合計経過時間（秒）
            "step": min(done_steps + (1 if child is not None else 0), max(self.total, 1)),
            "steps": self.total,                      # 対象サイト数
            "done_steps": done_steps,                 # 完了サイト数
            "left_steps": max(self.total - done_steps, 0),   # 残りサイト数
            "percent": int(done_steps * 100 / self.total) if self.total else 0,
            "label": self.current,                    # 現在の抽出先
            "mode": child.mode if child is not None else "",
            "site_elapsed": int(step_elapsed) if step_elapsed is not None else None,
            "history": self.steps[-40:],              # 各サイトの所要時間
        }

    def snapshot(self, full=False, log_offset=0):
        # 一括抽出：いま実行中の子ジョブがあれば、その詳細進捗をこの親の進捗として返す
        # （＝単体でそのモードを動かしたときと同じ「3/120ページ」等の表示・ログになる）
        child = self.child
        if child is not None and self.state == "running" \
                and child.state in ("queued", "running", "stopping"):
            s = child.snapshot(full, log_offset)
            s["id"], s["mode"], s["state"] = self.id, self.mode, self.state
            s["note"] = self.note
            s["logs"] = self.logs[log_offset:]
            # 子の elapsed はサイト別タイマー。全体は batch 側に入れる
            s["batch"] = self.batch_progress(child)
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
            "logs": self.logs[log_offset:],
            "error_urls": self.error_urls[-200:],
        }
        # 一括抽出は、終わったあとも合計経過時間と各サイトの所要時間を見られるようにする
        if self.steps or self.total and self.mode.startswith("batch"):
            s["batch"] = self.batch_progress()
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
        try:
            store.save_job_log(self)
        except Exception:
            pass  # ログ永続化は最善努力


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
