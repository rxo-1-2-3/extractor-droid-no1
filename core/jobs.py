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
# 終了処理（stop_all.bat → /api/shutdown）に入ったら立てる。立っている間は新しいジョブを作らない
# （自動トリガーや画面のボタンが、止めている最中に次の取得を始めないように）。
CLOSING = threading.Event()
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
        self.state = "queued"        # queued/running/stopping/done/partial/blocked/error
        self.done = 0
        self.total = len(tickers)
        self.current = ""
        self.rows = 0
        self.skipped = 0             # 差分取得でスキップした件数
        self.remaining = list(tickers)
        self.results = []            # 取れなかった・該当なしの記録（core/manifest.py が足す）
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

    # ── 「いま何をしているか」──────────────────────────────────────────
    # current を書いた時刻と、最後にログを書いた時刻を覚えておく。
    # current を更新しないまま次の仕事に進むモードがあると、PowerShell には
    # 「日報_株式相場表 解析中 420/420ページ」が20分以上出続けて止まって見えた
    # （2026-12-12 の JPX一括DL）。ログの方が新しければ、そちらを見せる。
    @property
    def current(self):
        return self.__dict__.get("_current", "")

    @current.setter
    def current(self, value):
        self.__dict__["_current"] = value
        self.__dict__["_current_t"] = time.time()

    def activity(self, stale_sec=3.0):
        """画面とPowerShellに出す「取得中: …」の中身。"""
        cur = self.__dict__.get("_current", "") or ""
        msg = self.__dict__.get("_last_msg", "")
        if msg and self.__dict__.get("_log_t", 0) - self.__dict__.get("_current_t", 0) > stale_sec:
            return msg[:60]
        return cur or msg[:60] or "準備中"

    def progress(self):
        """(済, 全体, 割合%) を矛盾なく返す。

        モードによっては全体を決めずに数えるので、済が全体を超えることがある
        （JPXニュースで 13/1＝1300% と出ていた）。そのときは全体を済に合わせる。
        全体が1以下（＝数えていない）なら割合は出さない。
        """
        done, total = int(self.done or 0), int(self.total or 0)
        if done > total:
            total = done
        pct = int(done * 100 / total) if total > 1 else (100 if done and total else None)
        return done, total, pct

    def status_line(self):
        """PowerShell に出す1行。画面の数字と同じものを使う。"""
        done, total, pct = self.progress()
        p = f"{pct}%" if pct is not None else "--%"
        return (f"[{self.mode}] {done}/{total} ({p}) 取得中: {self.activity()}"
                f"  行数 {self.rows:,}  スキップ {getattr(self, 'skipped', 0)}"
                f"  失敗 {len(self.failures)}")

    # ── ログ ──────────────────────────────────────────────────────────
    def log(self, level, msg):
        text = self.redact(msg)
        self.logs.append({"t": datetime.now().strftime("%H:%M:%S"),
                          "level": level, "msg": text})
        if level in ("info", "success", "warn", "error"):
            self.__dict__["_last_msg"] = str(text).strip()
            self.__dict__["_log_t"] = time.time()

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
        done, total, pct = self.progress()
        rate = done / elapsed if elapsed > 0 and done else 0
        eta = int((total - done) / rate) if rate > 0 and total > 1 else None
        finished = self.state in ("done", "partial", "blocked", "error")
        s = {
            "id": self.id, "mode": self.mode, "state": self.state,
            "done": done, "total": total, "percent": pct,
            "current": self.activity() if self.state == "running" else self.current,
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
    if CLOSING.is_set():
        raise RuntimeError("終了処理中のため、新しい取得は始めません")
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


class _Elsewhere:
    """ほかのプロセス（コマンド・画面）で動いている取得。このプロセスには無いので、番号は無い。"""

    id = None

    def __init__(self, info):
        from .fetchlock import describe
        self.mode = info.get("mode") or ""
        self.message = describe(info)


def running_anywhere():
    """新しい取得を始めてよいかの確認。このプロセスのジョブか、ほかのプロセスの取得。無ければ None。"""
    from . import fetchlock
    job = running_job()
    if job:
        return job
    info = fetchlock.other()
    return None if info is None else _Elsewhere(info)


_IN_RUN = set()                         # run_job の中にいるジョブ（後始末・取得記録の書き出しも含む）


def run_begin(job):
    with JOBS_LOCK:
        _IN_RUN.add(job.id)


def run_end(job):
    with JOBS_LOCK:
        _IN_RUN.discard(job.id)


def busy():
    """まだ終わっていない取得があるか。state が done になっても、取得記録
    （output/manifest/）の書き出しが終わるまでは「終わっていない」と見る。
    終了処理はこれが False になるまで待ってから本体を止める（集めたものを失わない）。"""
    with JOBS_LOCK:
        if _IN_RUN:
            return True
        return any(j.state in ("queued", "running", "stopping") for j in JOBS.values())


def active_jobs():
    """動いている（止めている途中も含む）ジョブを全部。一括抽出の子も含む。"""
    with JOBS_LOCK:
        return [j for j in JOBS.values() if j.state in ("queued", "running", "stopping")]


def purge():
    """完了から一定時間経ったジョブをメモリから落とす（履歴はDBに残る）。"""
    ttl = float(load_settings().get("job_ttl_hours", 24)) * 3600
    now = time.time()
    with JOBS_LOCK:
        for jid in [k for k, v in JOBS.items()
                    if v.finished and now - v.finished > ttl]:
            JOBS.pop(jid, None)
