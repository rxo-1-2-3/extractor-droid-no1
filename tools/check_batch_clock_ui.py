"""一括抽出の全体時計を実ブラウザで確かめる。

画面のJSは単体テストでは動かないので、Chromiumで実際に開いて
  ・実行中：合計経過とサイト別経過が別に出る（サイト切り替えで合計が戻らない）
  ・完了後：合計経過・終了時刻・各サイトの所要時間が残る
を見る。/api/status を差し替えるだけなので外部へは何も出さない。

使い方: python tools/check_batch_clock_ui.py
"""

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_HIST = [{"label": "JPX 上場銘柄一覧", "state": "done", "rows": 4449,
          "elapsed_text": "00時間01分58秒", "at": "17:42:48"},
         {"label": "JPX 一括DL", "state": "done", "rows": 4545,
          "elapsed_text": "00時間07分17秒", "at": "17:47:47"}]
_RUNNING = {"id": "d1", "state": "running", "done": 4, "total": 10, "rows": 120,
            "skipped": 0, "failed_n": 0, "elapsed": 12, "eta": 30,
            "current": "JPX 指数値", "mode": "batch_stop", "logs": [],
            "error_urls": [], "remaining_n": 0,
            "batch": {"started_at": "17:40:47", "finished_at": None, "elapsed": 205,
                      "step": 3, "steps": 7, "done_steps": 2, "left_steps": 5,
                      "percent": 28, "label": "JPX 指数値", "mode": "jindex",
                      "site_elapsed": 12, "history": _HIST}}
_DONE = {**_RUNNING, "state": "done", "elapsed": 0, "current": "",
         "batch": {**_RUNNING["batch"], "finished_at": "18:01:12", "elapsed": 1225,
                   "done_steps": 7, "left_steps": 0, "percent": 100,
                   "label": "", "site_elapsed": None}}


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from app import app

    server = make_server("127.0.0.1", 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []
    state = {"s": _RUNNING}

    def text(page, sel):
        return page.locator(sel).inner_text().strip()

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route("**/api/status/**", lambda r: r.fulfill(
                status=200, content_type="application/json", body=json.dumps(state["s"])))
            page.goto(f"{base}/extract")
            page.wait_for_timeout(300)
            page.evaluate("() => sessionStorage.setItem('qs.jobid.v2','d1')")
            page.reload()
            page.wait_for_timeout(1400)

            if text(page, "#bcTotal") != "00時間03分25秒":
                problems.append(f"実行中の合計経過が {text(page, '#bcTotal')}")
            if text(page, "#bcSite") != "0:12":
                problems.append(f"サイト別経過が {text(page, '#bcSite')}")
            if text(page, "#sElapsed") != "0:12":
                problems.append("上の「経過」がサイト別になっていない")
            if "2 / 7サイト" not in text(page, "#bcSteps"):
                problems.append(f"進捗が {text(page, '#bcSteps')}")
            if not page.locator("#bcEndWrap").is_hidden():
                problems.append("実行中に終了時刻の欄が出ている")

            state["s"] = _DONE                 # 同じ画面のまま完了が来る
            page.wait_for_timeout(2500)
            if text(page, "#bcTotal") != "00時間20分25秒":
                problems.append(f"完了後の合計経過が {text(page, '#bcTotal')}")
            if text(page, "#bcEnd") != "18:01:12":
                problems.append(f"終了時刻が {text(page, '#bcEnd')}")
            if text(page, "#bcPct") != "100%":
                problems.append(f"進捗率が {text(page, '#bcPct')}")
            if page.locator("#bcHist tr").count() != 2:
                problems.append("各サイトの所要時間が残っていない")
            if text(page, "#bcSite") != "—":
                problems.append("完了後にサイト別経過が残っている")
            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()

    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  実行中も完了後も、合計経過とサイト別経過が別に出ている")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
