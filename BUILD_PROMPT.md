# Quant Sniper Engine PRO ── ゼロから作るための構築プロンプト（AI向け・完全版）

このファイル1枚を渡せば、どんなAIでもこのツールを**最初から作れる**ように書いた指示書です。
仕様の全一覧（JPX取得先48件・設定23キーの完全表など）は同梱の `SPEC_PROMPT.md` に載っています。
**この構築プロンプトは「作る順番・各部品の契約・過去に踏んだ罠の回避策」を示します。**
細かい数値の完全な一覧が要るところは「`SPEC_PROMPT.md` 第○章のとおり」と指しています。両方を渡してください。

---

## 第0章 あなた（AI）への指示（最初に必ず読む）

あなたは Python / Flask / スクレイピングに詳しいエンジニアです。次を必ず守って、このツールを**ゼロから作ります**。

1. **第1章「理念」に反する作りは絶対にしない。** 速さのための並列化や待機下限の短縮はしない。
2. コードは省略しない。「...」「以下同様」と書かず、動く形で全部出す。
3. ファイル名・関数名・列名・APIのパス・設定キーは、この文書と `SPEC_PROMPT.md` の名前を**一字一句そのまま**使う。
4. 第7章「過去に踏んだ罠」に書いた**旧手法は実装しない**。必ず「解決策」の側を実装する。
5. 各ステップを作ったら、その場で小さくテストしてから次へ進む。
6. 全部できたら `python tools/factcheck.py` を実行し「不一致 0」を確認する。
7. 分からないことは推測で埋めず「分からない」と書き、何を確認すればよいか書く。

---

## 第1章 理念（最優先。作りのすべてがこれに従う）

Webからデータを集めるツール。**相手のサイトに迷惑をかけないことを、速さより優先する。**

| # | 理念 | 実装で守ること |
|---|---|---|
| 1 | 相手サーバーを壊さない | 1アクセスごとに必ず待つ。下限 **1.5秒**（`SLEEP_FLOOR`、UIから短くできない）。**並列化しない**（スレッド・非同期・複数タブ・複数ページ同時は禁止）。アクセス制限を検知したら止まる |
| 2 | 公式配布物はスクレイピングしない | 日証金・JPX・PTSは配布ファイルを直接DLする。画面解析は最後の手段 |
| 3 | データを失わない | 1ページ取るごとにSQLiteへ即コミット。最後にまとめて保存する作りにしない |
| 4 | 二度取りしない | DBにある日付は取りに行かない。最新分を持っていればページを開く前にスキップ |
| 5 | ローカル完結 | `127.0.0.1` のみ。外部送信・クラウド連携・ログイン機能を作らない |

---

## 第2章 完成形の姿（これができたら完成）

日本株のデータを集め、ローカルSQLiteに貯め、Excel/CSV/Parquetに出すツール。`python app.py` → ブラウザで `http://127.0.0.1:5000`。CLI（`cli.py`）でも同じ操作ができる。対象は東証上場 約4,441銘柄（内国株 3,707）。

できること：Yahooから最新指標・株価履歴・信用残高履歴を取る／日証金CSVを一括DL／JPX・JSDAの配布物・HTML表・PDFを一括DLして1枚に横結合／Japannext PTSでランキング／集めたデータを証券コードで横結合／銘柄検索・絞り込み／手持ちCSV・Excel・旧DBの注入／定時自動実行。

---

## 第3章 技術スタックと依存

- Python **3.11〜3.13 推奨**（作者は3.14。pandas 3.0 + xlrd の .xls 読み取りだけ要注意＝第7章#22）
- ライブラリ（`requirements.txt`）：`flask>=3.0` / `pandas>=2.0` / `openpyxl>=3.1` / `beautifulsoup4>=4.12` / `playwright>=1.40` / `schedule>=1.2` / `pyarrow>=14.0` / `pdfplumber>=0.11` / `lxml` / `xlrd==1.2.0`
- 導入：`pip install -r requirements.txt` → `playwright install chromium`

---

## 第4章 作るファイル（全体ツリー）

```
quant_sniper/
├── app.py                 Flask本体。画面とAPIの入口。業務処理は書かない
├── cli.py                 コマンドと定時自動実行の入口
├── requirements.txt
├── README.md
├── SPEC_PROMPT.md         保守用の完全仕様書（別ファイル。参照する）
├── BUILD_PROMPT.md        この構築プロンプト
├── core/
│   ├── __init__.py        空
│   ├── settings.py        理念の数値・MODES・列定義・設定の読み書き
│   ├── utils.py           コード整形・数値変換・日付・営業日・待ち時間・Excel読取
│   ├── store.py           SQLiteのすべての読み書き
│   ├── jobs.py            実行中ジョブ（状態・ログ・進捗）
│   ├── runner.py          実行制御・WAF検知・打ち切り・クラッシュ復帰
│   ├── browser.py         Playwright管理（待ち方・作り直し・通信横取り）
│   ├── extract.py         表→JSON→DOM の自動切替と列の取り違え検証
│   ├── scrapers.py        Yahoo 3モード。アクセス前スキップ
│   ├── bulk.py            日証金・JPX・PTSの一括DL
│   ├── jpxsources.py      JPX/JSDA取得先レジストリ（1行足せば増える）
│   ├── pdfparse.py        JPXのPDFを表にする
│   ├── merge.py           証券コードで横結合
│   ├── exporter.py        Excel/CSV/Parquet出力・シート分割
│   ├── stocklist.py       銘柄マスター読取
│   └── importer.py        手持ちデータ注入
├── templates/
│   └── index.html         画面（HTML/CSS/JSが1ファイル）
├── tools/
│   └── factcheck.py       仕様書とコードの食い違い検査
├── data/
│   ├── .gitkeep
│   └── stocks_seed.xlsx   初回起動で取り込む銘柄マスター
└── output/
    ├── .gitkeep
    └── raw/
```
Pythonファイルは合計19個（`app.py`・`cli.py`・`tools/factcheck.py`・`core/`の16）。

---

## 第5章 作る順番（各ステップで作って→テスト）

依存の下から積む。上の層は下の契約だけを使う。

1. **`core/settings.py`** … `SLEEP_FLOOR=1.5`、`WAF_BACKOFF=(60,180,600)`、`WAF_MARKERS`、`MODES`（第6章）、列定義、`DEFAULT_SETTINGS`（`SPEC_PROMPT.md` 第12章の23キーそのまま）、`load_settings/save_settings`（`sleep_min` は1.5未満を弾く）
2. **`core/utils.py`** … `normalize_ticker`／`bare_code`／`to_num`／日付／`is_business_day`／`expected_price_date`／`expected_margin_date`／`guard_sleep`（下限1.5）／`jitter`／`read_excel_bytes`（.xlsはxlrd直読み＝第7章#22）／シート名整形。→ ここで関数を単体テスト
3. **`core/store.py`** … 7テーブル作成（第6章）と読み書き。1件ごとコミット。`merge_database` はATTACHを使わず読み取り専用で開く。→ 一時DBでテスト
4. **`core/jobs.py`** … `Job`（state・logs・進捗・`snapshot()`）
5. **`core/exporter.py`** … Excel/CSV/Parquet出力、シート名31字・禁止文字対策
6. **`core/extract.py`** … 3方式（table/json/dom）と列検証と `Chain`。→ **偽のHTMLで先にテスト**（第7章#9・信用残の罠）
7. **`core/browser.py`** … `BrowserSession`（`goto(url,kind)`・待ち方切替・`recycle`・`_on_response`横取り）
8. **`core/scrapers.py`** … `scrape_daily/price_history/margin_history` と `SCRAPERS`。アクセス前スキップ・時間上限。→ **1銘柄で試してから**増やす
9. **`core/runner.py`** … 銘柄ループ・休憩・WAF 60/180/600・連続失敗打ち切り・クラッシュ復帰・抽出方式内訳ログ
10. **`app.py`** … API18本（第6章）。入力チェックだけして処理は core に委譲
11. **`templates/index.html`** … 画面。モードのボタンは `/api/settings` が返す `MODES` から自動生成
12. **`core/stocklist.py`** … 銘柄マスター読取（JPX形式・2列形式）
13. **`core/bulk.py`・`core/jpxsources.py`・`core/pdfparse.py`** … 一括DL（第6章の取得先契約、`SPEC_PROMPT.md` 第9章の48件）
14. **`core/merge.py`** … 横結合（見出しを上から20行走査＝第7章#17）
15. **`core/importer.py`** … 手持ちデータ注入
16. **`cli.py`** … サブコマンド5つ（第6章）
17. **`tools/factcheck.py`** … 仕様書とコードの照合。最後に「不一致 0」

---

## 第6章 各部品の契約（この名前・形をそのまま使う）

### モード `MODES`（`settings.py`。UIとバックエンドの唯一の正）
`daily`・`price_history`・`margin_history`（engine=browser、銘柄要）／`pts`・`taisyaku`・`jpx`（engine=bulk、銘柄不要）／`merge`（engine=local）。各エントリは `label / desc / engine / tickers(bool) / period(bool) / sec_per_item`。詳細表は `SPEC_PROMPT.md` 第5章。

### モードの処理関数の形
- browser系：`def 関数(sess, ticker, job) -> list[dict]`。ページは `sess.goto(URL, kind)` で開く（kind は "price"/"margin"/"top"）。`core/scrapers.py` の `SCRAPERS` に登録。
- bulk系：`def 関数(job) -> dict[シート名, DataFrame]`。`core/bulk.py` の `BULK` に登録。

### データベース（SQLite・`data/quantsniper.db`）
書き込みは必ず `store.py` を通す。

| テーブル | 主キー | 列 |
|---|---|---|
| `prices` | code,date | open,high,low,close,volume,adj_close,updated_at |
| `margins` | code,date | sell,buy,sell_wow,buy_wow,ratio,updated_at |
| `indicators` | code,date | name,payload(JSON),updated_at |
| `stocks` | code | name,market,sector33,sector17,scale,listed_on,updated_at |
| `bulk_files` | id | source,sheet,path,rows,fetched_on,fetched_at |
| `jobs` | id | mode,state,total,done,rows,started_at,finished_at,file,note |
| `failures` | （なし） | job_id,code,reason,at |

### API（`app.py`・全18本）
`/`／`/api/parse-file`／`/api/start`／`/api/status/<id>`／`/api/stop/<id>`／`/api/retry-failed/<id>`／`/api/download/<id>`／`/api/jobs`／`/api/db/summary`／`/api/db/export`／`/api/db/import`／`/api/db/coverage`／`/api/stocks/import`／`/api/stocks/search`／`/api/stocks/facets`／`/api/stocks/all`／`/api/settings`(GET)／`/api/settings`(POST)。送受の形は `SPEC_PROMPT.md` 第10章。

### CLI（`cli.py`・サブコマンド5つ）
`run`／`export`／`stocks`／`import`／`schedule`。オプションは `SPEC_PROMPT.md` 第11章。**引数を読んでからDBを作る**（`--help` だけでDBを作らない＝第7章#21）。

### 規格
- 証券コード整形：正規表現 `^(?:\d{3}[0-9A-Z]|\d{5})$` に当たるものへ `.T` を付ける（`7203`→`7203.T`、`130A`→`130A.T`、`25935`→`25935.T`）。**この正規表現は `utils.py`・`merge.py`・`index.html` の3か所に同じものを置く。** DB保存時は `.T` を外す（`bare_code`）。
- 日付：DB内は `YYYY-MM-DD`。読み込みは `2026/9/18`・`20260918`・`2026-09-18` を受ける。
- 数値：`1,234億円`→123400000000 のように**単位を掛けて**数値化。`---`・空は None。

### 取得先の要点（完全版は `SPEC_PROMPT.md` 第9章）
- Yahoo：最新 `/quote/<code>`、株価履歴 `/quote/<code>/history?page=n`、信用残 `/quote/<code>/history?styl=margin&page=n`。**信用残の表はJSが後から出す**ので、見出し名（「売残」等）で表の種類を必ず検証（第7章#5・#9）。
- 日証金：`download_info.json` で当日ファイルを探し、無ければ `zandaka.csv` など4つの固定URL。CSVは「一番列の多い行」を見出しにする。
- JPX：DLリンクは文字が無くアイコン画像だけ。**href のファイル名パターン（正規表現）**で特定し `urllib.parse.urljoin` で絶対URL化。ファイル名の日付で最新を選ぶ。証券コード列を持つ表は横結合、持たない表は個別シート。取得先48件は `jpxsources.py`。
- PTS：配布物は JSON でなく JavaScript の文（`mdata[i]=[...]`）。専用パーサで読む。前日終値が無いので騰落率は「始値比」。

---

## 第7章 過去に踏んだ罠と、必ず実装する解決策

**開発記録で実際に踏んだ罠。旧手法は実装せず、必ず「解決策」を実装すること。** ⚠️は「今の完成版で方針が変わった＝旧手法を採らない」もの。

| # | 罠 | 実装する解決策 |
|---|---|---|
| 1 | GAS単体ではSPA描画とGoogle IPのBot判定で失敗 | **ローカルPC + Playwright** で取る（GAS・スプレッドシート構成は採らない） |
| 2 | ページ数の暴走 | `max_pages`（既定60）＋期間・最新日ストッパーで打ち切る |
| 3 | コード照合が空白でずれる | 取り込み時に `.replace(".T","").strip()`（`bare_code`） |
| 4 | requests が1ページ目に固執（`?page=2` 無視） | **Playwright** で開く（requests単体で時系列は取らない） |
| 5 | 日足へ強制リダイレクト | 正しい `styl=margin` を使い、**見出しで信用残の表かを検証**（位置だけで読まない） |
| 6 | Bot検知で表が出ない | 実在UA・`--disable-blink-features=AutomationControlled`・1440x900。**ただし検知回避目的のCookie削除やIP変更はしない（理念1）** |
| 7 | StaleElement（裏で再描画） | クラッシュ扱いで**作り直して同一銘柄を1回だけ再試行** |
| 8 | 最終ページ超過で同じデータの無限ループ | 先頭日付の比較＋DB最新日到達で打ち切り（差分取得） |
| 9 | 表構造が9列→6列・spanの入れ子 | **タグに頼らず、見出し名で列を対応づけ、列の取り違えを検証**（高値<安値・範囲外・残高が負→その方式は失敗扱い） |
| 10 | 会社名に「(株)」等が混入 | 正規表現でクリーニング |
| 11 | PyInstaller が AppLocker で起動拒否 | **exe化しない**（必要なら `.bat` から `python` を呼ぶ。第14章の判断） |
| 12 | バッチのパス文字化け | （exe化しない方針なので該当時のみ）`chcp 65001` ＋ `cd /d` |
| 13 | `.wdm` ロック干渉 | Playwright管理なので該当せず（Seleniumドライバは使わない） |
| ⚠️爆弾1 | 旧解決策は `networkidle` 待機 | **採らない。** Yahooは広告通信が止まらずタイムアウトする。**「目的の表が出るまで待つ」**を基本にし、5回続けてタイムアウトしたら固定1.2秒へ。`networkidle` は既定OFFの実験オプションとしてだけ残す（`SPEC_PROMPT.md` 第19章） |
| 爆弾2 | ノイズ・広告行で IndexError | 日付フォーマット一致（`^\d{4}/\d{1,2}/\d{1,2}$`）の行だけ通す。範囲外参照はしない |
| ⚠️爆弾3 | 旧解決策は「50銘柄ごと再起動でBAN検知スコアもリセット」 | 作り直しは**メモリ解放と異常復帰のためだけ**。検知回避に使わない（理念1）。既定 `recycle_every=50` |
| ⚠️API傍受 | 旧文書「JSON傍受でパースエラー完全ゼロ」 | JSONは**3方式のうちの1つ**。表と1回突き合わせ、食い違えばそのジョブでJSONを止める（過信しない） |
| 17 | JPX配布Excelが横結合されない | 見出しを上から20行走査して「コード」を含む行を見出しにする（`merge._find_header`） |
| 21 | `cli.py --help` でDBができる | 引数を読んでから `init_db()` |
| 22 | pandas 3.0 で .xls が読めない | `read_excel` を通さず `xlrd.open_workbook` を直接呼ぶ（`utils.read_excel_bytes`）。bulk・stocklist・importer 全経路をこれに統一 |

そのほかの既知バグと対策の全リストは `SPEC_PROMPT.md` 第15章（#1〜#30）。

---

## 第8章 検知（WAF）に引っかからないための正攻法

回避テクニックではなく「行儀よくすること」。これ以外は実装しない。
1. 1.5秒以上の間隔＋ゆらぎ（`sleep_min/max`、下限は破れない）
2. 50銘柄ごとの休憩（`bulk_every/bulk_sleep`）
3. アクセス前スキップ・差分取得で総アクセスを減らす
4. 自然なブラウザ指紋（実在UA・自動化フラグ隠し・日本語ロケール）
5. 制限を受けたら素直に止まる（粘らない）

**やらない：** 待機下限の短縮、並列化、プロキシ・IP変更、検知回避目的のCookie削除、WAF後の続行、`host="0.0.0.0"`、外部送信。（理念1・5違反。`SPEC_PROMPT.md` 第19章に理由）

---

## 第9章 完成チェック

すべて作り終えたら、`quant_sniper` フォルダで：
```
python tools/factcheck.py
```
「不一致 0」が出れば、仕様書とコードが一致している。出ないところは、名前・数値・テーブル列・設定キーを `SPEC_PROMPT.md` に合わせて直す。**目視で確認したことにしない。** 本物のサイトで動くかは別問題で、`SPEC_PROMPT.md` 第16章「未確認」の手順で確かめる。
