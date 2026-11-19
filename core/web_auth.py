"""Optional single-owner authentication for the HTTPS reverse proxy deployment."""

import base64
import binascii
import hashlib
import hmac
import json
import os
import threading
import time
from urllib.parse import urlsplit


_ITERATIONS = 600_000
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _ITERATIONS)


def _origin(value, *, exact=False):
    try:
        url = urlsplit(value)
        if not url.hostname or url.username or url.password:
            return None
        if exact and (url.path not in ("", "/") or url.query or url.fragment):
            return None
        return f"{url.scheme.lower()}://{url.netloc.lower()}"
    except (ValueError, TypeError):
        return None


def _error(start, status, message, *headers):
    body = json.dumps({"error": message}, ensure_ascii=False).encode("utf-8")
    start(status, [("Content-Type", "application/json; charset=utf-8"),
                   ("Cache-Control", "no-store"), ("Content-Length", str(len(body))), *headers])
    return [body]


class OwnerAuth:
    def __init__(self, app, origin, user, encoded_password):
        self.app = app
        self.origin = _origin(origin, exact=True)
        if not self.origin or not self.origin.startswith("https://") or not user or ":" in user:
            raise ValueError("遠隔認証にはHTTPSのオリジンとユーザー名が必要です")
        try:
            salt, digest = encoded_password.split(":")
            self.salt, self.digest = bytes.fromhex(salt), bytes.fromhex(digest)
        except ValueError as error:
            raise ValueError("遠隔認証のパスワードハッシュが不正です") from error
        if len(self.salt) != 16 or len(self.digest) != 32:
            raise ValueError("遠隔認証のパスワードハッシュが不正です")
        self.user = user.encode("utf-8")
        self.lock = threading.Lock()
        self.failures = 0
        self.window_start = time.monotonic()

    def _authorized(self, header):
        try:
            scheme, token = header.split(" ", 1)
            if scheme.lower() != "basic" or len(token) > 4096:
                return False
            user, password = base64.b64decode(token, validate=True).split(b":", 1)
            decoded = password.decode("utf-8")
        except (ValueError, UnicodeError, binascii.Error):
            return False
        with self.lock:
            now = time.monotonic()
            if now - self.window_start >= 60:
                self.window_start, self.failures = now, 0
            if self.failures >= 10:
                return None
            expected = password_digest(decoded, self.salt)
            matches = hmac.compare_digest(self.user, user) & hmac.compare_digest(self.digest, expected)
            if not matches:
                self.failures += 1
            return matches

    def __call__(self, env, start):
        forwarded_https = (env.get("REMOTE_ADDR") in ("127.0.0.1", "::1")
                           and env.get("HTTP_X_FORWARDED_PROTO") == "https")
        if env.get("wsgi.url_scheme") != "https" and not forwarded_https:
            return _error(start, "403 Forbidden", "HTTPSが必要です")

        def private_start(status, headers, exc_info=None):
            headers = [(key, value) for key, value in headers if key.lower() != "cache-control"]
            return start(status, [*headers, ("Cache-Control", "no-store")], exc_info)

        method = env.get("REQUEST_METHOD")
        path = env.get("PATH_INFO")
        # The existing trigger verifies HMAC, freshness, nonce and its allowlist.
        if method == "POST" and path == "/api/trigger":
            return self.app(env, private_start)
        auth = self._authorized(env.get("HTTP_AUTHORIZATION", ""))
        if auth is None:
            return _error(start, "429 Too Many Requests", "認証試行が多すぎます", ("Retry-After", "60"))
        if not auth:
            return _error(start, "401 Unauthorized", "ログインが必要です",
                          ("WWW-Authenticate", 'Basic realm="Extractor", charset="UTF-8"'))
        if method not in _SAFE_METHODS:
            source = env.get("HTTP_ORIGIN") or env.get("HTTP_REFERER")
            if _origin(source) != self.origin:
                return _error(start, "403 Forbidden", "送信元を確認できません")
        return self.app(env, private_start)


def protect(app):
    values = [os.environ.get(key, "") for key in
              ("EXTRACTOR_WEB_ORIGIN", "EXTRACTOR_WEB_USER", "EXTRACTOR_WEB_PASSWORD_HASH")]
    return OwnerAuth(app, *values) if any(values) else app
