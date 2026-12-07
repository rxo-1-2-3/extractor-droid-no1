"""東証(tseHpFront)の挙動を模したローカルサーバで JPX の取得を通しで試す。

なぜ必要か
----------
JPXへ実際に繋がない環境でも、リクエストの組み立て方（送信先・ListShow・
hidden引き継ぎ・送ってはいけない項目）と、返ってきたHTMLの解析が
正しいかを確かめられるようにする。全銘柄が0件になった過去の原因は
どれもここで、本番で1回試すまで分からなかった。

この試験が返すHTMLは4つとも実機が返した本物
----------------------------------------------
  jpx_simple_search_form.html … 検索条件入力「簡易検索」(JJK010010Form)
  jpx_search_form.html        … 検索条件入力「詳細検索」(JJK010020Form)
  jpx_result_list.html        … 検索結果一覧(JJK010030Form・総4449件)
  jpx_detail_1301.html        … 上場会社詳細(JJK010040Form・極洋)

推測が残るのは「どの入力に対してどの画面を返すか」という模擬サーバの
判断だけで、その判断も実機HTMLのボタン定義（Show / ListShow / Switch /
Transition / BaseJh）から読み取れるものに限っている。
なお一覧は実機の1ページ目そのものなので、コード検索でも10件返る。
実機は1件に絞られるはずで、そこは本物と違う。

使い方:
    python tools/simulate_jpx.py
"""

from __future__ import annotations

import http.server
import pathlib
import re
import socketserver
import sys
import threading
import urllib.parse
from types import SimpleNamespace

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

FIX = pathlib.Path(__file__).resolve().parent.parent / "tests" / "fixtures"


def _fix(name):
    return (FIX / name).read_text(encoding="utf-8")


SIMPLE_FORM_HTML = _fix("jpx_simple_search_form.html")
DETAIL_FORM_HTML = _fix("jpx_search_form.html")
RESULT_HTML = _fix("jpx_result_list.html")
DETAIL_HTML = _fix("jpx_detail_1301.html")

# 一覧(実機)に載っている5桁コード。模擬の台帳はここから作る。
BOOK = dict(re.findall(r"gotoBaseJh\('([0-9A-Za-z]{5})', '([0-9])'\)", RESULT_HTML))
HAS_DETAIL = "13010"          # 詳細ページを持っているのは極洋だけ

NO_HIT_HTML = """<html><head><title>東京証券取引所　東証上場会社情報サービス</title></head>
<body><div id="pagelayout"><div id="bodycontents"><div class="pagecontents">
<h2 class="fontsizeM">検索結果</h2>
<p class="fontsizeS">該当する銘柄がありませんでした。</p>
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
        if self.path.startswith("/tseHpFront/JJK010010Action.do"):
            self.log.append("GET 簡易検索 → フォーム＋JSESSIONID発行")
            self._send(SIMPLE_FORM_HTML, cookie="SIM0123456789")
        elif self.path.startswith("/tseHpFront/JJK010020Action.do"):
            self.log.append("GET 詳細検索 → フォーム＋JSESSIONID発行")
            self._send(DETAIL_FORM_HTML, cookie="SIM0123456789")
        else:
            self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8")
        got = {k: v[0] for k, v in
               urllib.parse.parse_qs(body, keep_blank_values=True).items()}

        if self.always_form:
            self.log.append("POST → （故障再現）検索フォーム")
            self._send(SIMPLE_FORM_HTML)
            return

        if not self._has_session():
            self.log.append("POST セッション無し → 検索フォームへ戻す")
            self._send(SIMPLE_FORM_HTML)
            return

        if "JJK01001" in self.path or "JJK01002" in self.path:
            self._do_search(got)
        elif "JJK010030" in self.path:
            self._do_result(got)
        else:
            self.send_error(404)

    def _do_search(self, got: dict[str, str]):
        # Show は「検索条件入力画面を表示」、Switch は「タブ切替」。
        # これらが載っていると検索は実行されない（実機HTMLのボタン定義どおり）。
        if "Show" in got:
            self.log.append("POST 検索 → Show が載っている＝検索条件入力画面を表示")
            self._send(SIMPLE_FORM_HTML)
            return
        if "Switch" in got:
            self.log.append("POST 検索 → Switch が載っている＝タブ切替")
            self._send(DETAIL_FORM_HTML)
            return
        if "ListShow" not in got:
            self.log.append("POST 検索 → ListShow が無い＝検索の実行指示なし")
            self._send(SIMPLE_FORM_HTML)
            return
        if "dspSsuPdMapOut" not in got:
            self.log.append("POST 検索 → フォームの hidden が欠けている")
            self._send(SIMPLE_FORM_HTML)
            return
        if got.get("jjHisiKbnChkbx"):
            self.log.append("POST 検索 → 上場廃止会社のみを検索＝0件")
            self._send(NO_HIT_HTML)
            return
        if got.get("szkbuChkbx"):
            self.log.append(f"POST 検索 → 市場区分{got['szkbuChkbx']}で絞り込み＝0件")
            self._send(NO_HIT_HTML)
            return

        code = (got.get("eqMgrCd") or "").strip().upper()
        if not code and not (got.get("mgrMiTxtBx") or "").strip():
            self.log.append("POST 検索 条件なし → 全件検索の一覧(4449件)")
            self._send(RESULT_HTML)
            return
        if any(c5.startswith(code) for c5 in BOOK):
            self.log.append(f"POST 検索 {code} → 一覧を返す")
            self._send(RESULT_HTML)
            return
        self.log.append(f"POST 検索 {code} → 該当銘柄なし")
        self._send(NO_HIT_HTML)

    def _do_result(self, got: dict[str, str]):
        if "Transition" in got:
            page = got.get("lstDspPg", "1")
            self.log.append(f"POST 一覧 {page}ページ目 → ページ遷移")
            self._send(RESULT_HTML)
            return
        if "BaseJh" not in got:
            self.log.append("POST 一覧 → BaseJh も Transition も無い")
            self._send(SIMPLE_FORM_HTML)
            return
        code5 = (got.get("mgrCd") or "").strip().upper()
        if code5 == HAS_DETAIL:
            self.log.append(f"POST 詳細 mgrCd={code5} jjHisiFlg={got.get('jjHisiFlg')}"
                            " → 上場会社詳細(基本情報)")
            self._send(DETAIL_HTML)
            return
        if code5 in BOOK:
            self.log.append(f"POST 詳細 mgrCd={code5} → 詳細を持っていない（一覧を返す）")
            self._send(RESULT_HTML)
            return
        self.log.append(f"POST 詳細 mgrCd={code5!r} → 開けない（5桁でない等）")
        self._send(SIMPLE_FORM_HTML)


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


def _serve():
    srv = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _report(sheets):
    print("\n  --- 取得結果 ---")
    for name, df in sheets.items():
        print(f"    {name}: {df.shape[0]}行 × {df.shape[1]}列")
        head = df.head(3).to_string(max_colwidth=36)
        print("      " + head.replace("\n", "\n      "))


def _log_dump():
    print("\n  --- 模擬サーバが受け取ったもの ---")
    for line in Handler.log:
        print(f"    {line}")


def run_detail_case(title, tickers, always_form=False, **opts):
    from core import jpxdetail

    print(f"\n{'=' * 72}\n■ {title}\n{'=' * 72}")
    Handler.always_form = always_form
    Handler.log = []
    srv = _serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}/tseHpFront"
    old = (jpxdetail._SEARCH_URL, jpxdetail._DETAIL_URL)
    jpxdetail._SEARCH_URL = f"{base}/JJK010010Action.do"
    jpxdetail._DETAIL_URL = f"{base}/JJK010030Action.do"
    try:
        job = make_job(tickers, **opts)
        sheets = jpxdetail.fetch_jpxdetail(job)
    finally:
        jpxdetail._SEARCH_URL, jpxdetail._DETAIL_URL = old
        srv.shutdown()
    _log_dump()
    _report(sheets)
    return sheets, job


def run_jlist_case(title, **opts):
    """銘柄一覧モードを模擬サーバで通す。DBは触らせない。"""
    from core import bulk

    print(f"\n{'=' * 72}\n■ {title}\n{'=' * 72}")
    Handler.always_form = False
    Handler.log = []
    srv = _serve()
    base = f"http://127.0.0.1:{srv.server_address[1]}/tseHpFront"
    old = (bulk.JLIST_URL, bulk.JLIST_RESULT_URL, bulk.store.upsert_stocks)
    bulk.JLIST_URL = f"{base}/JJK010010Action.do"
    bulk.JLIST_RESULT_URL = f"{base}/JJK010030Action.do"
    captured = []
    bulk.store.upsert_stocks = lambda recs: (captured.extend(recs), len(recs))[1]
    try:
        job = make_job([], **opts)
        sheets = bulk.fetch_jpx_listed(job)
    finally:
        bulk.JLIST_URL, bulk.JLIST_RESULT_URL, bulk.store.upsert_stocks = old
        srv.shutdown()
    _log_dump()
    _report(sheets)
    return sheets, captured, job


def main():
    bad = []

    # ── 1. JPX詳細の正常系 ───────────────────────────────────────────────
    sheets, _job = run_detail_case(
        "JPX詳細 正常系: 1301 / 1301.T（接尾辞つき）/ 9999（存在しない）",
        ["1301", "1301.T", "9999"])

    basic = sheets.get("JPX詳細_基本情報")
    if basic is None or len(basic) != 1:
        bad.append(f"基本情報が1行でない（{0 if basic is None else len(basic)}行）")
    else:
        row = basic.iloc[0]
        for key, want in (("証券コード", "1301"), ("銘柄名", "極洋"),
                          ("ISINコード", "JP3257200000"), ("市場区分", "プライム"),
                          ("代表者氏名", "井上 誠")):
            if str(row.get(key)) != want:
                bad.append(f"基本情報の{key}が {row.get(key)!r}（想定 {want!r}）")
        if len(basic.columns) < 25:
            bad.append(f"基本情報の項目が{len(basic.columns)}個（実機は31個ほど）")

    for key, want in (("JPX詳細_適時開示", 137), ("JPX詳細_縦覧書類", 27),
                      ("JPX詳細_法定開示", 75), ("JPX詳細_ガバナンス", 6),
                      ("JPX詳細_開示ファイル", 235)):
        got = len(sheets.get(key, []))
        if got != want:
            bad.append(f"{key} が {got}行（実機のページからは {want}行）")

    # ── 2. 詳細が返らない場合 ───────────────────────────────────────────
    _s, job = run_detail_case("JPX詳細 異常系: 一覧に居るが詳細が返らない(1305)", ["1305"])
    if not any("詳細ページが返ってきませんでした" in m for _l, m in job.logs):
        bad.append("詳細が返らないのに成功扱いしている")

    # ── 3. 検索フォームに戻される場合 ───────────────────────────────────
    _s, job = run_detail_case("JPX詳細 故障再現: サーバが常に検索フォームを返す",
                              ["1301", "1305", "1306", "1308", "1309"],
                              always_form=True)
    if not any("検索が成立していません" in m for _l, m in job.logs):
        bad.append("検索フォーム戻りを検知できていない")
    elif job.done >= 5:
        bad.append(f"全{job.done}銘柄ぶん往復してしまった")

    # ── 4. 銘柄一覧 ─────────────────────────────────────────────────────
    _s, recs, job = run_jlist_case("銘柄一覧: 条件なしの全件検索（10件/ページ）",
                                   jlist_per_page=10, jlist_max_pages=3)
    codes = sorted({r["code"] for r in recs})
    want = sorted({c5[:4] for c5 in BOOK})
    if codes != want:
        bad.append(f"銘柄マスターへ渡ったコードが {codes}（想定 {want}）")
    if not any("総4449件" in m for _l, m in job.logs):
        bad.append("一覧ページの総件数(souKnsu=4449)を読めていない")

    print(f"\n{'=' * 72}")
    if bad:
        print("結果: 想定と違う点あり")
        for b in bad:
            print(f"  × {b}")
    else:
        print("結果: すべて想定どおり")
    print("=" * 72)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
