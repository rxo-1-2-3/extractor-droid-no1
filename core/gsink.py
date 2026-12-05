# -*- coding: utf-8 -*-
"""Google 送信シンク（S1）。

抽出結果（payload = {シート名: DataFrame}）を、Google Apps Script の Web App(doPost) へ
HMAC 署名付きで POST し、「抽出_<グループ>」スプレッドシートの**同名タブ**へ書き込む。

設計（REMOTE_DESIGN.md S1）:
  - ファイル＝グループ分け（Apps Script 側が Drive フォルダ内に自動 find-or-create）
  - 複数タブ必須（payload のシートごとに1タブ）
  - AIが分析しやすいタブ名に正規化＋既定は追記(append)。各行に _取得日時 / _モード のメタ列を付与。
  - Python 側は Google 認証鍵を一切持たない（Apps Script が利用者権限で動く）。
  - 署名: HMAC-SHA256(secret, "ts.group.tab.len(csv)") を base64、ts は5分以内（リプレイ防止）。

環境変数:
  GSCRIPT_URL    … Apps Script ウェブアプリの /exec URL
  GSCRIPT_SECRET … Apps Script 側 ScriptProperty SHARED_SECRET と同じ共有秘密
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.request


def _env(name):
    return os.environ.get(name, "") or ""


# モード → グループ（＝スプレッドシート「抽出_<グループ>」）。未知は「その他」。
GROUPS = {
    "JPX公式": {"jpx", "jquote", "jquote_detail", "jlist", "jindex", "jfut",
               "pricerange", "jpxnews", "catalog"},
    "PTS代替市場": {"pts", "jpts", "jax", "odx", "offexch"},
    "地方取引所": {"regional", "exstats"},
    "日証金": {"taisyaku"},
    "Yahoo": {"daily", "price_history", "margin_history"},
    "まとめマスター": {"merge", "merge_ts", "merge_margin", "merge_pts"},
}


def group_of(mode):
    for g, ms in GROUPS.items():
        if mode in ms:
            return g
    return "その他"


_BAD_TAB = re.compile(r"[:\\/?*\[\]]")        # Googleシート名に使えない文字


def ai_tab_name(s):
    """タブ名をAI分析向けに正規化：全角/改行/禁止文字を除き、空白は _ に。最大95文字。"""
    s = str(s).replace("　", " ").replace("\n", " ").replace("\r", " ").strip()
    s = _BAD_TAB.sub("", s)
    s = re.sub(r"\s+", "_", s)
    return (s or "sheet")[:95]


def configured():
    return bool(_env("GSCRIPT_URL") and _env("GSCRIPT_SECRET"))


def _post(group, tab, csv, mode, timeout=30, key="", name=""):
    url, secret = _env("GSCRIPT_URL"), _env("GSCRIPT_SECRET")
    if not url or not secret:
        raise RuntimeError("GSCRIPT_URL / GSCRIPT_SECRET が未設定です（環境変数で設定してください）")
    ts = int(time.time())
    base = f"{ts}.{group}.{tab}.{len(csv)}"
    sig = base64.b64encode(
        hmac.new(secret.encode(), base.encode(), hashlib.sha256).digest()).decode()
    # key / name は署名の材料には入れない。古い Apps Script は知らない項目を
    # 無視するだけなので、入れ替え前のデプロイでもそのまま動く。
    body = json.dumps({"ts": ts, "group": group, "tab": tab,
                       "mode": mode, "csv": csv, "sig": sig,
                       "key": key or "", "name": name or ""},
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        res = json.loads(r.read().decode("utf-8", errors="replace"))
    if not res.get("ok"):
        raise RuntimeError(f"Apps Script エラー: {res.get('error')}")
    return res


def push_payload(payload, mode, opts=None):
    """payload({シート名:df}) の各シートを「抽出_<グループ>」の同名タブへ送る。
    opts['gmode'] = 'append'(既定) / 'replace'。各行に _取得日時 / _モード を付与。

    送信先は既定では「抽出_<グループ>」という名前のスプレッドシートを
    グループごとに作る。設定で宛先を決めている場合はそちらを使う。
      gspread_key … 書き込み先のキー（URLの /d/ と /edit の間）。最優先。
      gsheet_name … 書き込み先のファイル名。キーが空のときに使う。
    どちらも1冊にまとめたい人向け。空なら今までどおり。"""
    opts = opts or {}
    group = group_of(mode)
    gmode = opts.get("gmode") or "append"
    if gmode not in ("append", "replace"):
        gmode = "append"
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    sent = []
    for sheet, df in (payload or {}).items():
        if df is None or getattr(df, "columns", None) is None:
            continue
        if "エラー" in list(df.columns):             # 失敗シートは送らない
            continue
        d = df.copy()
        d.insert(0, "_モード", mode)                 # AI分析用メタ列（出所の明示）
        d.insert(0, "_取得日時", stamp)
        csv = d.to_csv(index=False)
        tab = ai_tab_name(sheet)
        res = _post(group, tab, csv, gmode,
                    key=str(opts.get("gspread_key") or "").strip(),
                    name=str(opts.get("gsheet_name") or "").strip())
        sent.append(f"{group}/{tab}:{res.get('written', '?')}行")
    return "、".join(sent) if sent else "送信対象なし"
