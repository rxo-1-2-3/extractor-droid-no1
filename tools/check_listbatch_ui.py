"""「ストップ高ストップ安予想 一覧」のボタンと、自動抽出の入り切りを実ブラウザで確かめる。

  ・ボタンが8つ出て、押すとすぐ /api/start に、その mode と証券コード欄のコードが送られる
  ・証券コード欄が空でも始められる
  ・自動抽出をオンにすると、いまの証券コード欄が送られ、表示が「オン」になる
送信は差し替えて受け取るだけで、外部へは何も飛ばさず、設定も書き換えない。

使い方: python tools/check_listbatch_ui.py [画面の写真を保存するファイル名]
"""

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from app import app
    from core import autoget
    from core.listbatch import LIST_MODES
    from core.settings import DEFAULT_SETTINGS

    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems, sent, saved = [], [], []
    conf = dict(DEFAULT_SETTINGS)

    def on_start(route):
        sent.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=409, content_type="application/json", body='{"error":"試験"}')

    def on_auto(route):
        body = json.loads(route.request.post_data or "{}")
        saved.append(body)
        conf["autoget_enabled"] = body.get("enabled", conf["autoget_enabled"])
        conf["autoget_codes"] = body.get("codes", conf["autoget_codes"])
        route.fulfill(status=200, content_type="application/json", body=json.dumps(autoget.status(conf)))

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page(viewport={"width": 1280, "height": 1000}, device_scale_factor=2)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route(f"{base}/api/start", on_start)
            page.route(f"{base}/api/autoget", on_auto)
            page.goto(f"{base}/extract")
            keys = page.eval_on_selector_all("[data-list]", "els => els.map(e => e.dataset.list)")
            if set(keys) != set(LIST_MODES):
                problems.append(f"ボタンが {keys}")
            for i, key in enumerate(keys):
                page.evaluate("v => { document.getElementById('tickers').value = v; }", "" if i == 0 else "7203\n130A")
                page.click(f'[data-list="{key}"]')
                page.wait_for_function("() => !document.getElementById('start').disabled")
                want = [] if i == 0 else ["7203.T", "130A.T"]
                got = sent[-1] if len(sent) == i + 1 else {}
                if got.get("mode") != key or got.get("tickers") != want:
                    problems.append(f"{key}: 送ったのは {got.get('mode')} / {got.get('tickers')}")
                if (got.get("options") or {}).get("batch_include"):
                    problems.append(f"{key}: 項目が絞られている")
                if not page.is_visible("#tickerPanel"):
                    problems.append(f"{key}: 証券コード欄が出ていない")
            page.click("#autogetBox summary")
            page.click("#agToggle")
            page.wait_for_function("() => document.getElementById('agState').textContent === 'オン'")
            if saved != [{"enabled": True, "codes": ["7203.T", "130A.T"]}]:
                problems.append(f"自動抽出の送信が {saved}")
            if page.locator("#agWatches tr").count() != len(autoget.WATCHES):
                problems.append("見る先の表の行数が違う")
            if len(sys.argv) > 1:
                page.locator("#listBox").screenshot(path=sys.argv[1])
            page.click("#agToggle")
            page.wait_for_function("() => document.getElementById('agState').textContent === 'オフ'")
            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()
    for p in problems:
        print("NG", p)
    if not problems:
        print("OK  8つのボタン・送信内容・自動抽出の入り切り、いずれも想定どおり")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
