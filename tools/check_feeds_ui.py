"""設定ページの「おすすめのRSS」を実ブラウザで確かめる。

  ・おすすめが並び、理由とURLが出る
  ・「追加」を押すと下の表に行が入り、値（名前・URL・ページ・出し方・件数）が埋まる
  ・押したおすすめは「追加済み」になる
  ・保存していない段階では設定が変わらない（勝手に取得先を増やさない）

設定ファイルは作業用フォルダに逃がすので、実機の設定は触らない。
使い方: python tools/check_feeds_ui.py
"""

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    tmp = tempfile.mkdtemp()
    from core import settings as settings_mod
    settings_mod.CFG_PATH = os.path.join(tmp, "settings.json")

    import app as appmod
    from core import watch

    # threaded=True：画面は同時に何本も叩くので、1本ずつだと待たされて固まる
    server = make_server("127.0.0.1", 0, appmod.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    try:
        with sync_playwright() as pw, pw.chromium.launch() as browser:
            page = browser.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{base}/settings")
            page.wait_for_selector("#feed-osusume-list .osusume", timeout=15000)

            cards = page.locator("#feed-osusume-list .osusume")
            if cards.count() != len(watch.RECOMMENDED_FEEDS):
                problems.append(f"おすすめが {cards.count()}件"
                                f"（定義は {len(watch.RECOMMENDED_FEEDS)}件）")
            first = watch.RECOMMENDED_FEEDS[0]
            shown = page.locator("#feed-osusume-list").inner_text()
            for want in (first["name"], first["url"], first["why"][:12]):
                if want not in shown:
                    problems.append(f"おすすめに「{want[:20]}」が出ていない")

            rows_before = page.locator("#feeds-table tbody tr").count()
            page.locator("#feed-osusume-list button[data-add]").first.click()
            page.wait_for_timeout(600)

            got = page.evaluate("""() => {
                const r = [...document.querySelectorAll('#feeds-table tbody tr')]
                    .find(tr => tr.querySelector('[data-f="url"]').value);
                if (!r) return null;
                const v = n => r.querySelector(`[data-f="${n}"]`);
                return {name: v("name").value, url: v("url").value,
                        page: v("page").value, place: v("place").value,
                        limit: v("limit").value, enabled: v("enabled").checked};
            }""")
            if not got:
                problems.append("「追加」を押しても表に行が入らない")
            else:
                for key in ("name", "url", "page", "place"):
                    if str(got[key]) != str(first[key]):
                        problems.append(f"追加された行の {key} が {got[key]}"
                                        f"（期待 {first[key]}）")
                if str(got["limit"]) != str(first["limit"]):
                    problems.append(f"件数が {got['limit']}（期待 {first['limit']}）")
                if not got["enabled"]:
                    problems.append("追加した行が「使う」になっていない")

            if "追加済み" not in page.locator("#feed-osusume-list .osusume")\
                    .first.inner_text():
                problems.append("押したおすすめが「追加済み」にならない")
            if page.locator("#feeds-table tbody tr").count() < rows_before:
                problems.append("表の行が減っている")

            # 探索の結果の欄（まだ探していない状態の案内が出るか）
            # 折りたたみの中なので text_content（表示されていなくても読める）
            found = page.locator("#feed-found-list").text_content() or ""
            if "まだ探していません" not in found:
                problems.append(f"探索前の案内が出ていない（{found[:40]!r}）")

            saved = json.loads(page.evaluate(
                "async () => JSON.stringify(await (await fetch('/api/settings')).json())"))
            if (saved.get("settings") or {}).get("custom_feeds"):
                problems.append("保存前なのに設定に書き込まれている")
            if "保存" not in page.locator("#feeds-status").inner_text():
                problems.append("保存を促す案内が出ていない")
            if errors:
                problems.append("JSエラー: " + " / ".join(errors[:3]))
    finally:
        server.shutdown()

    if problems:
        print("NG")
        for p in problems:
            print("  -", p)
        return 1
    print("OK  おすすめが並び、追加で行が埋まり、保存前は設定を変えていない")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
