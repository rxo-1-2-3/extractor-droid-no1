"""取得が終わったときの「まとめ」（エラーと代替え・更新されていないもの・取り直しの予定）を実ブラウザで確かめる。

画面のJSは単体テストでは動かないので、Chromiumで実際に開いて
  ・終わったらログの下に3つの表が出る（取れなかったもの・更新されていない表・取り直しの予定）
  ・取れなかったものに ファイル名・サイト名・URL・列のデータ内容・代替え（列の一致・値の一致）が出る
  ・http(s) でない URL はリンクにしない
  ・「やめる」で /api/refetch/cancel に 'モード|シート' が送られ、表が消える
  ・次に始めたら表を隠す
を見る。/api/start・/api/status・/api/refetch/cancel は差し替えて受け取るだけで、外へは何も飛ばさない。

使い方: python tools/check_report_ui.py
        Chromium が無い環境では CHROME=/usr/bin/google-chrome のように場所を渡す。
"""

import json
import os
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REPORT = {
    "errors": [{
        "mode": "kabutan_night", "label": "株探ランキング", "sheet": "PTS夜_値上がり率",
        "file": "原本 output/raw/<日付>/kabutan_PTS夜_値上がり率.<拡張子>・表 抽出roid君1号_kabutan_night_<日時>",
        "site": "株探", "url": "https://kabutan.jp/warning/pts_night_price_increase", "reason": "HTTP 500",
        "columns": ["証券コード＝1301", "銘柄名＝極洋", "PTS株価＝4,600"], "columns_from": "前に取れたとき（2026-12-23）の1行目",
        "alternatives": [{"mode": "jpts", "label": "Japannext 詳細", "sheet": "Japannext_<日付>_相場情報_夜",
                          "site": "Japannext（PTS）", "col_hit": 4, "col_all": 11, "col_rate": 36, "curated": True,
                          "cols": ["証券コード＝銘柄コード", "PTS株価＝直近値"], "missing": ["PER"],
                          "value_text": "値の一致 97%（同じ証券コード 120 件・比べた値 360 個）"}],
        "alt_text": "",
    }, {
        "mode": "odx", "label": "ODX 日報", "sheet": "（このモードの表すべて）", "file": "表 抽出roid君1号_odx_<日時>（14 枚）",
        "site": "ODX（大阪デジタルエクスチェンジ）", "url": "javascript:alert(1)", "reason": "処理が中断しました",
        "columns": ["ODX信用残高"], "columns_from": "このモードが出す表", "alternatives": [],
        "alt_text": "表ごとの代替えは、取得結果のページ（/fetch-results）で表ごとに出ます",
    }],
    "stale": [{"mode": "taisyaku", "label": "日証金 一括DL", "sheet": "銘柄別残高一覧", "kind": "日付が同じ",
               "detail": "表のいちばん新しい日付が 2026-12-23 のままです", "cause": "公開の時間より前", "retry": True,
               "next_at": "2026-12-24T16:00:00", "until": "2026-12-24T23:50:00", "text": "16:00 から15分おきに取り直します"}],
    "refetch": [{"key": "taisyaku|銘柄別残高一覧", "mode": "taisyaku", "label": "日証金 一括DL", "sheet": "銘柄別残高一覧",
                 "cause": "公開の時間より前", "next_at": "2026-12-24T16:00:00", "until": "2026-12-24T23:50:00", "tries": 0}],
}
STATUS = {"id": "dummy", "mode": "batch_list_evening", "state": "done", "done": 1, "total": 1, "percent": 100,
          "current": "", "rows": 10, "skipped": 0, "elapsed": 3, "eta": None, "remaining_n": 0, "failed_n": 0,
          "file": None, "note": "", "logs": [], "error_urls": [], "report": REPORT}


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from app import app

    server = make_server("127.0.0.1", 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []
    cancels: list[dict] = []
    try:
        with sync_playwright() as pw:
            exe = os.environ.get("CHROME") or None
            browser = pw.chromium.launch(executable_path=exe) if exe else pw.chromium.launch()
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route(f"{base}/api/start", lambda r: r.fulfill(
                status=200, content_type="application/json", body='{"job_id":"dummy","count":1}'))
            page.route(f"{base}/api/status/dummy*", lambda r: r.fulfill(
                status=200, content_type="application/json", body=json.dumps(STATUS, ensure_ascii=False)))
            page.route(f"{base}/api/refetch/cancel", lambda r: (
                cancels.append(json.loads(r.request.post_data or "{}")),
                r.fulfill(status=200, content_type="application/json", body='{"cancelled":1,"plans":[]}')))

            page.goto(f"{base}/extract")
            if not page.evaluate("document.getElementById('runReport').hidden"):
                problems.append("始める前からまとめが出ている")
            page.click('.mode[data-mode="batch_list_evening"]')
            page.evaluate("document.getElementById('start').disabled = false")
            page.click("#start")
            page.wait_for_function("!document.getElementById('runReport').hidden", timeout=8000)
            text = page.inner_text("#runReport")
            for want in ("取れなかったもの（2件）", "更新されていない・いつもと違う表（1件）", "取り直しの予定（1件・15分おき）",
                         "株探", "PTS夜_値上がり率", "HTTP 500", "証券コード＝1301", "列の一致 4/11（36%）",
                         "値の一致 97%", "日付が同じ", "公開の時間より前", "次 12-24 16:00"):
                if want not in text:
                    problems.append(f"まとめに「{want}」が無い")
            links = page.eval_on_selector_all("#rrErrors a", "els => els.map(e => e.getAttribute('href'))")
            if links != ["https://kabutan.jp/warning/pts_night_price_increase"]:
                problems.append(f"リンクが {links}（javascript: をリンクにしてはいけない）")
            if "javascript:alert(1)" not in text:
                problems.append("リンクにしない URL も文字では出す")
            page.click('#rrPlans [data-rfkey="taisyaku|銘柄別残高一覧"]')
            page.wait_for_timeout(400)
            if cancels != [{"key": "taisyaku|銘柄別残高一覧"}]:
                problems.append(f"やめるで送られたのが {cancels}")
            if "取り直しの予定" in page.inner_text("#runReport"):
                problems.append("やめたあとも取り直しの予定が残っている")
            # 次に始めたら隠す
            STATUS["state"] = "running"
            STATUS["report"] = None
            page.evaluate("document.getElementById('start').disabled = false")
            page.click("#start")
            page.wait_for_timeout(500)
            if not page.evaluate("document.getElementById('runReport').hidden"):
                problems.append("次に始めてもまとめが残っている")
            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
            browser.close()
    finally:
        server.shutdown()
    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  まとめの3つの表・ファイル名/サイト/URL/列/代替え・リンクの安全・やめる・次の開始で隠す、いずれも想定どおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
