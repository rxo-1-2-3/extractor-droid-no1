"""東証(tseHpFront)の挙動を模したローカルサーバで JPX詳細モードを通しで試す。

なぜ必要か
----------
JPXへ実際に繋がない環境でも、リクエストの組み立て方（送信先・ListShow・
hidden引き継ぎ・送ってはいけない項目）が正しいかを確かめられるようにする。
全銘柄が0件になった過去2回の原因はどちらもここで、本番で1回試すまで
分からなかった。

どこまでが実機の裏付けか
------------------------
・検索条件入力フォーム … 実機が返したHTMLそのもの（tests/fixtures）。
  Show / ListShow / Switch が disabled で置かれ、検索ボタンが
  submitPage(form, form.ListShow) を呼ぶことも、このHTMLに書かれている。
・検索結果ページ・詳細ページ … 実機のHTMLが手元に無いため**こちらの推測**。
  パーサが期待する構造（gotoBaseJh / #body_basicInformation /
  tr id="1101_*" / tr id="hotei_*"）で組んである。
  したがって本スクリプトが通っても「詳細ページの解析が実機で通る」証明には
  ならない。保証できるのは検索が成立するまでの手順と、構造が想定どおりなら
  解析できることまで。

使い方:
    python tools/simulate_jpx.py
"""

from __future__ import annotations

import http.server
import pathlib
import socketserver
import sys
import threading
import urllib.parse
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

FORM_HTML = (pathlib.Path(__file__).resolve().parent.parent
             / "tests" / "fixtures" / "jpx_search_form.html").read_text(encoding="utf-8")

# 模擬の銘柄台帳（4桁 → (5桁, 社名, 市場区分コード)）
BOOK = {
    "1301": ("13010", "株式会社極洋", "011"),
    "7203": ("72030", "トヨタ自動車株式会社", "011"),
    "130A": ("130A0", "テスト上場会社", "013"),
}

NO_HIT_HTML = """<html><head><title>東京証券取引所　東証上場会社情報サービス</title></head>
<body><div id="pagelayout"><div id="bodycontents"><div class="pagecontents">
<h2 class="fontsizeM">検索結果一覧</h2>
<p class="fontsizeS">該当する銘柄がありませんでした。</p>
</div></div></div></body></html>"""


def result_html(code4: str) -> str:
    """検索結果一覧ページ（推測）。実機同様に gotoBaseJh で詳細へ飛ぶ形。"""
    code5, name, _mkt = BOOK[code4]
    return f"""<html><head><title>東京証券取引所　東証上場会社情報サービス</title></head>
<body><div id="pagelayout"><div id="bodycontents"><div class="pagecontents">
<h2 class="fontsizeM">検索結果一覧</h2>
<form name="JJK010020Form" method="POST" action="/tseHpFront/JJK010020Action.do">
<input type="hidden" name="BaseJh" value="BaseJh" disabled="disabled">
<input type="hidden" name="sniMtGmnId" value="JJK010020">
<input type="hidden" name="souKnsu" value="1">
<input type="hidden" name="lstDspPg" value="1">
<input type="hidden" name="dspGs" value="10">
<input type="hidden" name="jjHisiFlg" value="1">
<input type="hidden" name="mgrCd" value="">
<table class="tableStyle01"><tbody>
<tr><th>コード</th><th>銘柄名</th></tr>
<tr><td>{code4}</td>
    <td><a href="javascript:gotoBaseJh('{code5}')">{name}</a></td></tr>
</tbody></table>
</form>
</div></div></div></body></html>"""


def list_html(page: int, per_page: int = 2) -> str:
    """全件検索の一覧ページ（推測）。銘柄一覧モード用。"""
    items = list(BOOK.items())
    chunk = items[(page - 1) * per_page: page * per_page]
    rows = "\n".join(
        f'<tr><td>{c4}</td>'
        f'<td><a href="javascript:gotoBaseJh(\'{v[0]}\')">{v[1]}</a></td>'
        f'<td>{"プライム" if v[2] == "011" else "グロース"}</td>'
        f'<td>水産・農林業</td></tr>'
        for c4, v in chunk)
    return f"""<html><head><title>東京証券取引所　東証上場会社情報サービス</title></head>
<body><div id="pagelayout"><div id="bodycontents"><div class="pagecontents">
<h2 class="fontsizeM">検索結果一覧</h2>
<form name="JJK010020Form" method="POST" action="/tseHpFront/JJK010020Action.do">
<input type="hidden" name="Transition" value="Transition" disabled="disabled">
<input type="hidden" name="souKnsu" value="{len(items)}">
<input type="hidden" name="lstDspPg" value="{page}">
<input type="hidden" name="dspGs" value="{per_page}">
<table class="tableStyle01"><tbody>
<tr><th>コード</th><th>銘柄名</th><th>市場区分</th><th>業種分類</th></tr>
{rows}
</tbody></table>
</form>
</div></div></div></body></html>"""


def detail_html(code4: str) -> str:
    """銘柄詳細ページ（推測）。パーサが拾う構造で組んである。"""
    _code5, name, _mkt = BOOK[code4]
    return f"""<html><head><title>東京証券取引所　東証上場会社情報サービス</title></head>
<body><div id="pagelayout"><div id="bodycontents"><div class="pagecontents">
<h1 class="fontsizeL">{name}</h1>
<div id="body_basicInformation">
<table class="tableStyle01"><tbody>
<tr><th>コード</th><td>{code4}</td></tr>
<tr><th>市場区分</th><td>プライム</td></tr>
<tr><th>業種分類</th><td>水産・農林業</td></tr>
<tr><th>本社所在地</th><td>東京都港区</td></tr>
<tr><th>決算期</th><td>3月</td></tr>
<tr><th>売買単位</th><td>100</td></tr>
</tbody></table>
</div>
<h3 class="fontsizeM">適時開示情報</h3>
<table class="tableStyle01"><tbody>
<tr id="1101_1"><td>2026/12/01</td>
    <td>2027年3月期 第2四半期決算短信〔日本基準〕（連結）</td>
    <td><a href="/disc/13010/140120261201500001.pdf">PDF</a>
        <a href="/disc/13010/081220261201500001-ixbrl.htm">XBRL</a></td></tr>
<tr id="1101_2"><td>2026/11/14</td>
    <td>剰余金の配当に関するお知らせ</td>
    <td><a href="/disc/13010/140120261114500002.pdf">PDF</a></td></tr>
</tbody></table>
<h3 class="fontsizeM">法定開示情報</h3>
<table class="tableStyle01"><tbody>
<tr id="hotei_1"><td>2026/11/10</td><td>四半期報告書</td></tr>
<tr id="hotei_2"><td>2026/06/25</td><td>有価証券報告書</td></tr>
</tbody></table>
</div></div></div></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    """東証の画面遷移を模す。断る条件は実機のHTMLから読み取れるものに限る。"""

    always_form = False          # True で「常に検索フォームを返す」壊れた状態を再現
    log: list[str] = []

    def log_message(self, *a):   # アクセスログは出さない
        pass

    def _send(self, body: str, cookie: str | None = None):
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=UTF-8")
        self.send_header("Content-Length", str(len(raw)))
        if cookie:
            self.send_header("Set-Cookie", f"JSESSIONID={cookie}; Path=/")
        self.end_headers()
        self.wfile.write(raw)

    def _has_session(self) -> bool:
        return "JSESSIONID=" in (self.headers.get("Cookie") or "")

    def do_GET(self):
        if self.path.startswith("/tseHpFront/JJK010020Action.do"):
            self.log.append("GET 検索フォーム → フォーム＋JSESSIONID発行")
            self._send(FORM_HTML, cookie="SIM0123456789")
            return
        self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8")
        f = urllib.parse.parse_qs(body, keep_blank_values=True)
        got = {k: v[0] for k, v in f.items()}

        if self.always_form:
            self.log.append(f"POST {self.path.split('/')[-1]} → （故障再現）検索フォーム")
            self._send(FORM_HTML)
            return

        if not self._has_session():
            self.log.append("POST セッション無し → 検索フォームへ戻す")
            self._send(FORM_HTML)
            return

        if self.path.startswith("/tseHpFront/JJK010020Action.do"):
            self._do_search(got)
        elif self.path.startswith("/tseHpFront/JJK010030Action.do"):
            self._do_detail(got)
        else:
            self.send_error(404)

    def _do_search(self, got: dict[str, str]):
        if "Transition" in got and "ListShow" not in got:
            page = got.get("lstDspPg", "1")
            self.log.append(f"POST 一覧 {page}ページ目 → ページ遷移")
            self._send(list_html(int(page)))
            return
        # Show は「検索条件入力画面を表示」、Switch は「タブ切替」。
        # これらが載っていると検索は実行されない（実機HTMLのボタン定義どおり）。
        if "Show" in got:
            self.log.append("POST 検索 → Show が載っている＝検索条件入力画面を表示")
            self._send(FORM_HTML)
            return
        if "Switch" in got:
            self.log.append("POST 検索 → Switch が載っている＝タブ切替")
            self._send(FORM_HTML)
            return
        if "ListShow" not in got:
            self.log.append("POST 検索 → ListShow が無い＝検索の実行指示なし")
            self._send(FORM_HTML)
            return
        if "dspSsuPdMapOut" not in got:
            self.log.append("POST 検索 → フォームの hidden が欠けている")
            self._send(FORM_HTML)
            return

        code = (got.get("eqMgrCd") or "").strip().upper()

        # 「上場廃止会社はこちら」が立っていると現役銘柄は出てこない
        if got.get("jjHisiKbnChkbx"):
            self.log.append(f"POST 検索 {code} → 上場廃止会社のみを検索＝0件")
            self._send(NO_HIT_HTML)
            return

        if not code and not (got.get("mgrMiTxtBx") or "").strip():
            # 条件なし＝全件検索（銘柄一覧モード）
            self.log.append("POST 一覧 条件なし → 全件検索の1ページ目")
            self._send(list_html(1))
            return

        entry = BOOK.get(code)
        if entry and got.get("szkbuChkbx") and got["szkbuChkbx"] != entry[2]:
            self.log.append(f"POST 検索 {code} → 市場区分の絞り込みで除外＝0件")
            self._send(NO_HIT_HTML)
            return

        if not entry:
            self.log.append(f"POST 検索 {code} → 該当銘柄なし")
            self._send(NO_HIT_HTML)
            return

        self.log.append(f"POST 検索 {code} → 1件ヒット（gotoBaseJh('{entry[0]}')）")
        self._send(result_html(code))

    def _do_detail(self, got: dict[str, str]):
        if "BaseJh" not in got:
            self.log.append("POST 詳細 → BaseJh が無い")
            self._send(FORM_HTML)
            return
        code5 = (got.get("mgrCd") or "").strip().upper()
        hit = [c4 for c4, v in BOOK.items() if v[0] == code5]
        if not hit:
            self.log.append(f"POST 詳細 mgrCd={code5!r} → 開けない（5桁でない等）")
            self._send(FORM_HTML)
            return
        self.log.append(f"POST 詳細 mgrCd={code5} → 詳細ページ")
        self._send(detail_html(hit[0]))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_job(tickers, **opts):
    """本番と同じ形のジョブを作る（ログは画面に出す）。"""
    logs = []

    def log(level, msg):
        logs.append((level, msg))
        print(f"    [{level}] {msg}")

    return SimpleNamespace(
        tickers=list(tickers),
        opts={"sleep_min": 0.0, **opts},
        stop_flag=threading.Event(),
        log=log, logs=logs,
        total=0, done=0, rows=0, current="",
    )


def run_case(title, tickers, always_form=False, **opts):
    from core import jpxdetail

    print(f"\n{'=' * 72}\n■ {title}\n{'=' * 72}")
    Handler.always_form = always_form
    Handler.log = []

    with Server(("127.0.0.1", 0), Handler) as srv:
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}/tseHpFront"
        old = (jpxdetail._SEARCH_URL, jpxdetail._DETAIL_URL)
        jpxdetail._SEARCH_URL = f"{base}/JJK010020Action.do"
        jpxdetail._DETAIL_URL = f"{base}/JJK010030Action.do"
        try:
            job = make_job(tickers, **opts)
            sheets = jpxdetail.fetch_jpxdetail(job)
        finally:
            jpxdetail._SEARCH_URL, jpxdetail._DETAIL_URL = old
            srv.shutdown()

    print("\n  --- 模擬サーバが受け取ったもの ---")
    for line in Handler.log:
        print(f"    {line}")

    print("\n  --- 取得結果 ---")
    for name, df in sheets.items():
        print(f"    {name}: {df.shape[0]}行 × {df.shape[1]}列")
        print("      " + df.head(3).to_string().replace("\n", "\n      "))
    return sheets, list(Handler.log), job


def run_jlist_case(title, **opts):
    """銘柄一覧モード（bulk.fetch_jpx_listed）を模擬サーバで通す。

    DBは触らせない（upsert_stocks を差し替える）。
    """
    from core import bulk

    print(f"\n{'=' * 72}\n■ {title}\n{'=' * 72}")
    Handler.always_form = False
    Handler.log = []

    with Server(("127.0.0.1", 0), Handler) as srv:
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old_url = bulk.JLIST_URL
        old_upsert = bulk.store.upsert_stocks
        bulk.JLIST_URL = f"http://127.0.0.1:{port}/tseHpFront/JJK010020Action.do"
        captured = []
        bulk.store.upsert_stocks = lambda recs: (captured.extend(recs), len(recs))[1]
        try:
            job = make_job([], **opts)
            sheets = bulk.fetch_jpx_listed(job)
        finally:
            bulk.JLIST_URL = old_url
            bulk.store.upsert_stocks = old_upsert
            srv.shutdown()

    print("\n  --- 模擬サーバが受け取ったもの ---")
    for line in Handler.log:
        print(f"    {line}")
    print("\n  --- 取得結果 ---")
    for name, df in sheets.items():
        print(f"    {name}: {df.shape[0]}行 × {df.shape[1]}列")
        print("      " + df.head(5).to_string().replace("\n", "\n      "))
    return sheets, captured


def main():
    ok = True

    sheets, _log, _job = run_case("正常系: 1301 / 1301.T（接尾辞つき）/ 9999（存在しない）",
                                  ["1301", "1301.T", "9999"])
    basic = sheets.get("JPX詳細_基本情報")
    if basic is None or len(basic) != 1:
        print(f"\n  × 基本情報が1行でない（{0 if basic is None else len(basic)}行）。"
              "1301 と 1301.T を二度取っている可能性")
        ok = False
    elif list(basic["証券コード"]) != ["1301"]:
        print("\n  × 証券コードの正規化がおかしい")
        ok = False
    else:
        print("\n  ○ 1301 と 1301.T を同一銘柄として一度だけ取得し、9999 は該当なしで処理された")

    for key, want in (("JPX詳細_適時開示", 2), ("JPX詳細_法定開示", 2),
                      ("JPX詳細_開示ファイル", 3)):
        got = len(sheets.get(key, []))
        if got != want:
            print(f"  × {key} が {got}行（想定 {want}行）")
            ok = False
    if ok:
        print("  ○ 適時開示・法定開示・開示ファイルも想定どおりの行数")

    _s, _log, job = run_case("故障再現: サーバが常に検索フォームを返す",
                             ["1301", "7203", "130A", "1301", "1301"],
                             always_form=True)
    msgs = [m for _l, m in job.logs]
    if not any("検索が成立していません" in m for m in msgs):
        print("\n  × 検索フォーム戻りを検知できていない（該当なしと誤認している）")
        ok = False
    elif job.done >= 5:
        print(f"\n  × 全{job.done}銘柄ぶん往復してしまった（早めに止まるべき）")
        ok = False
    else:
        print(f"\n  ○ {job.done}銘柄で停止し「検索が成立していません」と報告した"
              "（5銘柄ぶん往復しない）")

    _s, recs = run_jlist_case("銘柄一覧: 条件なしの全件検索（2件/ページ × 2ページ）",
                              jlist_per_page=2, jlist_max_pages=5)
    codes = sorted(r["code"] for r in recs)
    if codes != sorted(BOOK):
        print(f"\n  × 銘柄マスターへ渡ったコードが {codes}（想定 {sorted(BOOK)}）")
        ok = False
    else:
        print(f"\n  ○ 全{len(codes)}銘柄がページ送りを含めて取得できた: {codes}")

    print(f"\n{'=' * 72}")
    print("結果:", "すべて想定どおり" if ok else "想定と違う点あり（上記 × を参照）")
    print("=" * 72)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
