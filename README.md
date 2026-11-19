# 抽出ロイド君1号（Quant Sniper Engine PRO）

日本株のデータ収集基盤。ローカルPCで動かし、ブラウザから操作する。

## 理念
1. 相手のサーバーを壊さない（待機に下限1.5秒。UIから短くできない）
2. 公式が配布しているものはスクレイピングしない（日証金・JPXは配布ファイルを直接DL）
3. 取ったデータは絶対に失わない（1銘柄ごとにSQLiteへ即コミット）
4. 同じものを二度取りに行かない（DBにある日付はスキップ）
5. ローカル完結（外部送信なし、127.0.0.1のみ）

ネットワークドライブや同期フォルダに置くとSQLiteのWALが使えないため、自動で通常ジャーナルに切り替わる。

## クイックスタート（最短の使い方）
1. `起動.bat` をダブルクリック（Windows）、または `python app.py`。ブラウザで `http://127.0.0.1:5000` が開く。
2. 最初に一度だけ、JPX「東証上場銘柄一覧」を `data/stocks_seed.xlsx` として置くと全銘柄マスター（約4,350）が入る。無くても動く。
3. **まず「00 一括抽出」タブ**で、画面先頭の緑ボタン「**JPX系＋日証金 一括**」を押す→公式配布を順に全取得し、まとめ・DB書き出しまで自動で進む。進捗はバーとログに出る。
4. 取れたデータは「**10 銘柄ステータス**」で銘柄検索、「**09 データ目録**」で項目を選んで抽出、「**06 自動グラフ**」で可視化できる。
5. 毎日自動で回したいなら「00 一括抽出」内の「自動トリガー」で時刻を設定し、`python app.py` を起動したままにする。

通信が失敗した所は画面下の「失敗したURL一覧」に出る。クリックすれば開いて中身を確認できる。

## 画面の開き方（統合ポータル /suite）
`http://127.0.0.1:5000/`（＝`/suite`）が入口。上部のタブ（00〜11）で全機能を切り替える。各タブは個別URLでも直接開ける。中央枠は右端の縦の取っ手をドラッグで幅可変（ダブルクリックで既定に戻る）。

| # | タブ | 単独URL | 何をする所か |
|---|---|---|---|
| 00 | 一括抽出 | `/extract` | モード選択・項目チェック・実行。中核エンジン |
| 01 | 日付指定DL | `/catalog` | JPX目録から日付・種類を選んで実在ファイルを直DL |
| 02 | データソース一覧 | `/sources` | 取引所・日証金・PTS・Yahoo・任意URLを1クリック取得 |
| 03 | PDF解析変換 | `/convert` | PDFを見て取り出しロジックを自動構築しExcel化 |
| 04 | シート結合 | `/combine` | 複数ファイルを各シートタブにした1冊に結合 |
| 05 | 3色連想 | `/assoc` | 緑=選択/白=関連/グレー=非関連で「見えないデータ」を可視化 |
| 06 | 自動グラフ | `/viz` | 列の型から最適グラフを自動割当（Plotlyダッシュボード） |
| 07 | AutoML | `/ml` | 複数モデル自動探索＋特徴量重要度（ホワイトボックス） |
| 08 | 予想台帳 | `/ledger` | ストップ高/安の予想台帳の的中率・損益・根拠（下記） |
| 09 | データ目録 | `/explore` | 全ファイル名・シート名・項目を選んで期間指定で抽出 |
| 10 | 銘柄ステータス | `/stock` | 1銘柄のDB全情報＋原本の該当行をまとめて表示 |
| 11 | 市場データ225 | `/market` | nikkei225jp.com の日本・米国市場データ（別枠） |

## 取得モード
画面左の「取得モード」は用途別にグループ表示される。`※既定オフ` は詳細設定で有効化したときだけ現れる。

| モード | 取り方 | 内容 |
|---|---|---|
| **一括抽出** | 自動連鎖 | 主要ソースを順に全取得→まとめ→DB書き出しまで自動（下記） |
| 最新データ / 株価時系列 / 信用残高履歴 | ブラウザ(Yahoo) | 銘柄ごとに指標・四本値・週次信用残 |
| Japannext PTS | 直DL | Japannext PTS 全銘柄の四本値・出来高・始値比＋ランキング |
| 日証金 一括DL | 直DL | 貸借残高・品貸料率・貸借対象銘柄・制限措置 |
| JPX 一括DL | 直DL | 配布ファイル・HTML表・相場表PDF を1枚にまとめる |
| JPX クオート一括 | 直DL(公式JSON) | 全上場銘柄の当日スナップ（現在値・前日比・PER・PBR・ROE・市場・33業種） |
| ダウ平均(S&P Global) ※既定オフ | 保存JSON取込/Cookie | ダウ平均ほか海外指数の構成銘柄・日次・リスク等（下記「海外指数」） |
| フィボナッチ抽出 ※既定オフ | 保存JSON(通信なし) | 各銘柄のフィボナッチ水準を算出し、現在値が水準に乗っている銘柄を抽出（下記） |
| JPX 指数値 ※既定オフ | 直DL(公式JSON) | TOPIX系・JPX日経400等の準リアルタイム指数値（1回のみ） |
| JPX 先物 ※既定オフ | 直DL(公式JSON) | 日経225/TOPIX等の先物を限月別に（日中/ナイト） |
| ODX 日報 ※既定オフ | 直DL | 大阪デジタルエクスチェンジ(PTS)の日報・信用残・品貸料・市況概況 |
| JapanAlternativeX ※既定オフ | 直DL(POST) | PTS昼/夜の全銘柄・売買停止・空売り規制・信用残Excel |
| Japannext 詳細 ※既定オフ | 直DL | Japannext公式のCSV/JSON/信用残高xlsxを網羅（マスター・売買代金/シェア/ランキング・歩み値・空売り規制・信用情報/規制・FSA日報/四本値・信用残高日次/全体/合計） |
| 地方取引所 ※既定オフ | 直DL | 福証・札証の公式配布（福証=日報PDF/空売り規制翌日CSV/トリガーxls/気配PDF/月次相場表xlsx、札証=日報PDF/前場気配PDF）。PDFは自動表化 |
| JPX クオート詳細 | 直DL(公式JSON) | 指定銘柄の公式詳細（投資指標・決算・財務・CF・時系列OHLC）。時系列はJPX印でDB格納。要・証券コード |
| JPX 上場銘柄一覧 | 直DL | 公式検索から全上場銘柄一覧（コード・銘柄名・市場区分・業種）を取得し銘柄マスターを更新 |
| Yahoo日足(軽量) ※既定オフ | 直DL(JSON) | Yahooチャート直JSONで日足OHLC（Playwright不要・自宅IP向け）。要・証券コード。prices(Y印) |
| J-Quants 日足 ※既定オフ | 直DL(公式API) | JPX公式 J-Quants API で日足OHLC（公式・J印でDB格納）。要・証券コード＋認証キー |
| 取引所HTML統計 ※既定オフ | 直DL | 5取引所（東京・名古屋・大阪・札幌・福岡）の公式HTMLページから表を総取り |
| 特徴量生成 ※既定オフ | DB内 | DBの株価から調整後終値・多期間リターン・ボラ等を自前計算しAutoML用の表を出力（ネット不要） |
| サイト調査 ※既定オフ | 直DL | 取引所サイト（既定:福証）を巡回し配布データファイルを自動発見・一覧化 |
| JPXニュース ※既定オフ | 直DL(公式JSON) | JPX公式のお知らせ(JSON)を月別に取得して1枚にまとめる |
| 立会外取引 ※既定オフ | 直DL | JSDAの立会外取引 月間報告を全時間帯スイープで取得（公式） |
| 横結合マスター | DB内 | 証券コードで全データを1行に（最新値／基準日指定可） |
| 時系列マスター | DB内 | 証券コード×日付で株価・信用残・指標を並べる |
| 信用残まとめ | DB内 | 全ソースの信用残を1枚に（Yahoo/JPX/日証金/ODX） |
| PTSまとめ | DB内 | 各PTSの取得データを1枚に（Japannext/ODX/JapanAlternativeX） |
| 任意URL | /sources | 任意URLの表/CSV/JSONを取得（「データソース一覧」画面から） |
| 日付指定DL | /catalog | JPX配布ファイル目録から日付・種類を選んで実在ファイルを直DL（専用画面） |

JPXクオートは `quote.jpx.co.jp` の公式JSON APIで全約4,400銘柄を1系統取得し指標DB(indicators)へ保存。画面の金色ボタン「JPXクオート一括を取得（ワンクリック）」でも実行できる。

### 一括抽出（batch）
画面先頭の「一括抽出」で、次を1つずつ順に自動実行する（並列化なし＝理念1）。各ステップは個別の出力ファイルを作り、最後に成否サマリーを出す。
`jquote → jpx → jindex → jfut → jax → odx → taisyaku → PTSまとめ → 信用残まとめ → 横結合マスター → 時系列マスター → 株価DB書き出し → 指標DB書き出し`
既定オフのモード（jindex/jfut/jax/odx/jpts）も、その一括に含まれる場合は自動でオンにして実行される。
進捗は**今どのステップを処理しているか＋何パーセントか**を、画面のログ（`[一括 3/13 15%] JPX先物 を実行します`）と、`python app.py` を動かしているターミナル（`[batch] 3/13 (15%) 取得中: JPX先物 …`）の両方に表示する。画面上部の進捗バーと「◯%（done/total・残り）」も同期する。

一括は3種類あり、**実行ボタンは「実行ログ」見出しの下のバー**に置いてある：
- **取得を開始** … いま選択中のモードを実行
- **JPX系＋日証金 一括**（`batch_jpx`）… jquote→jpx→jindex→jfut→taisyaku→信用残まとめ→横結合→時系列→DB書き出し（PTSは含めない）
- **PTS系 一括**（`batch_pts`）… pts→odx→jax→jpts→PTSまとめ→信用残まとめ→DB書き出し

「**本日すでに取得したデータは再取得しない（重複スキップ）**」（設定 `skip_fetched`）をオンにすると、同じ日に取得済みの一括データ（Japannext詳細など）は再ダウンロードしない。

### 自動トリガー（アプリ内スケジューラ）
`python app.py` を起動したままにすると、画面「自動トリガー」で決めた時刻に自動実行する。
- 有効ON/OFF・実行内容（一括抽出や各モード）・時刻（24時間 `HH:MM` 複数可）・土日/休業日スキップを画面から設定
- 20秒ごとに時刻を照合し、同一分は1回だけ発火。実行中や休業日は自動スキップ
- 設定キー：`trigger_enabled` / `trigger_times` / `trigger_mode` / `trigger_holiday_skip`

### データソース一覧（/sources）
ヘッダの「データソース一覧」→ `http://127.0.0.1:5000/sources`。サイト名と取得できる情報を一覧表示し、各行の「取得」でその場で取り込める。任意URL欄にURLを入れると、サーバー側が1回GETしてJSON/CSV/HTMLの表を自動判別し、プレビュー＋CSV保存する。

### 日付指定ダウンロード（/catalog）
ヘッダの「日付指定DL」→ `http://127.0.0.1:5000/catalog`。JPXが配布するファイルの目録 `core/data/jpx_catalog.csv`（公式URL・更新日時・内容説明つき、約2,400件）を索引に、次の流れで取得する。
1. **期間・絞り込み**：開始日〜終了日（直近7/30/90日・今日・全期間のプリセット付き）と、語での絞り込み（例「信用」「空売り」「mtdaily」）。
2. **データの種類**：分類ごとのチェックリスト（件数・拡張子・日付範囲を表示）。チェックしたものだけ取得、未チェックなら全分類。＝「なんのデータか」を見て「必要／不要」を選ぶ。
3. **① 調べる**（通信なしの下見）で、目録に実在する件数・分類別内訳・一覧を確認 → **② ダウンロード**で実在ファイルを直DL。公式(jpx.co.jp)のみ・取得間隔1.5秒厳守・取得済み（同名ファイル）はスキップ。保存先は `output/catalog/<日付>/`、取得サマリーも別途出力。
- JPXは多くのファイルを公開のたびに別の `-att` ハッシュ階層へ置くため、日付からURLを推測しても外れることが多い。そのため既定は「目録にある正確なURL」だけを叩く確実動作。目録に無い日付は、フォルダが全期間一定の種類に限り「試行」として組み立てる（チェックで有効化／外れる場合あり）。
- 目録を新しくするには、更新した一覧CSVを `core/data/jpx_catalog.csv` に差し替えるだけ。

### データ・インテリジェンス機能（規格書 v1.0.0 準拠・採用分）
「次世代データ・インテリジェンス基盤」規格から、このツールに有用な機能を採用。ローカル完結・ホワイトボックス（推論ロジックはすべてコードで明示）。

- **3色アソシエーション（/assoc）** — 全上場銘柄をメモリに保持したまま、選んだ条件に対し各値を<b>緑=選択 / 白=関連 / グレー=非関連</b>で色分け。SQLの切り捨てをせず「どの銘柄・業種が選択とつながっていないか（見えないデータ）」を可視化。証券コードを基盤キーに stocks＋各データの有無（株価/信用/指標）を評価。
- **自動グラフ・ダッシュボード（/viz）** — 表ファイルを入れると列の型とカーディナリティから最適グラフ（折れ線/棒/ドーナツ/散布/ヒートマップ）を決定論的に割り当て、Plotly.jsの自己完結HTMLを生成。
- **ホワイトボックスAutoML（/ml）** — sklearn Pipeline＋GridSearchCVで回帰/分類の最適モデルを自動探索し、指標と<b>特徴量重要度</b>・モデル(.pkl)を出力。LightGBMがあれば採用、無ければGradientBoosting。評価指標は自動選択（分類=ROC-AUC/F1、回帰=RMSE）。※株価予測は過学習しやすいため「要因把握」用途を推奨。
- **シート結合（/combine）** — 複数のスプレッドシート/CSVを**1つのExcelブック**にまとめる。**各ファイルが別シートタブ**になり（ファイル名＝タブ名）、1ファイルに複数シートがある場合は「ファイル名_シート名」で分割。アップロードとoutputフォルダの既存ファイルの両方から選べる。ヘッダの「シート結合」→ `http://127.0.0.1:5000/combine`。
- **イベント駆動アラート（Slack等）** — 取得結果が規制・売買停止などに該当したらWebhook通知。理念5の唯一の例外で、<b>URLを設定し有効化したときだけ</b>外部送信（既定オフ＝一切送らない・該当はログに残す）。設定はメイン画面の「アラート通知」。
- **Parquet(zstd)＋型最適化** — Parquet出力をzstd圧縮にし、繰り返しの多い文字列列をCategorical化してメモリ・ファイルを削減。
- **来歴（リネージ）** — ジョブごとに「モード・日時・行数・出力ファイル・結合ソース」を `output/lineage/<job_id>.json` に記録（追跡可能性）。

※規格のうち FastAPI非同期・RBAC・CDC専用コネクタ(Snowflake/Salesforce)・Polars全面移行は、本ツール（ローカル単独利用）には過剰/高リスクのため見送り（差分取得は既に実装済み）。追加ライブラリ（scikit-learn/joblib、任意でlightgbm・camelot・OCR系）は未導入でも本体は動作。

### PDF解析投入（/convert）
ヘッダの「PDF変換」→ `http://127.0.0.1:5000/convert`。PDFを**まとめて**入れると、中身を見て**取り出し方（ロジック）を自動で組み立て**、スプレッドシート（Excel・xlsx）に変換する。各PDF＝1つのExcel、2件以上は「ZIPでまとめてDL」。
- **あらゆるレイアウトに対応**：ページごとに信頼順で複数手法を試し、最初に「本物の表（2列×2行以上）」が取れた手法を採用する。
  0. 開く前にページ構造を正規化（`PyMuPDF`(fitz)→`pypdf` の順。古い・壊れたPDFを開けるように）
  1. JPX相場表PDF（stq日報など）は専用パーサ
  2. 罫線表（pdfplumber）→ 3. camelot lattice（罫線・結合セル）→ 4. 文字位置表（余白揃え）→ 5. camelot stream → 6. 座標復元（単語X座標クラスタ）→ 7. **OCR**（スキャン画像PDF。`PaddleOCR`＝日本語高精度→`tesseract` の順）→ 8. それも無ければ本文テキスト
  - camelot・OCRは重いので、pdfplumber系で取れないときだけ遅延実行。複数ページ・複数表はシート分け。
- **ダウンロードしたPDFも自動で変換**：日付指定DLでPDFを取得すると、同じ場所に `.xlsx` を自動生成する（設定 `pdf_autoconvert`、既定ON）。
- 追加ライブラリ（`PyMuPDF` / `camelot-py[cv]` / `pdf2image`+poppler / `pytesseract`+tesseract / `paddleocr`+`paddlepaddle`）はすべて任意。未導入でもその手法を自動スキップして本体は動く。日本語スキャンは tesseract の `jpn` 辞書か PaddleOCR（`lang=japan`）で対応。

## データ目録（/explore）
ヘッダの「データ目録」→ `http://127.0.0.1:5000/explore-dl`。取得した**全ファイル名・シートタブ名・ヘッダー項目**を3列の一覧で表示し、選んだものだけをDBと保存済み原本から抽出する（通信なし・元データは変えず、結果は新しいxlsxで output に保存）。
- **選び方で抽出が変わる**：ファイル名→そのファイルだけ／シートタブ名→そのシートだけ／ヘッダー項目→その列を持つ全シートからその列（＋証券コード・取得日）だけ。複数選ぶと「かつ」で絞る。
- **同じ意味の項目をまとめる**：「コード／銘柄コード／証券コード」などを1つに束ねて抽出（全角半角・空白の違いも吸収）。束ね方は画面で編集でき `data/explore_aliases.json` に保存。
- **銘柄×日付で横に並べる**：選んだ項目を1つの表にまとめる。日付は**取引日／取得日**を選べる（原本は「日付の列→見出しの日付→ファイル名の日付→無ければ取得日」の順で取引日を決める）。
- 300前後のシートでも、見出しは先頭だけ読む＋キャッシュで軽い（初回だけ時間がかかる）。

## 銘柄ステータス（/stock）
ヘッダの「銘柄ステータス」→ `http://127.0.0.1:5000/stock-dl`（`?code=7203` で直接開ける）。銘柄を検索すると、その銘柄について**DBの全部**（株価＋終値グラフ・信用残高・指標・内訳）と、**一括DL原本にあるその銘柄の行**（13010のような5桁表記も一致）をまとめて表示する。同じ日付で値が変わった履歴・取得失敗の記録も出る。xlsxでも保存可。

## 市場データ225（/market・別枠）
ヘッダの「市場データ225」→ `http://127.0.0.1:5000/market-dl`。**nikkei225jp.com** の日本・米国市場データ（第三者サイト＝独立ソース）を扱う専用枠。**既存の株価DB（JPX・Yahoo・日証金）とは別テーブル**に入り、混ざらない。
- 取れるもの（実データで件数確認済みの15系列）：日経225日足OHLC、構成225銘柄の寄与度、市場横断の上昇/下落ランキング、決算イベント、更新管理15区分、2009年からの市場統計4,311×24（意味未確定の列は名前を付けず生のまま保持）／米国株一覧（通常・寄前・引後 各245）、米国個別株の速報633・マスター633、短期時系列122、業種19、ランキング各20。
- 使い方：①点検JSONを選んで取り込む（通信なし）、②「確定URLを全部取得」でサイトから直接取得（直列・1.5秒以上・403/429で自動停止）、③取り込んだソースをクリックして中身を表で確認。
- CLI：`python cli.py market --list` / `--ingest <点検JSON|フォルダ>` / `--fetch [ソース名]`。
- 注意：これは**収集だけ**。意味が未確定の項目は推測で命名しない。URL要検証の8系列（R111 等）は自動取得オフ。

## 予想台帳（/ledger・ストップ高/安の予想記録）
ヘッダの「予想台帳」→ `http://127.0.0.1:5000/ledger-dl`。手作りの「ストップ高／ストップ安 予想台帳」xlsx を読み込み、**1銘柄＝1行**のレコードに直して、日次の**的中率と損益シミュレーション**、予想理由・使った関数／シートまでまとめて見返す。外部送信なし・計算はExcel版（集計シートのCOUNTIFS／シミュレート結果シートのSUMIFS）と同じ定義。
- **読み込み（/api/ledger/load）**：xlsxをアップロードするか output のファイル名を指定。対象シートは「ストップ高予想」「ストップ安予想」（分割版優先、無ければ「予想記録」統合版）。的中数＝的中印〇/○の行、件数＝的中が空でない行。的中印が空でも騰落率があれば予想方向に動いたかで的中を逆算して補う。損益＝前日終値×騰落率×100（ストップ高予想＝買い、ストップ安予想＝空売りで符号反転）。
- **前日終値の自動補完（/api/ledger/prefill）**：空欄の前日終値だけをローカルDBの日足（prices）から埋める。PTS・PTS騰落率・PTS区分はDBに持たないので埋めない。
- **翌営業日の候補出し（/api/candidates/pick＝pick_up/pick_down）**：抽出ファイルから翌営業日のストップ高/安候補を出す。機械判定するのはv3ルールの①②④だけ（③「材料」・配分・手動追加は人の判断なので出さない）。JAX夜間の銘柄リスト（基準値段・公式ストップ値段）も渡せる。台帳に貼れる並びのxlsxを output に保存。通信なし。
- **再判定（/api/ledger/judge）**：取り込んだレコードを同じ定義で判定し直す。
- 注意：台帳の「使用した関数名」に出てくる `stop_candidates.py` は実ファイルではない。判定ルールの正は台帳「説明」シートのv1/v3条件①〜④。

## 銘柄の見張り（watch・JPX更新の自動取り直し）
JPXのサイト更新情報 `https://www.jpx.co.jp/site-updates/index.html`（静的HTML）を見張り、更新された項目だけを自動で取り直す。
- **1回の見張りで1リクエストだけ**・間隔の下限10分・429/403で停止（理念1）。見つけた更新は watch テーブルに即記録し、同じ更新で二度実行しない（理念3）。読むだけ・外部送信なし（理念5）。
- 更新タイトル→取り直すモードを `core/watch.py` の RULES で上から順に判定（例「制限値幅」→jpx）。`mode=None` の項目は実行せず知らせるだけ（人の作業が要るもの）。ルール表自体が変わった場合は `core/pricerange.py` の見直しが要る旨も併記。
- API：`/api/watch/check`（いますぐ1回。`{autorun:false}` で記録だけ）・`/api/watch/log`（見つけた更新の履歴、新しい順）。

## 海外指数・ダウ平均（dow モード）
S&P Global（spglobal.com）の公式APIから、ダウ平均などの海外指数データを取得する一括抽出モード。1レスポンスに十数個の「ホルダー」（構成銘柄・日次推移・リスク指標など）が入り、**それぞれをシート別**にして既存の一括抽出パイプラインでそのまま xlsx/csv/json に出す。**既存の株価DB（prices等）には一切書かない**（出力ファイルのみ）。
- **指数プリセット**（設定 `dow_index`）：`dow`＝ダウ平均 DJI（Price Return・既定）／`dow_tr`＝DJITR（Total Return）／`dow_ntr`＝DJINR（Net TR）／`sp500`＝S&P 500（Net TR）。
- **取り方（Akamai対策で保存JSON取込を推奨）**：spglobalはボット対策Cookieを要求し、データセンターIPを弾くことがある。そのため既定は「ブラウザで開いて保存した実レスポンスJSONを取り込む」経路（設定 `dow_json_path`・最優先・Cookie不要・確実）。Cookieを渡せばライブ取得も可能（設定 `dow_cookie`。cURLの `-b` の中身。失効に注意）。どちらも無ければ取得手順の案内だけ返す。
- **理念との整合**：ライブ取得は一括抽出と同じ1.5秒ゲート・429/403停止・受信サイズ上限。原本JSONは保存（既存を上書きしない）。
- 出力シートは日本語見出しを併記（英語も残す）。市場データ225（/market）の米国株データとは別系統。

## フィボナッチ抽出（fibo モード）
Investing.com で保存したJSONから、各銘柄の**フィボナッチ・リトレースメント水準**（23.6 / 38.2 / 50 / 61.8 / 78.6%）を算出し、**現在値がどれかの水準に乗っている銘柄だけ**を抽出する一括抽出モード。**外部通信なし**（保存JSONを読むだけ＝1リクエスト換算0）、既存DBには書かない（出力xlsxのみ）。
- **入力**：`fibo_sources`（複数ソース。1行1件で `ラベル=パス` または `パス`）、または単一の `fibo_json_path`。
- **判定の調整**：`fibo_tolerance`＝許容幅%（既定0.5。現在値が水準±この幅に入れば「効いている」）、`fibo_timeframe`＝`intraday`(当日high/low・既定)/`month`/`year`、`fibo_min_range`＝スイング幅の最小比率%（小さすぎる値動きはノイズとして除外）、`fibo_ratios`＝使う比率をカンマ区切りで上書き。
- **ヘッダのフィボナッチ計算器**：メイン画面ヘッダー直下に、スイング高値・安値を入れると各水準を自動計算する計算器（Investing.com 日本提供のiframe・折り畳み式）を常設。手計算なしで水準を確認できる。

## JPX最新更新ティッカー
メイン画面ヘッダー直下に、JPXの最新更新（見張り watch が拾ったRSS項目）を**右→左に流れるティッカー**で表示。項目クリックで該当ページを開く。マウスを乗せると停止。売買停止RSSなども自動取得の対象にできる（watch のフィード単位ルール）。

## 失敗したURL一覧（抽出中の赤文字エラーを調査）
抽出中に通信が失敗（403/429・HTTPエラー・タイムアウト・接続エラー）すると、**その実URL**を控え、実行ログの下に「**● 失敗したURL（クリックで開いて調査）**」として並べる。
- URLをクリックすると新しいタブで開き、そのまま中身を調べられる。各URLに「取得先／理由」を併記。
- ログの文章からではなく**失敗したその場所で実URL**を記録するので取りこぼさない（同じURLは1件に集約）。
- DBに残すのでジョブ終了後・画面を開き直した後でも見られる。「一括抽出」画面と「市場データ225」画面の両方にある。API：`/api/errors/urls`（一覧）・`/api/errors/clear`（消去）。

## メイン画面の幅調整
統合ポータルの中央枠は、**右端の縦の取っ手（⋮⋮）を左右にドラッグ**すると広く／狭くできる（今の幅をpxで表示）。ダブルクリックで既定（1220px）に戻り、変えた幅は記憶される。スマホ幅では取っ手は出ない。

## 保守ツール（本番DBを壊さない）
- **取得先別DB**：`python cli.py bysite`。本番の `quantsniper.db` を**読み取りだけ**で、取得先（JPX=J／Yahoo=Y、不明は unknown）ごとに分けた派生DBを `data/by_source/` に作る。取得のたびに自動で差分追記され、同じ銘柄・日付の値が後で変わっても**変わる前の版が履歴として残る**。`--rebuild` で「今の姿」を作り直す。source列を持たない信用残は分けられず、その旨を明記。
- **止まった銘柄の取り直し**：`python cli.py refill`。株価が止まっている銘柄（最新日が「あるはずの最新日」より古い）を探し、Yahoo日足で取り直す。`--dry-run` で対象と見込み時間だけ確認、`--range 1y` で過去1年分も取得元印つきで埋め直す。
- **不正行の隔離**：`python tools/db_quarantine.py`。休場日の埋め草・壊れた行・取引日の欠損日を「承認→バックアップ→隔離→いつでも復元」で片付ける。東証の休場日は外部ライブラリなしの `core/jpcal.py`（2000〜2030年を祝日一覧と照合済み）で判定。隔離した行は `_prices_quarantine` に全列JSONで残る。`scan`→判定列に「隔離」記入→`check`→`--apply`→（戻すとき）`restore`。

## 横結合マスター（merge モード）
既定は**銘柄ごとの最新値**のスナップショット。UIの「マスターの基準日」に日付を入れると、
その日以前の最新値で作る。「一括DL原本の日」はJPX・日証金の原本フォルダを指定する。
CLIは `python cli.py run --mode merge --as-of 2026-09-11`。

## JPXの取得対象
`core/jpxsources.py` のレジストリで管理。3方式を1回の実行でまとめて取り、
**証券コードを持つ表はすべて1枚のシートに横結合**してファイル数を抑える。

- file … Excel/CSV配布物（個別銘柄信用取引残高表・品貸料・空売り規制2種ほか）
- html … ページ内の表（ランキング・立会外分売・日々公表・規制銘柄・権利処理・市況など）
- pdf  … 相場表PDF（日報 stq/est-set/boq・月間 st）。VWAP・前後場別4本値が取れるのはこの経路だけ

注意点：
- **日報PDF（stq/est-set/boq）はJPXがJSON+JS描画方式に変更したため、ページのHTMLにリンクが出ない。**
  日付で決まる固定URL `/automation/markets/statistics-equities/daily/files/YYYYMM/{stq,est-set,boq}_YYYYMMDD.pdf`
  を直接組み立て、直近営業日からさかのぼって取得する。
- **信用取引現在高の「一般制度別」「週次」は、2026-09-25からJPXが「信用取引現在高」の
  `YYYYMMDD_mtcurrent.xlsx` に一本化した。** 旧2ページは任意項目（既定オフ）。
  画面「詳細設定」の「JPX一括DLの任意項目も取得」をオンにすると取りに行く（`settings.json` の `jpx_optional`）。
- 月間相場表・統計月報は月次データのため約1か月遅れ。10月頭に8月分が最新なのは正常。

取得先を足すときは `jpxsources.py` に1行足すか、コードを触らず `settings.json` に足せる（下記）。

### 設定で取得先を足す（コード変更なし）
`settings.json` に書くだけで `jpx` の取得対象を増やせる。目録（JPXのファイル一覧）から欲しいURLを選んで追加する。
```json
{
  "jpx_extra_files": [["シート名","そのファイルが載るページURL","ファイル名の正規表現"]],
  "jpx_extra_html":  [["シート名","表のあるページURL"]],
  "jpx_extra_js":    [["シート名","JS描画ページのURL"]]
}
```
`jpx_extra_files` はページ内リンクからパターン一致（最新日付）を1本DL、`jpx_extra_html` はそのページの静的 `<table>` を読む。**JS描画で静的 `<table>` が無いページ（売買代金ランキング・分割比率調整・価格調整など）は、ヘッドレスブラウザ(Playwright)で描画後に取得する**（`JPX_JS_TARGETS`／設定 `jpx_browser_pages`＝既定ON、`jpx_extra_js` で追加可）。証券コード列があれば横結合マスターにも載る。ODXも `odx_file_codes` / `odx_table_codes` で追加できる。

## 任意URLの取得（/sources）
「データソース一覧」(`/sources`) の任意URL欄にHTTP(S)のURLを入れて「取得」すると、サーバー側が1回GETし、JSON / CSV / HTMLの表を自動判別して整形、先頭100行プレビューと全行CSVを作る。ログインやCAPTCHAが要るページ、画像だけの表、アクセス制限のあるページは取得できないことがある。サイトの利用条件とアクセス間隔を守って使うこと。

## 手持ちデータの注入
過去に取ったデータを蓄積DBへ入れておくと、差分取得の起点が先に作られ、
次回のスクレイピングは直近分だけになる（理念1・理念4）。

- 対応形式：CSV / Excel（全シート自動判別）/ 別の quantsniper.db
- 列名は日本語・英語どちらでも可。旧版の出力Excel（MasterData）もそのまま入る
- 方針：「既存の日付を守る」（既定）/「手持ちで上書き」

UI：蓄積データ欄の「データを注入」。CLI：
```
python cli.py import old1.xlsx old2.csv
python cli.py import 旧型\data\quantsniper.db --policy skip
```

注意：差分取得は「DBの最新日より新しい分」だけを取る。注入データの**途中に抜けがあっても埋まらない**。
抜けの確認は `/api/db/coverage?table=margins`（銘柄ごとの最古日・最新日・件数）。

## データ上の注意（Yahoo由来の制約）
- **調整後終値はほとんど空になる。** Yahooの株価履歴ページは調整後終値をほぼ返さない
  （PER・PBRが直近数行しか出ないのと同じ、有料会員向けの挙動）。株式分割をまたぐ
  長期の騰落率計算には使えないので、必要なら別途分割情報で補正すること。
- 株価を「上書き」で取り込むときは、分割前後で「調整済み」と「調整前」が混ざると時系列が壊れる。

## 市場休業日
`settings.json` の `holidays` に祝日を入れる（土日は自動除外）。
初期値は 2026-09-21/22/23 のみ。正確な一覧は JPX のカレンダーで確認して追記すること。
休業日を入れておくと `cli.py schedule` が無駄に起動しない。

## セットアップ

### いちばん簡単（Windows・おすすめ）
`起動.bat` をダブルクリックするだけ。使えるPython(3.10〜3.14)を探し、無ければ winget で入れ、
`.venv` が無い/壊れていれば作り直し、`requirements-core.txt` を入れて起動し、ブラウザを自動で開く。
2回目以降はライブラリ導入を省くので速い。別のPCでも同じ手順で動く。
うまくいかないときは、黒いウィンドウに出た内容をそのまま相談に貼る。

### 手動（Mac/Linux、または自分で管理したい場合）
```
pip install -r requirements.txt
playwright install chromium
python app.py          # → http://127.0.0.1:5000
```
`requirements.txt` は任意のPDF-OCR等も含む全部。起動だけなら `requirements-core.txt` で足りる。

## 銘柄マスター
JPX「東証上場銘柄一覧」(data_j.xls) を `data/stocks_seed.xlsx` として置くと初回起動時に自動取込。
コードと銘柄名だけの2列CSVも受け付ける（形式は自動判別）。保持する属性：

    コード / 銘柄名 / 市場・商品区分 / 33業種区分 / 17業種区分 / 規模区分

UIでできること：
- 銘柄名で検索して1銘柄ずつ追加（例：「トヨタ」→ 7203 トヨタ自動車・輸送用機器）
- 市場区分・33業種・17業種・規模区分で絞り込み、該当件数を見てから一括投入
- 「内国株式のみ」でETF・REIT・PRO Marketを除外（4,441 → 3,707銘柄）

取得結果には銘柄名・市場区分・業種・規模区分が自動で付く。
JPXクオート一括を走らせると、銘柄名・市場区分・33業種はマスターにも補充される（既存の17業種・規模区分は消えない）。

## コマンドライン
```
python cli.py stocks                       # 登録件数を表示
python cli.py stocks --file data_j.xls      # 銘柄マスターを取り込む
python cli.py stocks --sectors             # 市場・業種の内訳を表示
python cli.py run --mode daily --all       # マスターの全銘柄を対象に実行
python cli.py run --mode daily --domestic --scale "TOPIX Core30"
python cli.py run --mode margin_history --market "プライム（内国株式）" --sector 機械
python cli.py run --mode jquote             # JPXクオート一括（全上場銘柄の当日スナップ）
python cli.py run --mode taisyaku
python cli.py run --mode daily --file codes.csv --format csv
python cli.py export --what prices --format parquet
python cli.py schedule --at 15:20,16:50 --modes taisyaku,jpx
python cli.py bysite                        # 取得先別DBを差分追記（--rebuild で作り直し）
python cli.py refill --dry-run              # 止まった銘柄を一覧（--range 1y で過去分も埋め直し）
python cli.py market --list                 # 市場データ225のソース一覧
python cli.py market --ingest 点検JSON      # 点検JSONを取り込む（通信なし）
python cli.py market --fetch                # 確定URLをサイトから直接取得
python tools/db_quarantine.py scan          # 休場日/壊れた行/欠損日を点検→check→--apply→restore
```

## 構成
```
app.py              Flask本体（API）
cli.py              コマンド実行・スケジューラ
core/settings.py    理念のガード値・モード定義・設定
core/utils.py       正規化・数値変換・待機制御
core/store.py       SQLite（prices/margins/indicators/margin_detail/stocks/bulk_files/jobs/failures
                    ＋watch/market_source/market_fetch/market_raw/market_record/fetch_errors）
core/jobs.py        ジョブ管理（失敗URLの記録を含む）
core/scrapers.py    Playwright取得（daily / price_history / margin_history）
core/bulk.py        公式配布直DL（taisyaku/jpx/pts/jquote/jax/jindex/jfut/odx）
core/jquote.py      JPXクオートAPI（全上場銘柄の当日スナップショット）
core/jpxsources.py  JPXの取得先一覧（1行足す、または settings.json で追加）
core/pdfparse.py    JPXの相場表PDFを表にする（日報の株価）
core/stocklist.py   銘柄一覧ファイルの読取（JPX形式と2列形式を自動判別）
core/merge.py       横結合マスター / 時系列 / 信用残まとめ / PTSまとめ
core/catalog.py     JPX配布ファイル目録を索引にした日付指定DL（catalog モード）
core/pdfconvert.py  PDFを自動解析してスプレッドシート(xlsx)に変換
core/alerts.py      イベント駆動アラート（規制・売買停止等をSlack等へ通知）
core/autoviz.py     ルールベース自動グラフ生成（Plotlyダッシュボード）
core/assoc.py       3色アソシエーション・エンジン（選択/関連/非関連）
core/automl.py      ホワイトボックスAutoML（sklearn Pipeline＋特徴量重要度）
core/exporter.py    Excel / CSV / Parquet(zstd)・型最適化出力
core/runner.py      実行制御・一括抽出(batch)・日付指定DL(catalog)・WAFリトライ・異常時の復旧
core/browser.py     待ち方の自動切替・定期作り直し・通信の横取り
core/extract.py     表→JSON→DOMの自動切替と列の取り違え検出
core/clean.py       HTML由来の統計表を機械可読に整形（取引所HTML統計・JPX HTML表で共用）
core/ychart.py      Yahooチャート直JSONの日足取得（軽量・長期は1年ごと分割、ychartモード）
core/jquants.py     J-Quants（JPX公式API）日足の取得（jquantsモード・認証要）
core/features.py    特徴量生成（調整後終値・多期間リターン・ボラ等）＋Sharpe評価（AutoML用）
core/stqbar.py      JPX日報「株式相場表」PDFを予想判定の公式株価元にする
core/gsink.py       Googleスプレッドシートへの送信シンク（apps_script_gsink.gs と連携）
core/remote.py      遠隔トリガー受け口（member_front → /api/trigger の検証・監査・起動）
core/importer.py    手持ちデータの取り込み
core/ledger.py      予想台帳の取り込み・的中率/損益集計（/ledger）
core/candidates.py  翌営業日のストップ高/安候補出し（pick_up/pick_down）
core/pricerange.py  制限値幅・呼値のルール表（ストップ値段の算定）
core/watch.py       JPX更新の見張りと更新項目の自動取り直し（watch）
core/explore.py     データ目録・銘柄ステータス・項目の束ね・銘柄×日付の横並び（/explore・/stock）
core/bysite.py      取得先別DB（JPX/Yahoo/unknownに分けて差分追記・履歴保持）
core/market225.py   市場データ225（nikkei225jp.com）の取り込み・直接取得・JSパース
core/dow.py         海外指数・ダウ平均(S&P Global API)の取得（dowモード・出力ファイルのみ）
core/fibo.py        フィボナッチ水準の算出と現在値が乗っている銘柄の抽出（fiboモード）
core/jpcal.py       東証の休場日判定（外部ライブラリなし・2000〜2030年を照合済み）
core/data/jpx_catalog.csv  JPX配布ファイルの目録（日付指定DLの索引）
templates/index.html   UI（モード定義はバックエンドから受け取る）
templates/sources.html データソース一覧（/sources）
templates/catalog.html 日付指定ダウンロード（/catalog）
templates/convert.html PDF解析投入（/convert）
templates/viz.html     自動グラフ・ダッシュボード（/viz）
templates/assoc.html   3色アソシエーション（/assoc）
templates/ml.html      ホワイトボックスAutoML（/ml）
templates/combine.html シート結合（/combine。複数ファイルを各タブにした1冊に結合）
templates/suite.html   統合ポータル（タブ00〜11切替・中央枠ドラッグ幅可変・失敗URL一覧）
templates/ledger_dl.html 予想台帳（/ledger-dl）
templates/explore_dl.html データ目録（/explore-dl）
templates/stock_dl.html   銘柄ステータス（/stock-dl）
templates/market_dl.html  市場データ225（/market-dl）
tools/factcheck.py  仕様書とコードの整合チェック
tools/build_manual.py  README.md から HTML版取説（docs/manual.html）を生成
tools/db_quarantine.py  休場日/壊れた行/欠損日の隔離・復元（バックアップ付き）
docs/manual.html    HTML版の取扱説明書（READMEから自動生成）
data/quantsniper.db   蓄積DB
data/stocks_seed.xlsx 初回起動時に取り込む銘柄マスター（JPX上場銘柄一覧、任意）
output/               出力ファイル / raw に取得原本
```

自動トリガーを常時動かすには `python app.py` を起動したままにする（アプリ内スケジューラ）。OS側で動かしたい場合は `cli.py schedule` をタスクスケジューラ等から起動する。
