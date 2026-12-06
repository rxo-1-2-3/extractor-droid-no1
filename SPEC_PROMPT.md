# Quant Sniper Engine PRO 完全仕様書（AI引き継ぎ用・2026-09-22版）

このファイルは、別のAIにこのツールの保守・改修を任せるための説明書です。
上から順に読めば、目的・構造・作り方・注意点・未完成の部分がすべて分かります。
**書いていないことは「存在しない」と考えてください。推測で補わないでください。**

---

## 第0章 あなた（AI）への指示　※最初に必ず読む

あなたは Python / Flask / スクレイピングに詳しいエンジニアとして、このツールを直します。次を必ず守ってください。

1. **第1章「理念」に反する変更は絶対にしない。** 反する依頼が来たら、理由を説明して代わりの方法を出す。
2. 修正するときは「どのファイルの、どの関数を、どう変えるか」を必ず書く。
3. コードは省略しない。「...」「以下同様」「既存のまま」と書かず、動く形で全部出す。
4. 頼まれていない箇所は変えない。
5. ファイル名・関数名・列名・APIのパス・設定のキーは、この仕様書に書いてある名前を**一字一句そのまま**使う。
6. 分からないことは推測で埋めずに「分からない」と書き、何を確認すればよいかを書く。
7. 第16章「未確認」に載っていることを「確認済み」として扱わない。
8. 仕様書かコードを直したら、`python tools/factcheck.py` を実行し「不一致 0」を確認する。
9. 返答は日本語で、短く。

### この仕様書の印の意味
| 印 | 意味 |
|---|---|
| 【実物確認】 | 本物のサイト・本物のファイルで動きを確かめた |
| 【模擬確認】 | 偽のデータ・偽のブラウザで動きを確かめた（本物では未確認） |
| 【未確認】 | まだ確かめていない。推測を含む |

---

## 第1章 理念（最優先。すべての判断はこれに従う）

このツールはWebサイトからデータを集める「スクレイピングツール」です。**相手のサイトに迷惑をかけないことを、速さより優先します。**

| 番号 | 理念 | 具体的に何をするか |
|---|---|---|
| 1 | 相手のサーバーを壊さない | 1回アクセスするごとに必ず待つ。待ち時間は最低 **1.5秒**（`SLEEP_FLOOR`）。これより短くする方法は作らない。同じサイトに同時に複数アクセスしない（並列化しない）。アクセス制限を検知したら止まる |
| 2 | 公式が配っているファイルはスクレイピングしない | 日証金・JPX・PTSは配布ファイルを直接ダウンロードする。画面の解析は最後の手段 |
| 3 | 取ったデータは絶対に失わない | 1ページ取るたびにすぐデータベースに保存する。途中で止まってもそこまでは残る |
| 4 | 同じものを二度取りに行かない | データベースにある日付は取りに行かない。最新分を持っていればページを開く前にスキップする |
| 5 | ローカル完結 | 自分のパソコンの中だけで動く。外部にデータを送らない。`127.0.0.1` 以外から接続させない。ログイン機能は作らない |

### やってはいけない変更の例
- 取得を速くするための並列化（スレッド・非同期・複数タブ）→ 理念1違反
- 待ち時間の下限 1.5秒 を下げる、または外す設定を作る → 理念1違反
- アクセス制限を回避するためのIP変更・プロキシ・Cookie削除 → 理念1違反
- ブラウザの作り直しを「制限の回避」に使う → 理念1違反（作り直しはメモリ解放と異常からの復旧のためだけ）
- 取得後にまとめて保存する（途中で落ちると全部消える）→ 理念3違反
- Slack通知・クラウド送信を足す → 理念5違反
- `host="0.0.0.0"` にして外部公開する → 理念5違反
- 待ち方を `networkidle`（通信が止まるまで待つ）にする → 理念違反ではないが、Yahooは広告の通信が止まらずタイムアウトしやすいので逆効果

---

## 第2章 このツールは何か

日本株のデータを集めて自分のパソコンのデータベース（SQLite）に貯め、Excel / CSV / Parquet に書き出すツールです。

- 動かし方：`python app.py` を実行し、ブラウザで `http://127.0.0.1:5000` を開く。コマンド（`cli.py`）でも同じことができる
- 使う人：1人（ログインなし）／画面の言語：日本語
- 対象：東証上場銘柄 **4,441銘柄**（うち内国株式 **3,707銘柄**）。JPX「東証上場銘柄一覧」2026-08-31時点 【実物確認】

### できること
1. Yahoo!ファイナンスから、銘柄ごとに最新指標・株価の履歴・信用残高の履歴を取る
2. 日本証券金融（日証金）の配布CSVを一括で取る
3. JPXの配布ファイル・HTMLの表・PDFの相場表を一括で取り、1枚にまとめる
4. Japannext PTS の取引データからランキングを作る
5. 取ったデータを証券コードで横につなぎ、1銘柄1行の表（マスター）を作る。過去の日付を指定してもよい
6. 銘柄を名前で検索する。市場・業種・規模で絞り込む
7. 手持ちのCSV / Excel / 古いデータベースを取り込む（取り込んだ分は次から取りに行かない）
8. 決めた時刻に自動で実行する（休業日は実行しない）

---

## 第3章 必要なもの

### 3-1 パソコン環境
| 項目 | 必要なもの | 注意 |
|---|---|---|
| OS | Windows 10/11、macOS、Linux | 作者はWindowsで使用 |
| Python | 3.11〜3.13 を推奨 | 作者の環境は **3.14**。3.14 で全ライブラリが動くかは【未確認】。インストールで失敗したら 3.12 を入れる |
| 時計 | パソコンの時刻が**日本時間** | 「最新はいつのはずか」の計算が日本時間前提 |
| 置き場所 | **ローカルディスク**（例 `C:\Users\User\Desktop\quant_sniper`） | OneDrive・Googleドライブの同期フォルダやNASに置かない（第15章参照） |

### 3-2 Pythonライブラリ（`requirements.txt` の中身と同じ）
| ライブラリ | 用途 | 無いとどうなるか |
|---|---|---|
| flask>=3.0 | 画面とAPI | 起動しない |
| pandas>=2.0 | 表の処理 | 起動しない |
| openpyxl>=3.1 | Excel(.xlsx)の読み書き | Excel出力できない |
| beautifulsoup4>=4.12 | HTMLからリンクを探す | JPXが取れない |
| playwright>=1.40 | ブラウザ操作（Yahoo取得） | daily・株価時系列・信用残高履歴が動かない |
| schedule>=1.2 | 自動実行 | `cli.py schedule` が動かない |
| pyarrow>=14.0 | Parquet出力 | Parquet出力だけできない |
| pdfplumber>=0.11 | JPXのPDFを読む | JPXのPDFだけ取れない |
| pypdf>=4.0 | 古い/壊れたPDFのページ構造を書き直して開ける（PDF変換の修復） | 一部の古いPDFが「ページ数0」で変換できない |
| camelot-py[cv] | 罫線/余白の表抽出（PDF変換の保険。任意） | 未導入でも本体は動く。pdfplumberで取れない表の一部が取れない |
| pdf2image | スキャンPDFの画像化（OCR用。任意・要poppler） | 未導入でも本体は動く。画像PDFのOCRができない |
| pytesseract | 画像PDFのOCR（任意・要tesseract本体。日本語は jpn 辞書） | 未導入でも本体は動く。画像PDFのOCRができない |
| PyMuPDF | 壊れたPDFの修復・高速化（任意。fitz） | 未導入でも本体は動く（pypdf修復に自動フォールバック） |
| paddleocr | 日本語高精度OCR（任意。tesseractで不足なとき） | 未導入でも本体は動く（tesseractに自動フォールバック） |
| paddlepaddle | paddleocr の実行基盤（任意） | paddleocr を使うときだけ必要 |
| scikit-learn>=1.3 | ホワイトボックスAutoML（Pipeline+GridSearchCV・重要度） | /ml（AutoML）が使えない |
| joblib>=1.3 | 学習済みモデルの保存(.pkl) | AutoMLのモデル保存ができない |
| lightgbm | 任意。勾配ブースティングに採用（無ければsklearnのGradientBoosting） | 未導入でも本体は動く。LightGBMが選べないだけ |
| lxml | HTMLの表を読む（JPX・Yahooの表） | JPXのHTML表と、Yahooの表読み取り方式「table」が使えない |
| **xlrd==1.2.0** | JPXの .xls（古い形式）を読む | JPXの信用取引残高表・空売り規制・銘柄マスターが取れない。**2.x は .xls を読めないので必ず 1.2.0**。pandas 3.0 は read_excel から xlrd を外したため、コードは `utils.read_excel_bytes` で xlrd を直接呼ぶ |

### 3-3 インストール手順（この順番）
```
cd （app.py があるフォルダ）
pip install -r requirements.txt
playwright install chromium
python app.py
```
最後にブラウザで `http://127.0.0.1:5000` を開く。

---

## 第4章 ディレクトリツリー（すべてのファイル）

### 4-1 配布時（ZIPの中身）
```
quant_sniper/
├── app.py                 Flask本体。画面とAPIの入口。業務処理は書かない
├── cli.py                 コマンドで操作する入口。自動実行もここ
├── 起動.bat               ダブルクリックで起動（Python探し→.venv用意→ライブラリ導入→ブラウザ起動まで一括。setup/launch.ps1 を呼ぶだけ）
├── launch.ps1             setup/launch.ps1 の複製（ルート）。起動.bat は setup/ 版を呼ぶため未使用の重複＝整理推奨
├── requirements.txt       必要なライブラリ一覧（任意のPDF-OCR等も含む全部）
├── requirements-core.txt  起動に最低限のライブラリ（起動.bat が使う。新しすぎる版での事故を避けるため上限付き）
├── README.md              使い方の要約
├── SPEC_PROMPT.md         この仕様書（保守・改修用）
├── REMOTE_DESIGN.md       遠隔運用化（仲間内・ログイン・Google保存）の設計書
├── apps_script_gsink.gs   Google側の受け皿（Apps Script Web App/doPost）。Driveに抽出_<グループ>を自動作成し同名タブへ書込
├── BUILD_PROMPT.md        ゼロから作り直すための構築プロンプト
├── core/                  処理の本体
│   ├── __init__.py        空ファイル（パッケージにするため必要）
│   ├── settings.py        理念の数値・モード定義・列定義・設定ファイルの読み書き
│   ├── utils.py           コード整形・数値変換・日付・営業日・待ち時間・シート名
│   ├── store.py           SQLiteのすべての読み書き
│   ├── jobs.py            実行中の仕事（ジョブ）の管理
│   ├── runner.py          ジョブを動かす。休憩・制限検知・連続失敗の打ち切り・異常からの復旧
│   ├── browser.py         ブラウザ管理。待ち方の自動切替・定期作り直し・通信の横取り
│   ├── extract.py         表の読み取り。表→JSON→画面 の自動切替と、列の取り違え検出
│   ├── scrapers.py        Yahoo!ファイナンスの3モード。アクセス前スキップ
│   ├── bulk.py            日証金・JPX・PTS・JapanAlternativeXの一括ダウンロード
│   ├── jquote.py          JPXクオートAPI（全上場銘柄の当日スナップ）
│   ├── dow.py             ダウ平均ほかS&P Global指数API(get-performance-data...dot)。ホルダー別にシート化＋657項目スキャン。既存テーブルに書かず出力のみ。保存JSON取込(dow_json_path)推奨/Cookie(dow_cookie)でライブ可/指数切替(dow_index)
│   ├── fibo.py            フィボナッチ・リトレースメント抽出。Investing.com保存JSONから各銘柄の水準(既定 23.6/38.2/50/61.8/78.6%、fibo_ratiosで変更可)を計算し、現在値が±許容幅(fibo_tolerance)に乗る銘柄を抽出。スイング範囲は intraday/month/year(fibo_timeframe)。市場区分別に複数JSONを fibo_sources で一括取り込み(JP株/米株/FX/先物/ETF/仮想通貨)。外部通信なし
│   ├── alphav.py          Alpha Vantage API統合(alphavantage.co)。130+エンドポイントを統一クエリAPIで叩く。alphav_requestsに1行1リクエストで指定(ラベル=function=XXX&...)。制相時のNote/Information/Error Messageを検知して自動停止。JSON/CSV両対応、時系列/Quote/Technical/News/Gainers/経済指標等の各レスポンス形式を自動でDataFrame化。要APIキー(alphavantage_api_key)
│   ├── jscc.py            JSCC（日本証券クリアリング機構）統計データ自動取得。5対象ページ(定量開示/IRS月次/CDS月次/取引所取引/国債店頭)のHTMLをスクレイピングしxlsx/pdf/zipをdata/raw/jscc/に保存。Excelは読み込んでDataFrame化。jscc_max_files(既定5)/jscc_pagesでDL上限・対象ページ絞り込み
│   ├── massive.py         Massive API統合(api.massive.com)。158+ RESTエンドポイント(株50/オプション24/先物9/指数13/FX20/仮想通貨20/経済5/代替2/パートナー15)。massive_requestsに1行1リクエストで指定(ラベル=path=/vN/...?a=1&b=2)。Bearer認証(既定・URLにキーを残さない)またはクエリ認証可。next_url/Linkヘッダのページ送りはmassive_pages_maxで制御(既定1)。results配列を自動DataFrame化、status!="OK"を検知。要APIキー(massive_api_key)
│   ├── jpxsources.py      JPXの取得先一覧（1行足すと取得先が増える）
│   ├── pdfparse.py        JPXの相場表PDFを表にする。相場表はコードの後ろの注記記号（D/#/N/C/V/T。意味は未確認）も「注記」列に残す
│   ├── merge.py           証券コードで横につなぐ（マスター作成）
│   ├── gsink.py           Google送信シンク（S1）。抽出結果をApps Script経由で抽出_<グループ>の同名タブへHMAC署名POST
│   ├── remote.py          遠隔トリガー(B層)。/api/trigger のHMAC検証・許可リスト・レート・監査・dataset→実モード対応（手法は持たない）
│   ├── ychart.py          Yahooチャート直JSONの軽量日足取得（Playwright不要。prices Y印。2y以上・maxは約1年ずつ分割取得、maxの起点は2000-01-01以降。JST基準。返却周期が1d以外／約1か月間隔の連続は保存拒否。東証の休場日の行（Yahooの埋め草）は保存しない）
│   ├── jpcal.py           東証の休場日カレンダー（土日・祝日〔振替・国民の休日・2019/2020/2021の特例込み〕・年末年始。外部ライブラリなし。2000〜2030年を祝日一覧と照合済み）
│   ├── jquants.py         J-Quants(JPX公式API)日足取得（認証キー要。prices J印）
│   ├── catalog.py         JPX配布ファイル目録を索引にした日付指定ダウンロード
│   ├── pdfconvert.py      PDFを自動解析してスプレッドシート(xlsx)に変換する
│   ├── alerts.py          イベント駆動アラート（規制・売買停止等をSlack等へ通知）
│   ├── autoviz.py         ルールベース自動グラフ生成（Plotlyダッシュボード）
│   ├── assoc.py           3色アソシエーション・エンジン（選択/関連/非関連）
│   ├── automl.py          ホワイトボックスAutoML（sklearn Pipeline＋重要度）
│   ├── ledger.py          予想台帳の取り込み・集計（的中率＝〇の数÷判定済み件数、損益＝前日終値×騰落率×100株、sr別の的中率）、予想を立てる時点の自動補完（前日終値だけをDBの日足から埋める。PTS等はDBに無いため対象外）、取引後の自動判定（4本値で的中・騰落率・結果。空欄のみ記入・記入済みは検算・15:45前の値は不使用。前場後場別の高安があればストップに触った立会も注記）
│   ├── stqbar.py          JPX日報「株式相場表」(stq_YYYYMMDD.pdf)を判定機能の公式株価元にする（前場後場別の四本値→日足に畳む・日付が合う行だけに使う）
│   ├── candidates.py      翌営業日のS高/S安候補（pick_up / pick_down）。v3ルールの①②④のみ機械判定（③材料・配分・手動追加は人の判断）。しきい値は台帳306件から逆算（①:sr≥0.90、②④:逆行の許容0.05）。JAX夜間の銘柄リストがあれば基準値段・ストップ値段を公式値で判定（権利落ち・値幅拡大に対応）。別日のリストは一致率で検出して使わない
│   ├── watch.py          JPXの更新見張り（サイト更新情報HTML／RSSを読み、更新された項目のモードだけ取り直す。同じ更新では二度実行しない・下限10分）
│   ├── pricerange.py      値幅制限（東証公式ルール表・制限値幅/ストップ高安の純計算。低位株のストップ安は0.1円が下限）
│   ├── features.py        特徴量生成（調整後終値・多期間リターン・ボラ・フラグ・Sharpe評価）
│   ├── clean.py           HTML統計表の整形（空疎行・セル結合・指数表記の正規化）
│   ├── exporter.py        Excel / CSV / Parquet(zstd)・型最適化への書き出し
│   ├── stocklist.py       銘柄一覧ファイル（JPX形式・2列形式）の読み取り
│   ├── importer.py        手持ちデータの取り込み
│   ├── explore.py         データ目録と銘柄別ステータス（読み取りのみ。bulk_filesの原本＋DB4表を「ファイル×シート」に並べ、見出しは原本の先頭25行から判定。選択（AND）と期間で抽出しoutputへxlsx。見出し・本文はoutput/.explore_cacheにキャッシュ）
│   ├── bysite.py          取得先（サイト）別のDBを作る（本番quantsniper.dbは読み取りのみ。data/by_source/<取得先>.dbを新規作成。prices/indicatorsはsource列で振り分け＝不明はunknownへ、margins等は分けられずその旨を明記）
│   ├── market225.py       nikkei225jp.com（日本・米国市場＝独立ソース）の取得・解析・保存。5形式のJS文字列をevalせず括弧深度走査で読む＋f=1差分圧縮の復元。確定URL10本＋URL要検証（2026-11時点、404分を含む）を登録。既存のprices/margins/indicatorsには一切書かず market_* テーブルへ。意味未確定の列は c00.. / payload(JSON) で保持
│   ├── operations.py      取得状況のダッシュボード・取り込み前の確認・取り込み処理。日次の取得状況を market/raw データから集約（ソース別の成否・件数・最終取得時刻）、アップロードされたファイルを skip/overwrite 方針で取り込む
│   ├── operations_history.py  DB記録済み原本・失敗の来歴参照と、日次運用レポート（Excel）の組み立て。bulk一括ジョブと通常ジョブの履歴を切り分けて返す
│   ├── acquisition_presets.py 取得設定（opts群）の保存用検証。資格情報（APIキー等）は保存対象の項目に含めない安全網
│   ├── jpx_limit_news.py  JPXニュースRSSから対応形式の値幅告示を読み取る（価格の推定はしない。公表された値のみ）
│   ├── web_auth.py        HTTPSリバースプロキシ配備用の任意の単一オーナー認証（ローカル起動では使わない）
│   └── data/
│       └── jpx_catalog.csv  JPX配布ファイルの目録（日付指定DLの索引。公式URL・更新日時・内容説明）
├── templates/
│   ├── index.html         画面（HTML・CSS・JavaScriptを1ファイルに全部入れている）
│   ├── sources.html       データソース一覧ページ（/sources。サイト名・取得できる情報・その場取得）
│   ├── catalog.html       日付指定ダウンロード（/catalog。日付・種類を選んで実在ファイルを直DL）
│   ├── convert.html       PDF解析投入（/convert。PDFを入れると自動で表→xlsxに変換）
│   ├── viz.html           自動グラフ（/viz。表→ルールベースでダッシュボード生成）
│   ├── assoc.html         3色アソシエーション（/assoc。選択/関連/非関連を色分け）
│   ├── ml.html            ホワイトボックスAutoML（/ml。目的変数を選び最適モデル探索）
│   ├── combine.html       シート結合（/combine。複数ファイルを各タブにした1冊に結合）
│   ├── catalog_dl.html     日付指定DLの動的アニメ版（/catalog-dl。ポータルのカタログタブが埋め込み）
│   ├── sources_dl.html     データソース一覧の動的アニメ版（/sources-dl。ポータルのSourcesタブが埋め込み）
│   ├── convert_dl.html     PDF解析投入の動的アニメ版（/convert-dl。ポータルのConvertタブが埋め込み）
│   ├── combine_dl.html     シート結合の動的アニメ版（/combine-dl。ポータルのCombineタブが埋め込み）
│   ├── viz_dl.html         自動グラフの動的アニメ版（/viz-dl。ポータルのVizタブが埋め込み）
│   ├── ml_dl.html          ホワイトボックスAutoMLの動的アニメ版（/ml-dl。ポータルのMLタブが埋め込み）
│   ├── assoc_dl.html       3色アソシエーションの動的アニメ版（/assoc-dl。ポータルのAssocタブが埋め込み）
│   ├── ledger_dl.html      予想台帳の動的アニメ版（/ledger-dl。ポータルの台帳タブが埋め込み。的中率・損益・理由・使った関数/シート。前日終値のDB自動入力ボタンあり）
│   ├── explore_dl.html     データ目録（/explore-dl。ポータルのデータ目録タブが埋め込み。全ファイル名・シートタブ名・ヘッダー項目の一覧→選んだものを期間指定で抽出）
│   ├── stock_dl.html       銘柄別ステータス（/stock-dl。ポータルの銘柄ステータスタブが埋め込み。銘柄検索→DB全表＋一括DL原本のその銘柄の行。`?code=7203`で直接開ける）
│   ├── market_dl.html      市場データ225（/market-dl。ポータルの市場データタブが埋め込み＝別枠。点検JSON取り込み・サイト直接取得・レコード閲覧）
│   ├── operations.html     取得運用ダッシュボード（/operations。日次のソース別取得状況・失敗ソースの再取得・取り込み前の確認・プリセット管理・履歴ダイアログ）
│   └── suite.html         11機能統合ポータル（各機能をタブで切替。中央枠の幅は右端の取っ手をドラッグで可変＝localStorage保存。クライアントサイドで各APIを呼ぶ）
├── setup/
│   └── launch.ps1         起動.bat の実体（PowerShell）。使えるPython(3.10〜3.14)を探し、無ければwinget導入を試み、.venvが壊れていれば作り直し、requirements-core.txt を入れて app.py を起動
├── static/
│   ├── anim.css           アニメ各ページ用にローカルビルドしたTailwind（CDN非依存＝オフラインでも確実に表示。/static/anim.css で配信）
│   ├── operations.css     取得運用ダッシュボードの外観（ダークテーマ・パネル・バッジ等）
│   ├── operations.js      取得運用ダッシュボードのメイン（ソース別取得状況のレンダリングと再取得・取り込み発火）
│   ├── operations-tools.js プリセット一覧・保存・実行と、履歴ダイアログの描画
│   ├── watch-panel.js     JPX見張り手動実行・結果バッジ更新のUI補助
│   ├── frame-width.css    中央枠の幅調整グリップの外観（枠の右端にドラッグできる取っ手を描く）
│   └── frame-width.js     中央枠の幅をドラッグで調整し `localStorage` に保存（iframe内では無効化）
├── docs/
│   ├── manual.html        HTML版の取扱説明書。README.md から tools/build_manual.py で生成（手では編集しない）
│   └── market-sources.md  市場データ取得元（S&P Global/nikkei225jp/Investing/Yahoo/Bloomberg/世界の株価/株探/225225/w-index）の検証結果メモ（画面・保存形式・取り込み可否）
├── tools/
│   ├── factcheck.py       仕様書とコードの食い違いを機械的に探す（第18章）
│   ├── build_manual.py    README.md から HTML版取説（docs/manual.html）を生成する（外部ライブラリ不要）
│   └── db_quarantine.py   pricesの不正な行（休場日の埋め草・壊れた行・取引日の欠損日）を「scan→判定列で承認→check→--applyでバックアップ後に隔離→restoreで戻す」で片付ける保守ツール（隔離した行は _prices_quarantine 表に全列JSONで残す）
├── tests/
│   ├── test_app_smoke.py          Flaskアプリの最小起動・主要ルート応答確認
│   ├── test_capture_integrity.py  点検JSONの取り込み完全性（中断・レガシー形式・途中失敗）の確認
│   ├── test_market_regressions.py 市場データAPIの回帰（独立したreadonlyライブ疎通含む）
│   ├── test_operations.py         `core/operations` の集計・取り込み方針・エラー境界の単体テスト
│   ├── test_operations_browser.py `/operations` 画面経路のブラウザ側テスト（整形・空集合・失敗表示）
│   ├── test_operations_tools.py   プリセット保存・履歴 API の単体テスト
│   └── test_jscc.py               JSCC モジュールの単体テスト（リンク抽出・ソート・フェッチ・BULK/MODES/RSS登録確認）
├── .github/workflows/
│   ├── regression.yml             PR/push 時の pytest 回帰
│   └── live-smoke-once.yml        隔離環境でのライブ市場データ最小疎通（手動・1回きり）
├── data/
│   ├── .gitkeep           空フォルダを残すための空ファイル
│   └── stocks_seed.xlsx   JPXの上場銘柄一覧。初めて起動したとき自動で取り込む
└── output/
    ├── .gitkeep
    └── raw/               （空）
```
Pythonファイルは合計 **60個**（`app.py`、`cli.py`、`tools/` の3個、`core/` の48個、`tests/` の7個）。

### 4-2 使っているうちに自動でできるもの
```
quant_sniper/
├── settings.json                 設定を保存すると作られる
├── data/
│   ├── quantsniper.db            ★蓄積データ本体。絶対に消さない
│   ├── quantsniper.db-wal        データベースの一時ファイル（自動）
│   ├── quantsniper.db-shm        データベースの一時ファイル（自動）
│   ├── backups_quarantine/       tools/db_quarantine.py が隔離・戻しの前に作るDBのバックアップ（整合性チェック済み）
│   ├── explore_aliases.json      データ目録の「同じ意味の項目名」のまとめ方（画面で編集。無ければ既定）
│   └── by_source/<取得先>.db     取得のたびに自動で追記される取得先別の履歴（`_mark.json`が前回の続き。snapshot/は`bysite --rebuild`の作り直し分）
└── output/
    ├── 抽出roid君1号_<モード>_<年月日_時分秒>.xlsx   出力ファイル
    └── raw/<年-月-日>/            一括ダウンロードした元ファイル（日付ごと）
```

### 4-3 消してよいもの・だめなもの
| パス | 消してよいか | 理由 |
|---|---|---|
| `data/quantsniper.db` | **だめ** | 集めたデータ全部。これだけバックアップすれば元に戻せる |
| `data/stocks_seed.xlsx` | 取り込み後はよい | 最初の1回しか使わない |
| `output/*.xlsx` など | よい | データベースから作り直せる |
| `data/by_source/*.db` | **だめ** | 取得先別の履歴。同じ日付の古い版は本番DBから消えているため、ここが唯一の記録（`snapshot/`は消してよい） |
| `output/raw/` の古い日付 | よい | マスター作成は最新日しか使わない。当日分は残す |
| `settings.json` | よい | 消すと初期設定に戻る |
| `__pycache__/` | よい | 自動で作り直される |

---

## 第5章 モード（取得の種類）

モードの定義は `core/settings.py` の `MODES` だけにある。画面のボタンもここから自動で作られる。

| キー | 画面の名前 | engine | 銘柄入力 | 期間入力 | 何をするか |
|---|---|---|---|---|---|
| `batch` | 一括抽出 | batch | 不要 | なし | 主要ソースを順に全取得→まとめ→DB書き出しまで自動（jquote→jpx→jindex→jfut→jax→odx→taisyaku→merge_pts→merge_margin→merge→merge_ts→株価/指標DB書き出し） |
| `batch_jpx` | JPX系＋日証金 一括 | batch | 不要 | なし | JPX系＋日証金だけの一括（jquote→jpx→jindex→jfut→taisyaku→merge_margin→merge→merge_ts→DB書き出し）。PTSは含めない |
| `batch_pts` | PTS系 一括 | batch | 不要 | なし | PTS系だけの一括（pts→odx→jax→jpts→merge_pts→merge_margin→DB書き出し） |
| `daily` | 最新データ | browser | 必要 | なし | Yahooから指標（PER・PBRなど）と最新の株価を1行ずつ |
| `price_history` | 株価時系列 | browser | 必要 | あり | Yahooから始値・高値・安値・終値・出来高・調整後終値の履歴 |
| `margin_history` | 信用残高履歴 | browser | 必要 | あり | Yahooから週ごとの信用売残・買残の履歴 |
| `pts` | Japannext PTS | bulk | 不要 | なし | Japannextの取引データから値上がり・値下がり・出来高の上位50 |
| `taisyaku` | 日証金 一括DL | bulk | 不要 | なし | 貸借残高・品貸料率・対象銘柄・制限措置のCSV |
| `jpx` | JPX 一括DL | bulk | 不要 | なし | JPXの配布ファイル＋HTML表＋相場表PDFを取り、1枚にまとめる |
| `jquote` | JPX クオート一括 | bulk | 不要 | なし | JPXクオートAPIから全上場銘柄の当日スナップ（現値・前日比・PER/PBR/ROE） |
| `dow` | ダウ平均(S&P Global) | bulk | 不要 | なし | S&P Global(spglobal.com)の get-performance-data...dot(indexId+language_id=1)からダウ平均等の指数データを取得し、ホルダー別（指数基本情報・構成銘柄・日次指数・パフォーマンス・セクター・国別・リスク指標・QuickFacts等）にシート分割。657項目の全項目スキャンも添付。既存テーブルには書かず出力のみ。AkamaiのためCookie要＝既定は保存JSON取込(opts `dow_json_path`)推奨、`dow_cookie`でライブも可、`dow_index`で指数切替(dow/dow_tr/dow_ntr/sp500)。これらopts は `DEFAULT_SETTINGS` 非登録でjob.optsから直読み |
| `fibo` | フィボナッチ抽出 | bulk | 不要 | なし | Investing.comの保存JSONから銘柄quote(symbol/last/high/low/changeOneMonth/changeOneYear)を再帰で拾い、各銘柄のスイング高値・安値からフィボナッチ水準(既定 23.6/38.2/50/61.8/78.6%、`fibo_ratios`で任意比率に差し替え可)を計算。現在値が水準±許容幅(`fibo_tolerance`、既定0.5%)に乗ったら「効いている」判定。スイング範囲は `fibo_timeframe` = intraday(既定・当日high/low) / month(現+1M推定の3点) / year(現+1M+1Y推定の3点)。レンジ幅が `fibo_min_range`(既定0.5%)未満の銘柄はノイズとして除外。**複数市場を一括取り込み**: `fibo_sources` に `ラベル=パス` を改行区切りで並べる（JP株/米株/FX/先物/ETF/仮想通貨 等）。単一ソースは従来通り `fibo_json_path`。シート4枚＝効いている銘柄／全銘柄一覧／市場別サマリ／水準の意味。外部通信なし。これらopts は `DEFAULT_SETTINGS` 非登録でjob.optsから直読み |
| `alphav` | Alpha Vantage API | bulk | 不要 | 要APIキー | Alpha Vantage(alphavantage.co)の統一クエリAPI。`https://www.alphavantage.co/query?function=<FUNCTION>&...&apikey=<KEY>` に function名を変えて130+のデータ（時系列株価/指数/オプション/FX/仮想通貨/商品/経済指標/テクニカル指標/ニュース&センチメント/値上がり値下がり/インサイダー/議会取引/ファンダメンタル等）を取得。opts `alphavantage_api_key`(必須・settings.jsonに保存)、`alphav_requests`(行区切り「ラベル=function=XXX&...」で複数リクエスト。apikey/datatypeは不要)、`alphav_datatype`(json既定/csv)。制限時の `Note` / `Information` / `Error Message` を検知して以降の実行を停止（無料25req/日・5req/分の浪費を防ぐ）。レスポンス形式を自動判別して時系列/Quote/Technical/News feed/TopGainersLosers(3分割)/SymbolSearch/経済指標data/MarketStatus/ファンダ等を各シートに。原本JSON/CSVは `bulk._save_raw` に保存（既存を上書きしない）。1リクエスト=1シート（複数結果は `ラベル_subkey` で命名、31字制限対応） |
| `massive` | Massive API | bulk | 不要 | 要APIキー | Massive(api.massive.com)のREST API。158+エンドポイント（株式50/オプション24/先物9/指数13/FX20/仮想通貨20/経済5/代替2/パートナー15）を一つのモードで叩く。opts `massive_api_key`(必須)、`massive_requests`(行区切り「ラベル=path=/vN/...?a=1&b=2」でpath+query。apikey不要)、`massive_auth_mode`(header既定/推奨：Authorization: Bearer で送信しURLにキーを残さない。query：URL末尾に?apiKey=でレガシー互換)、`massive_pages_max`(既定1＝next_url追わない。2以上で複数ページを縦結合)。レスポンスは全エンドポイント共通で `{status, results[], count, next_url, request_id}`。`results` 配列を自動DataFrame化（dictのlistはそのまま、単一dictは1行表、空は0件通知）、メタ情報は `_meta` シートに分離。`status != "OK"` を検知したらそのリクエストのページ送りを停止。原本JSONは `bulk._save_raw` に保存（既存を上書きしない）、1リクエスト=1シート＋`_meta`（31字制限対応） |
| `jquote_detail` | JPX クオート詳細 | bulk | 必要 | なし | 指定銘柄のJPX公式詳細ページ（投資指標・決算・財務・CF・時系列OHLC）。時系列は prices へ JPX印(source=J)で格納し同日はJPX優先 |
| `jlist` | JPX 上場銘柄一覧 | bulk | 不要 | なし | 公式検索(JJK010020)から全上場銘柄一覧（コード・銘柄名・市場区分・業種）を取得し銘柄マスター(stocks)を更新。標準UA・ホスト別1.5秒・429/403停止・ログイン無し（匿名セッションのみ）・生HTMLを全ページ保存 |
| `ychart` | Yahoo日足(軽量) | bulk | 必要 | なし | Yahooチャート直JSON(query1.finance.yahoo.com/v8)で日足OHLCを取得（Playwright不要・自宅IP向け）。prices(Y印)。標準UA・1.5秒・429停止・生JSON保存。既定オフ（設定 `ychart_enabled`） |
| `jquants` | J-Quants 日足 | bulk | 必要 | なし | JPX公式 J-Quants API(api.jquants.com)で日足OHLC。認証(リフレッシュトークン or メール+パスワード)が必要でUIから入力。prices(J印＝公式優先)。1.5秒・429停止・生JSON保存。既定オフ（設定 `jquants_enabled`） |
| `jindex` | JPX 指数値 | bulk | 不要 | なし | JPX公式配信JSONからTOPIX等の指数の準リアルタイム値（1回のみ取得。既定オフ。設定 `jindex_enabled`） |
| `jfut` | JPX 先物 | bulk | 不要 | なし | JPX先物ポータルの公式JSONから日経225/TOPIX等の先物を限月別に（日中/ナイト。デリバティブ＝証券コードなし。既定オフ。設定 `jfut_enabled`） |
| `merge` | 横結合マスター | local | 不要 | 基準日 | 集めたデータを証券コードでつなぐ（ネットにアクセスしない）。出力に『品質レポート』シートを添付し、同名列は捨てず一意化して保持・結合時の列衝突も#2,#3で保持・コード不正行の除外件数・5桁→4桁の正規化・キー重複の値競合・未来日を記録する（merge/merge_ts/merge_margin/merge_pts 共通。黙ってデータを捨てない） |
| `merge_ts` | 時系列マスター | local | 不要 | あり | 証券コード×日付で株価・信用残・指標を並べる（ネットにアクセスしない） |
| `merge_margin` | 信用残まとめ | local | 不要 | なし | 全ソースの信用残を証券コードで1枚に横結合（Yahoo週次・JPX制度/一般・日証金貸借残・ODX信用残） |
| `merge_pts` | PTSまとめ | local | 不要 | なし | 各PTSの取得データを証券コードで1枚に横結合（Japannext・ODX・JapanAlternativeX） |
| `jax` | JapanAlternativeX | bulk | 不要 | なし | PTS規制・公表リストのCSV（既定オフ。設定 `jax_enabled` がオンのときだけ表示・実行） |
| `jpts` | Japannext 詳細 | bulk | 不要 | なし | Japannext公式のCSV/JSON/信用残高xlsxを網羅取得（銘柄マスター・売買代金/シェア/ランキング・歩み値・空売り規制・信用情報/規制・FSA日報/四本値・信用残高）。既定オフ。設定 `jpts_enabled` |
| `regional` | 地方取引所 | bulk | 不要 | なし | 福証・札証・名証の公式配布（福証=日報PDF/空売り規制翌日CSV/トリガーxls/気配PDF/月次相場表xlsx＋空売り価格規制PDF(`mar_stp/{ymd}kakui.pdf`・`kakui1.pdf`)/信用取引残高週次xls(`tru_bas/{ymd}shintai_weekly.xls`)/気配標準xls(`mar_std/kehai.xls`・静的)/品貸料資料PDF(`tru_bas/sinagasiryou.pdf`・静的)、札証=日報PDF索引から最新/前場気配PDF/週末信用残高PDF `wp-content/uploads/{YYYY}/{MM}/shinyou-m|z{ymd2}.pdf`（公開月フォルダのズレは当月＋翌月で吸収）、名証=日報PDF `condition/report/files/{ymd}.pdf`/空売り日次 `statistics/files/karahibi{ymd2}.pdf`/月報PDF `statistics/monthly/files/gepo_kabu|saiken|sanko_{ym2}.pdf`）。PDFは自動表化。既定オフ。設定 `regional_enabled` |
| `pricerange` | 値幅制限 | bulk | 不要 | なし | 東証の公式ルール表から制限値幅・ストップ高・ストップ安を計算（`core/pricerange.py`、ネット不要・即時）。`opts["prices"]` に基準値段を渡すと個別計算、DBに最新終値があれば銘柄別ストップ高安も出力。既定オフ。設定 `pricerange_enabled` |
| `exstats` | 取引所HTML統計 | bulk | 不要 | なし | 5取引所（東京JPX・名古屋・大阪OSE・札幌・福岡）の公式HTMLページ（`EXSTATS_TARGETS`）から表を総取り。各ページは静的HTML→表が無ければPlaywright描画で抽出。集約サイト不経由（全て取引所公式）。1ページ独立処理・1.5秒待ち・WAF停止・生HTML保存。既定オフ。設定 `exstats_enabled` |
| `sitescan` | サイト調査 | bulk | 不要 | なし | 取引所サイト（`scan_base`・既定 福証）を控えめに巡回し、配布データファイル(.pdf/.xls/.xlsx/.csv/.zip/.json)のリンクを自動発見して一覧化（`fetch_sitescan`）。同一ホストのみ・1.5秒待ち・WAF停止・`scan_max_pages`(既定80)/`scan_depth`(既定2)で上限。`scan_js=true`でPlaywright描画し、JS生成リンクに加え**ネットワーク応答からAPI/JSONエンドポイント**も収集。出力「発見データファイル」(URL/種類/フォルダ/ファイル名/日付入り/**取得パターン**=日付を{ymd}/{ym}化した安定URL/既存登録)＋「発見API_JSON」(API_URL/ステータス/content-type)＋「巡回ページ」。既定オフ。設定 `sitescan_enabled` |
| `jpxnews` | JPXニュース | bulk | 不要 | なし | JPX公式のお知らせJSON（`news_ym_00.json`=当月、`_01`…=過去月、`news_search_info(_static).json`=索引）を月別に取得し1枚に平坦化（`fetch_jpxnews`・`_news_frame`はフィールド名非依存）。連続2か月欠で打ち切り。1.5秒待ち。既定オフ。設定 `jpxnews_enabled` |
| `offexch` | 立会外取引 | bulk | 不要 | なし | JSDA（off-exchange.jp）の立会外取引 月間報告。`findMonthReportEnter`のフォーム項目を読み取り（年月・`_OSIAToken`等は継承）、`inDto.transactionTime`を全19時間帯で差し替えて`monthReportSearch`へPOST→各結果表を解析→改ページ(POST)も追って1枚に連結（`fetch_offexch`）。公式のみ・1.5秒待ち。`opts.offexch_fields`でフォーム項目を上書き（銘柄コード指定時は時間帯スイープせず1回）、`offexch_times`/`offexch_max_pages`。既定オフ。設定 `offexch_enabled` |
| `features` | 特徴量生成 | bulk | 不要 | なし | DBの株価（`prices`）だけから `core/features.py` で調整後終値・多期間リターン(1/5/20/60日)・対数リターン・ボラ(20/60)・移動平均乖離・出来高比・売買代金・日中値幅・ギャップ・監理/権利落ちフラグ・翌日リターン(目的変数)・日内ランクを計算し、AutoML用の表＋説明＋参考Sharpeを出力。ネット不要。既定オフ。設定 `features_enabled` |
| `odx` | ODX 日報 | bulk | 不要 | なし | 大阪デジタルエクスチェンジ(PTS)の公式配布を直DL：日報＋信用残高/日々公表/信用現在高＋品貸料率（既定オフ。設定 `odx_enabled`） |
| `jscc` | JSCC 一括DL | bulk | 不要 | なし | 日本証券クリアリング機構(JSCC)の統計データ(定量開示xlsx/pdf・IRS月次xlsx・CDS月次pdf・取引所取引pdf・国債店頭取引pdf)を自動取得（`core/jscc.py`）。各ページのHTMLをスクレイピングしてダウンロードリンクを収集、xlsx/pdf/zipを`data/raw/jscc/`に保存。Excelは読み込んでDataFrameシートとして返す。`jscc_max_files`でページあたりDL上限(既定5)、`jscc_pages`で対象絞り込み可(例:"IRS月次,CDS月次")。これらoptsは`DEFAULT_SETTINGS`非登録でjob.optsから直読み |
| `catalog` | 日付指定DL | catalog | 不要 | なし | JPX配布ファイル目録(`core/data/jpx_catalog.csv`)を索引に、ほしい日付・期間・種類を選んで実在ファイルを直DL（公式のみ・1.5秒厳守・取得済みスキップ）。専用ページ `/catalog` で操作 |

`engine` の意味：`browser`＝Playwrightでブラウザを動かす（遅い）／`bulk`＝ファイルを直接ダウンロード（速い）／`local`＝データベースの中だけで処理／`custom`＝任意URLの構造を調べて取得／`batch`＝複数モードを順番に自動実行。

### モードを追加する手順
1. `core/settings.py` の `MODES` に1件足す
2. browser なら `core/scrapers.py` の `SCRAPERS`、bulk なら `core/bulk.py` の `BULK` に関数を登録する
3. 関数の形は決まっている
   - browser：`def 関数名(sess, ticker, job) -> list[dict]`（`sess` は `browser.BrowserSession`。ページは `sess.goto(URL, 種類)` で開く）
   - bulk：`def 関数名(job) -> dict[シート名, DataFrame]`

---

## 第6章 データの流れ

```
[入力]                  [処理]                           [保存]            [出力]
証券コード ─┐
CSV/Excel  ─┼→ 整形 → ジョブ作成 → 別スレッドで実行 → SQLiteに即保存 → Excel/CSV/Parquet
名前検索・絞込┘           │                                                ↑
                         └→ 画面が0.9秒ごとに進み具合を聞く           DBから何度でも書き出せる
```
1. 画面で証券コードを入れる（貼り付け・ファイル・名前検索・絞り込み）
2. `/api/start` にモードとコードを送る → `job_id` が返る
3. 裏で `runner.run_job()` が動く。画面は `/api/status/<job_id>` を0.9秒ごとに聞く
4. 取るたびに SQLite に保存（理念3）
5. 終わったら出力ファイルを作る。`/api/download/<job_id>` で保存
6. 失敗した銘柄は `/api/retry-failed/<job_id>` でその分だけやり直せる

---

## 第7章 規格（決まりごと）

### 7-1 証券コードの整え方（`utils.normalize_ticker`）【模擬確認】
| 入力 | 出力 | 理由 |
|---|---|---|
| `7203` | `7203.T` | 数字4桁は日本株 |
| `130A` | `130A.T` | 数字3桁＋英字1文字は新しい形式の日本株 |
| `25935` | `25935.T` | 数字5桁は優先株など |
| `9432.T` | `9432.T` | すでに付いていればそのまま |
| `AAPL` | `AAPL` | 英字だけは米国株。`.T` を付けない |
| `証券コード`、日本語 | 無効（捨てる） | 見出しやゴミ |

判定の正規表現：`^(?:\d{3}[0-9A-Z]|\d{5})$`
**この正規表現は `utils.py`・`merge.py`・`index.html` の3か所にある。直すときは3か所同時に直す。**
データベースの中では `.T` を外した形（例 `7203`）で保存する（`bare_code()`）。

### 7-2 数値の変換（`utils.to_num`）【模擬確認】
| 入力 | 出力 |
|---|---|
| `1,234` | 1234 |
| `2.5倍` | 2.5 |
| `12.3%` | 12.3 |
| `1,234億円` | 123400000000（億・兆・万を掛ける。単位を捨てない） |
| `---`、`-`、空 | None |

### 7-3 日付
データベースの中は **`YYYY-MM-DD`** で統一。読み込みでは `2026/9/18`、`20260918`、`2026-09-18` を受け付ける。

### 7-4 ジョブの状態（`Job.state`）
`queued → running → (stopping) → done / blocked / error`
| 状態 | 意味 |
|---|---|
| `done` | 正常終了 |
| `blocked` | アクセス制限で止まった。ここまでのデータは保存済み |
| `error` | 異常終了。連続失敗による打ち切りもここ |
同時に動けるジョブは1つだけ。2つ目は 409 エラー。

### 7-5 アクセス制限（WAF）の扱い【模擬確認】
1. 画面に `WAF_MARKERS` の文言（「ご覧になろうとしているページは現在表示できません」など）が出たら `BlockedError`
2. **60秒 → 180秒 → 600秒** 待って**同じ銘柄から**やり直す（`WAF_BACKOFF`）
3. 回数（`waf_retry`、初期値2）を使い切ったら `blocked` で止める
4. 残りの銘柄リストには**制限を受けた銘柄そのものも含める**

### 7-6 連続失敗の打ち切り【模擬確認】
連続で `fail_streak`（初期値10）件失敗したら `error` で止める。途中で1件でも成功したら数え直す。
（通信が切れたまま何千銘柄もタイムアウト待ちを続けるのを防ぐ）

### 7-7 差分取得（理念4）
株価時系列・信用残高履歴では、DBにある最新の日付（`store.last_date()`）以下のデータが出てきたら、その銘柄の取得を終える。
**スキップされて0行になるのは正常。**

### 7-8 アクセス前のスキップ（理念1・4）【模擬確認】
ページを開く**前に**「今出ているはずの最新の日付」を計算し、DBがそれを持っていれば1回もアクセスしない。
| 対象 | 最新の日付の決め方 | 関数 |
|---|---|---|
| 株価 | 営業日の **17時以降**ならその日、それより前なら前の営業日 | `utils.expected_price_date` |
| 信用残 | 金曜時点のデータが翌週火曜に更新。**火曜18時以降**なら直前の金曜、それより前なら1週前の金曜。祝日で木曜付けになることがあるので**2日の余裕**を持たせて比べる | `utils.expected_margin_date` |
| daily | その日の指標を持っていればスキップ | `store.has_indicator_on` |
- 設定 `freshness_skip`（初期値 true）。`incremental` が false のとき、または期間の終了日を指定したときは働かない
- 例（休業日 9/21〜23 設定時）：9/22 10時 → 株価は 9/18、信用残は 9/11。9/22 19時 → 信用残は 9/18

### 7-9 待ち方の自動切替（`browser.py`）【模擬確認】
1. 基本は「目的の表が出るまで待つ」。株価は `table:has-text("始値")`、信用残は `table:has-text("売残")`、最新ページは `h1`。上限 `wait_timeout_ms`（8000ミリ秒）
2. `wait_switch_after`（5）回続けてタイムアウトしたら、固定1.2秒の待機（`FIXED_WAIT_MS = 1200`）に切り替える
3. ブラウザを作り直すタイミングで基本の待ち方に戻して再挑戦する

### 7-10 ブラウザの作り直しと異常からの復旧（`browser.py`・`runner.py`）【模擬確認】
- `recycle_every`（50）銘柄ごとにコンテキストを作り直してメモリを解放する
- 「has been closed」「Target closed」「crash」「ERR_ABORTED」「Page crashed」などのブラウザ異常・通信中断を検知したら、作り直して**同じ銘柄を1回だけ**やり直す。2回目も落ちたら失敗として次へ
- `goto` 自体も、一時的な `ERR_ABORTED`（ページは生きている軽い中断）を1.5秒待って1回だけ静かにやり直す。これで回復すれば作り直しは起きない
- ブラウザ自体が動かなければ起動し直す
- **目的はメモリ解放と復旧だけ。アクセス制限の回避ではない**（制限を受けたら止まる）

### 7-11 表の読み取り方式の自動切替（`extract.py`）【模擬確認】
読み込み済みの同じページに対して3つの方法を順に試す。**方法を変えても追加のアクセスは発生しない。**
| 順 | 名前 | 読み方 |
|---|---|---|
| 1 | table | ページHTMLの `<table>` を**見出しの名前**で特定して読む |
| 2 | json | 埋め込みJSON（`__PRELOADED_STATE__`・`__NEXT_DATA__`）と、読み込み中に流れたJSON通信（横取り）から読む |
| 3 | dom | 画面に出ている表を、見出しの位置に従って読む |
- ある方法が `extract_switch_after`（3）回続けて失敗したら、次の方法を優先に並べ替える
- JSONの値は、表でも読めるなら最初の1回だけ突き合わせる。食い違ったらそのジョブではJSONを使わない
- **すべての方法で、見出しを見て「株価の表か信用残の表か」を必ず確かめる**（9-1 の危険を防ぐため）
- 列の取り違えを捕まえる検証：高値＜安値／始値・終値が高値〜安値の外／終値が0以下／残高が負 → その方法は失敗扱い
- 見出しは、空白・改行・括弧内・pandasが付ける「.1」を消してから**完全一致**で比べる（「調整後終値」は「終値」を含むので部分一致は禁止）
- 信用残で「前週比」が2回出る表は、1つ目を売残、2つ目を買残の前週比とする
- ジョブの最後にログへ「抽出方式の内訳」（どの方法で何回読めたか）を出す

### 7-12 404の見分け方（取得できなかったURLの読み方）
取得ログに並ぶ `HTTP 404` / `アクセス制限(403)` は、**種類で対応が違う**。以下のいずれかに当てはめて判断する。

| 種別 | 具体例 | 意味 | 対応 |
|---|---|---|---|
| A. 当日分がまだ公開されていない | `20261119_mtall.pdf` / `stq_20261119.pdf` / `jnx_daily_report_EQUITIES_20261119.csv` / `TOTAL_CREDIT_BALANCE_20261119.xlsx` | 配布元が「当日分」をその日の決まった時刻に公開するため、**朝〜日中は常に404**。翌営業日になれば自動で取れる | **放置OK**。見張り(9-6)は同じURLを二度叩かず、次に `_fetch` で `url_status=verify` に落として翌日以降に再チャレンジ |
| B. 月報・月次分がまだ公開されていない | `gepo_sanko_2611.pdf`（11月分は12月上旬公開） | 月末締めの集計PDFで、翌月上旬までは404が普通 | **放置OK**。翌月上旬に取れるようになる |
| C. 休業日・取引なし | `karahibi261119.pdf` が祝日に出ない / Japannextの夜間報告が休日は出ない | 取引や発表自体が無い日 | **放置OK**。`core/jpcal.py`（東証カレンダー）に従い当日は見送る |
| D. サイト構造変更（恒常的404） | 旧 `statistics-derivatives/monthly/index.html` → 現 `monthly-statistics/index.html`、旧 `open-interest/` → 現 `trading-volume/` に統合 | 公式サイトのURLが変わった。放置しても取れない | **コードを直す**（`core/bulk.py` の `JPX_HTML_TARGETS` 類、`core/jpxsources.py` の該当URLを置換） |
| E. ボット対策による403 | ODX `ODX_EQ_DAILY_REPORT_*.xlsx` (403) | WAFや配信元のBOT除けに拒否されている | **既定オフ**のまま（settings.pyの `odx_enabled=False`）。手動取得や別経路の検討 |
| F. 元データが消えた／配信終了 | `nikkei225jp.com/.../country_ny_pre.js` | 配信元が公開を止めた | `core/market225.py` で `url_status="verify" / enabled=False` に落として記録のみ |

ログに404が並んでいても、**ほとんどはA〜Cで翌営業日に自然解消**する。DとFが残る場合だけ仕様書の該当表（9-3 JPX取得先一覧、9-4 PTS、9-5 地方取引所、15 市場指数）を手入れする。見張り(9-6)の `_fetch` は同一URLで**既にHTTP 404を受けたものは当日中は再試行しない**（理念1）。

### 7-13 Alpha Vantage を MCP サーバーとして使う（本アプリ外の設定・参考）
本アプリのモード `alphav` は REST API を叩いて xlsx 化する経路。一方 Alpha Vantage は**公式MCPサーバー**を提供しており、Claude 本体・ChatGPT・Cursor・VS Code 等の LLM クライアントから直接ツールとして呼べる（`tools/list` で検出、`tools/call` で実行）。本アプリの機能ではなく **クライアント側の設定**のため実装不要だが、ユーザーからよく聞かれるので手順を記録する。

| 項目 | 値 |
|---|---|
| 推奨接続（OAuth） | `https://mcp.alphavantage.co/mcp`（接続時に認証ページでAPIキーを入力） |
| レガシー接続 | `https://mcp.alphavantage.co/mcp?apikey=YOUR_API_KEY`（URLにキーが残るため非推奨） |
| ローカル接続 | `uvx marketdata-mcp-server YOUR_API_KEY` |

公開ツール（Alpha Vantage REST の 1:1 ラッピング・カテゴリ別）：
- core_stock_apis / options_data_apis / alpha_intelligence / fundamental_data / forex /
  cryptocurrencies / commodities / economic_indicators / technical_indicators /
  congress（CONGRESS_TRADES, POLITICIAN_METADATA）/ ping

**本アプリ側にコードは要らない**（REST版 `alphav` と機能面は同じ）。MCP版の利点は LLM からの対話操作で、REST版の利点は再現可能なバッチ・xlsx保存・1.5秒ゲート/429-403停止/原本保存といった理念準拠の運用。両者を目的に応じて使い分ける。

---

## 第8章 データベース（`data/quantsniper.db`）

| テーブル | 主キー | 列 |
|---|---|---|
| `prices` | code, date | open, high, low, close, volume, adj_close, updated_at, source |
| `margins` | code, date | sell（売残）, buy（買残）, sell_wow, buy_wow, ratio（倍率）, updated_at |
| `indicators` | code, date | name, payload（JSON）, source（取得元 Y/J）, updated_at |
| `margin_detail` | code, date | payload（JSON。制度/一般の内訳）, updated_at |
| `stocks` | code | name, market（市場）, sector33, sector17, scale（規模）, listed_on（基準日）, updated_at |
| `bulk_files` | id | source, sheet, path, rows, fetched_on, fetched_at, sha256, source_url |
| `jobs` | id | mode, state, total, done, rows, started_at, finished_at, file, note |
| `acquisition_presets` | id | name（一意）, configuration（JSON。資格情報は保存されない）, updated_at |
| `failures` | なし | job_id, code, reason, at |
| `audit` | id | ts, email, dataset（汎用ID）, mode（実モード）, ip, ua, platform, lang, tz, screen, fp（簡易指紋）, nonce, job_id, verdict（受理/拒否理由）, flags |
| `watch` | key | seen_at, date, category, title, url, rule（当たったルール）, label, mode（取り直すモード）, fired（実行/未実行の理由）, job_id, note |
| `fetch_errors` | id | job_id, mode, url, source, reason, at |
| `market_source` | source_id | region, url, parser, url_status, enabled, note, updated_at |
| `market_fetch` | fetch_id | source_id, region, request_url, http_status, content_type, fetched_at, content_sha256, byte_len, parse_status, rows, error |
| `market_raw` | fetch_id | source_id, raw, recorded_at |
| `market_record` | id | fetch_id, source_id, region, session, trade_date, code, idx, payload（1件=1 JSON。意味未確定の列もここに生のまま）, recorded_at |

決まりごと：
- 書き込みは必ず `store.py` の関数を通す。ほかのファイルで直接SQLを書かない
- 古いDBに新しい列が無いときは `init_db()` が自動で列を足す
- 銘柄マスターに部分的なデータを入れても、既存の市場区分・業種は消えない（`COALESCE`）
- WAL（高速な書き込み方式）が使えない場所では、自動で通常の方式に切り替える
- 別のDBの取り込み（`merge_database`）は、取り込み元を**読み取り専用**で開く。`ATTACH` は使わない（日本語パスで失敗するため）

---

## 第9章 取得先ごとの仕様（一番壊れやすいところ）

### 9-1 Yahoo!ファイナンス（`scrapers.py`）
- 最新：`https://finance.yahoo.co.jp/quote/<コード>`
- 株価履歴：`.../quote/<コード>/history?page=<n>`
- 信用残履歴：`.../quote/<コード>/history?styl=margin&page=<n>`
- 指標は、画面の `li, dl, tr` の文字から「PER」「PBR」などで始まるものを探して数値を抜く（`INDICATOR_LABELS`）

2026-10-17の変化【実物確認・HAR＋フロントJSソース】：**YahooがSPA化し、時系列はHTMLの表ではなく
`bff-quote-stocks` のJSON APIから配信されるようになった。** 旧来のHTML表/DOM読みは全滅する。
正しいエンドポイント（フロントJSで確認）：
- 株価：`GET /bff-quote-stocks/v1/ajax/history/price?code=&fromDate=&toDate=&timeFrameId=d&page=N`
- 信用残：`GET /bff-quote-stocks/v1/ajax/history/margin?code=&page=N`
- **いずれも認証ヘッダ `x-jwt-token` が必須**（ページ自身が投げる通信から横取りして使う＝`browser.api_token()`）。
- 応答：`{isSuccess, response:{history:{histories:[…]}|marginHistories:[…], pager}}`。各行は
  `{date, values:[{value,isMask}…]}`、`values` の並びは **始値/高値/安値/終値/出来高/調整後終値(/PER/PBR)**、
  信用残は **売残/買残/売残増減/買残増減/信用倍率**。分割行は `splitText`（除外）、VIP限定セルは `isMask`（None）。

対策：`scrapers.py` は **このBFF(JSON)を最優先**で取得する（`_bff_price_rows`/`_bff_margin_rows`）。
ページを開いて `x-jwt-token` を横取りし、1ページ目はSPAが取得済みの応答（`browser.find_json`）を再利用、
追加ページはtoken付きでGETする。`_parse_history` が `values` を上記の列順で割り当てる。
取れない場合のみ従来のHTML表→JSON→DOM（`extract.py`）にフォールバック。ページURLは新形式
`?styl=stock|margin&from=&to=&timeFrame=d`。

2026-09-22に実物で確かめた事実【実物確認】：
- **株価の表はサーバー側でHTMLに入っている**（JavaScriptなしでも出る）。見出しは「日付 / 始値 / 高値 / 安値 / 終値 / 出来高 / 調整後終値 / PER / PBR」
- 1ページ20行。初期表示は直近1年（例「1〜20/243件」）。PER・PBRは直近の数行だけ（残りは有料会員向け）
- **`?styl=margin` を付けても、サーバーは株価の表を返す。** 信用残の表はブラウザのJavaScriptが後から出す
- **危険：JavaScriptが切り替える前に位置だけで読むと、株価を信用残として保存してしまう。** だから見出しで表の種類を必ず確かめる（7-11）
- 信用残は「金曜時点のデータを翌週火曜に更新」（ページ下部に明記）。信用銘柄でない銘柄は表が出ない
- 信用残の表が10銘柄続けて見つからないと、ログに「サイトの構造が変わった可能性」と出す

### 9-2 日本証券金融（`bulk.fetch_taisyaku`）
- まず `https://www.taisyaku.jp/data/download_info.json` を読んで当日のファイルを探す。無ければ `/data/zandaka.csv` などの4つの決まった場所から取る
- CSVは見出しの位置が決まっていないので、**一番列の多い行を見出し**とみなす
- 文字コードは UTF-8 → cp932 の順に試す
- 状態：作者の環境で取得できた【実物確認】。ただし `download_info.json` の中身の形は推測で読んでいる【未確認】

### 9-3 JPX（`bulk.fetch_jpx`、取得先は `jpxsources.py`）
**超重要：JPXのダウンロードリンクは、文字がなくアイコン画像だけ。リンクの文字では探せない。リンク先のファイル名を正規表現で探す。**

配布ファイル（`JPX_FILE_TARGETS`、22件）【実物確認：ファイル名の形】
| シート名 | ページ | ファイル名の形 |
|---|---|---|
| 個別銘柄信用取引残高表 | `/markets/statistics-equities/margin/index.html` | `20260917_mtdaily.xlsx` |
| 品貸料 | `/markets/statistics-equities/margin/02.html` | `Premium_Charges.xlsx` |
| 信用取引現在高 | `/markets/statistics-equities/margin/04.html` | `xxxx.xlsx` |
| 空売り規制_トリガー抵触 | `/markets/equities/ss-reg/index.html` | `20260918_Triggered_Stocks.xls` |
| 空売り規制_翌日適用 | 同上 | `20260918_Stocks_Restricted_Nextday.csv` |
| 権利落_価格調整 | `/listing/others/ex-rights/index.html` | `20261009.xls` |
| 制限値幅_該当銘柄 | `/equities/trading/domestic/06.html` | `1030.csv`（MMDD。年が入らない） |
| 制限値幅_該当ETF | 同上 | `1030_ETF.csv` |
| ToSTNeT超大口約定 | `/markets/equities/tostnet/index.html` | `20261029_ToSTNeT_Trading_Information.xlsx` |
| 制度信用貸借_選定銘柄一覧 | `/listing/others/margin/index.html` | `20261001_list.xlsx` |
| 貸借猶予期間_ETF一覧 | `/listing/others/margin/02.html` | `t13vrt000000h535.xlsx`（日付無しの固定ID） |
| 取引最終日_指数先物OP | `/derivatives/rules/last-trading-day/index.html` | `<年>_indexfutures_options_1_j.xlsx` |
| 取引最終日_国債先物OP金利 | 同上 | `<年>_jgbfutures_options_1_j.xlsx` |
| 取引最終日_有価証券OP | 同上 | `<年>_securitiesoptions_1_j.xlsx` |
| 取引最終日_商品先物OP | 同上 | `<年>_commodityfutures_options_1_j.xlsx` |
| 取引開始日_指数先物OP | 同上 | `<年>_indexfutures_options_2_j.xlsx` |
| 取引開始日_国債先物OP金利 | 同上 | `<年>_jgbfutures_options_2_j.xlsx` |
| 取引開始日_有価証券OP | 同上 | `<年>_securitiesoptions_2_j.xlsx` |
| 取引開始日_商品先物OP | 同上 | `<年>_commodityfutures_options_2_j.xlsx` |
| 先物OP清算値段 | `/markets/derivatives/settlement-price/index.html` | `rb20261030.csv`（清算価格・理論価格・IV・日次） |
| 呼値制限値幅OP | `/markets/derivatives/price-limits/index.html` | `PriceLimits_J_H.xlsx`（日付無し） |
| デリバ建玉残高表 | `/markets/derivatives/trading-volume/index.html` | `20261030open_interest.xlsx`（日次） |

※ 清算値段・呼値制限値幅・建玉残高表はいずれも `/markets/derivatives/…/-att/` の静的リンク（既存19件と同じ扱い・Referer不要）【実物確認：2026/10/30 のHTMLでファイル名を確認】。先物のSQ・清算値は原資産（株価指数）に効くため取得（作者の指定）。

※ 取引最終日＝SQ日を決める一覧。**先物・オプションのSQは株価を動かすので必須**（作者の指定）。ファイル名は `<年>_<商品>_<1=取引最終日 / 2=取引開始日>_j.xlsx`。
※ **`{year}` の約束**：このページは同じ場所に今年分と来年分を並べて載せる【実物確認：2026/10/27 のHTMLに12本＝2026年分8本・2027年分4本】。年を取り違えると限月がまるごとズレるので、`pattern` に `{year}` と書き、`bulk._resolve_pattern` が実行時の「今年」に置き換える。置き換えた結果が無ければ素直に失敗させる（別の年のファイルで代用しない）。仕様書の表では `<年>` と書き、factcheck が今年に置き換えて突き合わせる。

※ 旧「信用取引現在高_一般制度別(03.html)」「同_週次(06.html)」は 2026-09-25 に mtcurrent(04.html) へ一本化され配信停止のため削除。
※ 制限値幅の該当銘柄CSVは「本日拡大要件に該当した銘柄」。2営業日連続で該当すると翌営業日から値幅が拡大する＝ストップ値段が変わる。種別は 1:ストップ高 2:ストップ安 3:ストップ高気配 4:ストップ安気配。正規化した保存CSVから内国株の2営業日連続の候補を判定できる。上下限には適用日を確認できた公式告示を使う（第14章参照）。
※ 制限値幅CSVのファイル名は `MMDD`（4桁）で年が入らないため、最新日付の自動選択は効かない。同ページに該当CSVは2本だけなので正規表現だけで特定する（実HTMLで確認済み）。
※ 貸借猶予期間_ETF一覧のファイル名は公表のたび変わる固定IDなので、ページ内の唯一の xlsx として拾う。

automation JSON がファイル一覧を配信するページ（`JPX_JSON_FILE_TARGETS`、1件）
| シート名 | JSON | キー | 読み方 |
|---|---|---|---|
| オプション理論価格 | `/automation/markets/derivatives/option-price/json/option_theoretical_price.json` | date=`TradeDate` / file=`File` | csv |

**【重要・実物確認】JPXの `/automation/` 配下は `Referer` 無しだと「リファラを送信してください」エラーを返す。** そのため automation JSON/CSV の取得時は、その情報が載っている自分のページURLを `Referer` に付ける（`referer` キー）。これは Cookie・IP偽装ではなく、ブラウザが自然に送るヘッダと同じ（ODX・JAX でも既存実装で付けている）。理念1には触れない。

JS描画ページのうち、裏のJSONが「日付＋ファイルパス」の一覧を返すもの。JSONを1回読み、`TradeDate` が8桁の行で `File` が `-` でないものから**一番新しい日付の1本だけ**を落とす。JSONとファイルの間は SLEEP_FLOOR 以上待つ（理念1）。合計2リクエストでブラウザは不要（理念2：配布物が先）。
※ オプション理論価格は**毎営業日16:45頃に掲載されるCSV**。ページの静的HTMLには見出し行しか無く、上のJSONをJSが読んで表を組み立てる【実物確認：ページ内のJSにJSONのURLとキー名が書かれている】。**【未確認】CSVの中身の列**。祝日取引実施日のデータは掲載されない。

HTML表（`JPX_HTML_TARGETS`、26件）
立会外分売、自己株式立会外買付、日々公表銘柄、特別周知銘柄、信用規制銘柄、委託保証金率、売買停止情報、注意喚起情報、株式・債券市況、市況_過去5営業日、最終清算数値、売買高売買代金、指数_JPXプライム150、指数_TOPIX、指数_JPX日経400、指数_JPXスタートアップ100、指数_ラインナップ、制限値幅_ルール表、制度信用貸借_選定銘柄、制度信用貸借_選定取消銘柄、貸借猶予期間入り銘柄、呼値制限値幅OP表、新規上場銘柄一覧、TPM新規上場、市場区分の変更銘柄一覧、上場廃止銘柄一覧
※ 指数ページは静的HTMLの仕様・改定ニュース等の表。指数の「値」は `jindex` が realvalues/3.1.txt で取得。構成銘柄ウエイト一覧・ラインナップ等のPDF/Excel/CSVは `jpx_optional` ON時に `_fetch_jpx_index_files` が各指数ページから収集・DL・表化する。
※ 後ろ4件【実物確認：2026/10/30 時点のHTMLで `pandas.read_html` の行数を数えた】
| シート名 | ページ | 表 |
|---|---|---|
| 制限値幅_ルール表 | `/equities/trading/domestic/06.html` | 基準値段→値幅の公式表 35行2列。`core/pricerange.py` の表の出どころ |
| 制度信用貸借_選定銘柄 | `/listing/others/margin/index.html` | 制度信用選定119行＋貸借選定47行（各4列） |
| 制度信用貸借_選定取消銘柄 | `/listing/others/margin/01.html` | 制度信用選定取消110行＋貸借選定取消51行（各4列・上場廃止日付き） |
| 貸借猶予期間入り銘柄 | `/listing/others/margin/02.html` | 猶予期間入り＋解除（各2行4列）。貸借＝空売り可否が近々変わる銘柄 |
| 新規上場銘柄一覧 | `/listing/stocks/new/index.html` | 102行8列（2段見出し）。上場日・公募売出価格・売買単位 |
| TPM新規上場 | `/equities/products/tpm/issues/index.html` | 84行8列（2段見出し）。TOKYO PRO Market |
| 市場区分の変更銘柄一覧 | `/listing/stocks/transfers/index.html` | 55行7列。変更日・市場区分・以前の市場区分 |
| 上場廃止銘柄一覧 | `/listing/stocks/delisted/index.html` | 141行5列。上場廃止日・上場廃止理由 |
| 呼値制限値幅OP表 | `/markets/derivatives/price-limits/index.html` | 5行4列。指数オプションの通常/第一次拡大/第二次拡大の呼値制限値幅（四半期見直し） |

※ 後ろ4件は**銘柄マスターを最新に保つための補助**。コード列を持つので横結合マスターに載る。銘柄マスターそのものは `jlist`（www2の公式検索）が本命で、この4件は「いつ・なぜ」（上場日・廃止理由・以前の市場区分）を足す役。更新見張り（9-6）の 新規上場／上場廃止銘柄一覧／市場区分の変更 は `jlist` を実行する（マスターの更新が主目的）。この4つの表は次の `jpx` 実行で入る。
※ 上2つは2段見出しなので `_store_html_tables` が「親_子」に畳む。実物では `コード_市場区分` のような列名になるが、中身はコードで、横結合マスターへの取込は成功している【実物確認】。

※ 「発行日決済取引 実施銘柄一覧」(`/equities/trading/when-issued/index.html`) は**取得対象に入れていない**。実HTMLを確認したところ、掲載が無い間は「現在ありません」の1行2列しか無く、表の採用条件（2行超かつ2列超）を満たさず毎回エラー表示になる。更新見張り（9-6）の通知のみ対象。掲載が始まったら `jpxsources.py` に1行足す。
※ 配布ファイルとHTML表で同じページ（`domestic/06.html`、`margin/index.html`、`margin/02.html`）を使うが、`page_cache` を共有しているのでページ取得は1回だけ（理念1）。

※ 「売買代金ランキング」「分割比率調整銘柄」「価格調整銘柄」はJS描画で静的HTML表が無い。
静的HTMLの対象からは外し、代わりにヘッドレスブラウザで描画後に取得する（下記 `JPX_JS_TARGETS`）。

JSページ（`JPX_JS_TARGETS`、Playwrightで描画後に `<table>` を読む。設定 `jpx_browser_pages`＝既定ON）
売買代金ランキング（/markets/equities/ranking/index.html）、分割比率調整銘柄（/rights/index.html）、価格調整銘柄（/rights/01.html）
理念1：ページ間はSLEEP_FLOOR以上待ち、WAF検知で停止。Playwright未導入なら自動でスキップ。

PDF（`JPX_PDF_TARGETS`、27件）
| シート名 | ファイル名の形 | 読み方 |
|---|---|---|
| 日報_株式相場表 | `stq_20260825.pdf` | quotes |
| 日報_概算精算表 | `est-set_20260825.pdf` | estset |
| 日報_債券相場表 | `boq_20260825.pdf` | boq |
| 月間_株式相場表 | `st_202608-2.pdf` | tables |
| 月間_株式相場表詳細版 | `st_202608.pdf` | tables |
| 銘柄別信用取引週末残高 | `20260917_mtall.pdf` | tables |
| 月報01_株式総括表 | `01_sokatu2607.pdf` | tables |
| 月報02_売買高売買代金 | `02_baibai2607.pdf` | tables |
| 月報03_株価指数株価平均 | `03_sisu2607.pdf` | tables |
| 月報04_上場株式数時価総額 | `04_jikaso2607.pdf` | tables |
| 月報05_株式利回り | `05_yield2607.pdf` | tables |
| 月報06_PER_PBR | `06_perpbr2607.pdf` | tables |
| 月報07_投資信託 | `07_etf2607.pdf` | tables |
| 月報08_債券 | `08_saiken2607.pdf` | tables |
| 月報09_投資部門別株式 | `09_t-kabu2607.pdf` | tables |
| 月報10_投資部門別ETF_REIT | `10_t-etf2607.pdf` | tables |
| 月報11_海外投資家地域別 | `11_kaigai2607.pdf` | tables |
| 月報12_信用取引現在高 | `12_sinyou2607.pdf` | tables |
| 月報13_発行済株式数増減 | `13_kabusu2607.pdf` | tables |
| 月報14_決算短信集計 | `14_tansin2607.pdf` | tables |
| 月報15_全国証券取引所統計 | `15_allse2607.pdf` | tables |
| 月報16_異動会社異動銘柄 | `16_idou2607.pdf` | tables |
| 月報17_新株落権利落 | `17_kenri2607.pdf` | tables |
| SQ履歴_指数国債金利 | `sq_his.pdf` | tables |
| SQ履歴_ミニWeeklyOP | `sq_his(mini,weekly).pdf` | tables |
| SQ履歴_商品先物OP | `sq_com_his.pdf` | tables |
| SQ履歴_電力先物週間 | `sq_com_his(elec_weekly).pdf` | tables |

SQ履歴4本は「最終清算数値・最終決済価格」ページ（`/markets/derivatives/special-quotation/index.html`）の過去分PDF。同ページの**最新値はHTML表**（`JPX_HTML_TARGETS` の「最終清算数値」。35行4列：対象/決定日/最終清算数値等/単位）で取り、こちらは履歴【実物確認：2026/10/30 のHTMLに4本】【未確認：PDFの中身が tables で読めるか】。
`sq_his.pdf` と `sq_com_his.pdf` を取り違えないよう `pattern` は `^` で先頭から固定する。ファイル名に `( ) ,` が入るのでエスケープする。

**概算精算表（`estset`）と債券相場表（`boq`）は専用パーサ**【実物確認：2026/10/29 の実PDFで検証】。汎用 `tables` では列見出しが壊れるため作った。

- `estset`（est-set、10ページ）… 行名が縦書き＋和英2段で、隣の行と文字単位で混ざって見える（`extract_text` だと `グ S ロ t Ma ー a r nd k ス a e r t 市 d 場` のように壊れる）。そこで**座標で読む**：単語を y（許容 0.8pt）でまとめ、x のすき間（1.0pt未満）で文字片をつなぎ直し、数値の x 中心を列ごとにまとめてから各行の数値を一番近い列に割り当てる。これで数値が一部しか入っていない行（TOKYO PRO Market など）も正しい列に入る。
  列は `表`／`市場`／`区分` ＋ 13列（普通取引・当日決済取引・発行日決済取引・立会外分売・立会市場計・ToSTNeT市場・合計・当月累計・当月一日平均・当月立会日数・今期累計・今期一日平均・今期立会日数）。
  `表` でページの表題（株券等売買高概算／株券等売買代金概算／債券等売買高概算＋それぞれの精算版の計7種）を分ける。13列で揃わないページは `C1`…`Cn` の仮名にして落とさず残す（理念3）。
  **制約**：`区分`（普通株／優先株等／計）は数値行に y が一番近い日本語を採るため、行間が 5pt ほどしかない箇所で**隣の行名を採ることがある**。実測で 92行中79行に区分が入り、`計` の行が `普通株` と出る例がある。値と列の対応は正しいので集計には使えるが、**区分名だけを鍵に使ってはいけない**。
- `boq`（boq、16ページ）… 1銘柄が2行（値の行＋`(利回)` の行）。発行価格と銘柄名がすき間なしでつながる（`100.090利付２年第４６６回`）ので正規表現で割る。出力は1銘柄1行22列（`BOQ_COLS`）で、利回は `始値利回` のように値とは別の列。区分（利付国債２年…その他債券の7種）も拾う。
  **実測：2026/10/29 は403銘柄すべて売買なし**（終値が入った銘柄は0件）。これはパーサの不具合ではなく、立会市場の債券普通取引に売買が無い日が普通にあるため。

月間相場表は `st_YYYYMM-2.pdf`（`-2` 付き）が株式相場表、`-2` 無しは詳細版。両方とも対象。
統計月報17種は `NN_名前YYMM.pdf`（末尾4桁が年月 YYMM）。フォルダ名は月ごとに違うので、ファイル名の日付で最新月を選ぶ。

決まりごと：
- リンクには `../` のような相対パスがある。**必ず `urllib.parse.urljoin` で完全なURLにする**
- ファイル名に日付が入っていれば一番新しい日付を選ぶ
- 配布Excelは見出しなしで読むので、**上から20行を走査して「コード」などを含む行を見出しにする**（`merge._find_header`）
- 証券コード列を持つ表は全部つないで「JPXマスター」シート1枚にする。コード列の無い表（ランキング・市況・統計月報・JSDA）だけ別シートで残す
- 統計月報17種・信用取引現在高・空売り月次なども取得対象（`jpxsources.py` 参照）。多くは市場全体の集計で銘柄コードを持たない
- 全部失敗したら `error`、一部でも取れたら `done`

### 9-3b JSDA 公社債店頭売買参考統計値（`bulk.py` + `jpxsources.JSDA_FILE_TARGETS`）
日本証券業協会（market.jsda.or.jp）の別サイト。**債券**のデータで、株式の証券コードとは別物。
`_fetch_jpx_files` を `source="jsda"` で呼んで取得する。横結合はされず個別シートで残る。
【未確認：実際のファイル名パターン。`.csv`/`.xlsx` を拾う汎用パターンで暫定対応】

### 9-4 JPX相場表PDF（`pdfparse.py`）
1銘柄が3行 【実物確認：web取得したPDFの文字】【未確認：pdfplumber での抽出結果】
```
1301 極洋                    ← コードと日本語名
KYOKUYO CO.,LTD.             ← 英語名
100 4,790.00 4,795.00 4,760.00 4,775.00 4,770.00 4,775.00 4,750.00 4,750.00 － -5.00 4,765.9829 23.4 111,524
```
3行目の14個の値（この順番）：売買単位 / 前場始値 / 前場高値 / 前場安値 / 前場終値 / 後場始値 / 後場高値 / 後場安値 / 後場終値 / 最終気配 / 前日比 / VWAP / 売買高(千株) / 売買代金(千円)
- **「－」（全角ハイフン）は「最終気配なし」。値が無くても1個として数える。数えないと以降の列が1つずれる**
- 抽出の順番は環境で前後するので、「コードの行を見つけたら次の数値行を探す」方法で読む
- VWAPと前場・後場別の値は、このPDFでしか手に入らない

**概算精算表PDF**: 罫線のある集計表。`pdfparse.parse_tables` が pdfplumber の表抽出で読む。
市場全体の集計で銘柄コードを持たないため横結合はされず、個別シートで残る。
罫線が読めないときは行テキスト（raw）に自動で切り替える。
【実物確認：ファイル名の形。中身の列構成は未確認（サンドボックスからJPXが403を返すため）】

### 9-5 Japannext PTS（`bulk.fetch_pts`）【実物確認：データの形】
**超重要：配布物は JSON ではなく JavaScript の文。`json.loads` では読めない。**
```
mdata[ 1 ] = [ "1301", "", "", "", "4705.5", "4733.0", "4658.0", "4709.5", "3600.0" ];
```
- 約定：`https://www.japannext.co.jp/pub_data/pts_info/pts_info_execution_J.js`（並び：コード / 状態 / 種別 / 売買単位 / 始値 / 高値 / 安値 / 現在値 / 出来高）
- マスター：`.../pts_info_stock_ref_data.js`（`all_stock[ i ] = [ コード, 英語名, 種別, 売買単位 ]`）
- **前日の終値は配布されていない。騰落率は「始値比」で計算する**
- 銘柄名は英語しかないので、日本語名は自分の銘柄マスターから付ける
- 出力列：証券コード / 銘柄名 / 始値 / 高値 / 安値 / 現在値 / 始値比 / 始値比(%) / 出来高 / 売買単位
- 取引の無い時間帯は0件。これは正常

### 9-5b 判定機能(C)の公式株価元：JPX日報「株式相場表」(`core/stqbar.py`)

判定機能はこれまでローカルDBの4本値（Yahoo由来）を使っていた。`stq_YYYYMMDD.pdf` は東京証券取引所が**大引け後に出す公式の相場表**で、
- 1銘柄ごとに**前場と後場の四本値が別々に**載っている
- その日の確定値（速報ではない）

ため、これを渡せば**株価の取得（Yahoo・JPX公式）が要らなくなる**うえ、「一時ストップ高／一時ストップ安」が**どちらの立会で起きたか**まで公式値で言える。

日足への畳み方（`stqbar.bars_from_frame`）
| 日足 | 作り方 |
|---|---|
| 始値 | 前場始値（無ければ後場始値＝前場が売買不成立の銘柄） |
| 高値 | max(前場高値, 後場高値) |
| 安値 | min(前場安値, 後場安値) |
| 終値 | 後場終値（無ければ前場終値＝後場が売買不成立の銘柄） |

前場・後場の高安は別キーでそのまま持たせ、`ledger._touch_session` が「前場にS高／後場にS安」のように**注記**を足す。結果（`結果` 列）の書き方は台帳の形式のまま変えない。

決まりごと：
- `updated_at` に `<日付>T15:45:00` を入れる。stqは大引け後の公式資料で常に確定値なので、`ledger._is_final` が確定と判断できる最小の時刻を渡している（空にすると当日分が pending になる）
- **日付が合う行だけに使う**。台帳の日付にstqが無ければ黙って別の日の値を使わず、DBの日足に回す（`stqbar.make_get_bar` の fallback）
- 前場・後場どちらも売買不成立の銘柄は入れない（値が無いものを0にしない＝理念3）
- 複数日のstqをまとめて渡せる（日付ごとに引く）
- ネット通信はしない。PDFは画面から選ぶ

【実物確認：stq_20261029.pdf（4,443行）＋作者の台帳（320行）】
- 日付 `2026-10-29` を自動判定、4,162銘柄の日足を作成
- 例 1301 極洋：始値4,440／高値4,475（前場4,460・後場4,475の最大）／安値4,435（前場4,435・後場4,440の最小）／終値4,475（後場終値）
- 台帳320行のうち**10/29の20行**にstqが当たり、**検算20行すべて一致・要確認0件**。
- 4228 積水化成品工業は「後場にS高」、7794・3909・3858 は「前場にS安／後場にS安」と立会まで出た
- 残り300行は日付が合わないためDBの日足に回る（1日分のstqしか渡していないため）

### 9-6 JPXの更新見張り（`core/watch.py`）

監視元（既定）は**JPXサイト更新情報のRSS** `https://www.jpx.co.jp/rss/site-updates.xml`【実物確認：2026-11-17 のRSSで52件すべて解析、ルール当たり30件（`jpx`/`taisyaku`/`jlist`）】。`watch_url` にHTMLの `https://www.jpx.co.jp/site-updates/index.html`（静的HTML・日付/分類/タイトル/リンク入り【実物確認：2026/10/30 のHTMLで50件解析】）を入れても同じ関数で読める。
トップページのお知らせ欄はJavaScriptで後から読み込むため静的HTMLに無く、**使えない**。
**RSSのフィードURL（確認済み）**：`https://www.jpx.co.jp/rss/site-updates.xml`。2026-11-17 に取得・解析を確認し、`WATCH_URL` の既定に採用した（`watch_url` 空のときこれを読む）。XML（RSS/Atom）もHTMLも同じ関数で解析できる。

やること：1回の見張りで監視元を**1リクエストだけ**読み、更新タイトルにルールが当たったものについて、その**モードだけ**取り直す。

**自動抽出まで動かすフィード（`WATCH_FEEDS`）**：`watch_url` が空のとき、見張りは次の5本を間隔1.5秒で順に読む。(1) `site-updates.xml`（サイト更新情報）、(2) `markets_news.xml`（マーケットニュース）、(3) `equities-suspended.xml`（売買停止・株式関連）、(4) `jscc/feed/feed.xml`（JSCC お知らせ）、(5) `jscc/feed/urgent_info.xml`（JSCC 緊急のお知らせ）。ティッカー表示用の `NEWS_FEEDS` はこれに `jpx-news.xml`（お知らせ）を足したもの。

**フィード単位ルール（`FEED_RULES`）**：売買停止フィードは項目タイトルが銘柄名のみ（例「ＫｅｙＨｏｌｄｅｒ（4712）」）で、下の内容ルール表のどの語にも当たらない。そこでURLに `equities-suspended` を含むフィードの各項目は、内容ルールが当たらなければフィード単位で `jpx`（売買停止・銘柄別）として記録・取り直す。jpx は「売買停止情報」ページ（`jpxsources.py`）を含むため整合する。【実物確認：2026-11-18 の売買停止RSSで株式関連の全項目が `jpx` に対応】
JSCCフィード（`jscc/feed/feed`・`jscc/feed/urgent_info`）は全項目を `jscc` モードとして記録・取り直す（JSCC統計データの更新通知）。

| 更新タイトルに含まれる語 | 取り直すモード | 備考 |
|---|---|---|
| 制限値幅 | `jpx` | 該当銘柄CSV・ルール表を取得。ただし先物・オプション・呼値等の語があれば除外（下の最後の行が拾う） |
| 超大口約定 | `jpx` | ToSTNeT 50億円以上 |
| 最終清算数値 | `jpx` | SQ値。最新値のHTML表＋履歴PDF4本 |
| 取引最終日 | `jpx` | SQ日の一覧（`<年>` の取引最終日・取引開始日 計8本） |
| オプション理論価格 | `jpx` | 日次CSV（JSON経由） |
| 発行日決済取引 | （実行しない） | 掲載が始まった可能性の通知のみ。取得先は未登録（9-3の注記） |
| 信用取引に関する規制等 | `jpx` | 空売り規制・信用規制 |
| 信用取引に関する日々公表 | `jpx` | 日々公表銘柄 |
| 銘柄別信用取引残高 | `jpx` | |
| 信用取引残高等－品貸料 | `jpx` | |
| 信用取引現在高 | `jpx` | |
| 制度信用・貸借銘柄一覧 | `taisyaku` | 日証金の貸借取引対象銘柄一覧を取り直す（作者の指定）。JPXの公式マスターも 9-3 に登録済みだが、このルールでは動かさない |
| 貸借選定取消 | `jpx` | 空売りできなくなる銘柄 |
| 猶予期間 | `jpx` | 貸借選定取消の猶予期間入り |
| 権利処理に関する情報 | `jpx` | 権利落ち・価格調整 |
| 立会外分売 | `jpx` | |
| 自己株式立会外買付 | `jpx` | |
| 売買停止 | `jpx` | サイト更新情報側のタイトル用。売買停止RSS（銘柄名のみの項目）は上記 `FEED_RULES` がフィード単位で拾う |
| 上場廃止銘柄一覧 | `jlist` | 銘柄マスター更新 |
| 新規上場 | `jlist` | 銘柄マスター更新 |
| 市場区分の変更 | `jlist` | 銘柄マスター更新 |
| 制限値幅（除外されたもの） | （実行しない） | 先物・オプション等の値幅の話。記録だけ残す |
| 証拠金 | `jscc` | JSCC 証拠金関連（呼値を含む場合は除外） |
| 清算基金 | `jscc` | JSCC 清算基金 |
| 定量的 | `jscc` | JSCC 定量的な情報開示（CPMI-IOSCO） |
| 金利スワップ | `jscc` | JSCC 金利スワップ統計 |
| CDS | `jscc` | JSCC CDS統計 |

決まりごと：
- ルールは**上から順に見て最初に当たったもの**を使う。`exclude` に挙げた語がタイトルに入っていたらそのルールは当たらず次へ進む
- 同じモードは1回の見張りで**1回だけ**実行する（`jpx` が13件当たっても実行は1回）
- 同じ更新では**二度実行しない**。鍵は `sha256(日付|タイトル|リンク)` の先頭32文字で `watch` テーブルに記録（理念3）
- **実行中・休業日は見送り**、理由を履歴に残す
- 間隔の下限は `WATCH_MIN_INTERVAL`＝10分。設定でこれより短くしても10分より下がらない
- 429/403を受けたらその場で止める（理念1）。外部送信はしない（理念5）

【実物確認：2026/10/30 のサイト更新情報】50件を読み、ルール当たり28件（`jpx` 25・`jlist` 2・通知のみ1）。初回は `jpx`・`jlist` を各1回実行。同じページを2回目に読むと新規0件・実行0件。

### 9-7 JSCC 統計データ（`core/jscc.py`）

日本証券クリアリング機構（JSCC＝ `https://www.jpx.co.jp/jscc/` ）の統計データを自動取得するモジュール。

**対象ページ（5件）**：

| キー | URL（`jpx.co.jp` 配下） | 取得形式 |
|---|---|---|
| 定量開示 | `/jscc/kaisya/fmi_pdf2.html` | xlsx / pdf / zip |
| IRS月次 | `/jscc/toukei_irs.html` | xlsx |
| CDS月次 | `/jscc/toukei_cds.html` | pdf |
| 取引所取引 | `/jscc/torihikijyo.html` | pdf |
| 国債店頭 | `/jscc/tentou.html` | pdf |

**仕組み**：各ページの HTML を `bulk._get()` で取得し、`HTMLParser`（stdlib）で `<a href="...xlsx">` 等のダウンロードリンクを抽出。ダウンロードリンクのパスにはハッシュ値のディレクトリが含まれるため（例：`/jscc/toukei_irs_archive/{hash}-att/irs_toukei_getuji_202611.xlsx`）、URL構築でなくページのスクレイピングが必要。ファイル名中の日付で降順ソートし、最新 N 件をダウンロード。保存先は `data/raw/jscc/`、SHA256 先頭16文字で重複スキップ。xlsx は `openpyxl` で読み込み DataFrame 化してシートとして返す。pdf/zip は raw 保存のみ。

**オプション（`job.opts`）**：
- `jscc_max_files`：ページあたりのダウンロード上限（既定 5）
- `jscc_pages`：対象ページの絞り込み（カンマ区切り、例 `"IRS月次,CDS月次"`。空=全対象）

**RSS 監視**：`watch.py` の `WATCH_FEEDS` に `jscc/feed/feed.xml`（お知らせ）と `jscc/feed/urgent_info.xml`（緊急のお知らせ）の2本を追加。`FEED_RULES` でフィード単位で `jscc` モードに対応。内容ルール（`RULES`）に「証拠金」「清算基金」「定量的」「金利スワップ」「CDS」の5語を追加し、サイト更新情報RSS経由でもJSCC関連の更新を検知する。

決まりごと：1.5秒待ち（`bulk._throttle`）・429/403停止・raw保存（`bulk._save_raw`）はbulkモード共通。`stop_flag` による中断に対応。循環import回避のため `_b()` で `bulk` を遅延import。

---

## 第10章 API一覧（`app.py`、全85本）

| パス | 方法 | 送るもの | 返るもの |
|---|---|---|---|
| `/` | GET | なし | 画面（10機能統合ポータル suite.html） |
| `/extract` | GET | なし | フル一括抽出UI（モード選択＋項目チェック＋実行。旧メイン index.html） |
| `/catalog-dl` | GET | なし | 日付指定DLの動的アニメ版（catalog_dl.html。ポータルのカタログタブに埋め込み） |
| `/sources-dl` | GET | なし | データソース一覧の動的アニメ版（sources_dl.html。ポータルのSourcesタブに埋め込み） |
| `/convert-dl` | GET | なし | PDF解析投入の動的アニメ版（convert_dl.html。ポータルのConvertタブに埋め込み） |
| `/combine-dl` | GET | なし | シート結合の動的アニメ版（combine_dl.html。ポータルのCombineタブに埋め込み） |
| `/viz-dl` | GET | なし | 自動グラフの動的アニメ版（viz_dl.html。ポータルのVizタブに埋め込み） |
| `/ml-dl` | GET | なし | ホワイトボックスAutoMLの動的アニメ版（ml_dl.html。ポータルのMLタブに埋め込み） |
| `/assoc-dl` | GET | なし | 3色アソシエーションの動的アニメ版（assoc_dl.html。ポータルのAssocタブに埋め込み） |
| `/ledger-dl` | GET | なし | 予想台帳の動的アニメ版（ledger_dl.html。ポータルの台帳タブに埋め込み） |
| `/sources` | GET | なし | データソース一覧ページ（サイト名・取得できる情報・その場で取得） |
| `/catalog` | GET | なし | 日付指定ダウンロードのページ（日付・種類を選んで実在ファイルを直DL） |
| `/convert` | GET | なし | PDF解析投入のページ（PDFを入れると自動で表→xlsxに変換） |
| `/viz` | GET | なし | 自動グラフ（ダッシュボード生成）のページ |
| `/assoc` | GET | なし | 3色アソシエーションのページ |
| `/ml` | GET | なし | ホワイトボックスAutoMLのページ |
| `/combine` | GET | なし | シート結合のページ（複数ファイルを1冊にまとめる） |
| `/ledger` | GET | なし | 予想台帳のページ（ストップ高/安予想の的中率・損益・理由・使った関数/シートを見返す） |
| `/api/parse-file` | POST | ファイル（A列に証券コード） | `{tickers, count}` |
| `/api/start` | POST | `{mode, tickers, options}` | `{job_id, count}`。実行中なら 409 |
| `/api/trigger` | POST | `{ts, dataset, email, nonce, device, sig}`（member_front/Apps Scriptから。HMAC署名） | `{ok, job_id, accepted, dataset}`。検証失敗は 400/403/409/429。データセット→実モード対応は `core/remote.py` のみが保持・結果はGoogle保存(gsave)でバックグラウンド起動・全経路を`audit`へ記録 |
| `/api/audit` | GET | `?limit=`（既定200・最大1000） | `{rows:[...]}` 遠隔トリガーの実行履歴（誰・端末・IP・時刻・結果）。S2導入後は管理者限定 |
| `/api/status/<job_id>` | GET | なし | 進み具合 |
| `/api/stop/<job_id>` | POST | なし | `{ok: true}` |
| `/api/retry-failed/<job_id>` | POST | なし | 失敗分だけの新しいジョブ |
| `/api/download/<job_id>` | GET | なし | 出力ファイル |
| `/api/jobs` | GET | なし | 直近20件の履歴 |
| `/api/db/summary` | GET | なし | データベースの件数など |
| `/api/db/export` | POST | `{what, format, tickers, start_date, end_date}` | DBから書き出し（ネット不要） |
| `/api/db/import` | POST | ファイル（csv/xlsx/db）、`policy`＝skip か overwrite | 取り込んだ件数・期間 |
| `/api/db/coverage` | GET | `?table=margins&tickers=` | 銘柄ごとに何日から何日まで持っているか |
| `/api/stocks/import` | POST | 銘柄一覧ファイル | 取り込んだ件数 |
| `/api/stocks/search` | GET | `?q=トヨタ` | 名前・コードで検索（最大50件） |
| `/api/stocks/facets` | GET | なし | 絞り込みの選択肢と件数 |
| `/api/stocks/all` | GET | `?market=&sector33=&sector17=&scale=&domestic=1` | 条件に合う銘柄 |
| `/api/settings` | GET | なし | 現在の設定 |
| `/api/settings` | POST | 設定 | 保存後の設定（`sleep_min` は1.5未満にならない） |
| `/api/fetch-url` | POST | `{url}` | 任意URLを1回GETし表に整形（JSON/CSV/HTML自動判別）。プレビュー＋CSV保存 |
| `/api/out/<path:name>` | GET | なし | `/api/fetch-url` が保存したCSVをダウンロード |
| `/api/out-zip` | POST | `{names:[...]}` | output内の複数ファイルを1つのZIPにまとめてダウンロード（PDF一括変換用） |
| `/api/catalog/categories` | GET | なし | JPX配布ファイルの分類（なんのデータか）一覧と件数 |
| `/api/catalog/search` | GET | `?from=&to=&q=&cats=&construct=` | 条件に合う実在ファイルの件数・分類別内訳・先頭プレビュー（通信なしの下見） |
| `/api/convert-pdf` | POST | PDFファイル | 自動解析してxlsx化。シート一覧・先頭100行プレビュー・組み立てログ・保存名 |
| `/api/alert/test` | POST | なし | 設定したWebhookへテスト通知を送る（疎通確認） |
| `/api/outputs` | GET | なし | output内の表ファイル(xlsx/csv/parquet)一覧（viz/mlの選択用） |
| `/api/viz` | POST | `{name}` か ファイル | 表からルールベースで自動ダッシュボードHTMLを生成 |
| `/api/assoc/dims` | GET | なし | 3色連想の各フィールド値と件数 |
| `/api/assoc/eval` | POST | `{selections}` | 選択に対する各値のGreen/White/Grey状態と非関連銘柄 |
| `/api/columns` | GET | `?name=` | 出力ファイルの列名一覧（目的変数選択用） |
| `/api/ml/run` | POST | `{name,target,task}` | 最適モデル探索。指標・特徴量重要度・モデル保存名 |
| `/api/combine-sheets` | POST | ファイル複数＋`names`（output選択） | 各ファイルを別シートタブにした1つのxlsxを生成。複数シートのファイルは「名前_シート名」で分割 |
| `/api/ledger/load` | POST | 予想台帳xlsx（file）か `{name}`（output選択） | 1銘柄＝1行のレコードと、日次の的中率・損益（前日終値×騰落率×100株）を返す。ネット通信なし |
| `/api/ledger/prefill` | POST | 予想台帳xlsx（file）か `{name}`（output選択） | 予想を立てる時点の自動補完。**前日終値**（空欄の行だけ）をローカルDBの日足（`prices`）から埋め、空欄だけ埋めた「_自動入力済」xlsxを output に保存（元ファイルは不変）。PTS・PTS騰落率・PTS区分はDBに持たないため埋められない（抽出直後の値のみ。候補抽出 `/api/candidates/pick` ならPTSも含めて自動で埋まる）。予想ストップ値段は空欄のままでよい（判定時に標準の値幅制限で自動計算）。`{file, summary, items, items_total}`。ネット通信なし |
| `/api/ledger/judge` | POST | 予想台帳xlsx（file）か `{name}`（output選択）＋**stq**（JPX日報の相場表PDF。複数可・任意） | 4本値で的中・騰落率・結果を判定し、空欄だけ埋めた「_判定済」xlsxを output に保存（元ファイルは不変・記入済みは検算）。`{file, summary, items, stq}`。**stqを渡すとそちらを優先**し、日付の合う行だけに使う（別の日の値は使わない）。stqに無い銘柄・日付はDBの日足に回る。15:45前に取得した日足は使わない。ネット通信なし |
| `/api/candidates/pick` | POST | 抽出xlsx（file）か `{name}`、JAX夜間リスト（night／`night_name`・任意）＋`{near, value_min, back_tol, top_n, target_date}` | 翌営業日のS高/S安候補（`pick_up`/`pick_down`）。v3の①②④のみ判定し、ssr・PTS売買代金・条件番号・確度素案・使用シート/関数を付けて返す。台帳に貼れるxlsxを output に保存。③材料・配分・手動追加は出さない。ネット通信なし |
| `/api/watch/check` | POST | `{autorun}`（省略時は設定の watch_autorun） | JPXのサイト更新情報を1回読み、新しくルールに当たった更新を `watch` に記録。autorun時は該当モードを実行（同じモードは1回・実行中/休業日は見送り）。`{hits, new, fired}` |
| `/api/watch/log` | GET | `?limit=`（既定200・最大1000） | 見張りが見つけた更新の履歴とルール一覧・既定の監視先・間隔の下限 |
| `/api/watch/latest` | GET | （なし） | ヘッダー直下ティッカー表示用。複数のJPX RSS（site-updates/markets_news/equities-suspended/jpx-news）の新着をまとめて新しい順で返す。サーバ側で5分キャッシュ（相手を叩かない）。`{items:[{date,title,url,feed}], cached_at}` |
| `/api/fibo/preview` | GET | `?tf=&tol=&min=&ratios=&sources=`（全て省略可、未指定は設定値） | フィボナッチ抽出の対話プレビュー。保存JSONを読み、パラメータに応じたヒット一覧（頭200件）を返す。外部通信しない。`{hits:[{市場,コード,名前,現在値,水準,水準の価格,距離(%),向き}], summary:[{市場区分,全銘柄数,効いている銘柄数,的中率(%)}], total_all, total_hit, ratios, timeframe, tolerance, min_range, errors}` |
| `/operations` | GET | （なし） | 取得運用ダッシュボード画面（`templates/operations.html`）を返す |
| `/api/operations` | GET | `?day=YYYY-MM-DD`（省略時は今日・JST） | 日次の取得状況。各ソースの成否・件数・最終取得時刻・再取得可否などを `core/operations.dashboard()` で集約。`{day, sources:[{name, status, count, last_at, retry, ...}], summary:{...}}` |
| `/api/operations/history/market/<source>` | GET | `?day=` | 1市場データソースの原本履歴。`{day, rows:[{fetch_id, saved_at, bytes, status, ...}]}` |
| `/api/operations/history/market/<source>/<int:fetch_id>/original` | GET | （なし） | 指定 fetch_id の原本バイト列をそのまま返す（Content-Type は保存時のもの）。見つからなければ 404 |
| `/api/operations/history/bulk` | GET | `?day=` | bulk一括ジョブの履歴。`{day, rows:[...]}` |
| `/api/operations/history/jobs/<job_id>` | GET | `?day=` | 指定 job_id の詳細履歴（ステップ・失敗・原本など）。`{day, rows:[...]}` |
| `/api/operations/report.xlsx` | GET | `?day=` | 日次運用レポート（Excel）をストリーム。`core/operations_history.daily_workbook()` が組み立て |
| `/api/operations/presets` | GET | （なし） | 保存済み取得プリセット一覧とモード選択肢。`{modes, presets:[{id, name, configuration, updated_at}]}` |
| `/api/operations/presets` | POST | `{name, configuration}` | プリセット新規保存（最大50件）。資格情報は `core/acquisition_presets.validate()` が除外。`{ok, preset:{id,name,...}}` 。同名は409 |
| `/api/operations/presets/<int:preset_id>/run` | POST | （なし） | 保存済みプリセットでジョブを起動。`{ok, job_id, mode}` 。見つからなければ 404 |
| `/api/operations/import` | POST | `multipart/form-data`: `file` と `policy` (`skip`/`overwrite`) | アップロードファイルを取り込む。`core/operations.process_import()` がフォーマット判別。`{ok, inserted, skipped, ...}` 。未対応形式は415 |
| `/api/operations/retry-source` | POST | `{source}` | 今日の失敗ソースから1つを選んで直接取得をやり直す。並列抑止ロック付き。取り直しできないソース指定は409 |

**フィボナッチ計算器＋対話プレビュー・パネル（`#fiboPanel`）**：ティッカー直下に折り畳みパネルで表示（`templates/suite.html` / `templates/index.html`。既定は閉）。左に Investing.com 日本提供のフィボナッチ計算器 iframe（`https://ssltools.investing.com/fibonacci-calculator/index.php?force_lang=11`、幅545px×高650px、`loading="lazy"`、クレジット表示付き）、右に **対話プレビュー**（範囲・許容幅・最小レンジ・比率を変えて `/api/fibo/preview` を叩き、効いている銘柄を即差し替え）。計算はサーバ側で保存JSONを読むだけ＝**外部通信なし**。
| `/explore-dl` | GET | なし | データ目録（explore_dl.html。ポータルのデータ目録タブに埋め込み） |
| `/stock-dl` | GET | `?code=`（任意。あれば開いた時点で表示） | 銘柄別ステータス（stock_dl.html。ポータルの銘柄ステータスタブに埋め込み） |
| `/api/explore/catalog` | GET | `?budget=`（秒。既定15・1〜60） | 取得済みの全**ファイル名**（`header_groups`＝同じ意味の項目をまとめた一覧、`aliases`＝今のまとめ方も返す）（一括DL原本は同じ配布物の別日・別版を1つにまとめる＋`quantsniper.db`）・**シートタブ名**（bulk_files.sheet＋DB4表）・**ヘッダー項目**（原本の見出し行／DB列とpayloadの項目名）の一覧と、取得日の範囲・状態（原本なし／表なし／読込中）。見出しの読み込みは1回budget秒まで、残りは`pending`件として返し画面が再度呼ぶ。読み取りのみ |
| `/api/explore/extract` | POST | `{files, sheets, headers, period:{mode:all/range/day, from, to, day}, preview, merge_alias(既定true), wide, date_basis(trade/fetch。既定trade)}` | 選んだファイル名・シートタブ名・ヘッダー項目（選択どうしはAND）のデータを抽出。原本は取得日、DBは日付列で期間を絞る。ヘッダーを選ぶとその列＋証券コード・取得日だけ。`merge_alias`＝同じ意味の項目名（まとめ方の組＋全角半角・空白の違い）を同じ項目として拾い、列名を選んだ名前にそろえる。`wide`＝シートごとの表に加え「証券コード×日付」で横に並べた1表（同名の列は「列名｜シート名」。コード列の無いシートは入れない）。`date_basis`＝横並びの日付：`trade`＝取引日（原本は①「日付」の組に当たる列（年月日・基準日等。Excelシリアル値も可）→②見出しより上の表題の日付（西暦・和暦・YYYYMMDD）→③ファイル名の日付→④無ければ取得日で代用。DBは日付列）／`fetch`＝取得日（原本は取得日、DBは`updated_at`の日付＝入れた／最後に更新した日）。原本の各シートには「取得日・取引日・ファイル」列、DBの表には「取得日」列が付き、シートごとに取引日の根拠の件数（`trade_basis`）を返す。`{datasets(シートごとの先頭行), wide, skipped(除外理由), file(outputに保存したxlsx。目次→横並び→各シート), total_rows}`。元データは不変 |
| `/api/explore/aliases` | POST | `{text}`（1行1組「正式名 = 別名, 別名」。空で既定に戻す） | 同じ意味の項目名のまとめ方を `data/explore_aliases.json` に保存（同じ別名を2組に入れたらエラー）。既定は 証券コード（コード・銘柄コード等）／銘柄名（銘柄名称・会社名等）／日付（年月日・基準日等）。一覧の`header_groups`と抽出の`merge_alias`に使う |
| `/api/explore/stock` | GET | `?code=&mode=&from=&to=&day=&scope=latest/period&offset=`（`save=1`でxlsx保存） | 銘柄別ステータス。銘柄マスター・DB4表（株価/信用残高/指標/内訳）・取得先別履歴で同じ日付の値が変わった記録・取得失敗の記録と、一括DL原本のその銘柄の行（5桁コードも一致）。原本は20秒ごとに区切り`next_offset`で続きを返す（画面が自動で続ける）。読み取りのみ |
| `/market-dl` | GET | なし | 市場データ225（market_dl.html。ポータルの市場データタブに埋め込み。別枠） |
| `/api/errors/urls` | GET | `?job=&limit=` | 抽出中に失敗した**実URL**の一覧（新しい順。クリックで開いて調査する用）。`_get`/`fetch_public_url`/ychart/market の失敗時に記録。読み取りのみ |
| `/api/errors/clear` | POST | `?job=` | 失敗URL一覧を消す（job指定でそのジョブ分、無指定で全部） |
| `/api/market/status` | GET | なし | nikkei225jp.com 市場データの登録ソースと取り込み状況（market_datasets）。読み取りのみ |
| `/api/market/ingest` | POST | `file`（点検JSON） | アップロードした点検JSONを取り込む（ingest_inspection_bundle）。ローカル完結・ネットに出ない。既存DBには書かない |
| `/api/market/fetch` | POST | `{sources?}` | 確定URLのソースをサイトから直接取得（fetch_live。直列1.5秒・403/429で全停止）。ローカルから実行 |
| `/api/market/records` | GET | `?source=<ソース名>&all=` | そのソースの取り込み済みレコード（既定は最新取得ぶん。payloadはJSONで展開）。未知ソースは400。読み取りのみ |
| `/api/market/export` | GET | `?all=` | 取り込み済み市場データを xlsx で書き出してダウンロード（exporter.export_market。先頭に _sources サマリー＋ソース別シート、payloadは列展開）。既定は最新取得ぶん、`all=`で全取得ぶん。データが無ければ400。読み取りのみ |

データ目録・銘柄別ステータス（`core/explore.py`）：本番DB・原本ともに**読み取りのみ**でネット通信なし。キャッシュ（`output/.explore_cache/`。見出し＝headers.json、本文＝*.pkl）は原本の更新時刻・サイズが変われば自動で読み直し、消しても次回作り直すだけ。目安（300シート×2000行で実測）：一覧の初回6.5秒→2回目以降0.01秒、銘柄ステータスの初回24秒（2回に分けて進捗表示）→2回目以降1秒。

`options` に入れられるもの：`settings.json` の全キー（第12章）＋ `start_date`、`end_date`、`as_of`、`fetched_on`、`batch_include`

`scan_base`/`scan_js`/`scan_seeds`/`scan_max_pages`/`scan_depth`：サイト調査(`sitescan`)の設定。画面では「サイト調査を有効化」直下のパネル（基点URL=福証/札証/名証/任意、JS描画トグル、ページ上限、深さ）から渡す。`scan_base` 未指定で福証。

`batch_include`：一括モード（`batch`/`batch_jpx`/`batch_pts`）で**実行する子モードを選ぶ**。実行したいモードキーのリスト（例 `["jpx","taisyaku"]`）を渡すと、そのバッチの構成のうち選ばれたものだけを元の順序で実行する（`core/runner.run_batch`）。未指定または全選択なら従来どおり全項目。画面では実行ログ付近の「一括で取得する項目を選ぶ」のチェックで指定（全チェック時は送らない）。

---

## 第11章 コマンド（`cli.py`、サブコマンド8つ）

| サブコマンド | 主なオプション |
|---|---|
| `run` | `--mode`（必須）、`--file`、`--tickers`、`--all`、`--market`、`--sector`、`--sector17`、`--scale`、`--domestic`、`--format`、`--start`、`--end`、`--as-of` |
| `export` | `--what`（prices/margins/indicators）、`--tickers`、`--start`、`--end`、`--format` |
| `stocks` | `--file`、`--sectors` |
| `import` | ファイル（複数可）、`--policy`（skip/overwrite） |
| `refill` | `--days`（既定3）、`--range`（省略時は抜けている日数から自動）、`--include-missing`、`--dry-run` |
| `market` | `--list`、`--ingest` <点検JSON｜フォルダ>、`--fetch` [ソース名,...]、`--export`、`--all` |
| `bysite` | `--rebuild`（追記ではなく今の姿を作り直す）、`--sources`（`--rebuild`時のみ。カンマ区切り） |
| `schedule` | `--at`、`--modes` |

`refill`：株価が止まっている銘柄（最新日が「今あるはずの最新日」より`--days`日以上古い銘柄。銘柄マスター基準）を探し、Yahoo日足(ychart)で取り直す。取得期間は抜けている日数から1銘柄1リクエストで済む最小の期間（1mo/3mo/6mo/1y）を自動で選ぶ。`--dry-run`で対象・止まっている日・見込み時間だけ表示。ychartの設定がオフでも、このコマンドではオンにして実行する。

`market`：nikkei225jp.com の市場データ（第三者サイト＝独立ソース）を扱う。`--list`で登録ソース（確定URL10本＋URL要検証。2026-11-17にUS系4本＋data_updが404となりverify降格）と取り込み状況、`--ingest`で保存済み原本（Console点検JSON か `<ソース名>.js/.json` のフォルダ）を取り込み、`--fetch`でライブ取得（`core.bulk._throttle`で直列1.5秒・403/429/401で全停止・原本を先に保存）、`--export`で取り込み済み市場データを xlsx 書き出し（ソース別シート。`--all`で全取得ぶん）。解析は原本JSをevalせず括弧深度走査で配列/オブジェクトを切り出す。保存先は `market_source/market_fetch/market_raw/market_record` だけで、**既存の prices/margins/indicators には書かない**。同一内容（source×SHA-256）は再保存しない（理念4）。意味未確定の列は c00.. / payload(JSON) で持ち、安易に命名しない。

`bysite`：取得先（サイト）別のDB（`core/bysite.py`）。本番の`quantsniper.db`は**読み取りのみ**。①既定は**追記型**：前回以降に増えた／更新された行を`data/by_source/<取得先>.db`に足す（`prices`/`indicators`はsource列でJ=jpx・Y=yahoo、空や未対応は`unknown`へ。`bulk_files`は登録のsourceで`bulk_files_log`へ）。古い版は消さない（同じ銘柄・日付の値が後で変わっても、変わる前の版が`updated_at`違いの行として残る。`UNIQUE(code,date,updated_at)`で二重登録もしない）。前回の続きは`data/by_source/_mark.json`。**取得が終わるたび`runner.run_job`が自動で呼ぶ**（一括の子ジョブは親の終了時。失敗しても取得は止めずログに残すだけ）。②`--rebuild`は今の姿を`data/by_source/snapshot/`に毎回作り直すスナップショット（履歴ではない。CSV/Excel原本はテーブル化、PDF等や消えたファイルは`_raw_files`にパスのみ）。`margins`/`margin_detail`はsource列を持たず、どちらも取得先別には分けられない（推測で割り振らず`_meta`に明記）。

```
python cli.py run --mode jpx
python cli.py run --mode daily --tickers 7203,6758
python cli.py run --mode margin_history --domestic --sector 機械
python cli.py run --mode merge --as-of 2026-09-11
python cli.py stocks --file data_j.xls
python cli.py import 旧データ.xlsx old.db
python cli.py export --what prices --format csv
python cli.py schedule --at 15:20,16:50 --modes taisyaku,jpx
```

---

## 第12章 設定（`settings.json`。無ければ下の初期値）

| キー | 初期値 | 意味 |
|---|---|---|
| sleep_min | 2.0 | 待ち時間の下限（秒）。**1.5未満は自動で1.5になる** |
| sleep_max | 4.0 | 待ち時間の上限（秒） |
| bulk_every | 50 | 何銘柄ごとに長めの休憩を入れるか |
| bulk_sleep | 30 | 長めの休憩の秒数 |
| headless | true | ブラウザを画面に出さない |
| incremental | true | 差分取得する |
| waf_retry | 2 | アクセス制限時にやり直す回数 |
| fail_streak | 10 | 連続何件失敗したら止めるか（0で止めない） |
| freshness_skip | true | 最新分を持っている銘柄はアクセスせずスキップ |
| skip_fetched | false | 本日すでに取得した一括データ（Japannext詳細等）は再取得しない（重複スキップ） |
| recycle_every | 50 | 何銘柄ごとにブラウザを作り直すか（0で作り直さない） |
| wait_timeout_ms | 8000 | 表が出るまで待つ上限（ミリ秒） |
| wait_switch_after | 5 | 表待ちが何回続けてタイムアウトしたら固定待機に切り替えるか |
| extract_switch_after | 3 | 読み取り方式が何回続けて失敗したら次の方式を優先するか |
| max_pages | 60 | 1銘柄で最大何ページまで遡るか |
| export_format | xlsx | 出力形式（xlsx / csv / parquet） |
| job_ttl_hours | 24 | 終わったジョブを何時間メモリに残すか |
| holidays | ["2026-09-21", "2026-09-22", "2026-09-23"] | 市場の休業日（土日は自動）。**残りの祝日は未入力** |
| schedule | ["15:20", "16:50"] | 自動実行の時刻（cli.py schedule 用） |
| schedule_modes | ["taisyaku", "jpx"] | 自動実行するモード（cli.py schedule 用） |
| trigger_enabled | false | アプリ内自動トリガーの常時オン/オフ |
| trigger_times | ["08:45"] | 自動トリガーの実行時刻（24時間表記 HH:MM・複数可） |
| trigger_mode | batch | 自動トリガーで実行するモード（既定は一括抽出） |
| trigger_holiday_skip | true | 土日・休業日(holidays)はスキップする |
| jquote_maxdisp | 25 | JPXクオートAPIの1ページ件数（25超が通るかは未確認） |
| jquote_max_pages | 300 | JPXクオート取得ページ数の上限（暴走よけ。全銘柄で約179ページ） |
| jpx_optional | false | JPX一括DLの任意項目（旧・一本化済みの信用取引現在高）を取るか |
| jax_enabled | false | JapanAlternativeXモードを有効化するか（オフ＝ボタン非表示・実行不可） |
| jpx_extra_files | [] | JPXで追加取得する配布ファイル `[["シート名","ページURL","ファイル名パターン"],…]`（目録から任意URLを追加） |
| jpx_extra_html | [] | JPXで追加取得するHTML表 `[["シート名","ページURL"],…]` |
| jpx_browser_pages | true | JS描画のJPXページをヘッドレスブラウザで取得する（売買代金ランキング等） |
| jpx_extra_js | [] | ブラウザ描画で追加取得するJSページ `[["シート名","ページURL"],…]` |
| jindex_enabled | false | JPX指数値モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| jfut_enabled | false | JPX先物モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| odx_enabled | false | ODX日報モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| jpts_enabled | false | Japannext詳細モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| regional_enabled | false | 地方取引所モード（福証・札証）を有効化するか（オフ＝ボタン非表示・実行不可） |
| pricerange_enabled | false | 値幅制限モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| exstats_enabled | false | 取引所HTML統計モード（5取引所の公式ページから表を総取り）を有効化するか（オフ＝ボタン非表示・実行不可） |
| features_enabled | false | 特徴量生成モード（DBの株価からAutoML用特徴量を計算）を有効化するか（オフ＝ボタン非表示・実行不可） |
| yahoo_enabled | false | Yahoo系3モード（daily/price_history/margin_history）を有効化するか。既定オフ＝非表示・実行不可（SPA化で不安定。株価はファイル取り込みで補える） |
| sitescan_enabled | false | サイト調査モード（取引所サイトを巡回し配布ファイルを自動発見）を有効化するか（オフ＝ボタン非表示・実行不可） |
| jpxnews_enabled | false | JPXニュースモード（JPX公式お知らせJSONの取得）を有効化するか（オフ＝ボタン非表示・実行不可） |
| offexch_enabled | false | 立会外取引モード（JSDA月間報告の全時間帯スイープ取得）を有効化するか（オフ＝ボタン非表示・実行不可） |
| odx_file_codes | [] | ODXで追加取得する contents/file のコード（例 [["F4000","名称"]]。組み込みに追加） |
| odx_table_codes | [] | ODXで追加取得する contents/table のコード（例 [["T4030","信用銘柄一覧"]]） |
| custom_sources | [] | 任意URLモードで保存した取得先の一覧 |
| catalog_from |  | 日付指定DLの開始日(YYYY-MM-DD)。空なら全期間。`/catalog` の操作で上書き |
| catalog_to |  | 日付指定DLの終了日(YYYY-MM-DD) |
| catalog_query |  | 日付指定DLの絞り込み語（内容説明・ファイル名の部分一致） |
| catalog_categories | [] | 日付指定DLで取得する分類（空＝全分類） |
| catalog_construct | false | 目録に無い日付も、-attフォルダが一定の種類だけ試行する |
| pdf_autoconvert | true | ダウンロードしたPDFを自動でスプレッドシート(xlsx)に変換して隣に保存する |
| alert_enabled | false | イベント駆動アラートを有効化（理念5の例外。URL設定かつ有効時だけ外部送信） |
| alert_webhook |  | Slack互換 Incoming Webhook URL（空＝送信しない） |
| alert_rules | [{"sheet": "空売り規制_トリガー抵触", "label": "空売り規制トリガー抵触", "op": "count>=", "value": 1}, {"sheet": "信用規制銘柄", "label": "信用規制銘柄", "op": "count>=", "value": 1}, {"sheet": "売買停止情報", "label": "売買停止", "op": "count>=", "value": 1}, {"sheet": "注意喚起情報", "label": "注意喚起", "op": "count>=", "value": 1}] | 該当したら通知するルール（シート存在/件数・数値しきい値） |
| watch_enabled | false | JPXの更新見張りを有効化（アプリ起動中のみ動く） |
| watch_interval_min | 20 | 見に行く間隔（分）。10分より短くはならない |
| watch_url |  | 監視先。空ならサイト更新情報（`core/watch.py` の既定）。RSSのXMLも可 |
| watch_autorun | true | 当たった更新のモードを自動実行する（オフなら記録だけ） |
| alphavantage_api_key |  | Alpha Vantage API のキー（モード `alphav` 用。利用者のアカウントで発行。空ならモードは案内のみ返す） |
| alphav_requests |  | Alpha Vantageに投げるリクエスト一覧。行区切りで「ラベル=function=XXX&param=value...」。コメントは `#` 始まり。例は `core/alphav.py` 冒頭参照 |
| massive_api_key |  | Massive API のキー（モード `massive` 用。空ならモードは案内のみ返す） |
| massive_requests |  | Massiveに投げるリクエスト一覧。行区切りで「ラベル=path=/vN/...?a=1&b=2」。コメントは `#` 始まり。例は `core/massive.py` 冒頭参照 |
| massive_pages_max | 1 | 1リクエスト当たりの next_url 追跡の上限（1=追わない、2以上で複数ページを縦結合） |
| massive_auth_mode | header | Massive認証方法：header(既定・Bearer送信でURLにキーを残さない) / query(URL末尾に?apiKey=) |
| daily_split_xlsx | false | 「最新データ」モード(`daily`)のExcelを「基本・指標」シートと「株価」シートの2枚に分けて出力する |
| jlist_monthly_enabled | false | JPX上場銘柄一覧(`jlist`)の月次自動取得を有効化する |
| jlist_monthly_day | 1 | `jlist` の月次自動取得日。この日以降の最初の営業日（JST）に走る |
| price_limit_auto_news | false | JPXニュースRSS(`core/jpx_limit_news.py`)から対応形式の値幅告示を自動で取り込む |
| price_limit_eligibility_path |  | 正規化した内国株の該当履歴CSVのパス（任意・空なら読み込まない） |
| price_limit_notices_path |  | 確認済みのJPX告示値CSVのパス（任意・空なら読み込まない） |

※ `freshness_skip` から `extract_switch_after` までの5つは、画面から変更できない（`settings.json` かAPIで変更）。

---

## 第13章 作成手順（ゼロから作る場合の順番）

1. `core/settings.py`：理念の数値、`MODES`、列定義、設定の読み書き
2. `core/utils.py`：コード整形、数値変換、日付、営業日、最新日の計算、待ち時間（下限つき）、シート名
3. `core/store.py`：テーブル作成と読み書き。ここで単体テストをする
4. `core/jobs.py`：Job クラス（状態・ログ・進み具合）
5. `core/exporter.py`：書き出し
6. `core/extract.py`：表の読み取り3方式と検証。**偽のHTMLで先にテストする**
7. `core/browser.py`：ブラウザ管理（待ち方・作り直し・横取り）
8. `core/scrapers.py`：Yahooの3モード。**1銘柄で試してから**増やす
9. `core/runner.py`：実行の流れ、休憩、制限検知、打ち切り、復旧
10. `app.py`：API。入力のチェックだけして、処理は `core` に任せる
11. `templates/index.html`：画面。モードのボタンは `MODES` から作る
12. `core/stocklist.py`：銘柄マスターの読み取り
13. `core/bulk.py`・`core/jpxsources.py`・`core/pdfparse.py`：一括ダウンロード
14. `core/merge.py`：横につなぐ処理
15. `core/importer.py`：手持ちデータの取り込み
16. `cli.py`：コマンド版

---

## 第14章 実装状況と残りの検証

| # | 内容 | 状態 |
|---|---|---|
| 1 | 年間の市場休業日 | 東証カレンダーと設定の追加休業日を自動実行に適用。境界日をローカルで検証済み |
| 2 | 取得の詳細設定 | 最新分スキップ、連続失敗、ブラウザ作り直し、待機切替、抽出方式切替を画面で設定可能 |
| 3 | JPX上場銘柄一覧の月次更新 | 設定した日以降の営業日に更新。同月の正常終了データを確認して重複を防止。ライブ取得は未検証 |
| 3b | ToSTNeT超大口約定情報 | URL登録と取得処理あり。取得したExcelの列は未確認 |
| 3c | 制限値幅の拡大 | 保存CSVで内国株の2営業日連続候補を表示。確認済みCSVと対応形式のJPX告示から、適用日が明記された上下限を採用。アプリからのライブRSS取得は未検証 |
| 4 | 業種平均との比較 | 最新データのExcel分割をオンにすると、同日に取得した銘柄を業種別に比較 |
| 5 | dailyのシート分割 | Excelの「基本・指標」「株価」「取得銘柄の業種比較」出力を選択可能 |
| 6 | exe化（PyInstaller） | 配布の必要が生じたときの検討項目 |
| 7 | 旧型フォルダの再取り込み | 旧環境の原本を用いた再実行は未確認 |

保存データの対象と検証件数は[市場データの取得元一覧](docs/market-sources.md)、ライブ取得の残りは第16章を参照。

---

## 第15章 注意事項と対策（実際に起きた問題）

| # | 起きたこと | 原因 | 対策（実装済み） |
|---|---|---|---|
| 1 | `130A` などの新しいコードが取れない | 正規表現が数字4桁だけ | `\d{3}[0-9A-Z]` に変更 |
| 2 | 優先株（5桁）が取れない | 同上 | `\d{5}` を追加 |
| 3 | JPXで「リンクが見つかりません」 | リンクの文字が空（アイコン画像だけ） | ファイル名で探す |
| 4 | 品貸料が取れない | ページURLが違っていた | `margin/01.html` に修正 |
| 5 | PTSが0件 | JSONだと思っていたが実はJavaScript | 専用の読み取り処理 |
| 6 | PDFの列が1つずれる | 「－」を数えていなかった | 「－」も1個として数える |
| 7 | 回線が切れているのに何時間も回り続ける | 失敗しても次へ進むだけ | 連続失敗で打ち切る |
| 8 | 同期フォルダでDBが壊れる／開けない | WALが共有メモリを使う | 使えなければ自動切替。同期フォルダに置かない |
| 9 | 古いDBの取り込みで「unable to open database」 | ファイルが無い／日本語パス | 先に存在確認し、読み取り専用で別に開く |
| 10 | 見出しの無いCSVで1行目が消える | 1行目を見出しと思い込んだ | 1行目がコードなら読み直す |
| 11 | 「1,234億円」が 1234 になる | 単位を捨てていた | 億・兆・万を掛ける |
| 12 | 制限を受けた銘柄が再開リストから消える | 残りリストを先に進めていた | その銘柄から再開 |
| 13 | Excelのシート名でエラー | `/ \ ? * [ ]` が使えない | 置き換え、31文字で切る |
| 14 | 一括DLが全部失敗しても「完了」 | 判定が無かった | 全部失敗なら error |
| 15 | 株価時系列が0行 | バグではない。休業日で新データが無い | 休業日を設定に追加 |
| 16 | 信用残に株価の値が入る危険 | 信用残の表はJSが後から出す。位置だけで読んでいた | 見出しで表の種類を確かめる。表が出るまで待つ |
| 17 | JPXの配布Excelが横結合されない | 見出しなしで読むため「コード」列が見つからない | 上から20行を走査して見出しを探す |
| 18 | 信用残の「前週比」が取れない | pandas が重複見出しを「前週比.1」にする | 比べる前に「.1」を外す |
| 19 | 数千銘柄でメモリが膨らむ | ブラウザを1つのまま使い続けた | 50銘柄ごとに作り直す |
| 20 | 最新なのに毎回1ページ見に行く | 開いてから判断していた | 開く前に最新日を計算してスキップ |
| 21 | `python cli.py --help` を打つだけでDBができる | 引数を読む前にDBを作っていた | 引数を読んでから作る（ファクトチェック中に発見） |
| 22 | JPX一括DLがMultiIndexエラーで落ちる | 2段見出しの表をpandasが多階層で読む | `_fetch_jpx_html` でMultiIndexを平坦化（実物で確認） |
| 23 | `index.html` のJSが動かない | テンプレートを別AIに渡すと `\|\|` が `\vert{}\vert{}` に文字化けすることがある | ファクトチェックで検出。渡す前にテキストで確認する |
| 24 | 概算精算表が表にならない | `parser: raw` で行テキストのまま出していた | `tables` パーサ（罫線ベース）を追加。読めなければrawにフォールバック |
| 25 | ターミナルが `GET /api/status` で埋まる | 0.9秒ごとの進捗確認がすべてログに出ていた | このログを抑制し、代わりに処理中の銘柄・行数を1行で表示 |
| 26 | 月間相場表が古い1月を拾う | ファイル名が `st_202608-2.pdf`（6桁YYYYMM）で、8桁日付しか見ていなかった | 6桁の年月も日付として認識。`-2` 付き（株式相場表）だけを対象に |
| 27 | JPXの一部HTMLで「表が見つかりません」 | 売買代金ランキング・分割比率調整・価格調整はJSで静的表が無く毎回失敗。信用取引現在高の旧2ページ(03/06.html)は一本化で配信停止 | 恒久的に取れないものは対象から削除（価格調整は配布ファイル「権利落_価格調整」で代替）。mtall・月間相場表は下記30で修正 |
| 28 | xlrd導入済みなのに「xlrdが必要」と出る | `except ImportError` が xlrd の別種エラーを捕まえられず、誤メッセージを出していた | 両エンジンを順に試し、失敗時は本当の理由を表示。HTML偽装 .xls も救済 |
| 29 | pandas 3.0 で .xls が一切読めない | pandas 3.0 が `read_excel` から xlrd を廃止（xlrd 2.0.1+ を要求、だが 2.0.1+ は .xls 非対応） | `utils.read_excel_bytes` で `xlrd.open_workbook` を直接呼ぶ。bulk・stocklist・importer 全経路をこれに統一 |
| 30 | 信用残の多ページ取得で `ERR_ABORTED`・`Page crashed` が出て銘柄を取りこぼす | 通信中断・タブ落ちを通常の失敗として次へ進めていた | クラッシュ扱いに追加し作り直して再試行。`goto` にも1回の自動リトライを追加 |
| 31 | 一括抽出が「0/13のまま」で進捗が見えない | 各ステップは子ジョブで動き、画面が見る親ジョブに子の進捗・ログが伝わっていなかった | 実行中の子ジョブの進捗・ログを親のスナップショットに合流（単体実行と同じ表示）。jquoteはページ基準で進捗更新 |
| 32 | 銘柄別週末残高(mtall)が「該当PDFなし」 | `margin/index.html` にJSで描画されリンクが出ない | 配布先の固定フォルダ `margin/tvdivq0000001rnl-att/{YYYYMMDD}_mtall.pdf` に日付を当てて直取り（直近営業日から遡る） |
| 33 | 月間相場表(st_YYYYMM)が「PDFから表を抽出できませんでした」 | 日報stqと桁組みが違い `quotes` パーサで読めない | パーサを `tables`（罫線抽出→読めなければ行テキスト）に変更。ダウンロード済みPDFは /convert でも変換可能 |
| 35 | 古いJPX PDF(131KB等)が「ページ数0／画像のみ」で変換失敗 | 古いページ構造を pdfplumber(pdfminer)が開けない（pypdfでは開ける） | `pdfconvert._normalize_pdf` で pypdf により書き直してから解析。最後の砦で pypdf テキスト抽出も追加 |
| 36 | PDFのレイアウトが多様で1手法では取りこぼす | 罫線表・余白揃え・スキャン画像など形式がバラバラ | `/convert` を多段化：ページごとに 罫線(pdfplumber)→camelot lattice→文字位置→camelot stream→座標復元→OCR の順で試し、最初に「2列2行以上の表」が取れた手法を採用。camelot/OCRは重いので pdfplumber系で取れないときだけ遅延実行。camelot/pdf2image/pytesseract 未導入でも本体は動く |
| 37 | 壊れたPDFの修復とOCR精度を強化 | pypdf修復で開けないPDFや日本語スキャンが残る | 修復段に PyMuPDF(fitz) を最優先で追加（fitz→pypdf の順。未導入ならpypdf）。OCR段に PaddleOCR(日本語高精度)を追加（Paddle→tesseract の順。未導入ならtesseract、jpn辞書があれば日本語も）。いずれも任意依存で未導入でも従来通り動く |
| 38 | JS描画のJPXページ（売買代金ランキング等）が静的取得で空 | ReactなどJSで描画されhtmlに表が無い | `_fetch_jpx_js` でヘッドレスブラウザ(Playwright)で描画後に `<table>` を取得（`JPX_JS_TARGETS`、設定 `jpx_browser_pages`）。1.5秒間隔・WAF検知で停止。表処理は静的HTMLと共通化(`_store_html_tables`) |
| 34 | 取得失敗時に理由が分からず、取れるはずのものも落とす | 1手法だけ試して失敗していた | 配布ファイル/PDFは「成功可能性の高い順」に多段で試し（①掲載ページのリンク ②配布目録の既知URL ③目録フォルダ＋日付遡り）、PDFは複数パーサ（quotes/tables/raw）を順に試す。全滅時は試した手法と各理由（404／JS描画／目録に無い／画像PDF等）をエラーに明記 |
| 39 | AutoML（`/ml`）で「翌日リターン」のような未来方向の目的変数を学習すると、検証スコアが実運用より楽観的になる危険 | `train_test_split`がランダム分割（`shuffle=True`既定）のため、同じ日付の別銘柄が学習／検証の両方に入りうる＝市場共通要因（その日の相場全体の動き）を通じて未来の情報が学習側に漏れるのと同じ結果になる | `core/automl.py`に日付列検出（`date`/`日付`/`対象日`/`取引日`/`発生日`）を追加。見つかれば古い日付75%で学習→新しい日付25%で検証する時系列分割に切替（未来の日付が学習側に混ざらない）。日付列が無い表のみ従来のランダム分割を使い、その旨を結果とレポートに明記（`split_method`） |
| 40 | 実際の予想台帳（ストップ高予想220行／ストップ安予想220行、2026/10/8〜）で確認：ストップ高予想シート側180件が**全件**的中率の集計から漏れていた（的中率が実際より高く出ていた） | 的中列（G列）が空だが騰落率（H列）・結果（I列）は入っている行があった（古い運用で的中列への記入をやめていた）。`aggregate()`は的中列が空の行を「未判定」として件数に入れないため、ストップ高側がまるごと0件（up_n=0）になっていた | `ledger.parse()`で的中列が空でも騰落率が入っていればjudge_oneと同じ定義（予想した方向に動いたか）で的中を逆算して補うよう修正。実ファイルで検証：的中率が0.805（ストップ安のみ200件）→0.7711（全380件、up_n=180/up_hit=132を含む）に修正 |
| 41 | `core/ychart.py`（Yahooチャート軽量日足）：①日付の変換がサーバーのローカル時刻依存（JST明示なし）。クラウド実行(UTC)だとYahooのタイムスタンプがJSTの0時台を指す場合に日付が1日ズレる可能性 ②長期レンジ取得時にYahoo側が粒度を黒子的に週足/月足へ落として返すケースを検知していない（月足を日足として保存しうる） | 他AI（別セッション／別DB向け）の指摘・改修案を検証して採用。①は合成データで実際にズレを再現（JST0:00のタイムスタンプが旧コードでは前日の日付になることを確認）②は`meta.dataGranularity`を未確認のまま信用していた | `_dt.timezone(+9)`を明示してJSTで日付変換。`meta.dataGranularity`が`1d`以外なら保存拒否、さらに日付が約1か月間隔で3回以上連続する場合も「月足混入の疑い」として保存拒否（`_monthly_like`）。合成データで3パターン（正常日足／月足混入／1mo明示）を検証：正常のみ保存、他2件は拒否してログに残ることを確認 |
| 42 | 実DB（773万行）の診断：①東証の休場日の行が87,397行（2000〜2006・2009・2017・2018年の年末年始・祝日。全てYahoo、99.5%が出来高0・前日と同値の埋め草）②日付がNaTで値が全部空の行7件 ③取引日なのに9割以上の銘柄が出来高0・前日と同値の日が10日（2000〜2002年。Yahoo側の欠け）。また「2回の照合でDB⇔Excelの値が逆転」は、1回目の時点でDBの月曜の行に週足（その週の最終営業日の終値。271件中263件で一致）が入っており、11/06の取り直しで日足に戻った後に、週足を含むExcelと比べたため（照合ツールのバグではない） | ychartが休場日の埋め草も日足として保存していた／古い取り込みが壊れた行を入れた／週足は過去の取得の不具合（戻したDBには残っていない） | `core/jpcal.py`（東証カレンダー）を追加し、ychartで休場日の行を保存しないよう修正。2y以上は約1年ずつ分割取得（maxの起点は2000年以降）。既存の行は `tools/db_quarantine.py` で承認制の隔離（実DBのコピーで87,404行の隔離→再実行の拒否→全件の復元を確認）。欠損日は穴になるため既定では隔離しない |

### 運用上の注意
- **ZIPを展開すると `quant_sniper\quant_sniper\` の二重フォルダになる。** `app.py` がある階層で実行する
- **新しい版に入れ替えるとき `data` フォルダを上書きしない。** Windowsなら `robocopy 新 旧 /E /XD data`
- 株価を「上書き」で取り込むときは注意。株式分割の前後で「調整済み」と「調整前」が混ざると時系列が壊れる
- 初めては1銘柄（例 `7203`）で試してから広げる
- 全銘柄（3,707件）の信用残高履歴は何時間もかかる。理念1のための仕様であり、速くしてはいけない。速くしたいなら「手持ちデータの取り込み」と「絞り込み」で量を減らす

---

## 第16章 未確認（本物で確かめていないこと）

| # | 内容 | 確かめ方 |
|---|---|---|
| 1 | 新しい `browser.py`・`extract.py` が本物のYahooで正しく動くか（模擬テストのみ） | 信用銘柄を3つ選んで「信用残高履歴」を実行し、ログ末尾の「抽出方式の内訳」を見る |
| 2 | Yahoo 信用残の表の本当の見出し名 | 上と同じ。table で読めていれば見出しは想定どおり |
| 3 | Yahoo 信用残の通信 【実物確認：`/bff-quote-stocks/v1/ajax/history/margin?code=...&page=N` で届く。`x-jwt-token` ヘッダーが要る。Playwrightが自動付与するかは未確認】 | 信用残を1銘柄実行し、ログの「抽出方式の内訳」を見る |
| 4 | Yahoo の株価ページで `?page=2` 以降が使えるか | 株価時系列を期間を広げて実行し、2ページ目の行が取れるか見る |
| 5 | JPX HTML表のうち4ページ（売買代金ランキング・分割比率調整・価格調整）が「表が見つかりません」 【実物確認：JSで描画 or 当日データ無し。要個別対応】 | ブラウザで各ページを開き、表がJSか空かを確認 |
| 6 | JPX相場表PDF・概算精算表を pdfplumber で読んだときの実際の列 | JPX一括DLを実行し各シートの列を見る |
| 7 | 日証金 `download_info.json` の本当の形 | 動いてはいる。ログに「配布情報から○件」と出れば読めている |
| 8 | Python 3.14 で全ライブラリが動くか 【pandas 3.0 + xlrd 1.2.0 の .xls 読み取りは対応済み（#29）。他ライブラリは未確認】 | `pip install -r requirements.txt` が通るか |
| 9 | 株価の「17時」、信用残の「火曜18時」という更新時刻 | 推測。遅れていれば1回余分にアクセスするだけで、データは壊れない |
| 10 | 日証金以外の一括DL・Yahoo 取得を作者の環境で最新版で実行した結果 | 未実行 |

---

## 第17章 よくある質問

**Q.「0 行を保存しました」と出た。壊れている？**
A. 最新分を持っていてスキップしただけのことが多い。ログに「取得済み」「アクセスせずスキップ」があれば正常。

**Q. マスターは最新だけ？全部？**
A. 1銘柄1行で、各銘柄の最新の値だけ。過去の時点が欲しければ「基準日」を入れる。時系列全部なら「DBから書き出す」を使う。

**Q. 速くしたい。**
A. 並列化・待ち時間短縮は理念1に反するのでしない。「手持ちデータの取り込み」で過去分を先に入れる、「内国株式のみ」「業種」で銘柄を絞る、のどちらかで量を減らす。

**Q. 新しい取得先を足したい。**
A. JPXなら `core/jpxsources.py` に1行足す。ほかのサイトは第5章の手順。まず配布ファイルが無いか調べる（理念2）。

**Q. 信用残の値がおかしい。**
A. ログの「抽出方式の内訳」を見る。json で読んでいて値が変なら、`extract_switch_after` や方式の順番（`Chain` の `order`）を見直す。表の種類の確認（見出しの照合）を外してはいけない。

---

## 第18章 ファクトチェック（`tools/factcheck.py`）

仕様書の表や数値を読み取り、コードの実際の値と機械的に突き合わせる。**目で読んで確かめるのではない。**

使い方：`quant_sniper` フォルダで `python tools/factcheck.py`。最後に「不一致 0」と出れば一致している。
本物の `data/quantsniper.db` には触れない（一時フォルダのDBで確かめる）。

### 照合している項目
| 分類 | 何と何を比べるか |
|---|---|
| ツリー | 第4章のツリー ⇔ 実在するファイル（自動でできるファイルは除く）、Pythonファイルの数 |
| API | 第10章の表 ⇔ `app.py` のルート（パスとGET/POST） |
| 設定 | 第12章の表 ⇔ `DEFAULT_SETTINGS`（キーと初期値）、画面に無い設定5つ |
| モード | 第5章の表 ⇔ `MODES`（名前・engine・銘柄入力・期間入力） |
| CLI | 第11章の表 ⇔ `cli.py <サブコマンド> --help` の実際のオプション |
| 定数 | 第7章の数値 ⇔ コード（待ち時間の下限、WAFの待ち、固定待機、待ち条件、抽出の順、更新時刻、余裕日数ほか） |
| DB | 第8章の表 ⇔ 実際に作ったテーブルの列 |
| 依存 | 第3章の表 ⇔ `requirements.txt` |
| JPX・PDF・PTS・日証金 | 第9章の表・列の並び ⇔ `jpxsources.py`・`pdfparse.py`・`bulk.py` |
| 規格 | 第7章の例（コード整形・数値変換・最新日の計算） ⇔ 関数を実際に実行した結果、銘柄数 |

### このチェッカーで**分からない**こと
- 本物のサイトで正しく動くか（それは第16章「未確認」。チェッカーは仕様書とコードが一致しているかだけを見る）
- 文章で書かれた説明（理念、経緯、注意事項の文）が正しいか
- 【模擬確認】の記述が本物でも成り立つか

---

## 第19章 実験的オプションと、あえて採用しないもの

過去に別AIへ渡した4種類の指示書（マスターステアリングプロンプト等）に載っていた機能を評価し、次のように整理した。**「速く・止まらない・検知されない」を、理念1を破らない範囲で追う。**

### 19-1 既に入っている・良い機能（有効のまま。触らない）
| 機能 | 場所 | 評価 |
|---|---|---|
| JSON通信の横取り（`page.on("response")`） | `browser.py` `_on_response`/`collect_json` | DOM構造変化に強い。抽出方式 json の材料。有効 |
| 3方式フォールバック（table/json/dom）＋列検証 | `extract.py` | 「爆弾2」（ノイズ行）対策も内包。有効 |
| 50銘柄ごとの作り直し | `browser.py` `recycle_every` | 「爆弾3」のメモリ解放。有効。ただし目的はメモリ解放だけ（検知回避ではない） |
| 日付フォーマット照合で本物行だけ通す | `extract.py`/`pdfparse.py` | 「爆弾2」対策。有効 |
| WAF検知→60/180/600秒待機→同一銘柄再試行 | `runner.py` | 有効。回数超過で `blocked` 停止（理念1） |
| クラッシュ復旧（ERR_ABORTED・Page crashed） | `browser.py`/`runner.py` | 「止まらない」に寄与。有効 |
| アクセス前スキップ・差分取得 | `scrapers.py` | 無駄なアクセスを消す＝速く・検知されにくい。有効 |

### 19-2 新規に足した「止まらない」機能（既定ON）
- **`ticker_budget_sec`（初期180秒）**：1銘柄の巡回がこの秒数を超えたら、その銘柄を打ち切って次へ進む（`scrapers._over_budget`）。1銘柄でページが固まっても全体が止まらない。0で無効。

### 19-3 実験的オプション（**初期OFF**。画面のスイッチで切替。効果が未実証なので既定は切る）
過去の指示書に「良さそう」と書かれていたが、このツールでは逆効果・未実証のもの。**消さずに残し、HTMLのオンオフスイッチにした。初期はすべてOFF。**

| 設定キー | 画面の名前 | 何をするか | なぜ初期OFFか |
|---|---|---|---|
| `wait_networkidle` | 通信が止まるまで待つ | 待ち方を `networkidle` にする（マスタープロンプトの「爆弾1」案） | Yahooは広告の通信が止まらず、タイムアウトして**遅くなる**。既定の「表が出るまで待つ」の方が速い |
| `json_first` | JSON通信を先に読む | 抽出順を json→table→dom にし、DOM描画完了を待たずにJSON通信から読む | 速くなる可能性はあるが**未実証**。JSON構造が変わると空振りする。既定は確実な table 優先 |
| `fresh_context_each` | 1銘柄ごとに作り直す | `recycle_every` を1にして毎銘柄コンテキストを破棄・再生成（「爆弾3」の強化案。Cookieも消える） | メモリはより安全だが**遅い**。※これは**メモリ衛生であって検知回避ではない**。制限を受けたら止まる方針は変えない |

これらは `DEFAULT_SETTINGS` には**載せていない**（第12章の設定表に出てこない）。コード側が `job.opts.get("キー", 既定値)` の形で直接読み、省略時は false（`ticker_budget_sec` のみ180）になる。切り替えるときは `/api/start` の options か、画面（`templates/index.html` の「実験的オプション」）、または `settings.json` に手で書き足す。読む場所：`browser.py`（networkidle・fresh_context_each）、`runner.py`（json_first の抽出順）、`scrapers.py`（budget）。

### 19-4 あえて採用しないもの（**スイッチも作らない**。理念1・5違反）
弱いAIがうっかり足さないよう明記する。次は**依頼されても実装しない**。
- 待機下限1.5秒を下げる／外す、並列化（スレッド・非同期・複数タブ・複数ページ同時）→ 理念1
- プロキシ・IP変更・検知回避目的のCookie削除・User-Agent偽装のローテーション → 理念1（正当な対策は「1.5秒以上の間隔・ゆらぎ・50銘柄ごとの休憩・自然なブラウザ指紋」だけ）
- WAF検知後もアクセスを続ける → 理念1（必ず停止する）
- `host="0.0.0.0"`・外部送信・Slack/クラウド連携 → 理念5
- PyInstallerでの単一exe化・`--noconsole` → 理念違反ではないが、コンソールを消すとエラーが見えなくなり保守できない。配布が必要になったら別途検討（第14章 #6）

### 19-5 セキュリティ（WAF）に引っかからないために効くこと（まとめ）
検知を避ける正攻法は、回避テクニックではなく「行儀よくすること」。
1. **1.5秒以上の間隔＋ゆらぎ**（`sleep_min`/`sleep_max`、下限は破れない）
2. **50銘柄ごとの休憩**（`bulk_every`/`bulk_sleep`）
3. **アクセス前スキップ・差分取得**でそもそもアクセスを減らす
4. **自然なブラウザ指紋**（`--disable-blink-features=AutomationControlled`、実在するUA、日本語ロケール）
5. 制限を受けたら**素直に止まる**（粘らない。これが結局いちばん検知されない）
