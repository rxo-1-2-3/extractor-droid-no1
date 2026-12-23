# -*- coding: utf-8 -*-
"""
Playwright のブラウザを1か所で管理する。

  ② 定期的な作り直し … recycle_every 銘柄ごとにコンテキストを作り直してメモリを解放する。
                        ブラウザ自体が落ちていたら起動し直す。
  ③ 待ち方           … 「目的の表が出るまで待つ」を基本にする。
                        続けてタイムアウトしたら固定時間の待機に切り替え、
                        作り直しのタイミングで元の方式に戻して再挑戦する。
  ① 通信の横取り      … ページが読み込むJSON通信を記録しておき、抽出の材料にする。
                        ページが元々行う通信を拾うだけで、アクセスは増えない（理念1）。

ここで作り直すのはメモリ解放と異常からの復旧のためであり、
アクセス制限を回避する目的ではない（制限を受けたら止まる。理念1）。
"""

from .jobs import BlockedError
from .settings import PAGE_TIMEOUT, UA
from .utils import is_blocked

WAIT_SELECTORS = {
    "price": 'table:has-text("始値")',
    "margin": 'table:has-text("売残")',
    "top": "h1",
}
FIXED_WAIT_MS = 1200
CRASH_WORDS = ("has been closed", "Target closed", "crash", "Browser closed",
               "Connection closed", "disconnected", "Execution context was destroyed",
               "ERR_ABORTED", "ERR_NETWORK_CHANGED", "ERR_CONNECTION", "Page crashed")


def is_crash(err):
    s = f"{err.__class__.__name__}: {err}"
    return any(w.lower() in s.lower() for w in CRASH_WORDS)


def _is_timeout(err):
    return "timeout" in err.__class__.__name__.lower() or "timeout" in str(err).lower()[:80]


class BrowserSession:
    def __init__(self, playwright, job):
        self.p = playwright
        self.job = job
        self.opts = job.opts
        self.browser = None
        self.ctx = None
        self.page = None
        self._pending = []
        self.wait_mode = "selector"
        self.wait_timeouts = 0
        self.wait_switch_after = int(self.opts.get("wait_switch_after", 5))
        self.wait_timeout_ms = int(self.opts.get("wait_timeout_ms", 8000))
        self.recycle_every = int(self.opts.get("recycle_every", 50))
        # ページを開いた回数。runner はこれで「この銘柄でアクセスしたか」を見分け、
        # アクセスしなかった銘柄（取得済みで飛ばした銘柄）では待たない。
        self.visits = 0
        # 実験的オプション（既定OFF）
        self.networkidle = bool(self.opts.get("wait_networkidle", False))
        if self.opts.get("fresh_context_each", False):
            self.recycle_every = 1                 # 1銘柄ごとに作り直す（メモリ衛生）
        self._last_recycle_at = 0
        self._launch()

    # ── 起動・作り直し ────────────────────────────────────────────────
    def _launch(self):
        self.browser = self.p.chromium.launch(
            headless=bool(self.opts.get("headless", True)),
            args=["--disable-blink-features=AutomationControlled",
                  "--no-sandbox", "--disable-dev-shm-usage"])
        self._new_context()

    def _new_context(self):
        self.ctx = self.browser.new_context(
            user_agent=UA, viewport={"width": 1440, "height": 900},
            locale="ja-JP", timezone_id="Asia/Tokyo")
        self.page = self.ctx.new_page()
        self._jwt = None
        try:
            self.page.on("response", self._on_response)
            self.page.on("request", self._on_request)   # x-jwt-token を常時拾う（新API認証用）
        except Exception:
            pass                                   # 横取りできなくても他の方法で読める

    def _close_context(self):
        for obj in (self.page, self.ctx):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass
        self.page = self.ctx = None

    def recycle(self, reason):
        self._close_context()
        try:
            self._new_context()
        except Exception:
            try:
                self.browser.close()
            except Exception:
                pass
            self._launch()
            reason += "・ブラウザを再起動"
        # 作り直しを機に、待ち方も基本の方式に戻して再挑戦する
        if self.wait_mode != "selector":
            self.job.log("info", "待ち方を「表が出るまで待つ」に戻して再挑戦します")
        self.wait_mode, self.wait_timeouts = "selector", 0
        self.job.log("info", f"ブラウザを作り直しました（{reason}）")

    def maybe_recycle(self, idx):
        if self.recycle_every > 0 and idx > 0 and idx % self.recycle_every == 0 \
                and self._last_recycle_at != idx:
            self._last_recycle_at = idx
            self.recycle(f"{self.recycle_every}銘柄ごとの定期処理")

    def close(self):
        self._close_context()
        try:
            if self.browser is not None:
                self.browser.close()
        except Exception:
            pass

    # ── ① 通信の横取り ────────────────────────────────────────────────
    def _on_response(self, resp):
        try:
            ct = (resp.headers or {}).get("content-type", "")
            if "json" in ct and "yahoo" in resp.url:
                self._pending.append(resp)
        except Exception:
            pass

    def collect_json(self):
        out = []
        for r in self._pending[:30]:
            try:
                out.append(r.json())
            except Exception:
                pass
        self._pending = []
        return out

    def _on_request(self, req):
        try:
            tok = (req.headers or {}).get("x-jwt-token")
            if tok:
                self._jwt = tok                    # 直近に見た x-jwt-token を保持
        except Exception:
            pass

    def find_json(self, substr):
        """横取り済みの応答から、URLに substr を含む最初のJSON本文を返す（_pendingは消さない）。"""
        for r in self._pending:
            try:
                if substr in r.url:
                    return r.json()
            except Exception:
                pass
        return None

    def wait_json(self, substr, timeout_ms=6000):
        """URLに substr を含むJSON応答を明示的に待って本文を返す（遅れて来るXHR対策）。
        併せて x-jwt-token も拾う。来なければ None。"""
        try:
            resp = self.page.wait_for_response(lambda r: substr in r.url, timeout=timeout_ms)
            try:
                tok = (resp.request.headers or {}).get("x-jwt-token")
                if tok:
                    self._jwt = tok
            except Exception:
                pass
            return resp.json()
        except Exception:
            return None

    def api_token(self):
        """新Yahoo APIが要求する x-jwt-token。リクエスト監視で拾った値を優先。"""
        if self._jwt:
            return self._jwt
        for r in self._pending:                    # 保険：横取り応答のリクエストヘッダから
            try:
                tok = (r.request.headers or {}).get("x-jwt-token")
                if tok:
                    return tok
            except Exception:
                pass
        return None

    # ── ③ 待ち方 ──────────────────────────────────────────────────────
    def _wait(self, kind):
        # 実験的：ONのときは「通信が止まるまで待つ」。Yahooは広告通信が止まらず
        # タイムアウトしやすいので、上限で打ち切って固定待機に落とす。
        if self.networkidle:
            try:
                self.page.wait_for_load_state("networkidle", timeout=self.wait_timeout_ms)
                return
            except Exception as e:
                if not _is_timeout(e):
                    raise
            self.page.wait_for_timeout(FIXED_WAIT_MS)
            return
        sel = WAIT_SELECTORS.get(kind)
        if self.wait_mode == "selector" and sel:
            try:
                self.page.wait_for_selector(sel, timeout=self.wait_timeout_ms, state="attached")
                self.wait_timeouts = 0
                return
            except Exception as e:
                if not _is_timeout(e):
                    raise
                self.wait_timeouts += 1
                if self.wait_timeouts >= self.wait_switch_after:
                    self.wait_mode = "fixed"
                    self.job.log("warn", f"表の出現待ちが{self.wait_timeouts}回続けてタイムアウト。"
                                         f"固定{FIXED_WAIT_MS / 1000:.1f}秒の待機に切り替えます")
        self.page.wait_for_timeout(FIXED_WAIT_MS)

    # ── ページを開く ──────────────────────────────────────────────────
    def goto(self, url, kind):
        # 一時的な ERR_ABORTED / 読み込み中断は、少し待って1回だけ静かにやり直す。
        # それでも駄目なら例外を上へ返し、runner 側が作り直して再試行する。
        last = None
        self.visits += 1
        for attempt in range(2):
            self._pending = []
            try:
                self.page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT)
                html = self.page.content()
                if is_blocked(html):
                    raise BlockedError(url)
                self._wait(kind)
                html = self.page.content()
                if is_blocked(html):
                    raise BlockedError(url)
                return html
            except BlockedError:
                raise
            except Exception as e:
                last = e
                if attempt == 0 and is_crash(e):
                    self.page.wait_for_timeout(1500)   # 落ち着かせてから1回だけ再試行
                    continue
                raise
        raise last
