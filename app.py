# -*- coding: utf-8 -*-
"""
抽出ロイド君1号（Quant Sniper Engine PRO）  —  Flask アプリ本体

起動:  python app.py    →  http://127.0.0.1:5000
理念は core/settings.py の冒頭に記載。
起動・終了・点検は start_all.bat / stop_all.bat / health_check.bat（中身は tools/launcher.py）。
"""

import os as _os

if __name__ == "__main__" and _os.environ.get("EDN1_LOG_DIR"):
    # start_all.bat から起動されたときは、画面の出力を logs/server_日付.log にも残す。
    # ライブラリの読み込みで落ちた場合も原因が残るよう、ほかの import より先に始める。
    from core import consolelog as _consolelog
    _consolelog.install(_os.environ["EDN1_LOG_DIR"])

import hashlib
import io
import json
import os
import re
import sqlite3
import threading
import time
from datetime import date

import pandas as pd
from urllib.parse import quote

from flask import (Flask, Response, jsonify, redirect, render_template, request,
                   send_file)

from core import chunk as chunkmod
from core import fields as fieldsmod
from core import formats as formatsmod
from core import jobs as jobmod
from core import store
from core.preferences import (FEED_PAGES, FEED_PLACES, INTERNAL, SECRETS, TABS,
                              appearance_settings, feeds_for, portal_tabs,
                              public_settings, settings_fields, validate_preferences)
from core.runner import run_job
from core.settings import DEFAULT_SETTINGS, MODES, SLEEP_FLOOR, load_settings, save_settings
from core.stocklist import read_stock_bytes
from core.version import (already_running_message, build_info, console_banner,
                          running_instance, stale_hint)
from core.utils import normalize_list, normalize_ticker, parse_jp_date

app = Flask(__name__)
# ローカル専用(127.0.0.1)。複数スプレッドシートの一括アップロード/結合を見込んで上限を広く取る。
# settings.json の max_upload_mb で変更可（既定512MB）。
try:
    from core.settings import load_settings as _ls
    _UP_MB = int(_ls().get("max_upload_mb", 512) or 512)
except Exception:
    _UP_MB = 512
app.config["MAX_CONTENT_LENGTH"] = max(32, _UP_MB) * 1024 * 1024

store.init_db()
store.seed_stocks_if_empty()


@app.context_processor
def _inject_shared():
    """共通ヘッダーが使う値を全テンプレートへ。各ルートで渡し忘れても効くようにする。
    appearance を明示的に渡しているページは、そちらが優先される。"""
    cfg = load_settings()
    look = appearance_settings(cfg)

    def feeds_for_current(page):
        return feeds_for(look, page)

    from core.pageguide import guide_for
    from core.preferences import nav_groups, portal_tabs

    def nav_for(page):
        return nav_groups(look, page)

    def next_steps():
        from core.nextstep import suggestions
        try:
            return suggestions()
        except Exception:          # 入口の案内で全体を落とさない
            return []

    return {"appearance": look, "page_feeds_for": feeds_for_current,
            "header_tabs": portal_tabs(look), "page_guide": guide_for,
            "nav_groups_for": nav_for, "next_steps": next_steps}


@app.errorhandler(413)
def _too_large(e):
    mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
    return jsonify({"error": f"アップロードが上限({mb}MB)を超えました。"
                            f"ファイルを分けるか settings.json の max_upload_mb を上げてください。"}), 413


def render_suite():
    from core.bulk import MODE_ITEMS
    cfg = load_settings()
    appearance = appearance_settings(cfg)
    return render_template("suite.html", modes=MODES, sleep_floor=SLEEP_FLOOR,
                           settings=public_settings(cfg), mode_items=MODE_ITEMS,
                           mode_formats=_mode_formats(),
                           appearance=appearance, tabs=portal_tabs(appearance))


@app.get("/suite")
@app.get("/index.html")
@app.get("/suite.html")
def index():
    return render_suite()


def _mode_formats():
    """画面に渡す「項目ごとの原本の形式」。{モード: {"items": {...}, "counts": {...}}}

    形式でまとめて選べるようにするため。表が読めないときは空で返して、
    画面側は形式の絞り込みを出さないだけにする（取得は止めない）。
    """
    try:
        cat = formatsmod.catalog()
        return {m: {"items": {s: sorted(e) for s, e in t.items()},
                    "counts": formatsmod.counts(m),
                    "order": formatsmod.available(m)}
                for m, t in cat.items()}
    except Exception:
        return {}


@app.get("/")
def home():
    """設定の「『/』を開いたときのページ」に従う。既定は統合ポータル。

    旧版ではこの設定が保存されるだけで何も起きなかった。当時の既定値
    （extract）が保存されたままの人を急に別ページへ飛ばさないよう、
    一度だけ統合ポータルへ寄せてから有効にする。"""
    from core.preferences import TAB_LINKS
    cfg = load_settings()
    if not cfg.get("ui_start_migrated"):
        save_settings({"ui_start": "suite", "ui_start_migrated": True})
        return render_suite()
    start = cfg.get("ui_start") or "suite"
    if start != "suite" and start in TAB_LINKS:
        return redirect(TAB_LINKS[start])
    return render_suite()


@app.get("/manual")
def manual_page():
    """取扱説明書。共通ヘッダーの中に表示するので、他のページと同じタブのまま読める。
    中身は README.md から tools/build_manual.py が生成した templates/_manual_body.html。"""
    here = os.path.dirname(os.path.abspath(__file__))
    if os.path.exists(os.path.join(here, "templates", "_manual_body.html")):
        return render_template("manual.html", page="manual")
    # 断片がまだ生成されていない場合は、従来の自己完結HTMLにそのまま落とす
    path = os.path.join(here, "docs", "manual.html")
    if os.path.exists(path):
        return send_file(path)
    return ("取説が見つかりません。`python tools/build_manual.py` で生成してください。", 404)


@app.get("/extract")
def extract_page():
    """モード選択＋項目チェック＋一括実行のフル抽出UI（旧メイン）。細かい絞り込みはこちら。"""
    from core.bulk import MODE_ITEMS
    cfg = load_settings()
    return render_template("index.html", modes=MODES, sleep_floor=SLEEP_FLOOR,
                           settings=public_settings(cfg), mode_items=MODE_ITEMS,
                           mode_formats=_mode_formats(),
                           appearance=appearance_settings(cfg), page="extract")


@app.get("/fibonacci")
def fibonacci_page():
    return render_template("fibonacci.html", appearance=appearance_settings(load_settings()))


@app.get("/settings")
def settings_page():
    cfg = load_settings()
    return render_template("settings.html", appearance=appearance_settings(cfg),
                           groups=settings_fields(), menu_pages=TABS, sleep_floor=SLEEP_FLOOR,
                           feed_pages=FEED_PAGES, feed_places=FEED_PLACES,
                           configured=[key for key in SECRETS if cfg.get(key)])


@app.get("/operations")
def operations_page():
    return render_template("operations.html", appearance=appearance_settings(load_settings()))


@app.get("/source-ledger")
def source_ledger_page():
    """抽出先台帳。どこから何を取っているかを1行1シートで見る。

    中身は tools/audit_sources.py が作った docs/抽出先台帳_<日付>.csv。
    「予想台帳」(/ledger-dl) とは別物。"""
    from core import srcledger
    d = srcledger.load()
    return render_template("source_ledger.html", page="sourceledger",
                           appearance=appearance_settings(load_settings()),
                           ledger=d,
                           rows_json=srcledger.embed(d["rows"]),
                           main_json=srcledger.embed(d["main_columns"]),
                           cols_json=srcledger.embed(d["columns"]),
                           detail_json=srcledger.embed(d["detail_columns"]))


@app.get("/fetch-results")
def fetch_results_page():
    """取れなかった・該当なし・見送りの記録（取得記録 manifest の results）。"""
    from core import fetchresults
    try:
        days = max(1, min(int(request.args.get("days", 14) or 14), 90))
    except ValueError:
        days = 14
    d = fetchresults.load(days=days)
    from core import triggerlog
    from core.utils import is_business_day
    cfg = load_settings()
    return render_template("fetch_results.html", page="fetchresults", appearance=appearance_settings(cfg),
                           res=d, trig=triggerlog.status(cfg, days=days, is_business=is_business_day))


@app.get("/api/fetch-results")
def api_fetch_results():
    from core import fetchresults
    try:
        days = max(1, min(int(request.args.get("days", 14) or 14), 90))
    except ValueError:
        days = 14
    return jsonify(fetchresults.load(days=days))


@app.get("/api/source-ledger")
def api_source_ledger():
    """抽出先台帳をJSONで返す。画面の絞り込みはブラウザ側でやる。"""
    from core import srcledger
    return jsonify(srcledger.load())


@app.get("/api/source-ledger.csv")
def api_source_ledger_csv():
    """台帳をCSVで落とす。Excelで開けるようBOM付きにする。"""
    from core import srcledger
    d = srcledger.load(clip=False)      # 落とすほうは全文
    if not d["ok"]:
        return jsonify({"error": d.get("error", "")}), 404
    body = srcledger.to_csv(d["rows"], d["columns"])
    name = f"抽出先台帳_{d['date']}.csv"
    return Response("\ufeff" + body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition":
                             f"attachment; filename*=UTF-8''{quote(name)}"})


# ── 各ツールのページ（templates/tools/*.html）。共通ヘッダーのタブから移動する ──
@app.get("/catalog-dl")
def catalog_dl_page():
    return render_template("tools/catalog.html", page="catalog",
                           settings=public_settings(load_settings()))

@app.get("/sources-dl")
def sources_dl_page():
    return render_template("tools/sources.html", page="sources",
                           settings=public_settings(load_settings()))

@app.get("/convert-dl")
def convert_dl_page():
    return render_template("tools/convert.html", page="convert")

@app.get("/combine-dl")
def combine_dl_page():
    return render_template("tools/combine.html", page="combine")

@app.get("/viz-dl")
def viz_dl_page():
    return render_template("tools/viz.html", page="viz")

@app.get("/ml-dl")
def ml_dl_page():
    return render_template("tools/ml.html", page="ml")

@app.get("/assoc-dl")
def assoc_dl_page():
    return render_template("tools/assoc.html", page="assoc")

@app.get("/ledger-dl")
def ledger_dl_page():
    return render_template("tools/ledger.html", page="ledger")


# ── 銘柄リストの取り込み ──────────────────────────────────────────────────
@app.post("/api/parse-file")
def api_parse_file():
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "ファイルがありません"}), 400
    name = (f.filename or "").lower()
    data = f.read()
    if not data:
        return jsonify({"error": "ファイルが空です"}), 400
    try:
        if name.endswith((".xlsx", ".xlsm", ".xls")):
            from core.utils import read_excel_frames
            df = read_excel_frames(data, sheet_name=0, header=None, dtype=str)
        else:
            for enc in ("utf-8-sig", "cp932", "utf-8"):
                try:
                    df = pd.read_csv(io.StringIO(data.decode(enc)), header=None, dtype=str)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                return jsonify({"error": "文字コードを判別できません"}), 400
    except Exception as e:
        return jsonify({"error": f"読み込めません: {e}"}), 400

    if df.empty:
        return jsonify({"error": "データがありません"}), 400
    codes = normalize_list(df.iloc[:, 0].dropna().tolist())
    if not codes:
        return jsonify({"error": "A列に有効な証券コードがありません"}), 400
    return jsonify({"tickers": codes, "count": len(codes)})


# ── ジョブ ───────────────────────────────────────────────────────────────
def _build_opts(body):
    cfg = load_settings()
    o = dict(cfg)
    o.update({k: v for k, v in (body.get("options") or {}).items() if v is not None})
    o["sleep_min"] = max(float(o.get("sleep_min", 2)), SLEEP_FLOOR)   # 理念1
    o["sleep_max"] = max(float(o.get("sleep_max", 4)), o["sleep_min"])
    return o


@app.post("/api/start")
def api_start():
    return _start_job(request.get_json(silent=True) or {})


def _start_job(body):
    """取得を1本始める（/api/start と、DBの健康診断の「取り直す」が使う）。"""
    mode = body.get("mode", "daily")
    if mode not in MODES:
        return jsonify({"error": f"未知のモードです: {mode}"}), 400

    meta = MODES[mode]
    if meta["tickers"]:
        tickers = normalize_list(body.get("tickers"))
        if tickers is None:
            return jsonify({"error": "tickers の形式が不正です"}), 400
        if not tickers:
            return jsonify({"error": "証券コードが1件もありません"}), 400
    elif meta.get("require_include") or meta.get("ticker_field"):
        # カスタム一括・一覧の一括：証券コードが要る子モードに、画面のコードを渡す
        tickers = normalize_list(body.get("tickers")) or ["BULK"]
    else:
        tickers = ["BULK"]

    opts = _build_opts(body)
    gate = meta.get("gate")                      # ゲート付きモードは設定オンの時だけ実行
    if gate and not opts.get(gate):
        return jsonify({"error": "このモードは設定でオフです（詳細設定でオンにしてください）"}), 400
    if mode == "merge":
        opts["as_of"] = (body.get("options") or {}).get("as_of") or ""
        opts["fetched_on"] = (body.get("options") or {}).get("fetched_on") or ""
    if meta["period"]:
        opts["_start_date"] = parse_jp_date(opts.get("start_date") or "")
        opts["_end_date"] = parse_jp_date(opts.get("end_date") or "")

    running = jobmod.running_anywhere()
    if running:
        return jsonify({"error": getattr(running, "message", "ほかのジョブが実行中です"), "job_id": running.id}), 409

    job = jobmod.create(mode, tickers, opts)
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return jsonify({"job_id": job.id, "count": len(tickers)})


@app.post("/api/trigger")
def api_trigger():
    """遠隔トリガー（member_front/Apps Script から）。HMAC検証・許可リスト・監査の上で
    データセットを実モードへ対応付け、Google保存ON(gsave)でバックグラウンド起動。
    手法・対応表は core/remote.py 側だけが持つ。"""
    from core import remote
    body = request.get_json(silent=True) or {}
    ip = (request.headers.get("CF-Connecting-IP")
          or (request.headers.get("X-Forwarded-For", "").split(",")[0].strip())
          or request.remote_addr or "")

    def run_fn(mode):
        if mode not in MODES:
            raise RuntimeError(f"未知のモードです: {mode}")
        meta = MODES[mode]
        if meta.get("tickers"):                      # ボタンは証券コード入力なし＝tickerless限定
            raise RuntimeError("このデータセットは証券コードが必要なため遠隔ボタンでは実行できません")
        if jobmod.running_anywhere():
            raise RuntimeError("ほかのジョブが実行中です")
        opts = _build_opts({"options": {"gsave": True, "gmode": "append"}})  # 結果はGoogleへ
        g = meta.get("gate")
        if g:
            opts[g] = True                            # 対応表に載せた＝許可とみなしゲート解放
        if mode == "merge":
            opts["as_of"] = ""
            opts["fetched_on"] = ""
        job = jobmod.create(mode, ["BULK"], opts)
        threading.Thread(target=run_job, args=(job,), daemon=True).start()
        return job.id

    code, res = remote.verify_and_enqueue(body, ip, run_fn)
    return jsonify(res), code


@app.get("/api/audit")
def api_audit():
    """遠隔トリガーの実行履歴（誰・端末・IP・時刻・データセット・結果）。
    ※ S2(ログイン)導入までは閉域/ローカル前提。導入後は管理者のみに限定する。"""
    try:
        limit = min(int(request.args.get("limit", 200)), 1000)
    except ValueError:
        limit = 200
    return jsonify({"rows": store.recent_audit(limit)})


@app.get("/api/jobs/active")
def api_active_job():
    job = jobmod.running_job()
    return jsonify({"job_id": job.id, "mode": job.mode} if job else {"job_id": None})


@app.get("/api/status/<job_id>")
def api_status(job_id):
    job = jobmod.get(job_id)
    if not job:
        return jsonify({"error": "ジョブが見つかりません"}), 404
    log_offset = max(0, request.args.get("log_offset", default=0, type=int))
    return jsonify(job.snapshot(log_offset=log_offset))


@app.post("/api/stop/<job_id>")
def api_stop(job_id):
    job = jobmod.get(job_id)
    if not job:
        return jsonify({"error": "ジョブが見つかりません"}), 404
    job.stop_flag.set()
    if job.state == "running":
        job.state = "stopping"
    job.log("warn", "停止を要求しました。現在の処理を終えたら保存します")
    return jsonify({"ok": True})


@app.post("/api/retry-failed/<job_id>")
def api_retry_failed(job_id):
    """失敗した銘柄だけを同じ設定で再実行する。"""
    src = jobmod.get(job_id)
    if not src:
        return jsonify({"error": "ジョブが見つかりません"}), 404
    if not MODES[src.mode]["tickers"]:
        return jsonify({"error": "このモードに再取得はありません"}), 400
    codes = [f["code"] for f in src.failures] + list(src.remaining)
    codes = normalize_list(codes)
    if not codes:
        return jsonify({"error": "再取得する銘柄がありません"}), 400
    if jobmod.running_anywhere():
        return jsonify({"error": "ほかのジョブが実行中です"}), 409
    job = jobmod.create(src.mode, codes, src.opts)
    job.log("info", f"ジョブ {src.id} の未取得 {len(codes)} 件を再実行します")
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return jsonify({"job_id": job.id, "count": len(codes)})


@app.get("/api/download/<job_id>")
def api_download(job_id):
    job = jobmod.get(job_id)
    if not job or not job.file or not os.path.exists(job.file):
        return jsonify({"error": "ファイルがまだありません"}), 404
    if os.path.isdir(job.file):
        return jsonify({"error": "フォルダ出力です。output を直接開いてください",
                        "path": job.file}), 400
    return send_file(job.file, as_attachment=True,
                     download_name=os.path.basename(job.file))


# ── 履歴・DB・設定 ───────────────────────────────────────────────────────
@app.get("/api/jobs")
def api_jobs():
    return jsonify({"jobs": store.recent_jobs(20)})


BUILD = build_info()          # 起動時に固定する（動かしたまま入れ替えても変わらない）


@app.get("/api/version")
def api_version():
    """いま動いているコードがいつのものか。

    「更新したのに直っていない」の切り分け用。stale が入っていれば、
    起動後にファイルが入れ替わっている＝再起動すれば新しいコードになる。
    """
    nxt = None
    try:
        from core.scheduler import next_run_at
        from core.utils import is_business_day
        when = next_run_at(load_settings(), is_business=is_business_day)
        nxt = when.strftime("%Y-%m-%d %H:%M") if when else None
    except Exception:                      # 予定の計算で画面を壊さない
        nxt = None
    return jsonify({**{k: v for k, v in BUILD.items() if not k.startswith("_")},
                    "stale": stale_hint(BUILD), "next_run_at": nxt,
                    "pid": os.getpid(), "port": _RUN.get("port"),
                    "closing": jobmod.CLOSING.is_set()})


# ── 安全な終了（stop_all.bat から） ───────────────────────────────────────
# 起動時（__main__）に合言葉を作り、run/server.json に書く。stop_all.bat はそれを読んで
# ヘッダ X-EDN1-Token に入れて送る。合言葉はファイルを読める人（この端末の利用者）しか
# 知らないので、ブラウザで開いた他のページから本体を止められることはない
# （独自ヘッダ付きの送信は、ブラウザが別サイトからは許さない）。
_RUN = {"token": None, "port": None}
_SHUTDOWN_STARTED = threading.Event()


def _shutdown_worker():
    """取得がすべて終わる（保存と取得記録の書き出しまで済む）のを待ってから本体を止める。
    待つ時間に上限は置かない。上限で切ると集めたものを失うため（理念3）。
    待ちきれないときに強制終了するかどうかは stop_all.bat 側で利用者に聞く。"""
    import sys as _sys
    import time as _t
    from core import consolelog, runfile
    _t.sleep(0.5)                               # 受付の返事を先に届ける
    announced = False
    while jobmod.busy():
        if not announced:
            print("  [終了] 取得を止めています。保存が済んだら本体を終了します", flush=True)
            announced = True
        _t.sleep(0.5)
    print("  [終了] 本体を終了します（stop_all）", flush=True)
    runfile.remove(pid=os.getpid())
    try:
        _sys.stdout.flush()
        _sys.stderr.flush()
    except Exception:
        pass
    consolelog.close()
    os._exit(0)


@app.post("/api/shutdown")
def api_shutdown():
    """本体を安全に止める。取得が動いていれば、stop_jobs=true のときだけ止めてから終わる。"""
    import hmac
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return jsonify({"error": "この端末からの要求だけを受け付けます"}), 403
    token = _RUN.get("token")
    given = request.headers.get("X-EDN1-Token", "")
    if not token or not hmac.compare_digest(given, token):
        return jsonify({"error": "合言葉が違います（run/server.json の本体ではありません）"}), 403
    body = request.get_json(silent=True) or {}
    jobs = [{"id": j.id, "mode": j.mode, "label": MODES.get(j.mode, {}).get("label", j.mode),
             "state": j.state}
            for j in jobmod.active_jobs() if not j.is_child]
    if jobmod.busy() and not body.get("stop_jobs"):
        return jsonify({"ok": False, "jobs": jobs,
                        "error": "取得が動いています。止めてから終了するなら stop_jobs を付けてください"}), 409
    jobmod.CLOSING.set()                        # 以後、新しい取得は始めない
    for j in jobmod.active_jobs():
        if not j.stop_flag.is_set():
            j.stop_flag.set()
            if j.state == "running":
                j.state = "stopping"
            j.log("warn", "終了の要求を受けました。現在の処理を終えたら保存して止めます")
    if not _SHUTDOWN_STARTED.is_set():
        _SHUTDOWN_STARTED.set()
        threading.Thread(target=_shutdown_worker, daemon=True).start()
    return jsonify({"ok": True, "pid": os.getpid(), "stopping": jobs}), 202


@app.before_request
def _refuse_while_closing():
    """終了処理に入ったら、取得の開始など書き込み系の要求は受けない（止める・状態を見るは可）。"""
    if not jobmod.CLOSING.is_set() or request.method != "POST":
        return None
    path = request.path or ""
    if path == "/api/shutdown" or path.startswith("/api/stop/"):
        return None
    return jsonify({"error": "終了処理中です。新しい操作は受け付けません"}), 503


@app.get("/api/db/summary")
def api_db_summary():
    return jsonify(store.summary())


@app.post("/api/db/export")
def api_db_export():
    """DBに貯めたデータをそのまま書き出す（スクレイピングなし）。"""
    from core.exporter import export
    from core.scrapers import MARGIN_JP, PRICE_JP, to_jp
    body = request.get_json(silent=True) or {}
    what = body.get("what", "prices")
    fmt = body.get("format", load_settings().get("export_format", "xlsx"))
    codes = normalize_list(body.get("tickers")) or None
    codes = [c.split(".")[0] for c in codes] if codes else None
    start, end = body.get("start_date") or None, body.get("end_date") or None

    if what == "prices":
        payload = {"株価": to_jp(store.fetch_prices(codes, start, end), PRICE_JP)}
    elif what == "margins":
        payload = {"信用残高": to_jp(store.fetch_margins(codes, start, end), MARGIN_JP)}
    elif what == "indicators":
        payload = {"指標": store.fetch_indicators(codes)}
    else:
        return jsonify({"error": "what は prices / margins / indicators"}), 400

    path = export(f"db_{what}", payload, fmt)
    return jsonify({"path": path, "name": os.path.basename(path)})


# ── 銘柄マスター ─────────────────────────────────────────────────────────
@app.post("/api/stocks/import")
def api_stocks_import():
    """JPX「東証上場銘柄一覧」または コード+銘柄名の2列ファイルを取り込む。"""
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "ファイルがありません"}), 400
    data = f.read()
    if not data:
        return jsonify({"error": "ファイルが空です"}), 400
    try:
        recs, kind = read_stock_bytes(data, f.filename or "")
    except Exception as e:
        return jsonify({"error": f"読み込めません: {e}"}), 400
    if not recs:
        return jsonify({"error": "有効な銘柄コードがありません"}), 400

    before = store.stock_count()
    n = store.upsert_stocks(recs)
    total = store.stock_count()
    return jsonify({"kind": kind, "rows": len(recs), "imported": n,
                    "duplicates": len(recs) - n, "added": total - before,
                    "total": total, "facets": store.stock_facets()})


@app.get("/api/stocks/search")
def api_stocks_search():
    return jsonify({"results": store.search_stocks(request.args.get("q", ""), 50)})


@app.get("/api/stocks/facets")
def api_stocks_facets():
    return jsonify(store.stock_facets())


@app.get("/api/stocks/all")
def api_stocks_all():
    """条件に合う銘柄を返す。条件なしなら全件。"""
    a = request.args
    if any(a.get(k) for k in ("market", "sector33", "sector17", "scale")) or a.get("domestic"):
        codes = store.filter_stocks(
            market=a.getlist("market") or None,
            sector33=a.getlist("sector33") or None,
            sector17=a.getlist("sector17") or None,
            scale=a.getlist("scale") or None,
            domestic=a.get("domestic") in ("1", "true", "True"))
    else:
        codes = store.all_stock_codes()
    return jsonify({"tickers": [normalize_ticker(c) or c for c in codes], "count": len(codes)})


@app.post("/api/db/import")
def api_db_import():
    """手持ちの CSV / Excel / quantsniper.db を蓄積DBへ注入する。"""
    import os as _os, tempfile
    from core.importer import import_bytes
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "ファイルがありません"}), 400
    policy = request.form.get("policy", "skip")
    if policy not in ("skip", "overwrite"):
        return jsonify({"error": "policy は skip / overwrite"}), 400
    data = f.read()
    if not data:
        return jsonify({"error": "ファイルが空です"}), 400
    if jobmod.running_anywhere():
        return jsonify({"error": "取得ジョブの実行中は注入できません"}), 409
    # 理念3：DBを書き換える前に控えを取る（失敗しても注入自体は止めない）
    backup = store.auto_backup("注入前")
    try:
        if (f.filename or "").lower().endswith(".db"):
            with tempfile.NamedTemporaryFile(delete=False, suffix=".db") as tmp:
                tmp.write(data); path = tmp.name
            try:
                rep = {"db": store.merge_database(path, overwrite=(policy == "overwrite"))}
            finally:
                _os.unlink(path)
        else:
            rep = import_bytes(data, f.filename or "", policy)
    except Exception as e:
        return jsonify({"error": f"取り込めません: {e}"}), 400
    rep["summary"] = store.summary()
    rep["backup"] = os.path.basename(backup) if backup else None
    return jsonify(rep)


@app.get("/api/db/coverage")
def api_db_coverage():
    table = request.args.get("table", "margins")
    codes = normalize_list(request.args.get("tickers") or "") or None
    codes = [c.split(".")[0] for c in codes] if codes else None
    return jsonify({"table": table, "rows": store.coverage(table, codes)[:5000]})


def _settings_response(cfg):
    response = jsonify({"settings": public_settings(cfg), "sleep_floor": SLEEP_FLOOR,
                        "modes": MODES, "configured": sorted(key for key in SECRETS if cfg.get(key))})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/settings")
def api_get_settings():
    return _settings_response(load_settings())


@app.post("/api/settings")
def api_post_settings():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "設定はJSONオブジェクトで指定してください"}), 400
    try:
        values = {k: v for k, v in body.items() if k not in INTERNAL}
        if "sleep_min" in values and not isinstance(values["sleep_min"], bool):
            values["sleep_min"] = max(float(values["sleep_min"]), SLEEP_FLOOR)
        patch = validate_preferences(values)
    except (TypeError, ValueError, OverflowError) as exc:
        return jsonify({"error": str(exc)}), 400
    return _settings_response(save_settings(patch))


@app.post("/api/stop-plan")
def api_stop_plan():
    """「仲良し君用の自動取得を入れる」。朝と夕方の予定を入れ、一括抽出の時刻を外す。"""
    from core import scheduler
    before = load_settings()
    saved = save_settings(validate_preferences(scheduler.stop_plan_patch(before)))
    return jsonify({"plan": scheduler.plan_summary(saved), "before": scheduler.plan_summary(before),
                    "settings": {k: saved.get(k) for k in ("trigger_enabled", "trigger_mode",
                                                           "trigger_times", "trigger_plan")}})


# ── T_N_E（3つのツールの受け渡しフォルダ）──────────────────────────────
@app.get("/api/tne")
def api_tne_status():
    from core import tne
    cfg = load_settings()
    r = tne.root(cfg)
    return jsonify({"root": r, "exists": os.path.isdir(r), "enabled": tne.enabled(cfg),
                    "out": tne.out_root(cfg)})


@app.post("/api/tne/setup")
def api_tne_setup():
    """「セット」。T_N_E と 抽出ロイド君in・抽出ロイド君out/Raw を作る。"""
    from core import tne
    try:
        return jsonify(tne.setup(load_settings()))
    except OSError as exc:
        return jsonify({"error": f"フォルダを作れませんでした: {exc}"}), 400


# ── 抽出する項目の選択（設定本体とは別の口。dict なので一般フォームには出さない）──
@app.get("/api/fields")
def api_get_fields():
    cfg = load_settings()
    sel = cfg.get("fields")
    labels = {m: v.get("label", m) for m, v in MODES.items()}
    response = jsonify({"catalog": fieldsmod.catalog(),
                        "selected": sel if isinstance(sel, dict) else {},
                        "labels": labels})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/fields")
def api_post_fields():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("fields"), dict):
        return jsonify({"error": "項目の選択は {\"fields\": {...}} で指定してください"}), 400
    try:
        patch = validate_preferences({"fields": body["fields"]})
    except (TypeError, ValueError, OverflowError) as exc:
        return jsonify({"error": str(exc)}), 400
    cfg = save_settings(patch)
    return jsonify({"selected": cfg.get("fields") or {}})


# ── 途中から再開の記録 ───────────────────────────────────────────────────
@app.get("/api/resume")
def api_get_resume():
    items = []
    try:
        names = sorted(os.listdir(chunkmod.RESUME_DIR))
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".json"):
            continue
        mode = name[:-5]
        st = chunkmod.load(mode)
        if not st:
            continue
        items.append({"mode": mode,
                      "label": (MODES.get(mode) or {}).get("label", mode),
                      "done": len(st.get("done") or []),
                      "parts": len(st.get("parts") or []),
                      "rows": int(st.get("rows") or 0),
                      "updated": st.get("updated", "")})
    response = jsonify({"items": items})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/resume/clear/<mode>")
def api_clear_resume(mode):
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", mode or ""):
        return jsonify({"error": "モード名が不正です"}), 400
    chunkmod.clear(mode)
    return jsonify({"ok": True, "mode": mode})


@app.post("/api/settings/migrate")
def api_migrate_settings():
    try:
        patch = validate_preferences(request.get_json(silent=True))
    except (ValueError, OverflowError) as exc:
        return jsonify({"error": str(exc)}), 400
    return _settings_response(save_settings({**patch, "ui_migrated": True}, only_missing=True))


@app.get("/api/settings/backup")
def api_backup_settings():
    data = {k: v for k, v in load_settings().items() if k in DEFAULT_SETTINGS and k not in (SECRETS | INTERNAL)}
    response = jsonify({"version": 1, "settings": data})
    response.headers["Content-Disposition"] = 'attachment; filename="extractor-settings.json"'
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/api/settings/restore")
def api_restore_settings():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("version") != 1 or not isinstance(body.get("settings"), dict):
        return jsonify({"error": "設定バックアップの形式が違います"}), 400
    try:
        patch = validate_preferences({k: v for k, v in body["settings"].items() if k not in (SECRETS | INTERNAL)})
    except (ValueError, OverflowError) as exc:
        return jsonify({"error": str(exc)}), 400
    return _settings_response(save_settings(patch))


@app.post("/api/settings/reset")
def api_reset_settings():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("confirm") is not True:
        return jsonify({"error": "初期化を確認してください"}), 400
    return _settings_response(save_settings({**DEFAULT_SETTINGS, "ui_migrated": True}))


@app.get("/sources")
def sources():
    """旧URL。データソース一覧は /sources-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、このURLを開くと別の画面が出ていた。
    """
    return redirect("/sources-dl", code=308)


@app.get("/catalog")
def catalog_page():
    """旧URL。日付指定ダウンロードは /catalog-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、このURLを開くと別の画面が出ていた。
    """
    return redirect("/catalog-dl", code=308)


@app.post("/api/alert/test")
def api_alert_test():
    """設定した Webhook にテスト通知を送る（アラート設定の疎通確認用）。"""
    from core import alerts
    cfg = load_settings()
    url = (cfg.get("alert_webhook") or "").strip()
    if not url.lower().startswith("http"):
        return jsonify({"error": "Webhook URL が設定されていません"}), 400
    try:
        alerts.post_webhook(url, "【抽出ロイド君1号】テスト通知です（アラート設定の疎通確認）")
    except Exception as e:
        return jsonify({"error": f"送信に失敗しました: {e}"}), 400
    return jsonify({"ok": True})


@app.get("/api/catalog/categories")
def api_catalog_categories():
    """配布ファイルの分類（なんのデータか）一覧。チェックリスト用。"""
    from core import catalog as cat
    return jsonify({"categories": cat.list_categories()})


@app.get("/api/catalog/search")
def api_catalog_search():
    """条件に合う実在ファイルを調べる（通信なし＝ダウンロード前の下見）。
    件数・分類別内訳・先頭プレビューを返す。construct=1 で目録に無い日付の試行数も返す。"""
    from core import catalog as cat
    a = request.args
    dfrom = (a.get("from") or "").strip() or None
    dto = (a.get("to") or "").strip() or None
    q = a.get("q", "").strip()
    cats = [c for c in a.get("cats", "").split(",") if c] or None
    hits = cat.search_catalog(dfrom, dto, q, cats)
    by = {}
    for h in hits:
        by[h["category"]] = by.get(h["category"], 0) + 1
    res = {"total": len(hits),
           "by_category": sorted(by.items(), key=lambda x: -x[1]),
           "preview": hits[:200]}
    if a.get("construct") in ("1", "true", "True") and dfrom and dto:
        seen = {h["url"] for h in hits}
        tryp = [p for p in cat.construct_plan(dfrom, dto, cats) if p["url"] not in seen]
        res["construct_count"] = len(tryp)
        res["construct_preview"] = tryp[:100]
    return jsonify(res)


@app.post("/api/fetch-url")
def api_fetch_url():
    """任意URLを1回だけサーバー側でGETし、表として解析してプレビュー＋CSV保存する。
    理念1：1クリック＝1リクエスト。DBには入れない（素の取得・確認用）。保存先は output/。"""
    import json as _json
    import time as _time

    from core.bulk import _decode_csv, _df_from_csv_text, fetch_public_url
    from core.settings import OUT_DIR

    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return jsonify({"error": "http(s) で始まるURLを入力してください"}), 400
    try:
        raw = fetch_public_url(url, timeout=30)   # P1-05：SSRF検証＋リダイレクト検証＋サイズ上限
    except ValueError as e:                       # 内部/プライベート宛など、検証で弾いた場合
        return jsonify({"error": f"このURLは取得できません（{e}）"}), 400
    except Exception as e:
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        safe_url = parsed._replace(netloc=parsed.netloc.rsplit("@", 1)[-1],
                                   query="", fragment="").geturl()
        store.record_fetch_error(None, safe_url, "任意URL", str(e).replace(url, safe_url), "url")
        return jsonify({"error": f"取得できません: {e}"}), 400

    text = _decode_csv(raw)
    low = text.lower()
    tj = text.strip()
    if tj.startswith("---"):                      # JPX指数などの --- フェンスを剥がす
        tj = tj.strip("-").strip()
    df, kind = None, ""
    try:
        if tj[:1] in ("{", "["):                  # 配列/オブジェクトはそのまま渡す
            df = pd.json_normalize(_json.loads(tj))
            kind = "JSON"
        elif "<table" in low or "<tbody" in low or tj[:1] == "<":
            html_in = text
            if "<tbody" in low and "<table" not in low:
                html_in = "<table>" + text + "</table>"   # tbody断片はtableで包む
            tables = pd.read_html(io.StringIO(html_in))
            df = max(tables, key=len) if tables else None
            kind = "HTML表"
        else:
            df = _df_from_csv_text(text)
            kind = "CSV/テキスト"
    except Exception as e:
        return jsonify({"error": f"表として解析できません（{kind or '形式不明'}）: {e}"}), 400

    if df is None or getattr(df, "empty", True):
        return jsonify({"error": "表が見つかりません（このURLはデータ表ではない可能性）"}), 400

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = ["_".join(str(c) for c in col if "Unnamed" not in str(c)).strip("_")
                      for col in df.columns]
    df = df.astype(str)
    os.makedirs(os.path.join(os.path.dirname(__file__), "output"), exist_ok=True)
    name = f"fetch_{_time.strftime('%Y%m%d_%H%M%S')}.csv"
    df.to_csv(os.path.join(OUT_DIR, name), index=False, encoding="utf-8-sig")
    return jsonify({"ok": True, "kind": kind, "name": name, "total": len(df),
                    "columns": [str(c) for c in df.columns][:40],
                    "preview": df.head(100).astype(str).values.tolist()})


# ── 追加RSSの取得 ────────────────────────────────────────────────────────
_FEED_CACHE = {}          # url -> (取得した時刻, 記事のリスト)
_FEED_TTL = 300           # 5分は取り直さない（相手サイトに負担をかけない）


@app.get("/api/feeds/found")
def api_feeds_found():
    """モード「RSSを探す」が見つけたRSSの一覧（最後の結果のファイルから読む）。

    探索は通信を伴うのでここでは行わない。抽出画面で「RSSを探す」を動かすと、
    出力ファイルに結果が入る。ここはそれを読んで画面に出すだけ。
    """
    import glob

    from core import feedfinder
    from core.settings import OUT_DIR

    files = sorted(glob.glob(os.path.join(OUT_DIR, "*_feedfind_*.xlsx")),
                   key=os.path.getmtime, reverse=True)
    if not files:
        return jsonify({"items": [], "ran": False})
    try:
        frames = pd.read_excel(files[0], sheet_name=None, dtype=str)
    except Exception as exc:
        return jsonify({"error": f"結果ファイルを読めません（{type(exc).__name__}）"}), 400
    rows = []
    for name, df in frames.items():
        if "RSSのURL" in df.columns:
            rows.extend(df.fillna("").to_dict("records"))
    have = {f.get("url") for f in (load_settings().get("custom_feeds") or [])}
    items = []
    for f in feedfinder.found_feeds(rows):
        items.append({**f, "osusume": "", "added": f["url"] in have})
    response = jsonify({"items": items, "ran": True,
                        "file": os.path.basename(files[0]),
                        "at": time.strftime("%Y-%m-%d %H:%M",
                                            time.localtime(os.path.getmtime(files[0]))),
                        "checked": len(rows)})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/feeds/recommended")
def api_feeds_recommended():
    """おすすめRSSの一覧。すでに足しているものには added を付けて返す。

    ここで返すのは各機関のRSS案内ページに載っている公式のURLだけ。
    追加するかどうかは利用者が決める（既定では1本も足さない）。
    """
    from core import watch

    current = [f.get("url") for f in (load_settings().get("custom_feeds") or [])]
    response = jsonify({"items": watch.recommended_feeds(current)})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/feeds/fetch")
def api_feeds_fetch():
    """設定に登録したRSSを1本読む。`?url=`（設定済みのものに限る）と `?limit=`。
    5分間はキャッシュを返すので、画面を開き直しても取りに行かない。"""
    import time as _t
    from core import watch

    url = (request.args.get("url") or "").strip()
    if not url:
        return jsonify({"error": "URLがありません"}), 400
    # 設定に入っているURLだけ許す（任意のURLを踏ませないため）
    allowed = {f.get("url") for f in (load_settings().get("custom_feeds") or [])}
    allowed |= set(getattr(watch, "NEWS_FEEDS", []) or [])
    if url not in allowed:
        return jsonify({"error": "設定に登録されていないURLです"}), 403
    try:
        limit = max(1, min(int(request.args.get("limit", 10) or 10), 50))
    except ValueError:
        limit = 10

    hit = _FEED_CACHE.get(url)
    if hit and _t.time() - hit[0] < _FEED_TTL:
        return jsonify({"items": hit[1][:limit], "cached": True})
    try:
        items = watch.latest_items([url], limit=50)
    except Exception as e:
        return jsonify({"error": f"取得できません（{type(e).__name__}）"}), 400
    _FEED_CACHE[url] = (_t.time(), items)
    return jsonify({"items": items[:limit], "cached": False})


@app.post("/api/feeds/test")
def api_feeds_test():
    """設定画面の「試す」ボタン用。未保存のURLでも1回だけ読んで中身を見せる。"""
    from core import watch
    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    if not re.match(r"https?://", url):
        return jsonify({"error": "http:// か https:// で始まるURLを入れてください"}), 400
    try:
        items = watch.latest_items([url], limit=5)
    except Exception as e:
        return jsonify({"error": f"取得できません（{type(e).__name__}）"}), 400
    if not items:
        return jsonify({"error": "RSSとして読めませんでした"}), 400
    return jsonify({"items": items})


# ── DBのバックアップと復元（理念3：取ったデータは絶対に失わない） ───────────
@app.get("/api/db/backups")
def api_db_backups():
    """取ってあるバックアップの一覧（新しい順）。"""
    return jsonify({"backups": store.list_backups(), "dir": store.backup_dir()})


@app.post("/api/db/backup")
def api_db_backup():
    """いますぐ控えを取る。SQLiteのバックアップAPIで整合性を保ち、検査もする。"""
    try:
        path, check = store.backup_db(store.backup_dir())
    except Exception as e:
        return jsonify({"error": f"控えを取れませんでした（{type(e).__name__}: {e}）"}), 400
    if check != "ok":
        return jsonify({"error": f"整合性の検査に通りませんでした（{check}）"}), 500
    store.prune_backups(10)
    return jsonify({"ok": True, "name": os.path.basename(path), "check": check,
                    "backups": store.list_backups()})


@app.post("/api/db/restore")
def api_db_restore():
    """バックアップからDBを戻す。戻す前に「今のDB」も自動で控える。"""
    body = request.get_json(silent=True) or {}
    if body.get("confirm") is not True:
        return jsonify({"error": "復元の確認がありません"}), 400
    if jobmod.running_anywhere():
        return jsonify({"error": "取得ジョブの終了後に戻してください"}), 409
    try:
        store.restore_db(str(body.get("name", "")))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"戻せませんでした（{type(e).__name__}: {e}）"}), 500
    return jsonify({"ok": True, "backups": store.list_backups()})


# ── バックテスト ──────────────────────────────────────────────────────────
@app.get("/backtest")
def backtest_page():
    """スクリーナーの条件を過去に当てはめて検証する。通信しない。"""
    from core import backtest
    return render_template("backtest.html", page="backtest",
                           fields=backtest.usable_fields())


@app.post("/api/backtest/run")
def api_backtest_run():
    """条件を過去に当てはめて勝率・平均損益・最大ドローダウンを出す。
    body: {conditions:[…], hold, start, end, max_codes}"""
    from core import backtest
    body = request.get_json(silent=True) or {}
    try:
        res = backtest.run(
            body.get("conditions") or [],
            hold=body.get("hold", 5),
            start=(body.get("start") or None),
            end=(body.get("end") or None),
            max_codes=max(1, min(int(body.get("max_codes", 300) or 300), 1000)))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"検証できません（{type(e).__name__}: {e}）"}), 400
    return jsonify(res)


# ── 値の変化で知らせる ────────────────────────────────────────────────────
@app.get("/api/change-alerts/rules")
def api_change_alert_rules():
    """使える条件の一覧（設定画面のプルダウン用）。"""
    from core import change_alerts
    return jsonify({"rules": change_alerts.rules_for_ui(),
                    "saved": load_settings().get("change_alert_rules") or []})


@app.post("/api/change-alerts/check")
def api_change_alert_check():
    """いま該当する銘柄を調べる。`send=true` を付けると通知も送る。"""
    from core import change_alerts
    body = request.get_json(silent=True) or {}
    rules = body.get("rules")
    if rules is None:
        rules = load_settings().get("change_alert_rules") or []
    if not rules:
        return jsonify({"error": "条件が1つも設定されていません"}), 400
    try:
        results = change_alerts.evaluate(rules)
    except Exception as e:
        return jsonify({"error": f"判定できません（{type(e).__name__}: {e}）"}), 400
    sent = False
    if body.get("send"):
        out = change_alerts.run()
        sent = out.get("sent", False)
    return jsonify({"results": results, "sent": sent,
                    "total": sum(r["n"] for r in results)})


# ── データの健康診断 ──────────────────────────────────────────────────────
@app.get("/health")
def health_page():
    """どのデータが抜けているか・止まっているかを見る。通信しない。"""
    return render_template("health.html", page="health")


@app.get("/api/health/overview")
def api_health_overview():
    """全体の健康状態。`?stale_days=` で「止まっている」の判定日数を変えられる。"""
    from core import health
    try:
        days = max(0, min(int(request.args.get("stale_days", 3) or 3), 365))
    except ValueError:
        days = 3
    return jsonify(health.overview(days))


@app.get("/api/health/gaps")
def api_health_gaps():
    """銘柄ごとの抜けの多い順。`?table=prices|margins`。"""
    from core import health
    table = request.args.get("table", "prices")
    if table not in ("prices", "margins"):
        return jsonify({"error": "table は prices か margins です"}), 400
    try:
        limit = max(1, min(int(request.args.get("limit", 200) or 200), 2000))
    except ValueError:
        limit = 200
    return jsonify(health.gaps(table, limit))


@app.post("/api/health/refill")
def api_health_refill():
    """止まっている銘柄を Yahoo日足(ychart) で取り直す。実際の取得はジョブで走る。"""
    from core import health
    body = request.get_json(silent=True) or {}
    try:
        days = max(0, min(int(body.get("stale_days", 3) or 3), 365))
    except (TypeError, ValueError):
        days = 3
    codes = health.stale_codes(days, bool(body.get("include_missing")),
                               limit=max(1, min(int(body.get("limit", 200) or 200), 1000)))
    if not codes:
        return jsonify({"error": "取り直す銘柄はありません"}), 400
    if jobmod.running_anywhere():
        return jsonify({"error": "ほかの取得が動いています。終わってからにしてください"}), 409
    return _start_job({"mode": "ychart", "tickers": codes})


# ── ウォッチリスト（自分で選んだ銘柄をまとめて見る） ───────────────────────
@app.get("/watchlist")
def watchlist_page():
    """登録した銘柄の株価・信用残・指標を1画面に並べる。通信しない。"""
    return render_template("watchlist.html", page="watchlist")


@app.get("/api/watchlist")
def api_watchlist():
    """登録銘柄と、その最新の数値をまとめて返す。"""
    from core import screener
    entries = store.watchlist()
    codes = [e["code"] for e in entries]
    rows = screener.build_rows(codes) if codes else {}
    out = []
    for e in entries:
        data = dict(rows.get(e["code"], {}))
        data.update({"code": e["code"], "note": e.get("note") or "",
                     "added_at": e.get("added_at")})
        data.setdefault("name", e.get("name"))
        data.setdefault("market", e.get("market"))
        data.setdefault("sector33", e.get("sector33"))
        out.append(data)
    return jsonify({"rows": out, "count": len(out)})


@app.post("/api/watchlist")
def api_watchlist_add():
    """銘柄を足す。`codes` でまとめて足せる（カンマ区切りも可）。"""
    body = request.get_json(silent=True) or {}
    raw = body.get("codes", body.get("code", ""))
    codes = normalize_list(raw) if not isinstance(raw, list) else normalize_list(",".join(map(str, raw)))
    # normalize_list は Yahoo 形式の .T を付けるが、銘柄マスターは素のコードなので外す
    codes = list(dict.fromkeys(c.removesuffix(".T") for c in codes))
    if not codes:
        return jsonify({"error": "証券コードを入れてください"}), 400
    if len(store.watchlist()) + len(codes) > 200:
        return jsonify({"error": "ウォッチリストは200銘柄までです"}), 400
    for code in codes:
        store.watchlist_add(code, body.get("note", ""))
    return jsonify({"ok": True, "added": codes})


@app.delete("/api/watchlist/<code>")
def api_watchlist_remove(code):
    # 登録時に .T を外しているので、消すときも同じ形に揃える
    if not store.watchlist_remove(str(code).removesuffix(".T")):
        return jsonify({"error": "登録されていません"}), 404
    return jsonify({"ok": True})


# ── TradingView の取得内容を選ぶ ─────────────────────────────────────────
@app.get("/tradingview")
def tradingview_page():
    """TradingView の10ジャンルから、取る項目を選んで抽出する。"""
    from core import tvall
    return render_template("tradingview.html", page="tradingview",
                           data={**tvall.for_ui(), "selected": tvall.clean(load_settings().get("tvall_select") or {})})


@app.post("/api/tradingview")
def api_tradingview_save():
    """選んだ内容を保存する（設定 tvall_select）。"""
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("selected"), dict):
        return jsonify({"error": "選んだ内容は {\"selected\": {...}} で指定してください"}), 400
    try:
        patch = validate_preferences({"tvall_select": body["selected"]})
    except (TypeError, ValueError, OverflowError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"selected": save_settings(patch).get("tvall_select") or {}})


# ── 銘柄スクリーナー ──────────────────────────────────────────────────────
@app.get("/screener")
def screener_page():
    """自前DBに数値条件をかけて銘柄を絞る。通信しない。"""
    from core import screener
    return render_template("screener.html", page="screener",
                           fields=screener.fields_for_ui(),
                           presets=list(screener.PRESETS))


@app.get("/api/screener/fields")
def api_screener_fields():
    """条件に使える項目と演算子の一覧。"""
    from core import screener
    return jsonify({**screener.fields_for_ui(),
                    "presets": {k: v for k, v in screener.PRESETS.items()}})


@app.post("/api/screener/run")
def api_screener_run():
    """条件をすべて満たす銘柄を返す（AND）。
    body: {conditions:[{field,op,value}…], limit, sort_by, desc}"""
    from core import screener
    body = request.get_json(silent=True) or {}
    try:
        limit = max(1, min(int(body.get("limit", 300) or 300), 2000))
    except (TypeError, ValueError):
        limit = 300
    try:
        res = screener.screen(body.get("conditions") or [], limit=limit,
                              sort_by=body.get("sort_by") or None,
                              desc=body.get("desc", True) is not False)
    except Exception as e:
        return jsonify({"error": f"絞り込めません（{type(e).__name__}: {e}）"}), 400
    if res["errors"]:
        return jsonify({"error": "／".join(res["errors"])}), 400
    return jsonify(res)


# ── スクレイピングテスト ──────────────────────────────────────────────────
@app.get("/scrape-test")
def scrape_test_page():
    """自作コードを書く前の下調べ用。URLを叩いてセレクタと表の当たりを見る。"""
    return render_template("scrape_test.html")


@app.post("/api/scrape/test")
def api_scrape_test():
    """自作コードでテストスクレイプ。URL＋CSSセレクタ＋属性でテーブルやテキストを抜き出す。
    通信は1回のみ。結果はプレビュー＋rawHTMLで返す。"""
    from core.bulk import fetch_public_url

    body = request.get_json(silent=True) or {}
    url = (body.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return jsonify({"error": "http(s) で始まるURLを入力してください"}), 400

    selector = (body.get("selector") or "").strip()
    attribute = (body.get("attribute") or "").strip()
    max_items = min(int(body.get("max_items", 100) or 100), 500)

    try:
        raw = fetch_public_url(url, {})
    except Exception as e:
        return jsonify({"error": f"取得失敗: {type(e).__name__}: {e}"}), 400

    if isinstance(raw, bytes):
        try:
            html_text = raw.decode("utf-8", "replace")
        except Exception:
            html_text = raw.decode("shift_jis", "replace")
    else:
        html_text = str(raw)

    result = {"url": url, "byte_len": len(raw) if isinstance(raw, bytes) else len(html_text),
              "raw_preview": html_text[:5000]}

    if selector:
        try:
            from html.parser import HTMLParser

            # 簡易CSSセレクタ抽出（タグ名, .class, #id に対応）
            import re as _re
            matches = []
            # BeautifulSoup があれば使う
            try:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(html_text, "html.parser")
                elements = soup.select(selector)[:max_items]
                for el in elements:
                    if attribute:
                        matches.append(el.get(attribute, ""))
                    else:
                        matches.append(el.get_text(strip=True))
            except ImportError:
                # bs4がない場合はシンプルな正規表現フォールバック
                tag = _re.sub(r'[.#\[\]].*', '', selector) or 'div'
                for m in _re.finditer(rf'<{tag}[^>]*>(.*?)</{tag}>', html_text, _re.S | _re.I):
                    matches.append(_re.sub(r'<[^>]+>', '', m.group(1)).strip())
                    if len(matches) >= max_items:
                        break
            result["matches"] = matches
            result["match_count"] = len(matches)
        except Exception as e:
            result["selector_error"] = str(e)

    # テーブル自動検出
    try:
        dfs = pd.read_html(io.StringIO(html_text))
        tables = []
        for idx, df in enumerate(dfs[:10]):
            tables.append({
                "index": idx,
                "shape": list(df.shape),
                "columns": [str(c) for c in df.columns][:30],
                "preview": df.head(20).astype(str).values.tolist()
            })
        result["tables"] = tables
        result["table_count"] = len(dfs)
    except Exception:
        result["tables"] = []
        result["table_count"] = 0

    return jsonify(result)


@app.get("/convert")
def convert_page():
    """旧URL。PDF解析変換は /convert-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、このURLを開くと別の画面が出ていた。
    """
    return redirect("/convert-dl", code=308)


@app.post("/api/convert-pdf")
def api_convert_pdf():
    """アップロードされたPDFを自動解析して表にし、xlsxを作って返す。
    中身を見て取り出し方を自動で組み立てる（罫線表／座標復元／JPX相場表／本文）。"""
    import time as _time

    from core.pdfconvert import convert_pdf_bytes, write_sheets_xlsx
    from core.settings import OUT_DIR

    f = request.files.get("file")
    if not f:
        return jsonify({"error": "ファイルがありません"}), 400
    data = f.read()
    if not data:
        return jsonify({"error": "ファイルが空です"}), 400
    if not (f.filename or "").lower().endswith(".pdf") and data[:4] != b"%PDF":
        return jsonify({"error": "PDFファイルを入れてください"}), 400
    try:
        sheets, log = convert_pdf_bytes(data, f.filename or "")
    except Exception as e:
        return jsonify({"error": f"変換できません: {e}"}), 400
    if not sheets:
        return jsonify({"error": "表もテキストも取り出せませんでした（画像のみのPDFの可能性）",
                        "log": log}), 400

    os.makedirs(OUT_DIR, exist_ok=True)
    stem = re.sub(r"[^\w.-]", "_", os.path.splitext(f.filename or "pdf")[0])[:40]
    name = f"pdf_{stem}_{_time.strftime('%Y%m%d_%H%M%S')}.xlsx"
    write_sheets_xlsx(sheets, os.path.join(OUT_DIR, name))

    first = next(iter(sheets.values()))
    return jsonify({"ok": True, "name": name, "log": log,
                    "sheets": [{"name": k, "rows": len(v), "cols": len(v.columns)}
                               for k, v in sheets.items()],
                    "columns": [str(c) for c in first.columns][:40],
                    "preview": first.head(100).astype(str).values.tolist()})


@app.get("/api/out/<path:name>")
def api_out(name):
    """output/ に保存した取得CSVをダウンロードする。"""
    from core.settings import OUT_DIR
    safe = os.path.basename(name)
    path = os.path.join(OUT_DIR, safe)
    if not os.path.exists(path):
        return jsonify({"error": "ファイルがありません"}), 404
    return send_file(path, as_attachment=True, download_name=safe)


@app.post("/api/out-zip")
def api_out_zip():
    """output/ にある複数ファイルを1つのZIPにまとめてダウンロードする（PDF一括変換の受け皿）。"""
    import time as _time
    import zipfile

    from core.settings import OUT_DIR
    body = request.get_json(silent=True) or {}
    names = [os.path.basename(n) for n in (body.get("names") or []) if n]
    paths = [(n, os.path.join(OUT_DIR, n)) for n in names]
    paths = [(n, p) for n, p in paths if os.path.exists(p)]
    if not paths:
        return jsonify({"error": "まとめる対象のファイルがありません"}), 400
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, p in paths:
            z.write(p, arcname=n)
    buf.seek(0)
    zname = f"pdf_excel_{_time.strftime('%Y%m%d_%H%M%S')}.zip"
    return send_file(buf, as_attachment=True, download_name=zname,
                     mimetype="application/zip")


def _read_tabular(data, name):
    """アップロード/出力ファイルのバイト列を DataFrame にする（xlsx/csv/parquet）。

    コード列は必ず文字列に直す。`1301` が int64、`634A` 混在列が object になると
    同じ銘柄が別物になり、結合が静かに0件になるため（監査B-6）。
    """
    from core import normalize
    low = (name or "").lower()
    df = None
    if low.endswith((".xlsx", ".xlsm", ".xls")):
        from core.utils import read_excel_frames
        df = read_excel_frames(data, sheet_name=0, header=0)
    elif low.endswith(".parquet"):
        df = pd.read_parquet(io.BytesIO(data))
    else:
        for enc in ("utf-8-sig", "cp932", "utf-8"):
            try:
                df = pd.read_csv(io.StringIO(data.decode(enc)))
                break
            except (UnicodeDecodeError, ValueError):
                continue
    if df is None:
        raise ValueError("表として読み込めません")
    fixed, _ = normalize.fix_code_columns(df, add_canonical=False)
    return fixed


def _combine_label(fname):
    """結合時のタブ名の素を作る。接頭辞（抽出roid君1号_ / 旧quantsniper_）と末尾の _YYYYMMDD_HHMMSS を落として読みやすく。"""
    from core.settings import OUTPUT_PREFIX
    base = os.path.splitext(os.path.basename(fname or ""))[0]
    for pre in (OUTPUT_PREFIX + "_", "quantsniper_"):
        if base.startswith(pre):
            base = base[len(pre):]
            break
    parts = base.split("_")
    if len(parts) >= 3 and parts[-1].isdigit() and parts[-2].isdigit():
        base = "_".join(parts[:-2])                       # 日付・時刻のサフィックスを除去
    return base or "sheet"


def _read_all_sheets(data, name):
    """ファイルの全シートを {シート名: DataFrame} で返す（xlsxは全タブ、csv/parquetは1つ）。"""
    low = (name or "").lower()
    if low.endswith((".xlsx", ".xlsm", ".xls")):
        from core.utils import read_excel_frames
        d = read_excel_frames(data, sheet_name=None, header=0, dtype=str)
        return {k: v for k, v in d.items()}
    return {"データ": _read_tabular(data, name)}


def _load_df(body_or_form, files):
    """{name:出力ファイル名} か アップロードファイルから DataFrame を得る。"""
    f = files.get("file") if files else None
    if f and f.filename:
        return _read_tabular(f.read(), f.filename), f.filename
    name = (body_or_form or {}).get("name")
    if name:
        from core.settings import OUT_DIR
        safe = os.path.basename(name)
        path = os.path.join(OUT_DIR, safe)
        if not os.path.exists(path):
            raise FileNotFoundError("出力ファイルが見つかりません")
        with open(path, "rb") as fh:
            return _read_tabular(fh.read(), safe), safe
    raise ValueError("ファイルまたは出力名を指定してください")


@app.get("/api/outputs")
def api_outputs():
    """output/ にある表ファイル（xlsx/csv/parquet）を新しい順に一覧（viz/ml のファイル選択用）。"""
    from core.settings import OUT_DIR
    items = []
    for n in os.listdir(OUT_DIR) if os.path.isdir(OUT_DIR) else []:
        p = os.path.join(OUT_DIR, n)
        if os.path.isfile(p) and n.lower().endswith((".xlsx", ".csv", ".parquet")):
            items.append({"name": n, "size": os.path.getsize(p),
                          "mtime": os.path.getmtime(p)})
    items.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify({"files": items[:100]})


# ── 自動グラフ（ダッシュボード） ─────────────────────────────────────────
@app.get("/viz")
def viz_page():
    """旧URL。自動グラフは /viz-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、このURLを開くと別の画面が出ていた。
    """
    return redirect("/viz-dl", code=308)


@app.post("/api/viz")
def api_viz():
    """表ファイルからルールベースで自動ダッシュボード(HTML)を生成する。"""
    import time as _time

    from core.autoviz import build_dashboard
    from core.settings import OUT_DIR
    try:
        df, src = _load_df(request.form, request.files)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    if df is None or df.empty:
        return jsonify({"error": "データが空です"}), 400
    html = build_dashboard(df, title=f"自動ダッシュボード — {src}")
    name = f"dashboard_{_time.strftime('%Y%m%d_%H%M%S')}.html"
    with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as f:
        f.write(html)
    return jsonify({"ok": True, "name": name, "html": html,
                    "rows": int(len(df)), "cols": int(len(df.columns))})


# ── 3色アソシエーション ─────────────────────────────────────────────────
@app.get("/assoc")
def assoc_page():
    """旧URL。3色連想は /assoc-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、このURLを開くと別の画面が出ていた。
    """
    return redirect("/assoc-dl", code=308)


@app.get("/api/assoc/dims")
def api_assoc_dims():
    from core import assoc
    return jsonify(assoc.dims())


@app.post("/api/assoc/eval")
def api_assoc_eval():
    from core import assoc
    body = request.get_json(silent=True) or {}
    return jsonify(assoc.evaluate(body.get("selections") or {}))


# ── ホワイトボックスAutoML ──────────────────────────────────────────────
@app.get("/ml")
def ml_page():
    """旧URL。AutoMLは /ml-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、このURLを開くと別の画面が出ていた。
    """
    return redirect("/ml-dl", code=308)


def _data_profile(df, target=None):
    """データの揃い具合（完成度メーター用）。欠損率・行数・列ごとの不足を返す。
    completeness=非欠損セルの割合(0〜1)、missing=欠損率の高い列順。"""
    try:
        rows = int(len(df))
        cols = [c for c in df.columns if target is None or str(c) != str(target)]
        if not cols or rows == 0:
            return {"rows": rows, "cols": len(cols), "completeness": 0.0,
                    "rows_enough": rows >= 50, "missing": []}
        total = rows * len(cols)
        filled = 0
        miss = []
        for c in cols:
            nn = int(df[c].notna().sum())
            filled += nn
            null_rate = 1.0 - (nn / rows if rows else 0.0)
            if null_rate > 0.0001:
                miss.append({"col": str(c),
                             "null_rate": round(null_rate, 4),
                             "filled": round(nn / rows if rows else 0.0, 4)})
        miss.sort(key=lambda x: x["null_rate"], reverse=True)
        completeness = round(filled / total, 4) if total else 0.0
        return {"rows": rows, "cols": len(cols), "completeness": completeness,
                "rows_enough": rows >= 50, "missing": miss[:30]}
    except Exception:
        return {"rows": 0, "cols": 0, "completeness": 0.0, "rows_enough": False, "missing": []}


def _rationale_report(res, name, profile):
    """AutoMLが実際に使った設定から「予測の根拠レポート」を自動生成する。
    嘘を書かないため、run()の戻り値（使った列・モデル・指標）だけを根拠にする。外部AIは使わない。"""
    import time as _t
    task = res.get("task")
    target = res.get("target")
    feats = res.get("features") or {}
    num = feats.get("numeric") or []
    cat = feats.get("categorical") or []
    scoring = res.get("scoring", "")
    score_jp = {
        "roc_auc": "ROC-AUC（2値分類の当たり具合。1に近いほど良い）",
        "f1_weighted": "F1スコア（多クラス分類の当たり具合。1に近いほど良い）",
        "neg_root_mean_squared_error": "RMSE（予測の誤差。小さいほど良い。内部は負の符号で扱う）",
    }.get(scoring, scoring)
    task_jp = "分類（どの区分になるかを当てる）" if task == "classification" else "回帰（数値そのものを当てる）"
    imps = res.get("importances") or []
    mt = res.get("metrics") or {}
    lb = res.get("leaderboard") or []
    bp = res.get("best_params") or {}
    p = profile or {}
    L = []
    L.append("# 予測の根拠レポート（自動生成）")
    L.append("")
    L.append(f"- 生成日時: {_t.strftime('%Y-%m-%d %H:%M:%S')}")
    L.append("- 抽出ロイド君のAutoMLが実際に使った設定から自動生成。外部AI（ChatGPT等）は使用していません。")
    L.append("")
    L.append("## 1. 使ったデータ（シート／ファイル）")
    L.append(f"- ファイル: {name}")
    L.append(f"- 学習に使った行数: {res.get('n_rows', 0)} 行")
    if p:
        L.append(f"- データの揃い具合: {round((p.get('completeness') or 0) * 100)}%")
    L.append(f"- 予測した答え（目的変数）: {target}")
    L.append(f"- 手がかりに使った列（説明変数）: {len(num) + len(cat)} 列")
    if num:
        L.append(f"  - 数値列: {', '.join(num)}")
    if cat:
        L.append(f"  - カテゴリ列: {', '.join(cat)}")
    L.append("")
    L.append("## 2. 使った手法・関数")
    L.append(f"- タスク種別: {task_jp}")
    L.append("- 前処理（scikit-learn Pipeline）:")
    if num:
        L.append("  - 数値列 → 欠損を中央値で補完(SimpleImputer median) → 標準化(StandardScaler)")
    if cat:
        L.append("  - カテゴリ列 → 欠損を最頻値で補完(SimpleImputer most_frequent) → One-Hot化(OneHotEncoder)")
    L.append(f"- 学習データ分割: {res.get('split_method') or 'train_test_split（学習75% / 検証25%）'}")
    L.append(f"- モデル探索: GridSearchCV（3分割交差検証、評価指標＝{score_jp}）")
    L.append(f"- 採用モデル: {res.get('best_model')}")
    if bp:
        L.append(f"  - 最適パラメータ: {', '.join(f'{k}={v}' for k, v in bp.items())}")
    if lb:
        L.append("- 比較したモデル（交差検証スコア）:")
        for l in lb:
            s = l.get("cv_score")
            L.append(f"  - {l.get('model')}: {s if s is not None else '失敗（' + str(l.get('error', '')) + '）'}")
    L.append("")
    L.append("## 3. この予測を出した理由")
    L.append(f"- 交差検証スコア（{score_jp}）: {res.get('cv_score')}")
    if mt:
        L.append(f"- 検証データでの精度: {', '.join(f'{k}={v}' for k, v in mt.items())}")
    if imps:
        L.append("- 予測に効いた指標トップ（重要度の高い順）:")
        for i, it in enumerate(imps[:10], 1):
            L.append(f"  {i}. {it.get('feature')} … {round((it.get('ratio') or 0) * 100, 1)}%")
        L.append("  ※ 上位の指標ほど予測の決め手になっています。")
    miss = p.get("missing") or []
    if miss:
        L.append("- 不足していたデータ（欠損が多く、埋めると精度が上がりやすい列）:")
        for m in miss[:5]:
            L.append(f"  - {m.get('col')} … 欠損 {round((m.get('null_rate') or 0) * 100, 1)}%")
    L.append("")
    L.append("## 4. 注意")
    L.append("- これは過去データからの統計的な参考値であり、将来の値や株価を保証するものではありません。")
    L.append("- 投資判断は自己責任でお願いします。")
    return "\n".join(L)


@app.get("/api/columns")
def api_columns():
    """出力ファイルの列名一覧（目的変数の選択用）。"""
    from core.settings import OUT_DIR
    name = os.path.basename(request.args.get("name", ""))
    path = os.path.join(OUT_DIR, name)
    if not name or not os.path.exists(path):
        return jsonify({"error": "ファイルがありません"}), 404
    try:
        with open(path, "rb") as fh:
            df = _read_tabular(fh.read(), name)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"columns": [str(c) for c in df.columns], "rows": int(len(df)),
                    "profile": _data_profile(df)})


@app.post("/api/ml/run")
def api_ml_run():
    """選んだファイルと目的変数で最適モデルを探索し、指標・特徴量重要度を返す。"""
    from core import automl
    body = request.get_json(silent=True) or {}
    name = os.path.basename(body.get("name", ""))
    target = body.get("target")
    task = body.get("task", "auto")
    if not name or not target:
        return jsonify({"error": "ファイルと目的変数を指定してください"}), 400
    from core.settings import OUT_DIR
    path = os.path.join(OUT_DIR, name)
    if not os.path.exists(path):
        return jsonify({"error": "ファイルがありません"}), 404
    df = None
    try:
        with open(path, "rb") as fh:
            df = _read_tabular(fh.read(), name)
        res = automl.run(df, target, task)
    except Exception as e:
        prof = _data_profile(df, target) if df is not None else None
        return jsonify({"error": f"学習に失敗: {e}", "profile": prof}), 400
    code = 400 if res.get("error") else 200
    if isinstance(res, dict):
        res.setdefault("profile", _data_profile(df, target))
        if not res.get("error"):
            try:
                import time as _t
                text = _rationale_report(res, name, res.get("profile"))
                res["rationale"] = text
                base = (res.get("model_file") or "").rsplit(".", 1)[0] \
                    or f"automl_{res.get('task', '')}_{_t.strftime('%Y%m%d_%H%M%S')}"
                rpath = os.path.join(OUT_DIR, base + "_rationale.md")
                with open(rpath, "w", encoding="utf-8") as fh:
                    fh.write(text)
                res["rationale_file"] = os.path.basename(rpath)
            except Exception:
                pass
    return jsonify(res), code


# ── シート結合（複数ファイル→1冊・ファイルごとにタブ） ────────────────────
@app.get("/combine")
def combine_page():
    """旧URL。シート結合は /combine-dl に移したので、そちらへ送る。

    ここで統合ポータルを返していたため、URLを直打ちすると「シート結合を
    開いたのに別の画面が出る」状態だった（機能自体は /combine-dl にある）。
    """
    return redirect("/combine-dl", code=308)


@app.post("/api/combine-sheets")
def api_combine_sheets():
    """複数のスプレッドシート/ CSV を1つのxlsxにまとめる。各ファイルを別シートタブにする。
    1ファイルに複数シートがあれば「ファイル名_シート名」でタブ分けする。"""
    import time as _time

    from core.settings import OUT_DIR
    from core.utils import safe_sheet_name

    sources = []                                         # [(表示名, {シート名: df})]
    for f in request.files.getlist("files"):
        if not f or not f.filename:
            continue
        try:
            sources.append((_combine_label(f.filename), _read_all_sheets(f.read(), f.filename)))
        except Exception as e:
            return jsonify({"error": f"{f.filename}: 読み込めません（{e}）"}), 400
    for n in request.form.getlist("names"):              # output から選んだ既存ファイル
        safe = os.path.basename(n)
        path = os.path.join(OUT_DIR, safe)
        if not os.path.exists(path):
            continue
        try:
            with open(path, "rb") as fh:
                sources.append((_combine_label(safe), _read_all_sheets(fh.read(), safe)))
        except Exception as e:
            return jsonify({"error": f"{safe}: 読み込めません（{e}）"}), 400
    if not sources:
        return jsonify({"error": "ファイルを1つ以上指定してください"}), 400

    from core.exporter import _fit_excel                  # Excel行・列上限に自動で収める（超過クラッシュ防止）
    os.makedirs(OUT_DIR, exist_ok=True)
    name = f"combined_{_time.strftime('%Y%m%d_%H%M%S')}.xlsx"
    used, tabs = set(), []
    try:
        with pd.ExcelWriter(os.path.join(OUT_DIR, name), engine="openpyxl") as w:
            for stem, sheetmap in sources:
                multi = len(sheetmap) > 1
                for sname, df in sheetmap.items():
                    tab = f"{stem}_{sname}" if multi else stem  # 1ファイル=1タブ（複数シート時は分割）
                    tab = safe_sheet_name(str(tab), used)
                    if df is None or df.empty:
                        df = pd.DataFrame([{"結果": "データなし"}])
                    df = df.where(pd.notnull(df), "").astype(object)  # NaN/型崩れでの書き込み失敗を防ぐ
                    _fit_excel(df).to_excel(w, sheet_name=tab, index=False)
                    tabs.append(tab)
    except Exception as e:
        return jsonify({"error": f"結合に失敗しました（{type(e).__name__}: {e}）"}), 500
    return jsonify({"ok": True, "name": name, "tabs": tabs,
                    "files": len(sources), "sheets": len(tabs)})


# ── 予想台帳（ストップ高/安 予想の取り込み・的中率・損益） ───────────────────
@app.get("/ledger")
def ledger_page():
    """旧URL。予想台帳は /ledger-dl に移したので、そちらへ送る。"""
    return redirect("/ledger-dl", code=308)


def _req_params():
    """JSON本体でもフォーム（multipart）でも同じように値を読む。"""
    out = dict(request.get_json(silent=True) or {})
    for k, v in request.form.items():
        out.setdefault(k, v)
    return out


def _ledger_source():
    """予想台帳の入力を取り出す。アップロード（file）か output のファイル名（{name}）。
    戻り値 (content, fname, error_response)。"""
    content, fname = None, None
    up = request.files.get("file")
    if up and up.filename:
        content, fname = up.read(), up.filename
    else:
        body = _req_params()
        nm = os.path.basename(body.get("name", ""))
        if nm:
            from core.settings import OUT_DIR
            path = os.path.join(OUT_DIR, nm)
            if os.path.exists(path):
                with open(path, "rb") as fh:
                    content, fname = fh.read(), nm
    if not content:
        return None, None, (jsonify({"error": "xlsxをアップロードするか、outputから選んでください"}), 400)
    if not fname.lower().endswith((".xlsx", ".xlsm")):
        return None, None, (jsonify({"error": "xlsx形式の予想台帳を指定してください"}), 400)
    return content, fname, None


@app.post("/api/ledger/load")
def api_ledger_load():
    """予想台帳xlsxを取り込み、1銘柄＝1行のレコードと日次の的中率・損益を返す。
    アップロード（file）か、outputフォルダのファイル名（JSON {name}）で指定する。"""
    from core import ledger
    content, fname, err = _ledger_source()
    if err:
        return err
    try:
        recs, agg = ledger.parse(content, fname)
    except Exception as e:
        return jsonify({"error": f"読み込めません（{type(e).__name__}: {e}）"}), 400
    if not recs:
        return jsonify({"error": "予想レコードが見つかりません（シート名や列の並びをご確認ください）"}), 400
    return jsonify({"file": fname, "count": len(recs), "records": recs,
                    "days": agg["days"], "overall": agg["overall"],
                    "rbands": agg.get("rbands", [])})


@app.post("/api/ledger/prefill")
def api_ledger_prefill():
    """予想を立てる時点の自動補完。台帳の前日終値（空欄の行だけ）をローカルDBの日足
    （prices）から埋める。PTS・PTS騰落率・PTS区分はDBに持たないため埋められない
    （抽出ファイルがあれば /api/candidates/pick でPTSも含めて自動で埋まる）。
    予想ストップ値段は空欄のままでよい（判定時に標準の値幅制限で自動計算する）。
    空欄だけを埋めた新しいxlsxを output に保存（元ファイルは変えない）。ネット通信はしない。"""
    import time as _t

    from core import ledger, store
    from core.settings import OUT_DIR
    content, fname, err = _ledger_source()
    if err:
        return err
    try:
        recs, _ = ledger.parse(content, fname)
        codes = sorted({r["code"] for r in recs if r["code"]})
        dates = sorted({r["date"] for r in recs if r["date"][:4].isdigit()})
        idx = {}
        if codes and dates:
            rows = store.fetch_prices(codes + [c + ".T" for c in codes], None, dates[-1])
            hist = {}
            for row in rows:
                if row.get("close") is None:
                    continue
                hist.setdefault(ledger._code(row["code"]), []).append((row["date"], row["close"]))
            for c in hist:
                hist[c].sort()
            for code in codes:
                h = hist.get(code) or []
                for d in dates:
                    prev = None
                    for dd, cl in h:
                        if dd < d:
                            prev = (dd, cl)
                        else:
                            break
                    if prev:
                        idx[(code, d)] = prev

        def get_prev_close(code, date):
            return idx.get((code, date))

        summary, items, out = ledger.prefill(content, get_prev_close, write=True)
    except Exception as e:
        return jsonify({"error": f"自動入力できません（{type(e).__name__}: {e}）"}), 400
    saved = None
    if out:
        stem = os.path.splitext(os.path.basename(fname))[0]
        stem = re.sub(r"_(自動入力済|判定済)_\d{8}_\d{6}$", "", stem)
        saved = f"{stem}_自動入力済_{_t.strftime('%Y%m%d_%H%M%S')}.xlsx"
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, saved), "wb") as fh:
            fh.write(out)
    show = [i for i in items if i["status"] != "skip"]
    return jsonify({"source": fname, "file": saved, "summary": summary,
                    "items": show[:500], "items_total": len(show)})


@app.post("/api/ledger/judge")
def api_ledger_judge():
    """取引後の自動判定。ローカルDBの4本値（prices）で 的中・騰落率・結果 を判定する。
    空欄だけを埋めた新しいxlsxを output に保存（元ファイルは変えない）。記入済みの行は検算。
    大引け前（15:45より前）に取得した日足は使わない。ネット通信はしない。"""
    import time as _t

    from core import ledger, store, stqbar
    from core.settings import OUT_DIR
    content, fname, err = _ledger_source()
    if err:
        return err
    stq_info = None
    try:
        recs, _ = ledger.parse(content, fname)
        codes = sorted({r["code"] for r in recs if r["code"]})
        dates = sorted({r["date"] for r in recs if r["date"][:4].isdigit()})
        rows = store.fetch_prices(codes + [c + ".T" for c in codes], dates[0], dates[-1]) \
            if codes and dates else []
        idx = {(ledger._code(x["code"]), x["date"]): x for x in rows}

        def _db_bar(c, d):
            return idx.get((c, d))

        # JPX日報(stq)が渡されたら公式の株価元として先に使う（理念2）。
        #  stqに無い銘柄・日付だけDBの日足に回る。日付が合わない行で他日の値は使わない。
        packs, names, errs = [], [], []
        for fs in request.files.getlist("stq"):
            try:
                d, bars = stqbar.load(fs.read(), fs.filename)
            except Exception as e:
                errs.append(f"{fs.filename}: 読めません（{type(e).__name__}: {e}）")
                continue
            if not d or not bars:
                errs.append(f"{fs.filename}: 日付または4本値が読めませんでした")
                continue
            packs.append((d, bars))
            names.append(f"{fs.filename}（{d}・{len(bars)}銘柄）")
        get_bar = stqbar.make_get_bar(packs, fallback=_db_bar) if packs else _db_bar
        if packs:
            stq_info = {**stqbar.coverage(packs, recs), "files": names, "errors": errs}
        elif errs:
            return jsonify({"error": "／".join(errs)}), 400
        summary, items, out = ledger.judge(content, get_bar, write=True)
    except Exception as e:
        return jsonify({"error": f"判定できません（{type(e).__name__}: {e}）"}), 400
    saved = None
    if out:
        stem = os.path.splitext(os.path.basename(fname))[0]
        stem = re.sub(r"_判定済_\d{8}_\d{6}$", "", stem)        # 判定済みを再判定しても名前が伸びない
        saved = f"{stem}_判定済_{_t.strftime('%Y%m%d_%H%M%S')}.xlsx"
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(os.path.join(OUT_DIR, saved), "wb") as fh:
            fh.write(out)
    # 画面用：記入した・食い違い・要確認・「空欄なのに判定できない」行だけ返す（全件はファイル側）
    def _blank(j):
        ex = j["existing"]
        return not (ex["hit"] or ex["change"] is not None or ex["result"])
    show = [j for j in items if j["filled"] or j["diff"] or j["status"] == "check"
            or (j["status"] != "ok" and _blank(j))]
    return jsonify({"source": fname, "file": saved, "summary": summary,
                    "items": show[:500], "items_total": len(show), "db_rows": len(rows),
                    "stq": stq_info})


@app.post("/api/candidates/pick")
def api_candidates_pick():
    """抽出ファイルから翌営業日のストップ高／ストップ安の候補を出す（pick_up / pick_down）。
    v3ルールの①②④だけを機械判定する。③「材料」・配分・手動追加は人の判断なので出さない。
    台帳に貼れる並びのxlsxを output に保存する。ネット通信はしない。"""
    import time as _t

    from core import candidates as cand
    from core.settings import OUT_DIR
    content, fname, err = _ledger_source()
    if err:
        return err
    body = _req_params()
    opts = {}
    for k in ("near", "value_min", "back_tol", "top_n"):      # フォーム経由は文字列で届く
        if k in body:
            try:
                opts[k] = float(body[k])
            except (TypeError, ValueError):
                pass
    if "skip_etf" in body:
        opts["skip_etf"] = str(body["skip_etf"]).lower() not in ("false", "0", "")
    night, nname = None, None                    # JAX夜間の銘柄リスト（基準値段・公式ストップ値段）
    nf = request.files.get("night")
    if nf and nf.filename:
        night, nname = cand.load_night(nf.read(), nf.filename), nf.filename
    else:
        nm = os.path.basename(body.get("night_name", ""))
        if nm:
            from core.settings import OUT_DIR as _OD
            npath = os.path.join(_OD, nm)
            if os.path.exists(npath):
                with open(npath, "rb") as fh:
                    night, nname = cand.load_night(fh.read(), nm), nm
    try:
        src = cand.load_sources(content, fname, night=night)
        up = cand.pick_up(src, opts)
        down = cand.pick_down(src, opts)
    except Exception as e:
        return jsonify({"error": f"候補を出せません（{type(e).__name__}: {e}）"}), 400

    target = body.get("target_date") or src["target_date"]
    for rec in up + down:                                  # 予想対象日は画面で直せる
        rec["date"] = target

    saved = None
    if up or down:
        try:
            frames = {}
            if up:
                frames["ストップ高候補"] = cand.to_frame(up)
            if down:
                frames["ストップ安候補"] = cand.to_frame(down)
            os.makedirs(OUT_DIR, exist_ok=True)
            saved = f"予想候補_{(target or '').replace('-', '')}_{_t.strftime('%H%M%S')}.xlsx"
            with pd.ExcelWriter(os.path.join(OUT_DIR, saved), engine="openpyxl") as w:
                for sheet, df in frames.items():
                    df.to_excel(w, sheet_name=sheet, index=False)
        except Exception:
            saved = None
    return jsonify({
        "source": fname, "file": saved,
        "base_date": src["base_date"], "target_date": target,
        "quote_sheet": src["quote_sheet"], "has_pts": src["has_pts"],
        "night_file": nname, "night_n": len(src.get("night") or {}),
        "night_match": src.get("night_match"), "night_ok": src.get("night_ok", True),
        "night_checked": src.get("night_checked", 0),
        "counts": {"quote": len(src["quote"]), "pts": len(src["pts"]),
                   "ban": len(src["ban"]), "nosell": len(src["nosell"]),
                   "loanable": len(src["loanable"])},
        "thresholds": {"near": float(opts.get("near", cand.NEAR_DEFAULT)),
                       "value_min": float(opts.get("value_min", cand.VALUE_MIN_DEFAULT)),
                       "back_tol": float(opts.get("back_tol", cand.BACK_TOL_DEFAULT))},
        "up": up, "down": down,
    })


_watch_state = {"last": 0.0}                 # 見張りを最後に実行した時刻（間隔の管理用）


def _watch_run(cfg, fire=None):
    """JPXの更新を1回見に行き、新しくルールに当たった更新を記録・必要なら実行する。
    戻り値 {checked_at, url, total, hits, new, fired}。同じ更新では二度実行しない。"""
    from core import watch
    feeds = [cfg["watch_url"]] if cfg.get("watch_url") else watch.WATCH_FEEDS
    try:
        res = watch.check_feeds(feeds)
    except Exception as exc:                 # 失敗も記録する（黙って止まらない）
        store.log_watch_run(feeds=len(feeds), error=f"{type(exc).__name__}: {exc}")
        raise
    hits = res["hits"]
    known = store.watch_seen_keys([h["key"] for h in hits])
    new = [h for h in hits if h["key"] not in known]
    for h in new:                                    # まず全部記録する（実行可否に関わらず）
        store.add_watch({**h, "fired": "", "job_id": ""})
    fired = []
    # 「ほかのジョブが実行中」で見送った分は、空いたときに自動で取り直す。
    # これが無いと、長い取得（JPX株価情報は2時間級）の最中に来た更新が、
    # 人が画面で押すまで取れないまま残る。見送り理由が実行中のものだけを拾う
    # （休業日は休業日のまま、取得失敗や0件は繰り返しても同じなので拾わない）。
    retry = []
    if fire:
        try:
            retry = [r for r in store.pending_watch(200)
                     if r.get("retryable") and any(w in str(r.get("fired") or "") for w in ("実行中", "運転の札"))]
        except Exception as exc:                     # 取り直しの調査で本体を止めない
            print(f"  [見張り] 見送り分の確認に失敗: {exc}", flush=True)
    if fire and (new or retry):
        modes, order = {}, []
        for h in list(new) + list(retry):            # 同じモードは1回だけ（jpxは重いので）
            if h["mode"] and h["mode"] in MODES and not MODES[h["mode"]]["tickers"]:
                if h["mode"] not in modes:
                    modes[h["mode"]] = []
                    order.append(h["mode"])
                modes[h["mode"]].append(h["key"])
        for mode in order:
            ok, job_id, why = fire(mode)
            for k in modes[mode]:
                store.set_watch_fired(k, "実行" if ok else f"未実行（{why}）", job_id)
            fired.append({"mode": mode, "label": MODES[mode]["label"],
                          "ok": ok, "job_id": job_id, "reason": why,
                          "retry": all(k not in {h["key"] for h in new}
                                       for k in modes[mode])})
    # 新着0件でも必ず残す。これが無いと「動いていない」のか
    # 「動いたが新着が無かった」のか画面から区別できない。
    store.log_watch_run(feeds=len(feeds), total=res.get("total", 0), hits=len(hits),
                        new=len(new), fired=",".join(f["mode"] for f in fired))
    return {**res, "new": new, "fired": fired}


def _watch_fire(mode, manual=False):
    """見張りから1モードを起動する。実行中は見送る。(ok, job_id, 理由)

    休業日の見送りは「自動で無駄に動かさない」ためのもの。人が画面で
    取り直しを押した場合（manual=True）は、その意思を優先して動かす。"""
    from datetime import datetime

    from core.utils import is_business_day
    cfg = load_settings()
    if (not manual and cfg.get("trigger_holiday_skip", True)
            and not is_business_day(datetime.now().date())):
        return False, "", "休業日"
    held = "" if manual else _run_ticket(cfg)
    if held:                                     # 「実行中」を含む理由なので、あとで自動で取り直す
        return False, "", held
    running = jobmod.running_anywhere()
    if running:
        return False, running.id or "", "ほかのジョブが実行中"
    job = jobmod.create(mode, ["BULK"], _build_opts({}))
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return True, job.id, ""


@app.post("/api/watch/check")
def api_watch_check():
    """いますぐ見張りを1回実行する。`{autorun: false}` なら記録だけで実行しない。"""
    body = _req_params()
    cfg = load_settings()
    autorun = body.get("autorun")
    autorun = cfg.get("watch_autorun", True) if autorun is None else \
        (str(autorun).lower() not in ("false", "0", ""))
    try:
        res = _watch_run(cfg, _watch_fire if autorun else None)
    except Exception as e:
        return jsonify({"error": f"見張りに失敗（{type(e).__name__}: {e}）"}), 400
    return jsonify({"ok": True, "autorun": autorun, **res})


@app.get("/watch-log")
def watch_log_page():
    """RSS見張りの状態と記録。「データの状態」の見方のひとつ。"""
    return render_template("watch_log.html")


@app.get("/api/watch/pending")
def api_watch_pending():
    """RSSで見つけたのに取れていない更新の一覧。"""
    limit = max(1, min(int(request.args.get("limit", 100) or 100), 500))
    return jsonify({"rows": store.pending_watch(limit)})


@app.post("/api/watch/retry")
def api_watch_retry():
    """取れていない更新を取り直す。body: {"key": "<更新のキー>"}
    モードが無い更新（人の確認が要るもの）は対象外。"""
    body = request.get_json(silent=True) or {}
    key = str(body.get("key") or "")
    target = next((r for r in store.pending_watch(500) if r["key"] == key), None)
    if target is None:
        return jsonify({"error": "その更新は取得済みか、見つかりません"}), 404
    if not target.get("mode"):
        return jsonify({"error": "この更新は自動では取れません（手で確認してください）"}), 400
    ok, job_id, why = _watch_fire(target["mode"], manual=True)
    store.set_watch_fired(key, "実行" if ok else f"未実行（{why}）", job_id)
    if not ok:
        return jsonify({"error": f"いまは実行できません（{why}）", "job_id": job_id}), 409
    return jsonify({"ok": True, "job_id": job_id, "mode": target["mode"]})


@app.get("/api/watch/status")
def api_watch_status():
    """見張りがいま動いているか、最後に見たのはいつかを返す。
    新着が無い日でも「動いている」ことが分かるようにするための画面用。"""
    from core import watch
    cfg = load_settings()
    every = max(int(cfg.get("watch_interval_min", 20) or 20), watch.WATCH_MIN_INTERVAL)
    last = store.last_watch_run()
    feeds = [cfg["watch_url"]] if cfg.get("watch_url") else list(watch.WATCH_FEEDS)
    return jsonify({
        "enabled": bool(cfg.get("watch_enabled")),
        "autorun": bool(cfg.get("watch_autorun", True)),
        "interval_min": every,
        "min_interval": watch.WATCH_MIN_INTERVAL,
        "feeds": feeds,
        "last": last,
        "runs": store.recent_watch_runs(30),
        "hits": store.recent_watch(100),
    })


@app.get("/api/watch/log")
def api_watch_log():
    """見張りが見つけた更新の履歴（新しい順）。"""
    limit = max(1, min(int(request.args.get("limit", 200) or 200), 1000))
    from core import watch
    return jsonify({"rows": store.recent_watch(limit),
                    "rules": watch.RULES,
                    "default_url": watch.WATCH_URL,
                    "min_interval": watch.WATCH_MIN_INTERVAL})


# ── 更新されたら自動で抽出（core/autoget.py）──────────────────────────────
def _auto_tickers(mode):
    """画面を通さない起動（自動トリガー・自動抽出）で、一覧の一括に渡す証券コード。"""
    if MODES[mode].get("ticker_field") or MODES[mode].get("tickers"):
        return normalize_list(load_settings().get("autoget_codes") or []) or ["BULK"]
    return ["BULK"]


def _autoget_start(mode, opts, on_finish):
    """自動抽出から1本始める。ほかの取得が動いていたら始めない（None を返す）。"""
    if jobmod.CLOSING.is_set() or jobmod.running_anywhere():
        return None
    o = {**_build_opts({}), **opts}
    if MODES[mode].get("gate"):
        o[MODES[mode]["gate"]] = True              # 自動抽出をオンにした＝一覧の取得先は許可済み
    job = jobmod.create(mode, _auto_tickers(mode), o)

    def _work():
        try:
            run_job(job)
        finally:
            on_finish(job)
    threading.Thread(target=_work, daemon=True).start()
    return job


def _stale_start(mode, opts, codes):
    """更新待ちの取り直しを1本始める。証券コードは、はじめに取ったときのものを使う。"""
    if jobmod.CLOSING.is_set() or jobmod.running_anywhere():
        return None
    job = jobmod.create(mode, list(codes) or ["BULK"], {**_build_opts({}), **opts})
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job


def _autoget_tick():
    from datetime import datetime

    from core import autoget, freshness
    from core.utils import is_business_day
    cfg = load_settings()
    if _run_ticket(cfg):
        return
    if not jobmod.running_anywhere() and freshness.tick(cfg, datetime.now(), _stale_start):
        return
    if not cfg.get("autoget_enabled") or jobmod.running_anywhere():
        return
    autoget.tick(cfg, datetime.now(), _autoget_start, is_business=is_business_day)


@app.get("/api/autoget/status")
def api_autoget_status():
    """自動抽出がオンか、取得先ごとに最後に見た時刻・最後に取った時刻・結果を返す。"""
    return jsonify(_autoget_status())


def _autoget_status():
    from core import autoget, freshness
    cfg = load_settings()
    return {**autoget.status(cfg), **freshness.status(cfg)}


@app.post("/api/autoget")
def api_autoget_save():
    """自動抽出の入り切り。body: {"enabled": true/false, "codes": ["7203", …], "cancel_pending": true}
    （どれも省略できる。cancel_pending は、更新待ちの取り直しを全部やめる）"""
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSONオブジェクトで指定してください"}), 400
    patch = {}
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            return jsonify({"error": "enabled は true か false です"}), 400
        patch["autoget_enabled"] = body["enabled"]
    if "codes" in body:
        codes = normalize_list(body["codes"])
        if codes is None:
            return jsonify({"error": "codes の形式が不正です"}), 400
        patch["autoget_codes"] = codes
    try:
        save_settings(validate_preferences(patch))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if body.get("cancel_pending") is True:
        from core import freshness
        freshness.cancel()
    return jsonify(_autoget_status())


_ticker = {"at": 0.0, "items": []}


@app.get("/api/watch/latest")
def api_watch_latest():
    """ヘッダー下のティッカー表示用。複数のJPX RSSの新着をまとめて返す。
    サーバ側で5分キャッシュ（ページを開くたびに相手を叩かない＝理念1）。"""
    import time as _t
    from core import watch
    now = _t.time()
    if now - _ticker["at"] > 300 or not _ticker["items"]:
        try:
            _ticker["items"] = watch.latest_items()
            _ticker["at"] = now
        except Exception as e:
            return jsonify({"items": _ticker["items"], "error": str(e)})
    return jsonify({"items": _ticker["items"], "cached_at": _ticker["at"]})


@app.get("/api/fibo/preview")
def api_fibo_preview():
    """フィボナッチ抽出の対話プレビュー。パラメータ（許容幅・範囲・比率）を変えて即座にヒット一覧を返す。
    外部通信はしない（保存JSONを読むだけ）。既定のソースは設定の fibo_sources / fibo_json_path。
    クエリ: ?tol=&tf=&min=&ratios=&sources= （未指定時は設定値）
    戻り値: {market_summary, hits:[{市場,コード,名,現在値,水準,距離}...], total_all, ratios, timeframe}
    サーバ側で保存JSON列の読み込みは1分キャッシュ。"""
    from core import fibo
    cfg = load_settings()
    args = request.args
    sources = args.get("sources") or cfg.get("fibo_sources") or ""
    json_path = cfg.get("fibo_json_path") or ""
    try: tol = float(args.get("tol") or cfg.get("fibo_tolerance") or 0.5)
    except (TypeError, ValueError): tol = 0.5
    tf = (args.get("tf") or cfg.get("fibo_timeframe") or "intraday").strip()
    if tf not in ("intraday", "month", "year"):
        tf = "intraday"
    try: mn = float(args.get("min") or cfg.get("fibo_min_range") or 0.5)
    except (TypeError, ValueError): mn = 0.5
    ratios = fibo.parse_ratios(args.get("ratios") or cfg.get("fibo_ratios"),
                               default=fibo.FIB_RATIOS)
    loaded, errors = fibo.load_sources(sources, fallback_path=json_path)
    if not loaded:
        return jsonify({"hits": [], "summary": [], "errors": errors,
                        "message": "fibo_sources か fibo_json_path を設定してください"})
    sheets = fibo.build_sheets(loaded, timeframe=tf, tolerance=tol,
                               min_range=mn, ratios=ratios)
    hit_df = sheets["効いている銘柄"].head(200)        # UIが溢れないよう頭だけ返す
    hits = []
    for _, r in hit_df.iterrows():
        hits.append({
            "市場": str(r.get("市場区分", "")),
            "コード": str(r.get("証券コード", "")),
            "名前": str(r.get("銘柄名", ""))[:40],
            "現在値": r.get("現在値"),
            "水準": r.get("最近接水準"),
            "水準の価格": r.get("最近接水準の価格"),
            "距離(%)": r.get("最近接水準との距離(%)"),
            "向き": r.get("スイングの向き"),
        })
    summary = sheets["市場別サマリ"].to_dict(orient="records")
    return jsonify({
        "hits": hits, "summary": summary,
        "total_all": int(len(sheets["全銘柄一覧"])),
        "total_hit": int(len(sheets["効いている銘柄"])),
        "ratios": ratios, "timeframe": tf, "tolerance": tol, "min_range": mn,
        "errors": errors,
    })


# ── データ目録（ファイル名・シートタブ名・ヘッダー項目）と銘柄別ステータス ─────────
# explore / stock / market 独立ページルート
@app.get("/explore")
@app.get("/explore-dl")
def explore_page():
    return render_template("tools/explore.html", page="explore")

@app.get("/stock")
@app.get("/stock-dl")
def stock_page():
    return render_template("tools/stock.html", page="stock")

@app.get("/market")
@app.get("/market-dl")
def market_page():
    """市場データ225ページ。"""
    return render_template("tools/market.html", page="market")


@app.get("/api/explore/catalog")
def api_explore_catalog():
    """取得済みの全ファイル名・シートタブ名・ヘッダー項目の一覧（読み取りのみ）。
    見出しの読み込みは1回 budget 秒まで。pending>0 なら画面がもう一度呼ぶ（読んだ分はキャッシュ済み）。"""
    from core import explore
    try:
        budget = max(1.0, min(float(request.args.get("budget", 15) or 15), 60.0))
    except ValueError:
        budget = 15.0
    return jsonify(explore.catalog(budget))


@app.post("/api/explore/extract")
def api_explore_extract():
    """選んだファイル名・シートタブ名・ヘッダー項目（AND）と期間で、DB・原本から抽出する。
    結果は画面用の先頭行と、output に保存したxlsx（元は変えない）。"""
    from core import explore
    b = request.get_json(silent=True) or {}
    try:
        res = explore.extract(b.get("files"), b.get("sheets"), b.get("headers"), b.get("period"),
                              preview=max(1, min(int(b.get("preview", 100) or 100), 1000)),
                              merge_alias=b.get("merge_alias", True) is not False, wide=bool(b.get("wide")),
                              date_basis="fetch" if b.get("date_basis") == "fetch" else "trade")
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"抽出できません（{type(e).__name__}: {e}）"}), 400
    return jsonify(res)


@app.post("/api/explore/aliases")
def api_explore_aliases():
    """同じ意味の項目名のまとめ方を保存する。`{text}`＝1行1組「正式名 = 別名, 別名」。
    data/explore_aliases.json に保存（本番DBには触れない）。空にすると既定に戻る。"""
    from core import explore
    text = (request.get_json(silent=True) or {}).get("text", "")
    try:
        if not str(text).strip():
            if os.path.exists(explore.ALIAS_FILE):
                os.remove(explore.ALIAS_FILE)
            groups = explore.load_aliases()
        else:
            groups = explore.save_aliases(text)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"aliases": explore.alias_text(groups), "groups": len(groups)})


@app.get("/api/explore/stock")
def api_explore_stock():
    """銘柄別ステータス：その銘柄の情報をDBの全表と一括DL原本から集める（読み取りのみ）。
    `?code=7203&mode=all|range|day&from=&to=&day=&scope=latest|period&offset=0`。
    原本は時間で区切って読み、next_offset があれば画面が続きを取りに来る。`save=1` でxlsxも保存。"""
    from core import explore
    a = request.args
    period = {"mode": a.get("mode", "all"), "from": a.get("from"), "to": a.get("to"), "day": a.get("day")}
    scope = "period" if a.get("scope") == "period" else "latest"
    try:
        if a.get("save"):
            name, st = explore.stock_export(a.get("code", ""), period, scope)
            return jsonify({"file": name, "code": st["code"]})
        return jsonify(explore.stock_status(a.get("code", ""), period, scope,
                                            offset=int(a.get("offset", 0) or 0)))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"取得できません（{type(e).__name__}: {e}）"}), 400


# ── 市場データ（nikkei225jp.com 独立ソース）の読み取りAPI ─────────────────────
@app.get("/api/market/status")
def api_market_status():
    """登録ソースと取り込み状況（読み取りのみ）。ライブ取得はローカルCLI（cli.py market --fetch）で行う。"""
    from core import store, market225 as mk
    store.market_register_sources(mk.SOURCES)
    return jsonify({"sources": store.market_datasets()})


@app.post("/api/market/ingest")
def api_market_ingest():
    """ブラウザからアップロードした点検JSON（{"results":[...]}）を取り込む。ローカル完結・ネットに出ない。"""
    from core import store, market225 as mk
    store.market_register_sources(mk.SOURCES)
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "ファイルがありません"}), 400
    try:
        obj = json.loads(f.read().decode("utf-8", "replace"))
    except Exception as e:
        return jsonify({"error": f"JSONを読めません（{type(e).__name__}）"}), 400
    if not (isinstance(obj, dict) and "results" in obj):
        return jsonify({"error": "点検JSON（results配列を持つ形）ではありません"}), 400
    try:
        results = mk.ingest_inspection_bundle(obj, store=store)
    except Exception as e:
        return jsonify({"error": f"取り込みに失敗（{type(e).__name__}: {e}）"}), 400
    return jsonify({"file": f.filename, "results": results,
                    "ingested": sum(1 for r in results if not r.get("skipped") and r.get("rows")),
                    "skipped": sum(1 for r in results if r.get("skipped"))})


class FetchBusy(RuntimeError):
    """ほかの取得が動いているので始めなかった。"""


def _market_fetch(names, logs):
    """市場データの直接取得。ほかの取得（このツールの画面・コマンド）が動いていれば FetchBusy。"""
    from core import fetchlock, store, market225 as mk
    running = jobmod.running_anywhere()
    if running:
        raise FetchBusy(getattr(running, "message", fetchlock.MESSAGE))
    lock = fetchlock.acquire("market", "画面", wait=5)
    if lock is None:
        raise FetchBusy(fetchlock.describe(fetchlock.other()))
    try:
        return mk.fetch_live(names, logger=lambda lv, m: logs.append(f"[{lv}] {m}"), store=store)
    finally:
        lock.release()


@app.post("/api/market/fetch")
def api_market_fetch():
    """確定URLのソースをサイトから直接取得（直列・1.5秒以上・403/429で全停止）。ローカルから実行。"""
    from core import store, market225 as mk
    store.market_register_sources(mk.SOURCES)
    b = request.get_json(silent=True) or {}
    names = b.get("sources") or None
    logs = []
    try:
        results = _market_fetch(names, logs)
    except FetchBusy as e:
        return jsonify({"error": str(e), "logs": logs}), 409
    except Exception as e:
        return jsonify({"error": f"取得に失敗（{type(e).__name__}: {e}）", "logs": logs}), 400
    return jsonify({"results": results, "logs": logs,
                    "fetched": sum(1 for r in results if r.get("rows"))})


@app.get("/api/market/records")
def api_market_records():
    """あるソースの取り込み済みレコードを返す（既定は最新取得ぶん）。`?source=country_jp_nk225N&all=1`。"""
    from core import store, market225 as mk
    name = request.args.get("source", "")
    if name not in mk.SOURCES:
        return jsonify({"error": f"未知のソース: {name}", "known": sorted(mk.SOURCES)}), 400
    rows = store.market_records(name, latest_only=not request.args.get("all"))
    return jsonify({"source": name, "note": mk.SOURCES[name].get("note"), "count": len(rows),
                    "records": rows[:2000]})


@app.get("/api/market/export")
def api_market_export():
    """取り込み済みの市場データを xlsx で書き出してダウンロード（ソース別に1シート＋_sources サマリー）。
    どう取得できているか中身を確認する用。既定は各ソースの最新取得ぶん、`?all=1` で全取得ぶん。"""
    from core import store, exporter, market225 as mk
    store.market_register_sources(mk.SOURCES)
    latest_only = not request.args.get("all")
    sources = {}
    for sid in store.market_record_sources():
        sources[sid] = store.market_records(sid, latest_only=latest_only)
    if not sources:
        return jsonify({"error": "取り込み済みの市場データがありません。先に『取り込み』か『取得』をしてください。"}), 400
    path = exporter.export_market(store.market_datasets(), sources)
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


# ── テクニカル分析（エリオット波動）API ─────────────────────────────────────
@app.get("/technical")
def technical_page():
    """旧テクニカル分析ページ（後方互換）。suite.html 内のタブから使う。"""
    from core.elliott import analyze

    raw_codes = request.args.get("codes", "")
    codes = list(dict.fromkeys(code.removesuffix(".T") for code in normalize_list(raw_codes[:500])))[:20]
    percent = request.args.get("reversal", 3.0, type=float)
    if not 0.1 <= percent <= 50:
        percent = 3.0
    grouped = {}
    if codes:
        variants = codes + [code + ".T" for code in codes]
        for row in store.fetch_prices(variants):
            code = row["code"].removesuffix(".T")
            dates = grouped.setdefault(code, {})
            if row["date"] not in dates or (row["code"] == code and row["close"] is not None):
                dates[row["date"]] = row
    # 詳しい判定（ewave）を足す。既存の表示は残したまま、下に並べる。
    from core import ewave

    detail_on = request.args.get("detail", "1") not in ("0", "off", "false")
    cfg = ewave.Config(threshold_pct=percent)
    cfg.basis = "close" if request.args.get("basis") == "close" else "hl"
    query = ewave.query_from_opts({
        "ew_wave": request.args.get("wave", ""),
        "ew_pattern": request.args.get("pattern", "ANY"),
        "ew_dir": request.args.get("dir", "ANY"),
        "ew_min_score": request.args.get("min_score", ""),
    })

    scans = []
    for code in codes:
        rows = sorted(grouped.get(code, {}).values(), key=lambda row: row["date"])[-750:]
        detail = None
        if detail_on and len(rows) >= 10:
            res = ewave.analyze(rows, cfg)
            cands = res["candidates"]
            if query:
                cands = [c for c in cands if ewave.match(c, res["dow"], query)]
            best = cands[0] if cands else None
            detail = {
                "dow": res["dow_jp"], "parent": res["parent_jp"],
                "pivots": res["pivots"], "best": best,
                "cands": cands[:6], "filtered": bool(query) and not cands,
                "bias": ewave.forecast_bias(best, res["dow"]) if best else None,
            }
        scans.append((code, len(rows), analyze(rows, percent), detail))

    # 日足が1本も無いと画面がほぼ空になり「使えない」ように見える。
    # どの銘柄なら今すぐ試せるかを示し、無ければ取得ページへ案内する。
    have = store.latest_price_dates()
    ready = sorted({code.removesuffix(".T") for code in have})
    nodata = [code for code, count, _, _ in scans if count == 0]
    return render_template(
        "technical.html",
        scans=scans,
        codes=raw_codes[:500],
        percent=percent,
        ready_count=len(ready),
        ready_sample=ready[:12],
        nodata=nodata,
        detail_on=detail_on,
        basis=cfg.basis,
        wave=request.args.get("wave", ""),
        pattern=request.args.get("pattern", "ANY"),
        direction=request.args.get("dir", "ANY"),
        min_score=request.args.get("min_score", ""),
        patterns=[("ANY", "すべて"), ("motive", "推進波のみ"), ("corrective", "修正波のみ"),
                  ("impulse", "インパルス"), ("diagonal", "ダイアゴナル"),
                  ("zigzag", "ジグザグ"), ("flat", "フラット"),
                  ("triangle", "トライアングル"), ("complex_wxy", "複合（WXY）")],
    )


@app.get("/api/technical/elliott")
def api_technical_elliott():
    """エリオット波動分析API。証券コードと反転率を受け取りJSON結果を返す。"""
    from core.elliott import analyze

    raw_codes = request.args.get("codes", "")
    codes = list(dict.fromkeys(code.removesuffix(".T") for code in normalize_list(raw_codes[:500])))[:20]
    try:
        percent = float(request.args.get("reversal", 3.0))
    except (TypeError, ValueError):
        percent = 3.0
    if not 0.1 <= percent <= 50:
        percent = 3.0
    if not codes:
        return jsonify({"scans": [], "error": "証券コードを指定してください"})
    grouped = {}
    variants = codes + [code + ".T" for code in codes]
    for row in store.fetch_prices(variants):
        code_clean = row["code"].removesuffix(".T")
        dates = grouped.setdefault(code_clean, {})
        if row["date"] not in dates or (row["code"] == code_clean and row["close"] is not None):
            dates[row["date"]] = row
    scans = []
    for code in codes:
        rows = sorted(grouped.get(code, {}).values(), key=lambda row: row["date"])[-750:]
        result = analyze(rows, percent)
        scans.append({"code": code, "count": len(rows), "candidates": result})
    return jsonify({"scans": scans, "reversal": percent})


@app.get("/api/technical/ewave")
def api_technical_ewave():
    """詳しいエリオット波動API。ダイアゴナル・フラット・トライアングル・複合波まで見る。

    既存の /api/technical/elliott は触らず、こちらを足している。
    """
    from core import ewave

    raw_codes = request.args.get("codes", "")
    codes = list(dict.fromkeys(
        code.removesuffix(".T") for code in normalize_list(raw_codes[:500])))[:50]
    opts = {f"ew_{k}": v for k, v in request.args.items()}
    if request.args.get("reversal") and not request.args.get("threshold"):
        opts["ew_threshold"] = request.args["reversal"]
    cfg = ewave.config_from_opts(opts)
    if not 0.1 <= cfg.threshold_pct <= 50:
        cfg.threshold_pct = 3.0
    query = ewave.query_from_opts(opts)

    if not codes:
        return jsonify({"scans": [], "error": "証券コードを指定してください"})
    grouped = {}
    variants = codes + [code + ".T" for code in codes]
    for row in store.fetch_prices(variants):
        clean = row["code"].removesuffix(".T")
        dates = grouped.setdefault(clean, {})
        if row["date"] not in dates or (row["code"] == clean and row["close"] is not None):
            dates[row["date"]] = row

    scans = []
    for code in codes:
        rows = sorted(grouped.get(code, {}).values(), key=lambda r: r["date"])[-750:]
        if len(rows) < 10:
            scans.append({"code": code, "count": len(rows),
                          "error": "日足が足りません（10本以上）"})
            continue
        res = ewave.analyze(rows, cfg)
        cands = res["candidates"]
        if query:
            cands = [c for c in cands if ewave.match(c, res["dow"], query)]
        best = cands[0] if cands else None
        scans.append({
            "code": code, "count": len(rows), "pivots": res["pivots"],
            "dow": res["dow_name"], "dow_jp": res["dow_jp"],
            "parent": res["parent_name"], "parent_jp": res["parent_jp"],
            "last_date": res["last_date"], "last_close": res["last_close"],
            "best": best.row() if best else None,
            "bias": ewave.forecast_bias(best, res["dow"]) if best else None,
            "candidates": [c.row() for c in cands[:cfg.max_cand]],
        })
    return jsonify({"scans": scans, "reversal": cfg.threshold_pct,
                    "basis": cfg.basis, "filtered": query is not None})


# ── エラーURLリスト ───────────────────────────────────────────────────────
@app.get("/errors")
def errors_page():
    """旧エラーページ（後方互換）。"""
    from urllib.parse import urlsplit

    rows = store.fetch_errors(limit=500)
    for row in rows:
        try:
            url = urlsplit(row["url"])
            row["link"] = url.scheme in ("http", "https") and bool(url.hostname)
        except ValueError:
            row["link"] = False
        reason = row["reason"] or ""
        if re.search(r"\b(403|429)\b", reason):
            row["diagnosis"] = "アクセス制限"
        elif re.search(r"\b(404|410)\b", reason):
            row["diagnosis"] = "配布先が見つかりません"
        elif re.search(r"\b(408|50[0234])\b|timeout|timed out|connection", reason, re.I):
            row["diagnosis"] = "通信・配布元の一時障害"
        elif "上限" in reason:
            row["diagnosis"] = "受信サイズ上限"
        else:
            row["diagnosis"] = "詳細を確認"
    return render_template("errors.html", rows=rows)


# ── ジョブログ永続化 API ──────────────────────────────────────────────────
@app.get("/api/logs")
def api_logs_list():
    """保存されたジョブログの一覧（新しい順）。"""
    logs = store.fetch_job_logs(limit=100)
    return jsonify({"logs": logs})


@app.get("/api/logs/<job_id>")
def api_logs_detail(job_id):
    """指定ジョブのログ詳細。"""
    log = store.fetch_job_log(job_id)
    if not log:
        return jsonify({"error": "ログが見つかりません"}), 404
    return jsonify(log)


@app.get("/api/errors/urls")
def api_errors_urls():
    """失敗した実URLの一覧（新しい順）。`?job=<id>` でそのジョブ分だけ。クリックで開いて調べる用。"""
    from core import store
    job = request.args.get("job") or None
    try:
        limit = max(1, min(int(request.args.get("limit", 500) or 500), 2000))
    except ValueError:
        limit = 500
    return jsonify({"errors": store.fetch_errors(job, limit)})


@app.get("/api/errors/detail")
def api_errors_detail():
    """取れなかったファイルの詳しい中身と、代わりのファイル。`?job=<id>` でその取得の分だけ。通信しない。"""
    from core import errorhelp
    try:
        days = max(1, min(int(request.args.get("days", 14) or 14), 90))
    except ValueError:
        days = 14
    return jsonify(errorhelp.load(days=days, job_id=request.args.get("job") or ""))


@app.post("/api/errors/clear")
def api_errors_clear():
    """失敗URL一覧を消す（`?job=<id>` でそのジョブ分だけ。無指定で全部）。"""
    from core import store
    store.clear_fetch_errors(request.args.get("job") or None)
    return jsonify({"ok": True})


# ── オペレーション（取得・検品）API ──────────────────────────────────────────
def _operations_day():
    from core.utils import jst_now
    today = jst_now().date()
    raw = request.args.get("day")
    day = date.fromisoformat(raw) if raw else today
    if not 1900 <= day.year or day > today:
        raise ValueError("今日までの日付を指定してください")
    return day


def _operations_response(handler):
    try:
        day = _operations_day()
    except ValueError:
        return jsonify({"error": "今日までの日付を指定してください"}), 400
    result = handler(day)
    if result is None:
        return jsonify({"error": "該当する履歴がありません"}), 404
    return jsonify(result)


@app.get("/api/operations")
def api_operations():
    from core.operations import dashboard
    return _operations_response(dashboard)


@app.get("/api/operations/history/market/<source>")
def api_operations_market_history(source):
    from core.market225 import SOURCES
    from core.operations_history import market_history
    if source not in SOURCES:
        return jsonify({"error": "ソースが見つかりません"}), 404
    return _operations_response(lambda day: {"rows": market_history(source, day)})


@app.get("/api/operations/history/bulk")
def api_operations_bulk_history():
    from core.operations_history import bulk_history
    return _operations_response(bulk_history)


@app.get("/api/operations/history/jobs/<job_id>")
def api_operations_job_history(job_id):
    from core.operations_history import job_history
    return _operations_response(lambda day: job_history(job_id, day))


@app.get("/api/operations/presets")
def api_operations_presets():
    from core.acquisition_presets import choices, public
    return jsonify({"modes": choices(), "presets": [public(row) for row in store.acquisition_presets()]})


@app.post("/api/operations/presets")
@app.put("/api/operations/presets/<int:preset_id>")
def api_operations_save_preset(preset_id=None):
    from core.acquisition_presets import public, validate
    try:
        name, configuration = validate(request.get_json(silent=True))
        saved = store.save_acquisition_preset(name, configuration, preset_id)
    except sqlite3.IntegrityError:
        return jsonify({"error": "同じ名前のプリセットがあります"}), 409
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    row = store.acquisition_preset(saved) if saved else None
    if row is None:
        return jsonify({"error": "プリセットが見つかりません"}), 404
    return jsonify(public(row)), 201 if preset_id is None else 200


@app.post("/api/operations/presets/<int:preset_id>/run")
def api_operations_run_preset(preset_id):
    """保存した取得プリセットを実行する。
    通常の「開始」と同じ手順（モード確認・ゲート確認・二重起動防止）を通すので、
    プリセット経由だけ制約を素通りするということが起きない。"""
    from core.acquisition_presets import public
    row = store.acquisition_preset(preset_id)
    if row is None:
        return jsonify({"error": "プリセットが見つかりません"}), 404
    preset = public(row)
    mode = preset.get("mode")
    if mode not in MODES:
        return jsonify({"error": f"未知のモードです: {mode}"}), 400

    meta = MODES[mode]
    if meta["tickers"]:
        tickers = normalize_list(preset.get("tickers")) or []
        if not tickers:
            return jsonify({"error": "このプリセットには証券コードがありません"}), 400
    else:
        tickers = ["BULK"]

    opts = _build_opts({"options": preset.get("options") or {}})
    gate = meta.get("gate")
    if gate and not opts.get(gate):
        return jsonify({"error": "このモードは設定でオフです（詳細設定でオンにしてください）"}), 400

    running = jobmod.running_anywhere()
    if running:
        return jsonify({"error": getattr(running, "message", "ほかのジョブが実行中です"), "job_id": running.id}), 409

    job = jobmod.create(mode, tickers, opts)
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return jsonify({"job_id": job.id, "preset": preset.get("name"), "count": len(tickers)})


@app.get("/api/operations/report.xlsx")
def api_operations_report_xlsx():
    """その日の取得状況をExcelで持ち出す。中身はDBに残っているものだけ。"""
    from core.operations_history import daily_workbook
    day = _operations_day()
    path = daily_workbook(day)
    response = send_file(path, as_attachment=True,
                         download_name=f"取得検品_{day.isoformat()}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.delete("/api/operations/presets/<int:preset_id>")
def api_operations_delete_preset(preset_id):
    if not store.delete_acquisition_preset(preset_id):
        return jsonify({"error": "プリセットが見つかりません"}), 404
    return jsonify({"ok": True})


_operations_import_lock = threading.Lock()


@app.post("/api/operations/import")
def api_operations_import():
    from core.operations import UnsupportedImport, process_import
    file = request.files.get("file")
    policy = request.form.get("policy", "skip")
    if not file or not file.filename or policy not in ("skip", "overwrite"):
        return jsonify({"error": "ファイルを選び、取り込み方針を指定してください"}), 400
    data = file.read()
    if not data:
        return jsonify({"error": "ファイルが空です"}), 400
    token = request.form.get("preview_token", "")
    with _operations_import_lock:
        try:
            report = process_import(data, file.filename, policy)
            digest = hashlib.sha256(data)
            digest.update(json.dumps([file.filename, policy, report], ensure_ascii=False,
                                     sort_keys=True, default=str).encode())
            report["preview_token"] = digest.hexdigest()
            if not token:
                return jsonify(report)
            if token != report["preview_token"]:
                return jsonify({"error": "ファイルまたは蓄積DBの状態が変わりました。もう一度検品してください"}), 409
            if not (report["counts"]["new"] or report["counts"]["update"]):
                return jsonify({"error": "追加・更新するデータがありません"}), 400
            if jobmod.running_anywhere():
                return jsonify({"error": "取得ジョブの終了後に取り込んでください"}), 409
            # 理念3：DBを書き換える前に控えを取る
            backup = store.auto_backup("検品の取り込み前")
            applied = process_import(data, file.filename, policy, apply=True)
            applied["backup"] = os.path.basename(backup) if backup else None
            return jsonify(applied)
        except UnsupportedImport as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            return jsonify({"error": f"読み込みまたは取り込みに失敗しました（{type(exc).__name__}）"}), 400


_market_fetch_lock = threading.Lock()


@app.post("/api/operations/retry-source")
def api_operations_retry_source():
    from core.operations import dashboard
    from core.utils import jst_now
    body = request.get_json(silent=True)
    source = body.get("source") if isinstance(body, dict) else None
    with _market_fetch_lock:
        entries = dashboard(jst_now().date())["sources"]
        if not any(entry["name"] == source and entry["retry"] for entry in entries):
            return jsonify({"error": "今日の失敗ソースから、直接取得できるものを選んでください"}), 409
        from core import market225 as mk
        store.market_register_sources(mk.SOURCES)
        logs = []
        try:
            results = _market_fetch([source], logs)
        except FetchBusy as e:
            return jsonify({"error": str(e), "logs": logs}), 409
        except Exception as e:
            return jsonify({"error": f"取得に失敗（{type(e).__name__}: {e}）", "logs": logs}), 400
        return jsonify({"results": results, "logs": logs,
                        "fetched": sum(1 for r in results if r.get("rows"))})


def _quiet_status_logs():
    """0.9秒ごとの /api/status 問い合わせでターミナルが埋まるのを止める。
    代わりに、いま何を処理しているかを1行で表示する（同じ内容は繰り返さない）。"""
    import logging

    class _Filter(logging.Filter):
        _last = None

        def filter(self, record):
            msg = record.getMessage()
            if "/api/status/" in msg:
                job = jobmod.running_job()
                if job:
                    # 一括抽出なら、いま動いている子ステップの詳細（例 3/120ページ）を表示する
                    cur, pfx = job, ""
                    if getattr(job, "child", None) is not None:
                        cur = job.child
                        pfx = f"[一括 {min(job.done + 1, job.total)}/{job.total}] "
                    # 画面と同じ数字（Job.progress）を使う。以前は別々に計算していて、
                    # 「13/1（1300%）」や画面とずれた数が出ていた
                    line = pfx + cur.status_line()
                    if line != _Filter._last:
                        _Filter._last = line
                        print("  " + line, flush=True)
                return False                      # このアクセスログ自体は出さない
            return True

    logging.getLogger("werkzeug").addFilter(_Filter())


_ticket_state = {"said": None}


def _run_ticket(cfg):
    """予約の取得を見送る理由。空なら今までどおり動く。変わったときだけ黒い画面に出し、
    札が壊れていれば通知先（設定済みのとき）にも1回知らせる。"""
    from core import alerts, runticket
    state, why = runticket.check(cfg)
    if _ticket_state["said"] != (state, why):
        was, _ticket_state["said"] = _ticket_state["said"], (state, why)
        if why:
            print(f"  [運転の札] 予約の取得を見送ります：{why}", flush=True)
        elif was and was[1]:
            print("  [運転の札] 終わりました。予約の取得を元に戻します", flush=True)
        url = (cfg.get("alert_webhook") or "").strip()
        if state == runticket.BROKEN and cfg.get("alert_enabled") and url:
            try:
                alerts.post_webhook(url, "【抽出ロイド君1号】統合運転の札が読めないため、予約の取得を止めています")
            except Exception as e:
                print(f"  [運転の札] 通知できませんでした: {type(e).__name__}", flush=True)
    return why


def _scheduler_loop():
    """自動トリガー：設定の時刻になったら、営業日だけ指定モードを1本実行する。
    アプリ起動中のみ動く（別ソフト不要）。20秒ごとに時刻を照合、1分につき1回だけ発火。"""
    import time as _t
    from datetime import datetime

    from core import manifest, scheduler, triggerlog
    from core.utils import is_business_day

    n = manifest.mark_interrupted()
    if n:
        print(f"  [取得記録] 前に途中で終わった取得が {n} 件ありました（取れなかった項目の画面で見られます）", flush=True)

    def _mode_ok(m):
        return m in MODES and not MODES[m]["tickers"]

    def _start(mode):
        job = jobmod.create(mode, _auto_tickers(mode), _build_opts({}))
        threading.Thread(target=run_job, args=(job,), daemon=True).start()
        return job

    fired = set()
    while True:
        if jobmod.CLOSING.is_set():                    # 終了処理中は新しい取得を始めない
            _t.sleep(1)
            continue
        try:
            cfg = load_settings()
            now = datetime.now()
            held = _run_ticket(cfg)                    # 統合運転の札があれば、予約の取得を見送る理由
            # 時刻の判断は core/scheduler.py に出してある（時刻を差し替えて試せるように）。
            # 「ちょうど一致」ではなく「過ぎてから追いかける」方式。見張りの通信で
            # ループが1分以上遅れても取りこぼさない。
            for d in scheduler.due_triggers(cfg, now, fired, running=bool(jobmod.running_anywhere()),
                                            is_business=is_business_day, mode_ok=_mode_ok):
                if held:                               # 札は待たずに見送る（同じ仕事はコントローラーがする）
                    d = {**d, "skip": held, "wait": False}
                if d.get("wait"):                      # ほかの取得が終わるのを、追いかける時間の間は待つ
                    continue
                fired.add(d["key"])
                day = now.date().isoformat()
                if d["skip"]:
                    print(f"  [トリガー] {d['time']} {d['skip']}のためスキップ", flush=True)
                    triggerlog.add(day, d["time"], d["mode"], triggerlog.SKIPPED, d["skip"], now=now)
                else:
                    job = _start(d["mode"])
                    triggerlog.add(day, d["time"], d["mode"], triggerlog.RAN, job_id=job.id, now=now)
                    print(f"  [トリガー] {d['time']} {MODES[d['mode']]['label']} を自動実行します",
                          flush=True)

            # 時刻を過ぎたのに動いていないもの（ツールが閉じていた・スリープ中）を記録する
            for m in triggerlog.note_missed(cfg, now, is_business_day):
                print(f"  [トリガー] {m['day']} {m['time']} {MODES.get(m['mode'], {}).get('label', m['mode'])} は"
                      f"動いていません：{triggerlog.WHY_MISSED}", flush=True)

            # 週次トリガー：曜日を決めて週1回。日次とは別に動く。
            # 休業日にぶつかったら既定では次の営業日にずらす（週1回しか出ない
            # ものは、飛ばすとその週が丸ごと抜けるため）。
            for d in scheduler.due_weekly(cfg, now, fired, running=bool(jobmod.running_anywhere()),
                                          is_business=is_business_day, mode_ok=_mode_ok):
                if held and not d["skip"]:             # 札が切れたら、追いかける時間の間なら動かす
                    continue
                fired.add(d["key"])
                if d["skip"]:
                    print(f"  [週次] {d['time']} {d['skip']}のためスキップ", flush=True)
                else:
                    _start(d["mode"])
                    label = MODES[d["mode"]]["label"]
                    print(f"  [週次] {d['time']} {label} を自動実行します{d.get('note', '')}",
                          flush=True)

            # 銘柄マスターの月次更新：決めた日以降の最初の営業日に、その月まだ取れて
            # いなければ1回だけ。上場・廃止・市場区分の変更を取り込み直さないと、
            # 他の集計が古い一覧で走る。
            month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            d = scheduler.due_monthly(
                cfg, now, fired, running=bool(jobmod.running_anywhere()),
                is_business=is_business_day,
                done_this_month=(cfg.get("jlist_monthly_enabled")
                                 and store.completed_mode_since("jlist", month_start)))
            if d and not (held and not d["skip"]):
                fired.add(d["key"])
                if d["skip"]:
                    print(f"  [月次] 銘柄マスターの更新を見送りました（{d['skip']}）", flush=True)
                else:
                    _start("jlist")
                    print(f"  [月次] 銘柄マスターを更新します（毎月{d['day']}日以降の営業日）",
                          flush=True)

            fired = scheduler.prune_fired(fired)
        except Exception as e:
            print(f"  [トリガー] エラー: {e}", flush=True)

        try:                                            # 更新されたら自動で抽出（一覧の取得先）
            _autoget_tick()
        except Exception as e:
            print(f"  [自動抽出] エラー: {e}", flush=True)

        try:                                            # JPXの更新見張り（規格書2.7）
            cfg = load_settings()
            if cfg.get("watch_enabled"):
                from core.watch import WATCH_MIN_INTERVAL
                every = max(int(cfg.get("watch_interval_min", 20) or 20),
                            WATCH_MIN_INTERVAL) * 60    # 下限10分（相手に負荷をかけない）
                if _t.time() - _watch_state["last"] >= every:
                    _watch_state["last"] = _t.time()
                    run = _watch_fire if cfg.get("watch_autorun", True) else None
                    res = _watch_run(cfg, run)
                    if res["new"]:
                        print(f"  [見張り] 新しい更新 {len(res['new'])}件", flush=True)
                        for h in res["new"][:10]:
                            print(f"      {h['date']} {h['label']} — {h['title'][:50]}", flush=True)
                        for f in res["fired"]:
                            mark = "実行" if f["ok"] else f"見送り（{f['reason']}）"
                            print(f"      → {f['label']}: {mark}", flush=True)
        except Exception as e:
            _watch_state["last"] = _t.time()            # 失敗しても間隔を空けて再挑戦する
            print(f"  [見張り] エラー: {e}", flush=True)

        _t.sleep(20)


def _server_port():
    """待ち受けポート。既定は5000。環境変数 EDN1_PORT で変えられる（試験用。普段は触らない）。"""
    try:
        port = int(os.environ.get("EDN1_PORT", "") or 5000)
    except ValueError:
        port = 5000
    return port if 1 <= port <= 65535 else 5000


if __name__ == "__main__":
    import atexit

    from core import consolelog, runfile

    _PORT = _server_port()

    # このフォルダの本体は1つだけ（start_all.bat を続けて押しても2つにならない）
    _LOCK = runfile.acquire_lock()
    if _LOCK is None:
        print("=" * 62)
        print("このフォルダの本体はすでに起動しています（または起動の途中です）。二重に起動はできません。")
        print(f"  フォルダ: {BUILD['root']}")
        print("=" * 62)
        raise SystemExit(1)

    # 二重起動の確認。先に動いている方（古いフォルダかもしれない）をブラウザが
    # 開いてしまうと、画面が変わらないので「更新が反映されない」ように見える。
    _found = running_instance(_PORT)
    if _found:
        print("=" * 62)
        print(already_running_message(_found, BUILD["root"]))
        print("=" * 62)
        raise SystemExit(1)

    # 管理情報（stop_all.bat が本体を特定するのに使う）。終わるときに自分で消す
    _RUN["port"] = _PORT
    _RUN["token"] = runfile.new_token()
    runfile.write(_PORT, _RUN["token"], launched_by=os.environ.get("EDN1_LAUNCHED_BY", ""))
    atexit.register(runfile.remove, pid=os.getpid())
    atexit.register(consolelog.close)
    if os.name == "nt":                                 # ウィンドウの題名で見分けられるように
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(
                f"抽出ロイド君1号 本体（ポート{_PORT}）  止めるときは stop_all.bat")
        except Exception:
            pass

    print("=" * 62)
    for line in console_banner(BUILD):
        print(line)
    print(f" http://127.0.0.1:{_PORT}")
    print(f" アクセス間隔の下限: {SLEEP_FLOOR} 秒（変更不可）")
    print(" 終了するには stop_all.bat か、このウィンドウで Ctrl+C を押してください")
    print("=" * 62)
    _quiet_status_logs()
    threading.Thread(target=_scheduler_loop, daemon=True).start()   # 自動トリガー常駐
    app.run(host="127.0.0.1", port=_PORT, debug=False, threaded=True)
