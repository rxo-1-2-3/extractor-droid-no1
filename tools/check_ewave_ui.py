"""テクニカル分析ページの「詳しい判定」を実ブラウザで確かめる。

Jinjaの組み立てやフォームの初期値は単体テストでは分からないので、
Chromiumで /technical を開いて
  ・既存の推進5波の表と、新しい「詳しい判定」の表が両方出る
  ・絞り込み（パターン・波・方向・最低スコア）がフォームに残り、効く
  ・detail=0 で詳細が消える
  ・日足が無い銘柄でも落ちない
を見る。DBは作業用に差し替えるので、実機のデータは触らない。

使い方: python tools/check_ewave_ui.py
"""

import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _textbook(code="7203", start=1000.0):
    """教科書どおりの推進5波の日足を作る（2波0.382・3波1.618・4波0.382・5波1.0）。"""
    n1 = start * 0.10
    legs = [start + n1]
    legs.append(legs[-1] - n1 * 0.382)
    legs.append(legs[-1] + n1 * 1.618)
    legs.append(legs[-1] - (legs[-1] - legs[-2]) * 0.382)
    legs.append(legs[-1] + n1)
    rows, price, day = [], start, 0

    def push(p):
        nonlocal day
        rows.append((code, f"2026-{1 + day // 28:02d}-{1 + day % 28:02d}",
                     p, p * 1.001, p * 0.999, p))
        day += 1

    push(price)
    for target in legs:
        for k in range(1, 13):
            push(price + (target - price) * k / 12)
        price = target
    return rows


def main() -> int:
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    tmp = tempfile.mkdtemp()
    from core import settings as settings_mod
    settings_mod.CFG_PATH = os.path.join(tmp, "settings.json")
    from core import store
    store.DB_PATH = os.path.join(tmp, "test.sqlite3")
    store.init_db()
    store.upsert_prices("7203", [
        {"date": d, "open": o, "high": h, "low": lo, "close": cl, "volume": 1000}
        for _, d, o, h, lo, cl in _textbook()
    ])

    import app as appmod
    appmod.store.DB_PATH = store.DB_PATH

    server = make_server("127.0.0.1", 0, appmod.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    problems: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # ① 既存の表と新しい表が両方出る
        page.goto(f"{base}/technical?codes=7203&reversal=2", wait_until="load")
        body = page.content()
        if "推進5波" not in body:
            problems.append("① 既存の推進5波の表が消えている（後方互換が壊れた）")
        if "詳しい判定" not in body:
            problems.append("① 詳しい判定の見出しが出ていない")
        if page.locator("h4", has_text="詳しい判定").count() == 0:
            problems.append("① 詳しい判定の見出しが見つからない")
        head = page.locator("table thead", has_text="副次波")
        if head.count() == 0:
            problems.append("① 詳しい判定の表（副次波の列）が無い")
        txt = page.inner_text("article")
        for want in ("インパルス", "スコア", "ダウ"):
            if want not in txt:
                problems.append(f"① 『{want}』が表示されていない")
        if "0.0" in txt and "スコア 0.000" in txt:
            problems.append("① スコアが0のまま（判定が動いていない）")

        # ② 絞り込みの初期値がフォームに残る
        page.goto(f"{base}/technical?codes=7203&reversal=2&pattern=impulse"
                  f"&wave=5&dir=UP&min_score=0.3&basis=close", wait_until="load")
        got = {
            "pattern": page.input_value("select[name=pattern]"),
            "wave": page.input_value("input[name=wave]"),
            "dir": page.input_value("select[name=dir]"),
            "min_score": page.input_value("input[name=min_score]"),
            "basis": page.input_value("select[name=basis]"),
        }
        want = {"pattern": "impulse", "wave": "5", "dir": "UP",
                "min_score": "0.3", "basis": "close"}
        for key, value in want.items():
            if got[key] != value:
                problems.append(f"② {key} がフォームに戻っていない（{got[key]!r}）")
        if page.locator("tbody tr").count() == 0:
            problems.append("② 条件に合うはずの候補が消えている")

        # ③ 合わない条件では「条件に合う候補はありません」と出す
        page.goto(f"{base}/technical?codes=7203&reversal=2&wave=2&dir=DOWN",
                  wait_until="load")
        if "条件に合う候補はありませんでした" not in page.inner_text("article"):
            problems.append("③ 0件のときの案内が出ていない")

        # ④ detail=0 で詳細が消える（既存表は残る）
        page.goto(f"{base}/technical?codes=7203&reversal=2&detail=0", wait_until="load")
        if page.locator("h4", has_text="詳しい判定").count():
            problems.append("④ detail=0 でも詳細が出ている")
        if "推進5波" not in page.content():
            problems.append("④ detail=0 で既存の表まで消えている")

        # ⑤ 日足が無い銘柄でも落ちない
        page.goto(f"{base}/technical?codes=9999&reversal=2", wait_until="load")
        if "日足" not in page.inner_text("body"):
            problems.append("⑤ 日足が無い銘柄の案内が出ていない")

        # ⑥ 反転率を変えても壊れない
        for pct in ("0.5", "12"):
            page.goto(f"{base}/technical?codes=7203&reversal={pct}", wait_until="load")
            if "Traceback" in page.content():
                problems.append(f"⑥ 反転率{pct}%で例外")

        if errors:
            problems.append(f"JSエラー: {errors[:3]}")
        browser.close()

    server.shutdown()
    if problems:
        print("見つかった問題:")
        for p in problems:
            print("  -", p)
        return 1
    print("テクニカル分析ページの詳しい判定：確認した項目はすべて通りました")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
