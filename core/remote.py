# -*- coding: utf-8 -*-
"""遠隔受け口（B層）。member_front(Apps Script) からの2つの依頼を検証・監査して実行する。

  run … POST /api/trigger  データセットを抽出する（バックグラウンド起動して即応答）
  get … POST /api/data     データセットの最新の成果物を返す

契約は docs/API_CONTRACT.md（member_front と同じもの）と一致させること。
  署名ベース: base = ts + "." + action + "." + dataset + "." + email + "." + nonce
             sig  = base64( HMAC_SHA256(秘密, base) )        … UTF-8
手法・取得先は一切ここに書かない（フロントは dataset=A/B/C しか知らない）。
dataset → 実モード の対応表は**この層だけ**が持つ（環境変数で上書き可）。

環境変数:
  TRIGGER_SECRET        … Apps Script の SHARED_SECRET と同じ値（SHARED_SECRET という名前でも読む）
  REMOTE_ALLOW_EMAILS   … 許可メール（カンマ区切り）。**空なら全員拒否**（契約v2で必須）
  REMOTE_DATASET_MAP    … {"A":"batch_jpx","B":"taisyaku","C":"merge"} のJSON（任意。既定は下記）
  REMOTE_RATE_MAX       … レート上限（既定5。run と get の合計）
  REMOTE_RATE_WIN       … レート窓・秒（既定60）
  REMOTE_DATA_MAX_MB    … get で本体をそのまま返す上限MB（既定10）
  REMOTE_PUBLIC_BASE    … 上限を超えたときに返す短命URLの頭（例 https://xxxx.example.com）。
                          空なら上限超えは too_large
  REMOTE_URL_TTL        … 短命URLの有効秒（既定300）
"""

import base64
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import tempfile
import threading
import time
import zipfile
from datetime import datetime

from . import store

ACTIONS = ("run", "get")

# dataset は「証券コード入力の要らない（tickerless）モード」に対応させること。
_DEFAULT_MAP = {"A": "batch_jpx", "B": "taisyaku", "C": "merge"}

# get で一緒に探す状態。一括は1ステップでも問題があると blocked で終わるが、
# 取れたデータは残っている（理念3）。error は中身が無いので渡さない。
_GET_STATES = ("done", "blocked")

_MIME = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".zip": "application/zip",
    ".json": "application/json",
    ".parquet": "application/octet-stream",
}

_LOCK = threading.Lock()
_NONCES = {}          # nonce -> 失効時刻
_RATE = {}            # email -> [受信時刻...]
_URLS = {}            # token -> {"path","name","mime","exp","temp"}


class Busy(Exception):
    """ほかのジョブが実行中（抽出ロイド君は1度に1つしか動かさない）。"""


class BadDataset(Exception):
    """対応表の先が遠隔では動かせないモード（未知・証券コードが要る など）。"""


def _env(k, d=""):
    return os.environ.get(k, d) or d


def _secret():
    return _env("TRIGGER_SECRET") or _env("SHARED_SECRET")


def allow_emails():
    return [e.strip().lower() for e in _env("REMOTE_ALLOW_EMAILS").split(",") if e.strip()]


def dataset_map():
    raw = _env("REMOTE_DATASET_MAP")
    if raw:
        try:
            return {str(k): str(v) for k, v in json.loads(raw).items()}
        except Exception:
            pass
    return dict(_DEFAULT_MAP)


def sign(ts, action, dataset, email, nonce, secret=None):
    """契約どおりの署名を作る（検証とテスト・手元の試し打ちで共用）。"""
    s = secret if secret is not None else _secret()
    base = f"{ts}.{action}.{dataset}.{email}.{nonce}"
    return base64.b64encode(
        hmac.new(s.encode("utf-8"), base.encode("utf-8"), hashlib.sha256).digest()).decode()


def _sig_ok(ts, action, dataset, email, nonce, sig):
    s = _secret()
    if not s:
        return False
    try:
        return hmac.compare_digest(sign(ts, action, dataset, email, nonce, s), str(sig))
    except Exception:
        return False


def _device(body):
    d = body.get("device")
    if not isinstance(d, dict):
        return {}
    out = {k: str(d.get(k) or "")[:400] for k in ("ua", "platform", "lang", "tz", "screen", "fp")}
    out["devtools_suspect"] = bool(d.get("devtools_suspect"))
    return out


class _Req:
    """1件の依頼。検証の途中で分かったことを持ち、どの経路でも監査に1行残す。"""

    def __init__(self, body, ip, path_action):
        body = body if isinstance(body, dict) else {}
        self.path_action = path_action
        self.ts = body.get("ts")
        self.action = str(body.get("action") or "")
        self.dataset = str(body.get("dataset") or "")
        self.email = str(body.get("email") or "").strip()
        self.nonce = str(body.get("nonce") or "")
        self.sig = body.get("sig")
        self.ip = ip
        self.device = _device(body)
        self.dmap = dataset_map()
        self.mode = self.dmap.get(self.dataset, "")

    def audit(self, verdict, job_id="", flags=""):
        dev = self.device
        marks = [f for f in (flags, "devtools_suspect" if dev.get("devtools_suspect") else "") if f]
        store.add_audit({
            "email": self.email, "action": self.path_action, "dataset": self.dataset,
            "mode": self.mode, "ip": self.ip, "ua": dev.get("ua", ""),
            "platform": dev.get("platform", ""), "lang": dev.get("lang", ""),
            "tz": dev.get("tz", ""), "screen": dev.get("screen", ""), "fp": dev.get("fp", ""),
            "nonce": self.nonce, "job_id": job_id, "verdict": verdict,
            "flags": " ".join(marks)[:200],
        })

    def fail(self, status, error, verdict=None, flags=""):
        self.audit(verdict or error, flags=flags)
        return status, {"ok": False, "error": error}


def _check(req):
    """契約の1〜7。通れば None、落ちれば (http_status, response) を返す（監査は済ませる）。"""
    # 1) タイムスタンプ（±5分）
    try:
        ts = int(req.ts)
    except Exception:
        return req.fail(400, "bad request", "bad_request")
    if abs(int(time.time()) - ts) > 300:
        return req.fail(400, "expired")

    # 2) 署名（action を含む。v1 の署名はここで落ちる）
    if not _sig_ok(ts, req.action, req.dataset, req.email, req.nonce, req.sig):
        return req.fail(403, "bad signature", "bad_sig")

    # 3) action とパスの一致（run の署名で /api/data を叩かせない）
    if req.action not in ACTIONS or req.action != req.path_action:
        return req.fail(400, "bad_action", flags=f"body={req.action[:20]}")

    now = time.time()
    # 4) nonce（リプレイ防止・10分）
    with _LOCK:
        for n, e in list(_NONCES.items()):
            if e < now:
                _NONCES.pop(n, None)
        if not req.nonce or req.nonce in _NONCES:
            dup = True
        else:
            _NONCES[req.nonce] = now + 600
            dup = False
    if dup:
        return req.fail(409, "replay")

    # 5) 許可リスト（空＝誰も通さない）
    allow = allow_emails()
    if not allow or req.email.lower() not in allow:
        return req.fail(403, "forbidden", flags="" if allow else "allowlist_empty")

    # 6) レート制限（run と get の合計）
    rmax = int(_env("REMOTE_RATE_MAX", "5"))
    rwin = int(_env("REMOTE_RATE_WIN", "60"))
    with _LOCK:
        arr = [t for t in _RATE.get(req.email, []) if t > now - rwin]
        arr.append(now)
        _RATE[req.email] = arr
        over = len(arr) > rmax
    if over:
        return req.fail(429, "rate_limited")

    # 7) dataset → 実モード
    if not req.mode:
        return req.fail(400, "unknown_dataset")
    return None


# ── run ───────────────────────────────────────────────────────────────────
def verify_and_enqueue(body, ip, run_fn):
    """POST /api/trigger。検証→ジョブ起動。(http_status, response_dict) を返す。全経路で監査記録。
    run_fn(mode) は job_id を返す。実行中なら Busy、動かせないモードなら BadDataset を投げる。"""
    req = _Req(body, ip, "run")
    bad = _check(req)
    if bad:
        return bad
    try:
        job_id = run_fn(req.mode)
    except Busy:
        return req.fail(409, "busy")
    except BadDataset as e:
        return req.fail(400, "unknown_dataset", flags=str(e)[:120])
    except Exception as e:
        return req.fail(500, "internal", "error", flags=str(e)[:120])
    req.audit("accepted", job_id=job_id)
    return 200, {"ok": True, "job_id": job_id, "accepted": True, "dataset": req.dataset}


# ── get ───────────────────────────────────────────────────────────────────
def _out_dir():
    from .settings import OUT_DIR
    return OUT_DIR


def _inside_out(path):
    """出力フォルダの中にある実在のファイル/フォルダだけを渡す（DBの値をそのまま信じない）。"""
    if not path:
        return False
    try:
        root = os.path.realpath(_out_dir())
        real = os.path.realpath(path)
        return os.path.commonpath([root, real]) == root and os.path.exists(real)
    except Exception:
        return False


def _is_batch(mode):
    from .settings import MODES
    return (MODES.get(mode) or {}).get("engine") == "batch"


def latest_artifact(mode):
    """mode の最新の成果物。無ければ None。
    戻り値: {"job_id", "finished_at", "paths": [...], "bundle": bool}
      一括（engine=batch）の成果物は要約1枚だけなので、その回に動いた各ステップの
      ファイルも束ねて渡す（要約＋中身）。フォルダ出力も束ねる。"""
    for job in store.finished_jobs(mode, _GET_STATES):
        main = job.get("file") or ""
        if not _inside_out(main):
            continue
        paths = [main]
        if _is_batch(mode):
            for child in store.jobs_started_between(job.get("started_at"), job.get("finished_at"),
                                                    exclude_id=job.get("id")):
                f = child.get("file") or ""
                if _inside_out(f) and f not in paths:
                    paths.append(f)
        bundle = len(paths) > 1 or os.path.isdir(main)
        return {"job_id": job.get("id") or "", "finished_at": job.get("finished_at") or "",
                "paths": paths, "bundle": bundle}
    return None


def _zip_to_temp(paths):
    fd, tmp = tempfile.mkstemp(prefix="remote_", suffix=".zip")
    os.close(fd)
    used = set()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths:
            if os.path.isdir(p):
                top = os.path.basename(os.path.normpath(p))
                for root, _dirs, files in os.walk(p):
                    for name in sorted(files):
                        full = os.path.join(root, name)
                        arc = os.path.join(top, os.path.relpath(full, p))
                        if arc not in used:
                            used.add(arc)
                            z.write(full, arc)
            else:
                arc = os.path.basename(p)
                if arc not in used:
                    used.add(arc)
                    z.write(p, arc)
    return tmp


def _stamp(finished_at):
    try:
        return datetime.fromisoformat(str(finished_at)).strftime("%Y%m%d_%H%M")
    except Exception:
        return datetime.now().strftime("%Y%m%d_%H%M")


def _updated(finished_at):
    try:
        return datetime.fromisoformat(str(finished_at)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(finished_at or "")


def _purge_urls(now=None):
    now = now or time.time()
    with _LOCK:
        dead = [t for t, v in _URLS.items() if v["exp"] < now]
        gone = [_URLS.pop(t) for t in dead]
    for v in gone:
        if v.get("temp"):
            try:
                os.remove(v["path"])
            except OSError:
                pass


def issue_url(path, name, mime, temp=False):
    """短命のダウンロードURLを発行する。公開ベースが無ければ None。"""
    base = _env("REMOTE_PUBLIC_BASE").rstrip("/")
    if not base.startswith("https://"):
        return None
    _purge_urls()
    token = secrets.token_urlsafe(32)
    ttl = int(_env("REMOTE_URL_TTL", "300"))
    with _LOCK:
        _URLS[token] = {"path": path, "name": name, "mime": mime,
                        "exp": time.time() + ttl, "temp": temp}
    return f"{base}/api/data/file/{token}"


def url_target(token):
    """GET /api/data/file/<token> の中身。期限切れ・未発行は None。"""
    _purge_urls()
    with _LOCK:
        v = _URLS.get(str(token or ""))
    if not v or not os.path.isfile(v["path"]):
        return None
    return dict(v)


def verify_and_fetch(body, ip):
    """POST /api/data。検証→最新の成果物を返す。(http_status, response_dict)。全経路で監査記録。"""
    req = _Req(body, ip, "get")
    bad = _check(req)
    if bad:
        return bad
    from .settings import MODES
    if req.mode not in MODES:
        return req.fail(400, "unknown_dataset", flags="mode_missing")
    art = latest_artifact(req.mode)
    if not art:
        return req.fail(404, "not_ready")

    temp = None
    try:
        if art["bundle"]:
            temp = _zip_to_temp(art["paths"])
            path, ext = temp, ".zip"
        else:
            path = art["paths"][0]
            ext = os.path.splitext(path)[1].lower() or ".bin"
        name = f"dataset_{req.dataset}_{_stamp(art['finished_at'])}{ext}"
        mime = _MIME.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        size = os.path.getsize(path)
        limit = float(_env("REMOTE_DATA_MAX_MB", "10")) * 1024 * 1024
        res = {"ok": True, "dataset": req.dataset, "filename": name, "mime": mime,
               "updated_at": _updated(art["finished_at"])}
        if size <= limit:
            with open(path, "rb") as f:
                res["content_b64"] = base64.b64encode(f.read()).decode()
            req.audit("accepted", job_id=art["job_id"], flags=f"size={size}")
            return 200, res
        url = issue_url(path, name, mime, temp=bool(temp))
        if not url:
            return req.fail(413, "too_large", flags=f"size={size}")
        temp = None                                   # 期限が来たら _purge_urls が消す
        res["url"] = url
        req.audit("accepted", job_id=art["job_id"], flags=f"size={size} url")
        return 200, res
    except Exception as e:
        return req.fail(500, "internal", "error", flags=str(e)[:120])
    finally:
        if temp:
            try:
                os.remove(temp)
            except OSError:
                pass


# ── トンネル越しの入口を絞る ─────────────────────────────────────────────
TUNNEL_PATHS = ("/api/trigger", "/api/data")


def tunnel_allowed(path):
    """Cloudflare 経由（CF-Connecting-IP あり）で通してよいパスか。
    本体の画面と /api/* は無認証のローカル専用なので、外からは遠隔の受け口だけにする。"""
    return path in TUNNEL_PATHS or path.startswith("/api/data/file/")
