# -*- coding: utf-8 -*-
"""遠隔トリガー（B層）。member_front(Apps Script) → /api/trigger の検証・監査・起動。

契約は member_front/API_CONTRACT.md と一致させること。
  署名ベース: base = ts + "." + dataset + "." + email + "." + nonce
             sig  = base64( HMAC_SHA256(TRIGGER_SECRET, base) )
手法・取得先は一切ここに書かない（フロントは dataset=A/B/C しか知らない）。
dataset → 実モード の対応表は**この層だけ**が持つ（環境変数で上書き可）。

環境変数:
  TRIGGER_SECRET        … Apps Script SHARED_SECRET と同一
  REMOTE_ALLOW_EMAILS   … 許可メール（カンマ区切り。空なら全ログインユーザー許可）
  REMOTE_DATASET_MAP    … {"A":"batch_jpx","B":"taisyaku","C":"merge"} のJSON（任意。既定は下記）
  REMOTE_RATE_MAX       … レート上限（既定5）
  REMOTE_RATE_WIN       … レート窓・秒（既定60）
"""

import base64
import hashlib
import hmac
import json
import os
import threading
import time

from . import store

# dataset は「証券コード入力の要らない（tickerless）モード」に対応させること。
_DEFAULT_MAP = {"A": "batch_jpx", "B": "taisyaku", "C": "merge"}

_LOCK = threading.Lock()
_NONCES = {}          # nonce -> 失効時刻
_RATE = {}            # email -> [受信時刻...]


def _env(k, d=""):
    return os.environ.get(k, d) or d


def _secret():
    return _env("TRIGGER_SECRET")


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


def _sig_ok(ts, dataset, email, nonce, sig):
    s = _secret()
    if not s:
        return False
    base = f"{ts}.{dataset}.{email}.{nonce}"
    exp = base64.b64encode(
        hmac.new(s.encode(), base.encode(), hashlib.sha256).digest()).decode()
    try:
        return hmac.compare_digest(exp, str(sig))
    except Exception:
        return False


def verify_and_enqueue(body, ip, run_fn):
    """契約に従い検証→ジョブ起動。(http_status, response_dict) を返す。全経路で監査記録。
    run_fn(mode) は job_id を返す／実行中なら RuntimeError を投げる。"""
    ts = body.get("ts")
    dataset = str(body.get("dataset") or "")
    email = str(body.get("email") or "").strip()
    nonce = str(body.get("nonce") or "")
    sig = body.get("sig")
    device = body.get("device") or {}
    dmap = dataset_map()

    def audit(verdict, job_id="", flags=""):
        store.add_audit({
            "email": email, "dataset": dataset, "mode": dmap.get(dataset, ""),
            "ip": ip, "ua": device.get("ua", ""), "platform": device.get("platform", ""),
            "lang": device.get("lang", ""), "tz": device.get("tz", ""),
            "screen": device.get("screen", ""), "fp": device.get("fp", ""),
            "nonce": nonce, "job_id": job_id, "verdict": verdict,
            "flags": flags or ("devtools_suspect" if device.get("devtools_suspect") else ""),
        })

    # 1) タイムスタンプ（±5分）
    try:
        ts = int(ts)
    except Exception:
        audit("bad_request")
        return 400, {"ok": False, "error": "bad request"}
    if abs(int(time.time()) - ts) > 300:
        audit("expired")
        return 400, {"ok": False, "error": "expired"}

    # 2) 署名
    if not _sig_ok(ts, dataset, email, nonce, sig):
        audit("bad_sig")
        return 403, {"ok": False, "error": "bad signature"}

    # 3) nonce（リプレイ防止）
    now = time.time()
    with _LOCK:
        for n, e in list(_NONCES.items()):
            if e < now:
                _NONCES.pop(n, None)
        if not nonce or nonce in _NONCES:
            audit("replay")
            return 409, {"ok": False, "error": "replay"}
        _NONCES[nonce] = now + 600

    # 4) 許可リスト
    allow = allow_emails()
    if allow and email.lower() not in allow:
        audit("forbidden")
        return 403, {"ok": False, "error": "forbidden"}

    # 5) レート制限
    rmax = int(_env("REMOTE_RATE_MAX", "5"))
    rwin = int(_env("REMOTE_RATE_WIN", "60"))
    with _LOCK:
        arr = [t for t in _RATE.get(email, []) if t > now - rwin]
        arr.append(now)
        _RATE[email] = arr
        if len(arr) > rmax:
            audit("rate_limited")
            return 429, {"ok": False, "error": "rate_limited"}

    # 6) dataset → 実モード
    mode = dmap.get(dataset)
    if not mode:
        audit("unknown_dataset")
        return 400, {"ok": False, "error": "unknown_dataset"}

    # 7) 起動（バックグラウンド）
    try:
        job_id = run_fn(mode)
    except RuntimeError as e:
        audit("busy")
        return 409, {"ok": False, "error": str(e)}
    except Exception as e:
        audit("error", flags=str(e)[:80])
        return 500, {"ok": False, "error": "internal"}

    audit("accepted", job_id=job_id)
    return 200, {"ok": True, "job_id": job_id, "accepted": True, "dataset": dataset}
