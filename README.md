# 抽出ロイド君1号（Quant Sniper Engine PRO）

日本株のデータ収集基盤。ローカルPCで動かし、ブラウザから操作する。公式の配布ファイル・公式API・公開ページ・PTS（私設取引所）・海外指数までを、相手に負荷をかけずに集め、1つのSQLiteに蓄積し、Excel/CSV/JSONに取り出す。取得・加工・可視化・予想台帳・銘柄監視・保守までを1つの画面（統合ポータル）で完結させる。

## 目次
- [理念](#理念) ― 必ず守る5つの原則
- [クイックスタート（最短の使い方）](#クイックスタート最短の使い方) ― 起動して最初の1回
- [画面の開き方（統合ポータル /suite）](#画面の開き方統合ポータル-suite) ― タブ00〜11の一覧
- [取得モード](#取得モード) ― ざっくり早見表
- [全モード詳細リファレンス](#全モード詳細リファレンス) ― 1モードずつ：取得先・必要なもの・オプション・出力・注意
- [一括抽出のしくみ](#一括抽出のしくみ) ― 自動連鎖で何が起きるか
- [自動トリガー（毎日決まった時刻に）](#自動トリガー毎日決まった時刻に)
- [データソース一覧（/sources）](#データソース一覧sources)
- [日付指定ダウンロード（/catalog）](#日付指定ダウンロードcatalog)
- [データ・インテリジェンス機能](#データインテリジェンス機能) ― 3色連想・自動グラフ・AutoML
- [PDF解析投入（/convert）](#pdf解析投入convert)
- [データ目録（/explore）](#データ目録explore)
- [銘柄ステータス（/stock）](#銘柄ステータスstock)
- [市場データ225（/market・別枠）](#市場データ225market別枠)
- [海外指数・ダウ平均（dow モード）](#海外指数ダウ平均dow-モード)
- [フィボナッチ抽出（fibo モード）](#フィボナッチ抽出fibo-モード)
- [Alpha Vantage API（alphav モード）](#alpha-vantage-apialphav-モード)
- [Massive API（massive モード）](#massive-apimassive-モード)
- [取得運用ダッシュボード（/operations）](#取得運用ダッシュボードoperations)
- [予想台帳（/ledger）](#予想台帳ledgerストップ高安の予想記録)
- [銘柄の見張り（watch）](#銘柄の見張りwatchjpx更新の自動取り直し)
- [JPX最新更新ティッカー](#jpx最新更新ティッカー)
- [失敗したURL一覧](#失敗したurl一覧抽出中の赤文字エラーを調査)
- [メイン画面の操作（表示・ログ・記録）](#メイン画面の操作表示ログ記録)
- [横結合マスター（merge）](#横結合マスターmerge-モード)
- [手持ちデータの注入](#手持ちデータの注入)
- [保守ツール（本番DBを壊さない）](#保守ツール本番dbを壊さない)
- [設定項目リファレンス](#設定項目リファレンス) ― settings.json の全キー
- [コマンドライン完全リファレンス](#コマンドライン完全リファレンス) ― cli.py の全サブコマンド
- [API一覧（開発者向け）](#api一覧開発者向け)
- [データベースのテーブル](#データベースのテーブル)
- [データ上の注意](#データ上の注意yahoo由来の制約) ／ [市場休業日](#市場休業日) ／ [セットアップ](#セットアップ) ／ [構成](#構成)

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
5. 毎日自動で回したいなら「設定」→「自動取得と営業日」で時刻を設定し、`python app.py` を起動したままにする。

通信が失敗した所は画面下の「失敗したURL一覧」に出る。クリックすれば開いて中身を確認できる。

## 画面の開き方（統合ポータル /suite）
`python app.py` または起動スクリプトで起動し、`http://127.0.0.1:5000/`（`/suite`）を開きます。12ツールは同じページ内で切り替わります。各ツールのURLも使用できます。専用ページ「フィボナッチ」「設定」「取得運用」「取説」はヘッダーから開きます。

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
画面左の「取得モード」は用途別にグループ表示される。`※既定オフ` は「設定」の取得モードで有効化したときだけ現れる。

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
| Alpha Vantage API ※既定オフ | 直DL(公式API) | `alphavantage.co` の統一クエリAPIから130+のデータ（株価/指数/オプション/FX/仮想通貨/商品/経済指標/テクニカル指標/ニュース等）。要APIキー |
| Massive API ※既定オフ | 直DL(公式API) | `api.massive.com` のREST APIから158+のエンドポイント（株50/オプション24/先物9/指数13/FX20/仮想通貨20/経済5/代替2/パートナー15）。要APIキー |
| JPX 指数値 ※既定オフ | 直DL(公式JSON) | TOPIX系・JPX日経400等の準リアルタイム指数値（1回のみ） |
| JPX 先物 ※既定オフ | 直DL(公式JSON) | 日経225/TOPIX等の先物を限月別に（日中/ナイト） |
| ODX 日報 ※既定オフ | 直DL | 大阪デジタルエクスチェンジ(PTS)の日報・信用残・品貸料・市況概況 |
| 株探ランキング ※既定オフ | 直DL(公開HTML) | 株探の/warning/公開ランキング12種（売買代金・出来高・52週高安・PTS昼夜の騰落/代金/出来高。遅延の公開値。下記） |
| 株探 情報系 ※既定オフ | 直DL(公開HTML) | 株探の適時開示・決算速報・日本の大株主ディレクトリ（公開値。下記） |
| JPX株価検索 ※既定オフ | 直DL(公式HTML) | JPX公式 quote.jpx の一覧（現在値/前日比/売買高/ROE/PER/PBR。下記） |
| 株探チャートAPI ※未検証・既定オフ | 直DL(API) | 機能枠のみ。chart_codesの各コードで生レスポンス保存（下記） |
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
| 統合マスター | DB内 | 全銘柄×全期間を正準スキーマ1枚に統合。JPX最優先・JPX印・年別シート（下記） |
| TradingViewスクリーナー | scanner.tradingview.com | 対象市場の全銘柄×任意指標を公開スクリーナーから一括JSON取得。キー不要（下記） |
| 任意URL | /sources | 任意URLの表/CSV/JSONを取得（「データソース一覧」画面から） |
| 日付指定DL | /catalog | JPX配布ファイル目録から日付・種類を選んで実在ファイルを直DL（専用画面） |

JPXクオートは `quote.jpx.co.jp` の公式JSON APIで全約4,400銘柄を1系統取得し指標DB(indicators)へ保存。画面の金色ボタン「JPXクオート一括を取得（ワンクリック）」でも実行できる。

## 全モード詳細リファレンス
各モードは「取得モード」の選択と、画面のチェック項目・設定で動く。**要コード**＝証券コードの入力/ファイルが要る。**既定オフ**＝「設定」のスイッチを入れると選べる。出力は特記なければ `output/` に xlsx（設定で CSV/JSON/Parquet も可）。

### 一括（自動連鎖）
- **一括抽出（batch）**：公式・PTS・地方・HTML統計・ニュース・立会外・値幅・まとめ・特徴量まで、オンになっている取得先を順に全部取り、まとめとDB書き出しまで自動。項目はチェックで選べる。
- **JPX系＋日証金 一括（batch_jpx）**：JPXクオート／配布ファイル／指数／先物＋日証金 → まとめ → DB書き出し。毎朝の定番。
- **PTS系 一括（batch_pts）**：Japannext／ODX／JapanAlternativeX／Japannext詳細 → PTSまとめ・信用残まとめ。

### 公式取得（JPX・日証金）
- **JPX クオート一括（jquote）**：全上場銘柄の当日スナップ（現在値・前日比・PER・PBR・ROE・市場・33業種）。公式JSON。
- **JPX クオート詳細（jquote_detail）**：**要コード**。指定銘柄の公式詳細（投資指標・決算・財務・CF・時系列OHLC）。時系列は**JPX印でDBに格納**。
- **JPX 上場銘柄一覧（jlist）**：公式検索（JJK010020）から全銘柄一覧（コード・銘柄名・市場区分・業種）を取得し**銘柄マスターを更新**。生HTMLも保存。「自動トリガー」で有効にすると、指定日以降の起動中の営業日に月1回更新できます。
- **JPX 一括DL（jpx）**：配布ファイル・HTML表・相場表PDFをまとめて取得（PDFは自動表化）。
- **JPX 指数値（jindex）※既定オフ**：TOPIX系・JPX日経400等の準リアルタイム指数値（1回のみ）。
- **JPX 先物（jfut）※既定オフ**：日経225／TOPIX等の先物を限月別に（日中・ナイト）。
- **日証金 一括DL（taisyaku）**：貸借残高・品貸料率・貸借対象銘柄・制限措置。公式配布を直DL。

### Yahoo・公式API（要コード）
- **最新データ（daily）※Yahoo有効化**：指標＋当日株価を1行で。ブラウザ取得（Playwright）。詳細設定で、Excelに「基本・指標」「株価」「取得銘柄の業種比較」を分けて出せます。業種平均は同日に取得した比較可能な銘柄から計算します。
- **株価時系列（price_history）※Yahoo有効化・期間指定**：四本値・出来高を期間で。
- **信用残高履歴（margin_history）※Yahoo有効化・期間指定**：週次の売残・買残を期間で。
- **Yahoo日足（軽量）（ychart）※既定オフ**：チャートAPI直JSONで日足OHLC（Playwright不要・自宅IP向け）。prices（Y印）。設定 `ychart_range`（1y/2y/5y/6mo/max）。
- **J-Quants 日足（jquants）※既定オフ**：JPX公式 J-Quants API で日足OHLC（公式・J印でDB格納）。認証（リフレッシュトークン、またはメール＋パスワード）を画面で入力。

### PTS・代替市場
- **Japannext PTS（pts）**：全銘柄の四本値・出来高・始値比＋ランキング。
- **Japannext 詳細（jpts）※既定オフ**：公式のCSV/JSON/信用残高xlsxを網羅（マスター・売買代金／シェア／ランキング・歩み値・空売り規制・信用情報／規制・FSA日報／四本値・信用残高日次／全体／合計）。
- **ODX 日報（odx）※既定オフ**：大阪デジタルエクスチェンジ（PTS）の日報・信用残・品貸料。
- **株探ランキング（kabutan_night）※既定オフ**：株探（kabutan.jp）の `/warning/` 公開ランキング12種をまとめて取得。内訳は「売買代金ランキング・出来高ランキング・52週高値更新・52週安値更新」と「PTS昼／PTS夜 それぞれの 値上がり率・値下がり率・売買代金・出来高」。各ランキングを1シートに出力し、全銘柄を全ページ巡回で収集する。**PTS 8表（昼/夜×値上がり率/値下がり率/売買代金/出来高）は確認済みの固定スキーマで位置対応付け**する（PTSの「前日比」は絶対値＋%の2セル＋2段ヘッダーで`<th>`の線形並びと1個ずれるため）。列は 通常取引終値／PTS株価／前日比／前日比(%)／出来高or売買代金／PER／PBR／利回り。非PTS（売買代金・出来高）と52週高安の表はサンプル未確認のため**`<th>`からの動的対応付けに自動フォールバック**する。先頭2列は常に証券コード・銘柄名に固定。数値セルは数値化し、日付や市場名などの文字列はそのまま残す（情報を落とさない）。URLは添付サイトマップのアンカーで実在を確認した12スラッグのみ使用し、ストップ高安・信用残・年初来高安などスラッグ未確認のものは推測で追加しない。遅延の公開値のみ（ログイン/リアルタイムには触れない）、ホスト別1.5秒直列・429/403停止・受信上限、既存DBには書かず出力xlsx＋生CSVのみ。予想台帳の材料（夜間・昼間の物色、代金・出来高の盛り上がり、52週高安の節目）に使える。
- **株探 情報系（kabutan_info）※既定オフ**：株探の情報系3ページをまとめて取得し、各1シートに出力。内訳は「適時開示 `/disclosures/`（証券コード・会社名・市場・情報種別・タイトル・開示日時＋開示PDFのURL）」「決算速報 `/news/`（日時・種別〈修正/決算〉・見出し＋記事リンク）」「日本の大株主 `/holder/`（海外/国内×銀行・生損保・資産運用会社などカテゴリ別の投資家・大株主名ディレクトリ）」。各ページ1画面分を取得する。確認済みの公開URLのみ使用。**信用買い残・売り残やストップ高安・年初来高安のランキングは、株探側でアドレスが `/warning/` 固定（スラッグ非公開）のため未対応**——実URLが判明すれば株探ランキング側に追加可能。遅延/公開値のみ（ログイン/リアルタイムには触れない）、ホスト別1.5秒直列・429/403停止・受信上限、既存DBには書かず出力xlsx＋生CSVのみ。設定 `kabutan_info_enabled`。
- **JPX株価検索（jpxquote）※既定オフ**：JPX公式 `quote.jpx.co.jp` の公開一覧を取得し1シート出力。列は 証券コード／銘柄名／所属部／業種／現在値／時刻／前日比／前日比(%)／売買高(千株)／ROE(%)／PER(倍)／PBR(倍)。◇□等の気配マークは除去して数値化、未約定銘柄は`-`のまま保持。**公式・全銘柄・数値そろい**で予想台帳の基礎データに向く。注：当ページはASP.NETフォーム/JSページングのため、現状は**GETで得られる既定の表示範囲**を取得する（全ページ巡回は実リクエスト＝POST/パラメータを確認でき次第ページングを拡張）。ホスト別1.5秒・429/403停止・受信上限、既存DB非書込・出力のみ。設定 `jpxquote_enabled`。
- **株探チャートAPI（kabutan_chart）※未検証・既定オフ**：`funit.api.kabutan.jp/jp/chart` の**機能枠のみ**。パラメータ名・レスポンス仕様が未確認のため、`chart_codes`（カンマ区切り・例 `7203,6758`）の各コードで GET し、返ってきた本文(JSON想定)を**生保存するだけ**（整形はスキーマ確認後に実装）。実リクエストの完全URL（?以降込み）とResponse本文が分かれば正式対応する。設定 `kabutan_chart_enabled`・`chart_codes`。
- **JapanAlternativeX（jax）※既定オフ**：PTS昼/夜の気配（実証前）。

### 海外・特殊
- **ダウ平均（dow）※既定オフ**：S&P Global のAPIから海外指数（構成銘柄・日次・リスク等）。詳細は[海外指数の節](#海外指数ダウ平均dow-モード)。
- **フィボナッチ抽出（fibo）※既定オフ**：保存JSONから各銘柄のフィボ水準を算出し当たっている銘柄を抽出。詳細は[フィボの節](#フィボナッチ抽出fibo-モード)。
- **Alpha Vantage API（alphav）※既定オフ**：`alphavantage.co` の統一クエリAPIから130+のデータ（株価/指数/オプション/FX/仮想通貨/商品/経済指標/テクニカル指標/ニュース等）を取得。詳細は[Alpha Vantageの節](#alpha-vantage-apialphav-モード)。
- **Massive API（massive）※既定オフ**：`api.massive.com` のREST APIから158+のエンドポイント（株50/オプション24/先物9/指数13/FX20/仮想通貨20/経済5/代替2/パートナー15）を取得。詳細は[Massiveの節](#massive-apimassive-モード)。
- **値幅制限（pricerange）※既定オフ**：東証の公式ルール表から制限値幅・ストップ高安を計算。任意でJPX告示をRSSから取得。
- **取引所HTML統計（exstats）※既定オフ**：5取引所の公式HTMLページから表を総取り。
- **サイト調査（sitescan）※既定オフ**：取引所サイト（既定:福証）を巡回し配布ファイルを自動発見・一覧化。
- **JPXニュース（jpxnews）※既定オフ**：公式お知らせ（JSON）を月別に取得して1枚に。
- **立会外取引（offexch）※既定オフ**：JSDAの立会外取引 月間報告を全時間帯スイープ。
- **地方取引所（regional）※既定オフ**：福証・札証・名証の日報/空売り/相場表（PDFは自動表化）。
- **特徴量生成（features）※既定オフ**：DBの株価から調整後終値・多期間リターン・ボラ等を自前計算しAutoML用の表を出力（ネット不要）。

### まとめ・加工（DB内・通信なし）
- **横結合マスター（merge）**：証券コードで全データを1行に（最新値／基準日指定可）。
- **時系列マスター（merge_ts）※期間指定**：証券コード×日付で株価・信用残・指標を並べる。
- **信用残まとめ（merge_margin）**：全ソースの信用残を1枚に（Yahoo/JPX/日証金/ODX）。
- **PTSまとめ（merge_pts）**：各PTSの取得データを1枚に（Japannext/ODX/JapanAlternativeX）。
- **日付指定DL（catalog）**：JPX配布ファイル目録から日付・種類を選んで直DL（専用画面 /catalog）。

## 統合マスター（master_unified）
集めた全ソースを**意味の同じ項目は1列に統合**した正準スキーマ（約74列。証券コード/銘柄コード/code→「銘柄コード」のように同義語を1本化）で、**全銘柄×全期間を1枚**に埋める。出力は**Excelブック（年ごとにシートタブ）**。DBを**読むだけ**で既存テーブルは一切書き換えず、外部送信もしない。
- **信用度は固定の優先表で機械裁定**：`jpx(100) ＞ 日証金(92) ＞ 株探(70) ＞ Japannext(62) ＞ ODX(58) ＞ JapanAlternativeX(55) ＞ TradingView(50) ＞ Yahoo(45) ＞ その他(30)`。空欄はどのサイトでも補完するが、**JPX由来の値は非JPXで上書きしない**（JPX保護）。
- **TradingViewスクリーナー連結**：`tvscan` を実行すると取得値が専用テーブル `tv_screener` に蓄積され、統合マスターが自動で読み込み、**指標系の空列（時価総額・PER・PBR・EPS・配当利回り・銘柄名・業種・現在値・前日比等）を一気に補完**する。OHLC/出来高は `prices` が所有し上書きしない。JPX値があればそちらが優先（TV(50)＜JPX(100)）。
- **JPX印**：JPX公式由来のセルはブックで淡い青に着色し、ひと目でJPXデータと分かる（`_凡例`シートに意味を併記）。
- **構造的に取得不可の列**：買い/売り気配・注文数量・スプレッド・VWAPは、遅延公開値（理念5）にリアルタイム板が存在しないため列は残すが**常に空**。
- **期間指定可**：`start_date`/`end_date` で範囲を絞れる。年をまたぐと自動で複数シートに分割。
- サイト独占情報（ISIN=JPX上場銘柄一覧、貸借倍率=日証金、適時開示/大株主=株探 等）は各ソースを取得しDBに入れておけば、この統合マスターに合流する。

## TradingViewスクリーナー（tvscan）
`scanner.tradingview.com/<市場>/scan` の**公開スクリーナーAPI**にJSON POSTし、対象市場の**全銘柄×任意指標**を一括取得する。キー不要・遅延/公開値のみ。
- **リクエスト**：`{columns, range:[0,上限], sort}` を送信。レスポンス `{"data":[{"s":"TSE:7203","d":[列値...]}],"totalCount":N}` を列と位置対応で表化。
- **列は自由**：`tvscan_columns`（カンマ区切り）でTradingViewのスクリーナー列名を指定。空なら既定13列（`name,description,close,change,change_abs,volume,market_cap_basic,price_earnings_ttm,price_book_fq,earnings_per_share_basic_ttm,dividends_yield_current,sector,industry`）で日本語ヘッダ付き。
- **市場**：`tvscan_market`（既定 `japan`。`america` 等に変更可）。`TSE:`接頭辞は証券コード/市場に自動分解。
- **上限**：`tvscan_limit`（0＝全件・上限1万）。SSRF検証・ホスト別1.5秒ゲート・429/403停止・原本JSON保存。
- 列名が不正だと全体が空になるため、空結果時は列指定を見直す。
- **統合マスターへ自動連結**：取得と同時に生の列値を専用テーブル `tv_screener` に保存し、統合マスターが指標系の空列を補完する（既存のprices/indicators/marginsは不変・JPX値は保護）。

## 一括抽出のしくみ
画面先頭の「一括抽出」で、次を1つずつ順に自動実行する（並列化なし＝理念1）。各ステップは個別の出力ファイルを作り、最後に成否サマリーを出す。
`jquote → jpx → jindex → jfut → jax → odx → taisyaku → PTSまとめ → 信用残まとめ → 横結合マスター → 時系列マスター → 株価DB書き出し → 指標DB書き出し`
既定オフのモード（jindex/jfut/jax/odx/jpts）も、その一括に含まれる場合は自動でオンにして実行される。
進捗は**今どのステップを処理しているか＋何パーセントか**を、画面のログ（`[一括 3/13 15%] JPX先物 を実行します`）と、`python app.py` を動かしているターミナル（`[batch] 3/13 (15%) 取得中: JPX先物 …`）の両方に表示する。画面上部の進捗バーと「◯%（done/total・残り）」も同期する。

一括は3種類あり、**実行ボタンは「実行ログ」見出しの下のバー**に置いてある：
- **取得を開始** … いま選択中のモードを実行
- **JPX系＋日証金 一括**（`batch_jpx`）… jquote→jpx→jindex→jfut→taisyaku→信用残まとめ→横結合→時系列→DB書き出し（PTSは含めない）
- **PTS系 一括**（`batch_pts`）… pts→odx→jax→jpts→PTSまとめ→信用残まとめ→DB書き出し

「**本日すでに取得したデータは再取得しない（重複スキップ）**」（設定 `skip_fetched`）をオンにすると、同じ日に取得済みの一括データ（Japannext詳細など）は再ダウンロードしない。

## 自動トリガー（毎日決まった時刻に）
`python app.py` を起動したままにすると、画面「自動トリガー」で決めた時刻に自動実行する。
- 有効ON/OFF・実行内容（一括抽出や各モード）・時刻（24時間 `HH:MM` 複数可）・土日/休業日スキップを画面から設定
- 20秒ごとに時刻を照合し、同一分は1回だけ発火。実行中や休業日は自動スキップ
- 設定キー：`trigger_enabled` / `trigger_times` / `trigger_mode` / `trigger_holiday_skip`

## データソース一覧（/sources）
ヘッダの「データソース一覧」→ `http://127.0.0.1:5000/sources`。サイト名と取得できる情報を一覧表示し、各行の「取得」でその場で取り込める。任意URL欄にURLを入れると、サーバー側が1回GETしてJSON/CSV/HTMLの表を自動判別し、プレビュー＋CSV保存する。

## 日付指定ダウンロード（/catalog）
ヘッダの「日付指定DL」→ `http://127.0.0.1:5000/catalog`。JPXが配布するファイルの目録 `core/data/jpx_catalog.csv`（公式URL・更新日時・内容説明つき、約2,400件）を索引に、次の流れで取得する。
1. **期間・絞り込み**：開始日〜終了日（直近7/30/90日・今日・全期間のプリセット付き）と、語での絞り込み（例「信用」「空売り」「mtdaily」）。
2. **データの種類**：分類ごとのチェックリスト（件数・拡張子・日付範囲を表示）。チェックしたものだけ取得、未チェックなら全分類。＝「なんのデータか」を見て「必要／不要」を選ぶ。
3. **① 調べる**（通信なしの下見）で、目録に実在する件数・分類別内訳・一覧を確認 → **② ダウンロード**で実在ファイルを直DL。公式(jpx.co.jp)のみ・取得間隔1.5秒厳守・取得済み（同名ファイル）はスキップ。保存先は `output/catalog/<日付>/`、取得サマリーも別途出力。
- JPXは多くのファイルを公開のたびに別の `-att` ハッシュ階層へ置くため、日付からURLを推測しても外れることが多い。そのため既定は「目録にある正確なURL」だけを叩く確実動作。目録に無い日付は、フォルダが全期間一定の種類に限り「試行」として組み立てる（チェックで有効化／外れる場合あり）。
- 目録を新しくするには、更新した一覧CSVを `core/data/jpx_catalog.csv` に差し替えるだけ。

## データ・インテリジェンス機能
「次世代データ・インテリジェンス基盤」規格から、このツールに有用な機能を採用。ローカル完結・ホワイトボックス（推論ロジックはすべてコードで明示）。

- **3色アソシエーション（/assoc）** — 全上場銘柄をメモリに保持したまま、選んだ条件に対し各値を<b>緑=選択 / 白=関連 / グレー=非関連</b>で色分け。SQLの切り捨てをせず「どの銘柄・業種が選択とつながっていないか（見えないデータ）」を可視化。証券コードを基盤キーに stocks＋各データの有無（株価/信用/指標）を評価。
- **自動グラフ・ダッシュボード（/viz）** — 表ファイルを入れると列の型とカーディナリティから最適グラフ（折れ線/棒/ドーナツ/散布/ヒートマップ）を決定論的に割り当て、Plotly.jsの自己完結HTMLを生成。
- **ホワイトボックスAutoML（/ml）** — sklearn Pipeline＋GridSearchCVで回帰/分類の最適モデルを自動探索し、指標と<b>特徴量重要度</b>・モデル(.pkl)を出力。LightGBMがあれば採用、無ければGradientBoosting。評価指標は自動選択（分類=ROC-AUC/F1、回帰=RMSE）。※株価予測は過学習しやすいため「要因把握」用途を推奨。
- **シート結合（/combine）** — 複数のスプレッドシート/CSVを**1つのExcelブック**にまとめる。**各ファイルが別シートタブ**になり（ファイル名＝タブ名）、1ファイルに複数シートがある場合は「ファイル名_シート名」で分割。アップロードとoutputフォルダの既存ファイルの両方から選べる。ヘッダの「シート結合」→ `http://127.0.0.1:5000/combine`。
- **イベント駆動アラート（Slack等）** — 取得結果が規制・売買停止などに該当したらWebhook通知。理念5の唯一の例外で、<b>URLを設定し有効化したときだけ</b>外部送信（既定オフ＝一切送らない・該当はログに残す）。設定はメイン画面の「アラート通知」。
- **Parquet(zstd)＋型最適化** — Parquet出力をzstd圧縮にし、繰り返しの多い文字列列をCategorical化してメモリ・ファイルを削減。
- **来歴（リネージ）** — ジョブごとに「モード・日時・行数・出力ファイル・結合ソース」を `output/lineage/<job_id>.json` に記録（追跡可能性）。

※規格のうち FastAPI非同期・RBAC・CDC専用コネクタ(Snowflake/Salesforce)・Polars全面移行は、本ツール（ローカル単独利用）には過剰/高リスクのため見送り（差分取得は既に実装済み）。追加ライブラリ（scikit-learn/joblib、任意でlightgbm・camelot・OCR系）は未導入でも本体は動作。

## PDF解析投入（/convert）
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
- ブラウザの一括保存JSON（`apiResponses`）も直接取り込めます。取得元・形式・検証結果は[市場データの取得元一覧](docs/market-sources.md)を参照してください。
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
- **入力**：`fibo_sources`（複数ソース。1行1件で `ラベル=パス` または `パス`）、または単一の `fibo_json_path`。市場区分（JP株/米株/FX/先物/ETF/仮想通貨）ごとに保存JSONを並べて一括判定できる。
- **判定の調整**：`fibo_tolerance`＝許容幅%（既定0.5。現在値が水準±この幅に入れば「効いている」）、`fibo_timeframe`＝`intraday`(当日high/low・既定)/`month`(現+1M推定の3点)/`year`(現+1M+1Y推定の3点)、`fibo_min_range`＝スイング幅の最小比率%（小さすぎる値動きはノイズとして除外）、`fibo_ratios`＝使う比率をカンマ区切りで上書き（例 `0.236,0.382,0.5,0.618,0.786,0.886`）。
- **出力シート**：効いている銘柄／全銘柄一覧／市場別サマリ（市場×的中率）／水準の意味。
- **専用のフィボナッチページ（`/fibonacci`）**：ヘッダーの「フィボナッチ」から開きます。高値・安値からリトレースメント水準を計算する機能と、保存JSONから該当銘柄を抽出する対話プレビューが使えます。既定のJSONパス・許容幅・比率は設定ページにあります。

## Alpha Vantage API（alphav モード）
`alphavantage.co` の統一クエリAPI（`https://www.alphavantage.co/query?function=<FUNCTION>&...`）に **function名を変えて** 130+のデータを取得する一括抽出モード。1モードで任意の関数を複数まとめて実行できる。
- **要APIキー**（`alphavantage_api_key`。無料は25req/日・5req/分、プレミアムで最大1200req/分）。
- **入力**：`alphav_requests` に 1行1リクエストで `ラベル=function=XXX&param=value...` の形式（`apikey`/`datatype` は自動付与、不要）。例：`IBM日足=function=TIME_SERIES_DAILY&symbol=IBM&outputsize=compact` / `USDJPY日足=function=FX_DAILY&from_symbol=USD&to_symbol=JPY` / `BTC日足=function=DIGITAL_CURRENCY_DAILY&symbol=BTC&market=USD` / `ニュース=function=NEWS_SENTIMENT&tickers=AAPL,MSFT` / `GDP=function=REAL_GDP&interval=annual` / `SMA=function=SMA&symbol=IBM&interval=daily&time_period=20&series_type=close`。コメントは `#` 始まり。
- **自動DataFrame化**：レスポンス形式を9種類自動判別（時系列／GLOBAL_QUOTE／Technical Analysis／TOP_GAINERS_LOSERS＝3シート分割／NEWS_SENTIMENT feed／SYMBOL_SEARCH bestMatches／経済指標 data／MARKET_STATUS markets／ファンダ等）。
- **浪費防止**：Alpha Vantage が制限時に返す `Note` / `Information` / `Error Message` を検知すると**その時点で停止**。1.5秒ゲート・429/403停止・原本JSON保存は既存の理念に準拠。
- **MCP接続も可**：Alpha Vantage は公式MCPサーバーも提供しており、Claude本体・ChatGPT・Cursor・VS Code から直接ツールとして呼べる（本アプリ外の設定）。詳細は仕様書 §7-13 を参照。

## Massive API（massive モード）
`api.massive.com` のREST APIから、158+ エンドポイント（**株式50／オプション24／先物9／指数13／FX20／仮想通貨20／経済5／代替2／パートナー15**）を1つのモードで叩く。全エンドポイント共通で `{status, results[], count, next_url, request_id}` のJSON形式。
- **要APIキー**（`massive_api_key`）。認証は **header モード**（既定・推奨：`Authorization: Bearer` でURLにキーを残さず済む＝ログ漏れ防止）／**query モード**（`?apiKey=` でレガシー互換）の切替可（`massive_auth_mode`）。
- **入力**：`massive_requests` に 1行1リクエストで `ラベル=path=/vN/...?a=1&b=2` の形式（`apiKey` は書かない）。例：`配当=path=/v3/reference/dividends?ticker=AAPL&limit=50` / `AAPL日足=path=/v2/aggs/ticker/AAPL/range/1/day/2024-01-01/2024-12-31` / `取引所=path=/v3/reference/exchanges`。URL直書き（`https://api.massive.com/...`）も許容。
- **ページ送り**：JSONの `next_url` と `Link: rel="next"` ヘッダの両方に対応。`massive_pages_max`（既定1＝追わない）で上限制御。複数ページは縦結合して1シートに。
- **自動DataFrame化**：`results` 配列を素直に表化、`status/count/request_id/next_url` 等のメタ情報は `_meta` シートに分離。`status != "OK"` を検知したらそのリクエストのページ送りを停止。

## 取得運用ダッシュボード（/operations）
日次の取得状況を一画面で把握・リカバリするための画面。URLに `/operations` を開く（統合ポータル /suite の中からも）。
- **ソース別の取得状況**：各市場データソース（JPX配布／市場データ225／各種API）について、その日の成否・件数・最終取得時刻・原本バイト数を表示。失敗しているソースは理由が出る。
- **失敗ソースの再取得**：取り直せる失敗ソースを選んで直接取得をやり直せる（同時取得を抑止するロック付き）。
- **取り込み前の確認**：ローカルのアップロードファイルを `skip`（重複スキップ）／`overwrite`（上書き）方針を指定してDB取り込み。フォーマット自動判別・未対応は415で拒否。
- **取得プリセット**：よく使うモード＋opts の組合せを名前付きで保存（最大50件）、ワンクリックで実行。資格情報（APIキー等）は**保存対象から除外**されるので、プリセット経由で意図せず鍵が漏れる心配はない。
- **履歴ダイアログ**：市場データソース別の原本履歴・bulk一括ジョブ履歴・特定ジョブの詳細を表示。原本バイト列はそのままダウンロードできる。
- **日次運用レポート**：`/api/operations/report.xlsx` から当日の運用サマリを Excel 1冊で書き出し。

## JPX最新更新ティッカー
メイン画面ヘッダー直下に、JPXの最新更新（見張り watch が拾ったRSS項目）を**右→左に流れるティッカー**で表示。項目クリックで該当ページを開く。マウスを乗せると停止。売買停止RSSなども自動取得の対象にできる（watch のフィード単位ルール）。

## 失敗したURL一覧（抽出中の赤文字エラーを調査）
抽出中に通信が失敗（403/429・HTTPエラー・タイムアウト・接続エラー）すると、**その実URL**を控え、実行ログの下に「**● 失敗したURL（クリックで開いて調査）**」として並べる。
- URLをクリックすると新しいタブで開き、そのまま中身を調べられる。各URLに「取得先／理由」を併記。
- ログの文章からではなく**失敗したその場所で実URL**を記録するので取りこぼさない（同じURLは1件に集約）。
- DBに残すのでジョブ終了後・画面を開き直した後でも見られる。「一括抽出」画面と「市場データ225」画面の両方にある。API：`/api/errors/urls`（一覧）・`/api/errors/clear`（消去）。

## メイン画面の操作（表示・ログ・記録）
- **表示幅・文字サイズ**：「設定」→「外観と起動」で変更して保存します。
- **実行ログ**：抽出中のログは高さ520pxで表示し、枠の下端をドラッグして**手動リサイズ**できる。「**拡大**」を押すと画面の78%高さまで広がる。「**コピー**」で全文コピー、「**消去**」でクリア。
- **実行の記録**：ログ見出しの「**記録**」で、直近20回の実行（日時・モード・状態・所要時間・行数・失敗数）をこのブラウザに保存した一覧が開く。各行をクリックすると**その回のログ**を見返せる。「実行履歴」パネル（画面下）にはDBに記録された全ジョブが**所要時間つき**で並ぶ。
- **一括抽出の合計時間**：一括抽出の最中は「合計目安」を表示する。**初回の一括抽出が1回完了するとその所要時間を基準値**として保存し、次回以降は残り時間をその基準で見積もる（モード別）。
- **全スイッチ一括**：「設定」→「取得モード」の「全部オン」「全部オフ」で切り替え、保存します。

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
  「設定」の「JPX一括DLの任意項目も取得」をオンにすると取りに行く（`settings.json` の `jpx_optional`）。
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
自動実行と取得済み判定に使う営業日は、`core/jpcal.py` の東証カレンダーを参照します。臨時休場などは `settings.json` の `holidays`、または「自動トリガー」の追加休業日欄に入れてください。ブラウザ版のトリガー時刻は日本時間です。

## 値幅拡大の確認

「JPXの値幅拡大告示をRSSから確認する」をオンにすると、直近のJPXニュースから適用日と銘柄数を照合できる定型告示の公式値を取り込みます。告示の記載日だけに適用し、継続日への自動延長は行いません。訂正・例外・取得失敗などで確認できないときはログに表示し、確認済みCSVを使えます。

「設定」→「値幅制限」に、次のローカルCSVを任意で指定できます。UTF-8またはCP932に対応します。

- 内国株の該当履歴は `日付,コード,種別`。直近2営業日で同方向に該当した銘柄を候補として出します。
- 確認済みJPX告示は `適用日,コード,基準値段,ストップ高,ストップ安`。適用日と銘柄が一致すると、告示の基準値段と上下限を表示します。適用期間が複数日ある場合は、確認済みの各適用日を記載してください。
- 日付は `YYYY-MM-DD`。候補は「公式告示の確認待ち」と表示されます。ETF等は別ルールのため、内国株の該当履歴から除いてください。

取得設定の `freshness_skip`、`fail_streak`、`recycle_every`、`wait_switch_after`、`extract_switch_after` は「設定」→「アクセス制御と重複取得防止」で変更できます。

## HTTPS遠隔運用（オーナー1名）

遠隔アクセスを使う場合は、同一マシンのHTTPSリバースプロキシからローカルのアプリへ転送します。アプリの待受はループバックのままにし、プロキシはクライアントから届いた転送ヘッダーを上書きしてください。外部から直接アプリのポートへ接続できないようにします。

- `EXTRACTOR_WEB_ORIGIN` に外部のHTTPSオリジン、`EXTRACTOR_WEB_USER` にログイン名、`EXTRACTOR_WEB_PASSWORD_HASH` に下記で生成したハッシュをサーバーの環境変数として設定します。部分設定ではアプリが起動時にエラーになります。
- ブラウザはHTTP認証のダイアログを表示します。外部からの設定変更・実行POSTは、設定済みのオリジンからだけ受け付けます。`POST /api/trigger` は既存のHMAC署名による機械向け認証を継続します。
- ローカルだけで使うときは3つの環境変数を設定する必要はありません。外部のTLS終端とGoogleへの送信先は運用環境で設定します。

ハッシュの生成（パスワードは非表示で入力）。

```bash
python -c "import os,getpass; from core.web_auth import password_digest; salt=os.urandom(16); print(salt.hex()+':'+password_digest(getpass.getpass(),salt).hex())"
```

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

## コマンドライン完全リファレンス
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

各サブコマンドのオプション：
- **run** `--mode <モード>`：取得。`--file <CSV/Excel>`／`--tickers 7203,6758`／`--all`（全銘柄マスター）で対象指定。絞り込み：`--market`（市場区分）／`--sector`／`--sector17`／`--scale`（規模）／`--domestic`（内国株のみ）。`--format xlsx|csv|json|parquet`。期間系は `--start`／`--end`／`--as-of`（マスターの基準日）。
- **export** `--what prices|margins|indicators|…`：DBから書き出し。`--tickers`／`--start`／`--end`／`--format`。
- **stocks** `--file <銘柄一覧>`：銘柄マスターを取り込み・更新。`--sectors` で業種も。
- **import** `<ファイル…>`：手持ちデータを注入。`--policy` で既存との突き合わせ方。
- **refill** `--days N`／`--range 1y`：止まった銘柄をYahoo日足で取り直し。`--include-missing`（欠損日も）／`--dry-run`（対象と見込み時間だけ）。
- **market** `--list`／`--ingest <点検JSON|フォルダ>`／`--fetch [ソース名]`／`--export`／`--all`：市場データ225。
- **bysite** `--rebuild`（今の姿を作り直す）／`--sources <J,Y,…>`（対象の取得先）。既定は差分追記。
- **schedule** `--at 15:20,16:50`／`--modes taisyaku,jpx`：OSのタスクに登録する時刻・モード。

## 設定項目リファレンス
ヘッダーの **設定**（`/settings`）に取得条件、取得先スイッチ、API認証、通知、監視、出力、自動取得と営業日、DBの取込・書き出しを集約しています。保存した設定は `settings.json` に残ります。以前のブラウザ設定は、保存済みのサーバー設定を優先して初回に移行します。

- **レイアウト・外観**：上部メニュー、左／右サイドバー、ダッシュボード、コンパクト、全画面集中の6種類を図で選べます。テーマ、色、フォント、文字サイズ、表示幅、余白、表の行間、ボタンの余白、ヘッダーの固定、起動ページとメニューの表示・順序を変更できます。狭い画面ではサイドメニューが上部に戻ります。
- **保存・復元**：「バックアップを保存」でJSONを書き出し、「バックアップから復元」で読み戻します。認証情報はバックアップに含まれません。初期化は設定のみが対象で、取得済みファイルやSQLiteのデータは保持されます。
- **追加の公開ページ**：JPXの上場関連3件、東証・大証の規則改正、定款・諸規則、機関投資家向け案内、CONNEQTOR、公式サイトメニューは「取得モード」で個別に有効化できます。追加9件の初期値はオフです。上場関連3件は既存のJPX一括とも併用できます。
- **JSCCの公表データ**：「取得モード」に取引所取引・国債店頭・金利スワップ（日次／月次）・CDS（日次／月次）の統計や清算値、定量開示、残高証明様式、お知らせを追加。9件とも初期オフです。統計・定量開示は、各資料欄の先頭に掲載されたPDFやExcelを原本のまま保存し、過去分はリンク一覧に出力します。残高証明は公開様式と記載例のリンクのみを扱います。
- **JPxData 銘柄情報カタログ**：銘柄情報ページのPageDataExtractor JSONを、`jpxdata_catalog_path` に指定して取り込みます。初期オフです。商品名・掲載料金・収録期間などを通信なしで出力します。

主な設定キーは以下のとおりです。
- **アクセス制御（理念1）**：`sleep_min`／`sleep_max`（1銘柄ごとの待機秒・下限1.5は下回れない）、`bulk_every`／`bulk_sleep`（一括の合間の休止）、`waf_retry`／`fail_streak`（弾かれた時の再試行・連続失敗での停止）、`wait_timeout_ms`／`max_pages`。
- **二度取り防止（理念4）**：`freshness_skip`／`skip_fetched`（同日取得済みはスキップ）、`recycle_every`。
- **出力**：`export_format`（xlsx/csv/json/parquet）、`job_ttl_hours`（履歴の保持）、`pdf_autoconvert`（DLしたPDFを自動でxlsx化）。
- **自動トリガー**：`trigger_enabled`／`trigger_times`／`trigger_mode`／`trigger_holiday_skip`、旧 `schedule`／`schedule_modes`。
- **取得先スイッチ（既定オフ）**：`jax_enabled`・`jindex_enabled`・`jfut_enabled`・`odx_enabled`・`jpts_enabled`・`regional_enabled`・`pricerange_enabled`・`exstats_enabled`・`features_enabled`・`yahoo_enabled`・`sitescan_enabled`・`jpxnews_enabled`・`offexch_enabled`。
- **JPX調整**：`jquote_maxdisp`／`jquote_max_pages`、`jpx_optional`、`jpx_extra_files`／`jpx_extra_html`／`jpx_browser_pages`／`jpx_extra_js`（取得先をコード変更なしで追加）。
- **ODX**：`odx_file_codes`／`odx_table_codes`。**任意URL**：`custom_sources`。
- **日付指定DL**：`catalog_from`／`catalog_to`／`catalog_query`／`catalog_categories`／`catalog_construct`。
- **通知**：`alert_enabled`／`alert_webhook`／`alert_rules`（Slack等へ条件通知）。
- **見張り**：`watch_enabled`／`watch_interval_min`（下限10分）／`watch_url`／`watch_autorun`。

## API一覧（開発者向け）
すべて `127.0.0.1:5000`・認証なし・ローカル専用。画面（HTML）を返すGETと、JSONで動くAPIがある。

**画面**：`/`・`/suite`（統合ポータル）、`/settings`、`/fibonacci`、`/operations`、`/extract`・`/sources`・`/catalog`・`/convert`・`/combine`・`/viz`・`/ml`・`/assoc`・`/ledger`・`/explore`・`/stock`・`/market`、および互換用の各 `*-dl`（単独ページ）。

**取得・ジョブ**：`POST /api/parse-file`（銘柄ファイル解釈）、`POST /api/start`（取得開始・`options` で各モードのオプションを渡す）、`GET /api/status/<job_id>`（進捗・ログ・失敗URL）、`POST /api/stop/<job_id>`、`POST /api/retry-failed/<job_id>`、`GET /api/download/<job_id>`、`GET /api/jobs`（履歴）、`POST /api/trigger`／`GET /api/audit`（遠隔トリガーと監査）。

**DB・銘柄**：`GET /api/db/summary`・`GET /api/db/coverage`、`POST /api/db/export`、`POST /api/db/import`、`GET /api/stocks/search`・`/api/stocks/facets`・`/api/stocks/all`、`POST /api/stocks/import`。

**設定・ソース**：`GET/POST /api/settings`（認証情報の値は応答に含めない）、`GET /api/settings/backup`、`POST /api/settings/restore`・`/api/settings/reset`、`POST /api/alert/test`、`GET /api/catalog/categories`・`/api/catalog/search`、`POST /api/fetch-url`（任意URL）。

**加工・出力**：`POST /api/convert-pdf`、`POST /api/combine-sheets`、`POST /api/viz`、`GET /api/assoc/dims`・`POST /api/assoc/eval`、`GET /api/columns`・`POST /api/ml/run`、`GET /api/out/<name>`・`POST /api/out-zip`・`GET /api/outputs`。

**台帳・見張り・フィボ**：`POST /api/ledger/load`・`/api/ledger/prefill`・`/api/ledger/judge`、`POST /api/candidates/pick`、`POST /api/watch/check`・`GET /api/watch/log`・`/api/watch/latest`、`GET /api/fibo/preview`。

**データ目録・銘柄ステータス**：`GET /api/explore/catalog`、`POST /api/explore/extract`・`/api/explore/aliases`、`GET /api/explore/stock`。

**市場データ225**：`GET /api/market/status`・`/api/market/records`・`/api/market/export`、`POST /api/market/ingest`・`/api/market/fetch`。

**失敗URL**：`GET /api/errors/urls`・`POST /api/errors/clear`。

## データベースのテーブル
`data/quantsniper.db`（SQLite）。**株価系の既存テーブルは取得で上書き・追記されるが、手で消さない**。
- **prices**：日足OHLC・出来高（source列：J=JPX／Y=Yahoo）。**margins**：信用残（売残・買残・比率）。**indicators**：PER・PBR・ROE等の指標。**margin_detail**：信用残の内訳。
- **stocks**：銘柄マスター（コード・銘柄名・市場区分・業種・規模）。**bulk_files**：一括DLした原本ファイルの登録。
- **jobs**：実行履歴（開始・終了・状態・行数・出力）。**failures**：取得失敗の記録。**fetch_errors**：失敗したURL（画面の一覧の元）。**audit**：遠隔トリガーの監査ログ。**watch**：JPX更新の見張りで見つけた更新。
- **market_source／market_fetch／market_raw／market_record**：市場データ225（既存株価DBとは別系統・混ざらない）。

## オフラインの回帰テスト

`python -m unittest discover -s tests -v` で、営業日、月次更新の記録、RSSの対象選択、値幅告示、保存データの取り込み、遠隔認証を検証します。テストは一時SQLiteとサンプルデータを使います。Flaskがあれば主要画面とAPIも確認します。

READMEを編集したときは `python tools/build_manual.py` で `docs/manual.html` を再生成してください。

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
templates/suite.html   統合ポータル（タブ00〜11切替・失敗URL一覧）
templates/tools/ledger.html 予想台帳（/ledger-dl）
templates/tools/explore.html データ目録（/explore-dl）
templates/tools/stock.html   銘柄ステータス（/stock-dl）
templates/tools/market.html  市場データ225（/market-dl）
tools/factcheck.py  仕様書とコードの整合チェック
tools/build_manual.py  README.md から HTML版取説（docs/manual.html）を生成
tools/db_quarantine.py  休場日/壊れた行/欠損日の隔離・復元（バックアップ付き）
docs/manual.html    HTML版の取扱説明書（READMEから自動生成）
data/quantsniper.db   蓄積DB
data/stocks_seed.xlsx 初回起動時に取り込む銘柄マスター（JPX上場銘柄一覧、任意）
output/               出力ファイル / raw に取得原本
```

自動トリガーを常時動かすには `python app.py` を起動したままにする（アプリ内スケジューラ）。OS側で動かしたい場合は `cli.py schedule` をタスクスケジューラ等から起動する。
