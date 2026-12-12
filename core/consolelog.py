# -*- coding: utf-8 -*-
"""本体の画面出力（コンソール）を、同時に logs/ のファイルにも残す。

start_all.bat から起動したときだけ使う（環境変数 EDN1_LOG_DIR が入っているとき）。
画面の表示はこれまでと同じ。ファイルの方は
  ・1行ごとに時刻を付ける
  ・APIキーなどの秘密の値は *** に置き換える（設定画面で後から入れた値も拾う）
  ・日付ごとに server_YYYYMMDD.log に分ける。古いものは KEEP_DAYS 本だけ残す

標準ライブラリだけで書く。
"""

import glob
import os
import sys
import threading
import time
from datetime import datetime
from urllib.parse import quote, quote_plus

PREFIX = "server_"
KEEP_FILES = 14                      # 日付ごとのファイルを何本残すか
_HINTS = ("key", "password", "token", "cookie", "secret", "webhook", "mailaddress")
_RELOAD_SEC = 30                     # 秘密の値を読み直す間隔


def secret_patterns(cfg, keys=()):
    """設定から「ログに出してはいけない文字列」を、URLに入る形も含めて並べる。
    jobs.Job._secret_patterns と同じ考え方（長いものから消す）。"""
    keys = set(keys or ())
    patterns = set()
    for name, value in (cfg or {}).items():
        if name not in keys and not any(h in str(name).lower() for h in _HINTS):
            continue
        if not isinstance(value, str):
            continue
        text = value.strip()
        if len(text) < 4:                              # 短すぎる値は巻き添えが大きい
            continue
        patterns.update({text, quote(text, safe=""), quote_plus(text),
                         text.replace(" ", "+"), text.replace(" ", "%20")})
    return sorted((p for p in patterns if p), key=len, reverse=True)


def _default_secrets():
    try:
        from core.preferences import SECRETS
        from core.settings import load_settings
        return secret_patterns(load_settings(), SECRETS)
    except Exception:                                  # 読めなくても出力は止めない
        return []


def prune(log_dir, prefix=PREFIX, keep=KEEP_FILES):
    """古い日付ファイルを消す（新しい keep 本だけ残す）。消した数を返す。"""
    files = sorted(glob.glob(os.path.join(log_dir, f"{prefix}*.log")))
    gone = 0
    for p in files[:-keep] if keep > 0 else files:
        try:
            os.remove(p)
            gone += 1
        except OSError:
            pass
    return gone


class DailyFile:
    """日付が変わったら次のファイルに移る、追記専用のファイル。"""

    def __init__(self, log_dir, prefix=PREFIX, keep=KEEP_FILES, secrets=None, clock=None):
        self.log_dir = log_dir
        self.prefix = prefix
        self.keep = keep
        self._secrets = secrets or _default_secrets
        self._clock = clock or datetime.now
        self._fh = None
        self._day = None
        self._buf = ""
        self._lock = threading.Lock()
        self._patterns = []
        self._patterns_at = 0.0
        os.makedirs(log_dir, exist_ok=True)

    def current_path(self):
        return os.path.join(self.log_dir, f"{self.prefix}{self._clock():%Y%m%d}.log")

    def _open(self):
        day = self._clock().strftime("%Y%m%d")
        if self._fh is not None and day == self._day:
            return
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
        self._day = day
        self._fh = open(self.current_path(), "a", encoding="utf-8", newline="\n")
        prune(self.log_dir, self.prefix, self.keep)

    def _redact(self, line):
        now = time.time()
        if now - self._patterns_at > _RELOAD_SEC:
            self._patterns = self._secrets() or []
            self._patterns_at = now
        for p in self._patterns:
            if p in line:
                line = line.replace(p, "***")
        return line

    def write(self, text):
        if not text:
            return
        with self._lock:
            self._buf += str(text).replace("\r\n", "\n").replace("\r", "\n")
            if "\n" not in self._buf:
                return
            *lines, self._buf = self._buf.split("\n")
            try:
                self._open()
                stamp = self._clock().strftime("%H:%M:%S")
                for line in lines:
                    self._fh.write(f"[{stamp}] {self._redact(line)}\n")
                self._fh.flush()
            except OSError:
                pass                                   # ログが書けなくても本体は止めない

    def close(self):
        with self._lock:
            try:
                if self._buf:
                    self._open()
                    self._fh.write(f"[{self._clock():%H:%M:%S}] {self._redact(self._buf)}\n")
                    self._buf = ""
                if self._fh is not None:
                    self._fh.close()
                    self._fh = None
            except OSError:
                pass


class Tee:
    """元の出力（画面）にはそのまま、ファイルにも同じものを書く。"""

    def __init__(self, stream, sink):
        self._stream = stream
        self._sink = sink

    def write(self, text):
        n = 0
        if self._stream is not None:
            try:
                n = self._stream.write(text)
            except (OSError, ValueError, UnicodeError):
                n = len(text or "")
        self._sink.write(text)
        return n if isinstance(n, int) else len(text or "")

    def flush(self):
        if self._stream is not None:
            try:
                self._stream.flush()
            except (OSError, ValueError):
                pass

    def isatty(self):
        try:
            return bool(self._stream and self._stream.isatty())
        except (OSError, ValueError):
            return False

    def __getattr__(self, name):                       # encoding・fileno などは元のまま
        return getattr(self._stream, name)


_installed = None


def install(log_dir):
    """sys.stdout と sys.stderr をファイルにも流す。2回呼んでも1回分だけ。"""
    global _installed
    if _installed is not None:
        return _installed
    sink = DailyFile(log_dir)
    sys.stdout = Tee(sys.stdout, sink)
    sys.stderr = Tee(sys.stderr, sink)
    _installed = sink
    return sink


def close():
    if _installed is not None:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        _installed.close()
