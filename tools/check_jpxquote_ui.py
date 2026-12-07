"""JPX株価情報の「日足の日付」パネルを実ブラウザで動かして確かめる。

画面のJSは単体テストでは動かないので、Chromiumで実際に開いて
  ・モードを選んだときにパネルが出る／他モードでは出ない
  ・「ほしい日付」を選んだときだけ日付欄が出る
  ・実行時に送られるJSONに jpxquote_range / _from / _to が入る
を見る。送信は /api/start を差し替えて受け取るだけで、JPXへは何も飛ばさない。

使い方: python tools/check_jpxquote_ui.py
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

    server = make_server("127.0.0.1", 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            # 実行は受け取るだけ。JPXへは出さない
            sent: list[dict] = []
            page.route(f"{base}/api/start", lambda route: (
                sent.append(json.loads(route.request.post_data or "{}")),
                route.fulfill(status=200, content_type="application/json",
                              body='{"job_id":"dummy","count":1}')))

            page.goto(f"{base}/extract")
            # 有効化スイッチは折りたたみ（details）の中にあるので先に開く
            page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
            page.check("#jpxquoteEnabled")                 # ゲートを開けてボタンを出す
            page.click('.mode[data-mode="jpxquote"]')

            if page.locator("#jpxqPanel").is_hidden():
                problems.append("jpxquote を選んでもパネルが出ない")
            if page.locator("#jpxqDates").is_visible():
                problems.append("既定（すべて）で日付欄が出ている")

            page.select_option("#jpxqRange", "range")
            if page.locator("#jpxqDates").is_hidden():
                problems.append("「ほしい日付」で日付欄が出ない")
            page.fill("#jpxqFrom", "2026-11-04")
            page.fill("#jpxqTo", "2026-11-10")
            page.fill("#tickers", "1301")
            page.click("#start")
            page.wait_for_timeout(400)

            if not sent:
                problems.append("/api/start が呼ばれなかった")
            else:
                opt = sent[-1].get("options") or {}
                for key, want in (("jpxquote_range", "range"),
                                  ("jpxquote_from", "2026-11-04"),
                                  ("jpxquote_to", "2026-11-10")):
                    if opt.get(key) != want:
                        problems.append(f"送信内容 {key}={opt.get(key)!r}（期待 {want!r}）")

            page.select_option("#jpxqRange", "latest")
            if page.locator("#jpxqDates").is_visible():
                problems.append("「最新だけ」で日付欄が残っている")

            page.click('.mode[data-mode="jlist"]')         # 他モードでは出さない
            if page.locator("#jpxqPanel").is_visible():
                problems.append("他モードでもパネルが出ている")

            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()

    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  パネルの表示・日付欄の出し入れ・送信内容、いずれも想定どおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
