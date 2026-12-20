# -*- coding: utf-8 -*-
"""大量抽出の分割保存と「続きから」。

何のためか
  全銘柄×過去全期間を取ると、行数も使うメモリも大きくなる。
  たとえば日足は 3,900銘柄 × 約360営業日 = 約140万行で、Excelの1シート上限
  （1,048,576行）を超える。途中で落ちればそこまでの数十分が消える。

やること
  ・溜まった行が上限に達したら、その時点までを1本のファイルに書き出して
    メモリを空にする（＝一旦ダウンロードだけさせる）。
  ・どこまで終わったかを output/resume/<モード>.json に残す。
  ・次に同じ条件で動かすと、済みの銘柄を飛ばして続きから取る。
  ・最後まで終わったら resume は消す（次は最初から）。

決まり
  ・条件（銘柄の並び・日付の絞り込み・項目の選択）が変わったら続きからにしない。
    別物を混ぜないため、指紋（fingerprint）で判定する。
  ・保存は exporter.export をそのまま使う。形式はいつもの設定どおり。
  ・分割しても原本（raw）は毎銘柄そのまま残る（理念3）。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time

from .settings import OUT_DIR

RESUME_DIR = os.path.join(OUT_DIR, "resume")
DEFAULT_CHUNK_ROWS = 300_000          # この行数に達したら一旦書き出す
_LOCK = threading.Lock()


# ── 設定の読み出し ───────────────────────────────────────────────────────
def chunk_rows(opts) -> int:
    """分割の行数。0以下・読めない値なら0（＝分割しない）。未設定は既定値。"""
    raw = (opts or {}).get("chunk_rows", DEFAULT_CHUNK_ROWS)
    if raw in (None, ""):
        return DEFAULT_CHUNK_ROWS
    try:
        n = int(raw)
    except Exception:
        return DEFAULT_CHUNK_ROWS
    return n if n > 0 else 0


def resume_enabled(opts) -> bool:
    v = (opts or {}).get("resume_enabled", True)
    return not (v is False or str(v).lower() in ("false", "0", "no", "off"))


def fingerprint(mode, tickers=(), extra=None) -> str:
    """条件の指紋。銘柄の並び・絞り込み・項目が同じなら同じ値になる。"""
    h = hashlib.sha256()
    h.update(str(mode).encode("utf-8"))
    h.update(b"\x00")
    h.update(",".join(str(t) for t in (tickers or ())).encode("utf-8"))
    h.update(b"\x00")
    h.update(json.dumps(extra or {}, ensure_ascii=False, sort_keys=True,
                        default=str).encode("utf-8"))
    return h.hexdigest()[:16]


# ── 続きからの記録 ───────────────────────────────────────────────────────
def _path(mode) -> str:
    return os.path.join(RESUME_DIR, f"{mode}.json")


def load(mode, fp=None):
    """保存された途中状態。無い・壊れている・指紋が違うなら None。"""
    try:
        with open(_path(mode), encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return None
    if not isinstance(st, dict) or not isinstance(st.get("done"), list):
        return None
    if fp is not None and str(st.get("fingerprint") or "") != str(fp):
        return None
    return st


def save(mode, fp, done, parts=(), rows=0, note="") -> None:
    """途中状態を書く。原子的に置き換える（途中停止で壊れた記録を残さない）。"""
    st = {"mode": str(mode), "fingerprint": str(fp), "done": [str(d) for d in done],
          "parts": [str(p) for p in parts], "rows": int(rows),
          "note": str(note), "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        with _LOCK:
            os.makedirs(RESUME_DIR, exist_ok=True)
            tmp = _path(mode) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, _path(mode))
    except Exception:
        pass


def clear(mode) -> None:
    """最後まで終わったとき。残っていても次回に影響しないよう消す。"""
    try:
        os.remove(_path(mode))
    except Exception:
        pass


def remaining(tickers, done):
    """まだ取っていない銘柄だけを、元の並びのまま返す。"""
    skip = {str(d) for d in (done or ())}
    return [t for t in tickers if str(t) not in skip]


# ── 本体 ────────────────────────────────────────────────────────────────
class Splitter:
    """行が増えたら書き出し、どこまで済んだかを覚える係。

    使い方（抽出側）:
        sp = chunk.Splitter("jpxquote", job, opts, tickers)
        tickers = sp.start(tickers)              # 続きから。飛ばす分はここで消える
        for code in tickers:
            ...                                  # 取得
            sp.done(code, {"表名": 行リスト, ...})  # 行数が上限を超えたら自動で書き出す
        sp.finish()                              # 残りは呼び出し側が通常どおり返す
    """

    def __init__(self, mode, job, opts=None, tickers=(), extra=None, label="",
                 frame=None):
        self.mode = str(mode)
        # 行リスト → 表 の作り方（表の名前, 行リスト）。列の並びを冊ごとに
        # 揃えたいモードが渡す。無ければ行の辞書をそのまま表にする。
        self.frame = frame
        self.job = job
        self.opts = opts or {}
        self.label = label or self.mode
        self.limit = chunk_rows(self.opts)
        self.fp = fingerprint(mode, tickers, extra)
        self.done_codes: list[str] = []
        self.parts: list[str] = []
        self.flushed_rows = 0
        self.skipped = 0
        self._since_save = 0
        self._buffers: dict[str, list] = {}

    # -- ログ（job が無くても落ちない） --
    def _log(self, level, msg):
        log = getattr(self.job, "log", None)
        if callable(log):
            try:
                log(level, msg)
            except Exception:
                pass

    def start(self, tickers):
        """続きからの判定。飛ばす銘柄を除いた一覧を返す。"""
        tickers = list(tickers)
        if not resume_enabled(self.opts):
            clear(self.mode)
            return tickers
        st = load(self.mode, self.fp)
        if not st or not st.get("done"):
            return tickers
        left = remaining(tickers, st["done"])
        self.skipped = len(tickers) - len(left)
        if not self.skipped:
            return tickers
        self.done_codes = [str(d) for d in st["done"]]
        self.parts = [str(p) for p in st.get("parts") or []]
        self.flushed_rows = int(st.get("rows") or 0)
        self._log("info", f"{self.label}：前回の続きから始めます"
                          f"（済み {self.skipped}銘柄を飛ばし、残り {len(left)}銘柄）")
        if self.parts:
            self._log("info", f"{self.label}：前回までの保存ぶん {len(self.parts)}本"
                              f"（{self.flushed_rows:,}行）はそのまま残ります")
        return left

    def add(self, buffers):
        """いまの行をもらう（表の名前 → 行リスト）。参照を持つだけで複製しない。"""
        self._buffers = buffers or {}

    def rows(self) -> int:
        return sum(len(v) for v in (self._buffers or {}).values())

    def done(self, code, buffers=None):
        """1銘柄ぶん終わった。上限を超えていれば書き出して空にする。

        戻り値：書き出したら True（呼び出し側は自分の行リストを空にする）。
        """
        if buffers is not None:
            self.add(buffers)
        self.done_codes.append(str(code))
        self._since_save += 1
        if self._since_save >= 25:            # 毎回書くと遅いのでまとめて
            self._persist()
        if self.limit and self.rows() >= self.limit:
            return self.flush(reason="上限")
        return False

    def flush(self, reason="") -> bool:
        """溜まっている行をファイルにして、メモリを空にする。"""
        n = self.rows()
        if not n:
            return False
        import pandas as pd

        from . import exporter
        sheets = {}
        for name, rows in self._buffers.items():
            if rows:
                df = None
                if self.frame is not None:
                    try:
                        df = self.frame(name, rows)
                    except Exception as e:      # 並べ替えに失敗しても行は捨てない
                        self._log("warn", f"{self.label}：{name} の列の並べ替えに失敗"
                                          f"（{e}）。そのままの並びで保存します")
                sheets[name] = df if df is not None else pd.DataFrame(rows)
        if not sheets:
            return False
        part = len(self.parts) + 1
        try:
            fmt = str(self.opts.get("export_format") or self.opts.get("format") or "xlsx")
            path = exporter.export(f"{self.mode}_分割{part:02d}", sheets, fmt)
        except Exception as e:
            self._log("error", f"{self.label}：分割保存に失敗しました（{e}）。"
                               f"続けて集めます（データは捨てません）")
            return False
        self.parts.append(path)
        self.flushed_rows += n
        for rows in self._buffers.values():
            del rows[:]                        # 呼び出し側のリストをそのまま空にする
        why = f"{reason}に達したので" if reason else ""
        self._log("success", f"{self.label}：{why}ここまでの {n:,}行を保存しました"
                             f"（{len(self.parts)}本目／累計 {self.flushed_rows:,}行）"
                             f" → {os.path.basename(path)}")
        self._log("info", f"{self.label}：このまま続きを取ります")
        self._persist()
        return True

    def _persist(self):
        self._since_save = 0
        if resume_enabled(self.opts):
            save(self.mode, self.fp, self.done_codes, self.parts, self.flushed_rows)

    def finish(self, complete=True):
        """最後まで行ったら記録を消す。途中で止めたときは残して次回に備える。"""
        if complete:
            clear(self.mode)
            if self.parts:
                self._log("info", f"{self.label}：分割 {len(self.parts)}本＋最後のぶんで完了です")
        else:
            self._persist()
            if resume_enabled(self.opts):
                self._log("warn", f"{self.label}：ここまでを記録しました。"
                                  f"同じ条件でもう一度動かすと続きから取ります"
                                  f"（済み {len(self.done_codes)}銘柄）")

    def note(self) -> str:
        """最後のログに足す1行。分割していなければ空。"""
        if not self.parts:
            return ""
        names = "・".join(os.path.basename(p) for p in self.parts[:3])
        more = "…" if len(self.parts) > 3 else ""
        return (f"{self.label}：大きいので {len(self.parts)}本に分けて保存しました"
                f"（{self.flushed_rows:,}行／{names}{more}）")


# 一時的なエラー（相手のサーバーが一時的に返事できない・接続が切れた）。
# 2026-12-13〜14 の JPX銘柄詳細では、502 Bad Gateway・503・接続の強制切断などで
# 44 銘柄が取れなかった。数分だけまとめて落ちる時間があり、時間をおけば取れる。
# 403・429（アクセス制限）は含めない。これは今までどおり即停止する（理念1）。
TRANSIENT_HTTP = (500, 502, 503, 504)


class ServerHTTPError(Exception):
    """相手が HTTP のエラー（404・5xx など）を返した。アクセス制限（403・429）ではない。

    bulk.fetch_public_url は 5xx も RuntimeError の仲間（_PublicHTTPError）で投げるので、
    「RuntimeError ＝ アクセス制限 → 全体を止める」としているモードでは、502 が1件出ただけで
    取得全体が止まってしまう。モードの側でこれに包み直して、ふつうの失敗として扱う。
    """

    def __init__(self, status, message=""):
        super().__init__(message or f"HTTP {status}")
        self.status = int(status)


def is_transient(e) -> bool:
    """取り直してよい一時的なエラーか。"""
    import http.client
    import socket
    import ssl
    import urllib.error
    if isinstance(e, urllib.error.HTTPError):
        return e.code in TRANSIENT_HTTP
    if isinstance(e, ServerHTTPError):
        return e.status in TRANSIENT_HTTP
    if isinstance(e, urllib.error.URLError):          # 接続できない・切られた（WinError 10054 など）
        return True
    return isinstance(e, (ConnectionError, TimeoutError, socket.timeout,
                          http.client.IncompleteRead, http.client.RemoteDisconnected,
                          ssl.SSLError))


def wait_before_retry(job, seconds) -> bool:
    """取り直しの前に待つ。停止ボタンが押されたら False。"""
    import time
    for _ in range(max(0, int(seconds))):
        if job.stop_flag.is_set():
            return False
        time.sleep(1)
    return not job.stop_flag.is_set()


def retry_wait_seconds(opts) -> int:
    try:
        return max(0, int((opts or {}).get("retry_wait_sec", 30)))
    except (TypeError, ValueError):
        return 30


def record_failure(job, code4, reason, *, source, url=""):
    """取れなかった銘柄を、ジョブの失敗一覧と取得記録（manifest）に残す。

    ログに1行出すだけだと、あとで「どの銘柄が・なぜ」抜けたのか分からない
    （2026-12-13〜14 の JPX銘柄詳細で 42 銘柄が黙って抜け、出力からは理由が追えなかった）。
    ・job.fail → 画面の「失敗」の数・「失敗した銘柄だけ再実行」・DB の failures 表
    ・manifest.failed → output/manifest/ の取得記録（シート名＝銘柄コード）
    出力の Excel にはシートを足さない（仲良し君が読む冊のシート構成を変えない）。
    """
    reason = str(reason)
    fail = getattr(job, "fail", None)
    try:
        if callable(fail):
            fail(code4, reason)
        else:
            job.log("warn", f"  {code4}：取得失敗（{reason}）")
    except Exception:
        job.log("warn", f"  {code4}：取得失敗（{reason}）")
    try:
        from . import manifest
        manifest.failed(str(code4), reason=reason, source=source, url=url)
    except Exception:
        pass


def is_access_limit(e) -> bool:
    """アクセス制限（403・429）か。ここで止めて、回り込まない（理念1）。
    bulk.fetch_public_url・各モードの _get は RuntimeError で、urlopen を直に使う所は HTTPError で来る。"""
    import urllib.error
    if isinstance(e, urllib.error.HTTPError):
        return e.code in (403, 429)
    if isinstance(e, ServerHTTPError):
        return False
    status = getattr(e, "status", None)            # bulk._PublicHTTPError（5xx も RuntimeError の仲間）
    if isinstance(e, RuntimeError) and status is not None:
        return int(status) in (403, 429)
    return isinstance(e, RuntimeError)


def retry_transient(job, failed, fetch, *, label, opts=None, sleep=1.5, halted=False, give_up_after=5):
    """一時的なエラー（is_transient）で取れなかったものを、待ってから1回だけ取り直す（KI-24 と同じ形）。

    failed は {キー（銘柄コードやページ）: 例外}。fetch(キー) が例外を出さなければ取れた扱いで failed から外す。
    アクセス制限（is_access_limit）が出たらそこで止める。止めたあと・停止ボタンのときは取り直さない。
    返り値は取り直せた数。"""
    import time
    again = [k for k, e in failed.items() if is_transient(e)]
    if not again or halted or job.stop_flag.is_set():
        return 0
    wait = retry_wait_seconds(opts)
    job.log("info", f"{label}：一時的なエラーで取れなかった {len(again)} 件を、"
                    f"{wait}秒待ってからもう1回だけ取り直します")
    if not wait_before_retry(job, wait):
        return 0
    got = streak = 0
    for i, key in enumerate(again):
        if job.stop_flag.is_set():
            break
        job.current = f"{key}（取り直し）"
        try:
            fetch(key)
        except Exception as e:
            failed[key] = e
            if is_access_limit(e):
                job.log("error", f"{label}：取り直し中に {key} で停止（{e}）")
                break
            streak += 1
            job.log("warn", f"  {key}：取り直しても取れませんでした（{e}）")
            if streak >= give_up_after:
                job.log("warn", f"{label}：取り直しも{give_up_after}件続けて失敗したので、ここでやめます")
                break
        else:
            streak = 0
            got += 1
            failed.pop(key, None)
        if i < len(again) - 1 and not job.stop_flag.is_set():
            time.sleep(sleep)                         # 理念1：必ず待つ
    job.log("success" if got == len(again) else "info",
            f"{label}：取り直し {len(again)} 件のうち {got} 件を取れました")
    return got


def record_failures(job, failed, *, source, label, url_of=None, hint="「失敗した銘柄だけ再実行」で取り直せます"):
    """最後まで取れなかったものを、まとめて失敗として残す（record_failure を1件ずつ呼ぶ）。"""
    for key, e in failed.items():
        try:
            url = url_of(key) if url_of else ""
        except Exception:
            url = ""
        record_failure(job, key, e, source=source, url=url)
    if failed:
        keys = list(failed)
        job.log("warn", f"{label}：取れなかったもの {len(keys)} 件"
                        f"（{'・'.join(str(k) for k in keys[:10])}{' ほか' if len(keys) > 10 else ''}）。{hint}")
