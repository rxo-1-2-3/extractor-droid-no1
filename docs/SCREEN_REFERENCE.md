# 画面説明書（SCREEN_REFERENCE）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

画面は Flask のテンプレート（`templates/`）と `static/` の JavaScript。ヘッダーから各画面へ行く。最初の画面（`/`）は統合ポータルで、ほかの画面を中に埋め込む（`?embed=1`）。

- 画面の口：42個（転送8個を含む）。2026-12-13 に、隔離した写しで41個すべて開き、HTTP 200・JavaScript のエラー無しを確認。
- そのとき、外のサイトへ取りに行くものを2つ見つけた（`cdn.jsdelivr.net` の紙吹雪・`fonts.googleapis.com` の字体）。オフラインでは読めないだけで、画面は動く（KNOWN_ISSUES KI-07）。
- 操作の手順は README（取説）。ここは「どの画面に何があるか」の一覧。

## 画面の一覧（app.py の画面の口から）


| URL | テンプレート | 説明（SPEC 第10章） |
|---|---|---|
| `/suite`・`/index.html`・`/suite.html` | （関数内で決める） | 画面（`/` と同じ。統合ポータル） |
| `/` | （関数内で決める） | 画面（10機能統合ポータル suite.html） |
| `/manual` | `templates/manual.html` | 取扱説明書（docs/manual.html を表示。ヘッダの📖取説ボタンから開く。未生成なら404で生成方法を案内） |
| `/extract` | `templates/index.html` | フル一括抽出UI（モード選択＋項目チェック＋実行。旧メイン index.html。`?embed=1`でポータル埋め込み時に重複ヘッダ/JPXバーを隠す）。「実行」の下に「ストップ高ストップ安予想 一覧」の8つのボタンと「更新されたら自動で抽出」（入り切り・使う銘柄・見る先と時刻の表）がある（2026-12-24）。更新待ちがあるときだけ、その表と「取り直しをやめる」が出る。取得が終わると、取れなかったファイルの中身と代わりのファイルがログの下に出る（2026-12-25 に結果の所から移した）（`static/error-help.js`） |
| `/fibonacci` | `templates/fibonacci.html` | フィボナッチのページ |
| `/settings` | `templates/settings.html` | 設定のページ |
| `/operations` | `templates/operations.html` | 運用のページ（取得状況・取得プリセット・履歴） |
| `/source-ledger` | `templates/source_ledger.html` | 抽出先台帳。どこから何を取っているかを1行1シートで見る。 |
| `/fetch-results` | `templates/fetch_results.html` | 取れなかった・該当なし・見送りの記録（取得記録 manifest の results）。上に「エラーの中身と、代わりのファイル」（2026-12-24）。自動取得が動いたかの表と、「一部だけ」「失敗」で終わった取得の表（2026-12-26） |
| `/catalog-dl` | `templates/tools/catalog.html` | 日付指定DLの動的アニメ版（catalog_dl.html。ポータルのカタログタブに埋め込み） |
| `/sources-dl` | `templates/tools/sources.html` | データソース一覧の動的アニメ版（sources_dl.html。ポータルのSourcesタブに埋め込み） |
| `/convert-dl` | `templates/tools/convert.html` | PDF解析投入の動的アニメ版（convert_dl.html。ポータルのConvertタブに埋め込み） |
| `/combine-dl` | `templates/tools/combine.html` | シート結合の動的アニメ版（combine_dl.html。ポータルのCombineタブに埋め込み） |
| `/viz-dl` | `templates/tools/viz.html` | 自動グラフの動的アニメ版（viz_dl.html。ポータルのVizタブに埋め込み） |
| `/ml-dl` | `templates/tools/ml.html` | ホワイトボックスAutoMLの動的アニメ版（ml_dl.html。ポータルのMLタブに埋め込み） |
| `/assoc-dl` | `templates/tools/assoc.html` | 3色アソシエーションの動的アニメ版（assoc_dl.html。ポータルのAssocタブに埋め込み） |
| `/ledger-dl` | `templates/tools/ledger.html` | 予想台帳の動的アニメ版（ledger_dl.html。ポータルの台帳タブに埋め込み） |
| `/sources` | → `/sources-dl` へ転送 | データソース一覧ページ（サイト名・取得できる情報・その場で取得） |
| `/catalog` | → `/catalog-dl` へ転送 | 日付指定ダウンロードのページ（日付・種類を選んで実在ファイルを直DL） |
| `/backtest` | `templates/backtest.html` | スクリーナーの条件を過去に当てはめて検証する。通信しない。 |
| `/health` | `templates/health.html` | どのデータが抜けているか・止まっているかを見る。通信しない。 |
| `/watchlist` | `templates/watchlist.html` | 登録した銘柄の株価・信用残・指標を1画面に並べる。通信しない。 |
| `/screener` | `templates/screener.html` | 自前DBに数値条件をかけて銘柄を絞る。通信しない。 |
| `/tradingview` | `templates/tradingview.html` | TradingView の10ジャンルから、取る項目を選んで抽出する。 |
| `/scrape-test` | `templates/scrape_test.html` | 自作コードを書く前の下調べ用。URLを叩いてセレクタと表の当たりを見る。 |
| `/convert` | → `/convert-dl` へ転送 | PDF解析投入のページ（PDFを入れると自動で表→xlsxに変換） |
| `/viz` | → `/viz-dl` へ転送 | 自動グラフ（ダッシュボード生成）のページ |
| `/assoc` | → `/assoc-dl` へ転送 | 3色アソシエーションのページ |
| `/ml` | → `/ml-dl` へ転送 | ホワイトボックスAutoMLのページ |
| `/combine` | → `/combine-dl` へ転送 | シート結合のページ（複数ファイルを1冊にまとめる） |
| `/ledger` | → `/ledger-dl` へ転送 | 予想台帳のページ（ストップ高/安予想の的中率・損益・理由・使った関数/シートを見返す） |
| `/watch-log` | `templates/watch_log.html` | RSS見張りの状態と記録。「データの状態」の見方のひとつ。 |
| `/explore`・`/explore-dl` | `templates/tools/explore.html` | データ目録のページ |
| `/stock`・`/stock-dl` | `templates/tools/stock.html` | 銘柄別ステータスのページ |
| `/market`・`/market-dl` | `templates/tools/market.html` | 市場データ225ページ。 |
| `/technical` | （関数内で決める） | 旧テクニカル分析ページ（後方互換）。suite.html 内のタブから使う。 |
| `/errors` | `templates/errors.html` | 旧エラーページ（後方互換）。 |

## 画面ごとのボタンと入力（テンプレートから）

動的に作るボタン（JavaScript が足すもの）は含まない。


### `templates/_header.html`

- ボタン：×

### `templates/backtest.html`

- ボタン：条件を追加／検証する／削除
- 入力・選択：何営業日持つか／開始日（任意）／終了日（任意）／調べる銘柄数の上限

### `templates/errors.html`

- ボタン：更新

### `templates/fibonacci.html`

- ボタン：水準を計算／再抽出
- 入力・選択：スイング高値／スイング安値／方向上昇下降／許容幅%／最小レンジ%／比率(カンマ区切り)

### `templates/health.html`

- ボタン：診断する／取り直しを始める／調べる
- 入力・選択：何日古かったら「止まっている」とみなすか／データが1日も無い銘柄も含める／対象株価信用残高

### `templates/index.html`

- ボタン：−／100%／＋／全部選択／全部解除／重複を削除／全て消す／この条件を入れる／マスターを取込／直近3か月／直近6か月／直近1年／直近3年／全部オン／全部オフ／福証／札証／名証／JPX／自動トリガーを保存／この予定を足す／週次トリガーを保存／保存／テスト送信／続きを取得／破棄／停止して保存／ファイルを保存／失敗分だけ再取得／拡大／記録／コピー／消去／取得を開始／JPX系＋日証金 一括／PTS系 一括／この組み合わせを保存／記録を消す／閉じる／DBから書き出す ほか
- 入力・選択：銘柄マスターから探して追加／絞り込んで一括投入／内国株式のみ（ETF・REIT・PRO Marketを除く）／基準日／一括DL原本の日／出す日付／開始日／終了日／本日すでに取得したデータは再取得しない（重複スキップ）／待機の下限（秒）／待機の上限（秒）／休憩を挟む間隔（銘柄）／休憩の長さ（秒）／制限検知時の再試行／出力形式／保存先 Google送信／Google書込／取得済みの日付はスキップする（差分取得）／ブラウザを画面に表示しない／完了したら自動で保存する／完了時にデスクトップ通知を出す／株探 情報系を有効化（適時開示・決算速報・日本の大株主ディレクトリ）／株探チャートAPIを有効化 未検証（機能枠のみ）／株探チャートのコード（カンマ区切り・例 7203,6758）／Alpha Vantage APIキー／Massive APIを有効化（158+エンドポイント・全共通JSON）／Massive APIキー／Massive ページ送り上限（既定1＝next_urlを追わない）／対象市場（scanner市場スラッグ・例 japan / america）／取得上限件数（0＝全件／上限1万）／JPX指数値を有効化（TOPIX等の準リアルタイム値・1回のみ取得）／JPXニュースを有効化（JPX公式のお知らせJSONを月別に取得）／JPX先物を有効化（日経225/TOPIX等の先物・日中/ナイト）／JPX一括DLの任意項目も取得（信用現在高の一般制度別/週次）／Yahoo日足の期間／ODX日報を有効化（大阪デジタルエクスチェンジPTSの公式日報）／Japannext詳細を有効化（公式CSV/JSON/信用残高xlsxを網羅）／地方取引所を有効化（福証・札証・名証の日報/空売り/相場表）／立会外取引を有効化（JSDAの月間報告を全時間帯スイープで取得）／サイト調査を有効化（取引所サイトを巡回し配布ファイルを自動発見） ほか

### `templates/operations.html`

- ボタン：更新／一括取得の原本履歴／すべて選択／すべて解除／保存／新規入力に戻す／検品する／取り込む／閉じる
- 入力・選択：確認日（JST）／状態／名前／取得モード／出力形式 ExcelCSVParquet／証券コード（改行・空白・カンマ区切り）／開始日／終了日／取得済みの最新データを省略／DBにある期間を省略／ファイル／株価・信用残の既存行 既存データを優先ファイルの内容で更新／検品した内容を蓄積DBへ保存する

### `templates/scrape_test.html`

- ボタン：テスト取得
- 入力・選択：URL／CSSセレクタ（任意）／属性（任意）

### `templates/screener.html`

- ボタン：条件を追加／全部消す／絞り込む／削除

### `templates/settings.html`

- ボタン：設定を保存／バックアップから復元／初期設定に戻す／全部オン／全部オフ／↑／↓／セット（T_N_E と抽出ロイド君in・out を作る）／保存済みWebhookへテスト送信／このモードを全選択／全解除（＝全項目）／項目の設定を保存／RSSを追加／RSSの設定を保存／試す／削除／条件を追加／いま確かめる／条件を保存／いま控えを取る／一覧を更新／書き出す／取り込む
- 入力・選択：保存した値を削除する／書き出すデータ株価信用残高指標／取込時の方針既存データを保持する既存データを上書き／手持ちデータ

### `templates/source_ledger.html`

- ボタン：絞り込む／条件をもどす
- 入力・選択：さがす／まとまり ぜんぶ／見出しの状態 ぜんぶ／取得 ぜんぶ 取得できた 取れなかった／列をぜんぶ横に並べる

### `templates/suite.html`

- ボタン：閉じる ×／取得／×

### `templates/tradingview.html`

- ボタン：おすすめ／ジャンル／カスタム／一括オン／一括オフ／選んだ内容で抽出する／全ての内容で抽出する／停止／ファイルを受け取る
- 入力・選択：おすすめ5つ／ジャンル10個／カスタム1〜3・おすすめを写す・項目を探す・項目のチェック／株とファンドの国／オプションのもとになる銘柄

### `templates/technical.html`

- ボタン：分析する
- 入力・選択：証券コード（最大20銘柄）／反転率（%）／基準 高値・安値 終値／パターン／波（例 3,5）／方向 どちらも 上昇 下降／最低スコア

### `templates/tools/assoc.html`

- ボタン：選択をクリア ↺

### `templates/tools/catalog.html`

- ボタン：直近7日／直近30日／直近90日／今日／期間なし(全期間)／全選択／全解除／🔍 ① 調べる（下見・通信なし）／⚡ ② ダウンロード開始
- 入力・選択：開始日 (FROM)／終了日 (TO)／語で絞る (任意・内容説明/ファイル名)

### `templates/tools/combine.html`

- ボタン：1冊に結合する／クリア／×
- 入力・選択：または出力フォルダから選ぶ（Ctrl / ⌘ で複数選択）

### `templates/tools/convert.html`

- ボタン：まとめて変換する／一覧をクリア

### `templates/tools/explore.html`

- ボタン：再読み込み／表示中を全選択／解除／まとめ方を編集／保存して一覧を作り直す／選んだデータを抽出
- 入力・選択：全ての期間／期間指定／単日／選んだファイル・シートで右の一覧を絞る／同じ意味の項目をまとめる／銘柄×日付で横に並べた1つの表も作る／取引日／取得日／${main}${sub}

### `templates/tools/ledger.html`

- ボタン：読み込む／前日終値をDBから自動入力／候補を出す／判定する／足りない株価をJPX公式から取得／Yahooから取得（速い）
- 入力・選択：① 台帳xlsxをアップロード／② または outputから選ぶ／予想対象日／①のしきい値 sr／①の売買代金（円）／片側の件数／日付／種類／的中／信用信頼度／銘柄名・コード検索

### `templates/tools/market.html`

- ボタン：このファイルを取り込む／確定URLを全部取得／消去／Excelでダウンロード／再読み込み
- 入力・選択：全取得ぶんを見る（既定は最新のみ）

### `templates/tools/ml.html`

- ボタン：学習する
- 入力・選択：ファイル／目的変数（予測したい列）／タスク

### `templates/tools/sources.html`

- ボタン：いま見に行く（実行あり）／記録だけ（実行しない）／取得
- 入力・選択：証券コード（カンマ・改行区切り。例 7203, 130A, 9432）

### `templates/tools/stock.html`

- ボタン：表示／xlsxで保存
- 入力・選択：全ての期間／期間指定／単日／一括DLの原本は各シートの最新の取得日だけ見る（速い）

### `templates/tools/viz.html`

- ボタン：ダッシュボード生成
- 入力・選択：出力ファイルから選ぶ／または ファイルをアップロード

### `templates/watchlist.html`

- ボタン：追加する
- 入力・選択：証券コード（カンマ区切りでまとめて追加できます）／覚書（任意）

