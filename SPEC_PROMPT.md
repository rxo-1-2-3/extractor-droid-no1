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
| psutil>=5.9 | 起動・終了・点検（`tools/launcher.py`）が本体のプロセスを確かめる・残った子プロセスを片付ける | start_all.bat が「ライブラリ不足」として setup を続けて実行する。stop_all.bat・health_check.bat はプロセスの確認だけ省いて動く |
| lxml | HTMLの表を読む（JPX・Yahooの表） | JPXのHTML表と、Yahooの表読み取り方式「table」が使えない |
| **xlrd==1.2.0** | JPX・日証協などの .xls（古い形式）を読む | JPXの信用取引残高表・空売り規制・空売り残高・裁定取引、日証協の貸借アーカイブが取れない。xlrd は 2.x でも .xls は読めるが、入れ替えると既存の環境の入れ直しが要るので 1.2.0 のまま。pandas の `read_excel` は xlrd 2.0.1 以上を求めて .xls を拒むので、**.xls は必ず `utils.read_excel_frames`（全シート・日付は日時）か `utils.read_excel_bytes`（先頭シート・文字）でxlrd を直接呼ぶ**（`pd.read_excel` を直に呼ぶ所が増えないよう `tests/test_xls_and_lending.py` が見張る）。xlsx か xls かは拡張子でなく中身の先頭で見分ける（`utils.excel_kind`） |

### 3-3 インストール手順（この順番）
Windows なら `setup.bat` → `start_all.bat` の2つで済む（第4章の各ファイル、README「起動・終了・点検」）。手で入れるなら：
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
├── .github/
│   └── pull_request_template.md PR の本文の雛形（docs/PROJECT_RULES.md 7章の報告の形）
├── app.py                 Flask本体。画面とAPIの入口。業務処理は書かない
├── cli.py                 コマンドで操作する入口。自動実行もここ
├── apps_script_gsink.gs   Google側の受け皿（Apps Script Web App/doPost）。Driveに抽出_<グループ>を自動作成し同名タブへ書込
├── BUILD_PROMPT.md        ゼロから作り直すための構築プロンプト
├── Git保存.bat              手元の変更をGitHubに保存（setup/git_save.ps1 を呼ぶ）
├── Git導入.bat              Gitを入れて、このフォルダをGitHubとつなぐ（setup/git_setup.ps1 を呼ぶ）
├── Git更新.bat              GitHubの最新版に更新（setup/git_update.ps1 を呼ぶ）
├── health_check.bat       ダブルクリックで点検（tools/launcher.py health）。Python・ライブラリ・Chromium・フォルダ・設定・DB・本体・ポート・競合・空き容量。何も変えない・取得先には出ない
├── launch.ps1             setup/launch.ps1 の複製（ルート）。起動.bat は setup/ 版を呼ぶため未使用の重複＝整理推奨
├── README.md              使い方の要約
├── REMOTE_DESIGN.md       遠隔運用化（仲間内・ログイン・Google保存）の設計書
├── requirements-core.txt  起動に最低限のライブラリ（起動.bat が使う。新しすぎる版での事故を避けるため上限付き）
├── requirements.txt       必要なライブラリ一覧（任意のPDF-OCR等も含む全部）
├── Script                 ブラウザのコンソールに貼るページ調査スクリプト（PageDataExtractor PRO。19種の情報を集める）
├── settings.sample.json   settings.json の見本（このファイル自体は読み込まれない。コピーして settings.json にする）
├── setup.bat              ダブルクリックで準備（setup/launch.ps1 -SetupOnly）。Python探し→.venv→足りないライブラリだけ導入→Chromium→tools/launcher.py check
├── SPEC_PROMPT.md         この仕様書（保守・改修用）
├── start_all.bat          ダブルクリックで起動（tools/launcher.py start）。二重起動しない・応答を確かめてからブラウザを開く・準備が足りなければ先に setup
├── stop_all.bat           ダブルクリックで終了（tools/launcher.py stop）。このフォルダの本体だけを、取得中なら保存を待ってから止める
├── 起動.bat                 ダブルクリックで起動（Python探し→.venv用意→ライブラリ導入→ブラウザ起動まで一括。setup/launch.ps1 を呼ぶだけ）
├── core/                  処理の本体
│   ├── __init__.py        パッケージの入口。openpyxl の印刷範囲などの不要な警告を出さない設定だけ
│   ├── acquisition_presets.py 取得設定の保存用検証。資格情報は保存対象の項目に含めない。
│   ├── alerts.py          イベント駆動アラート（規制・売買停止等をSlack等へ通知）
│   ├── autoget.py         「更新されたら自動で抽出」。見る先（WATCHES）と決まった時刻（TIMES）を判断して取得を頼む
│   ├── errorhelp.py       取れなかったファイルの中身（ファイル名・サイト・URL・列）と、代わりのファイル・合う割合
│   ├── freshness.py       取ったものがまだ更新されていなければ、15分ごとに取り直す（更新待ち）
│   ├── oddshape.py        いつもと違う中身（行が急に減った・列が無い）を見つける。freshness.py から使う
│   ├── marketdate.py      ファイルが何日の相場かを決めて、フォルダごとの 相場日一覧.csv に書く
│   ├── fetchlock.py       取得は1度に1つ（画面とコマンドの両方。run/fetch.lock）
│   ├── outcome.py         完了・一部だけ・失敗と理由を決める
│   ├── triggerlog.py      時刻で動く自動取得が、動いた・動かなかったの記録
│   ├── alphav.py          Alpha Vantage API（alphav）。統一クエリAPIをfunction名で叩き9系統レスポンスを自動DataFrame化。Note/Information/Error検知で停止。要APIキー
│   ├── assoc.py           3色アソシエーション・エンジン（選択/関連/非関連）
│   ├── automl.py          ホワイトボックスAutoML（sklearn Pipeline＋重要度）
│   ├── autoviz.py         ルールベース自動グラフ生成（Plotlyダッシュボード）
│   ├── backtest.py        バックテスト（スクリーナーの条件を過去に当てはめて検証する・通信なし）。
│   ├── browser.py         ブラウザ管理。待ち方の自動切替・定期作り直し・通信の横取り
│   ├── bulk.py            日証金・JPX・PTS・JapanAlternativeXの一括ダウンロード
│   ├── bysite.py          取得先（サイト）別のDBを作る（本番quantsniper.dbは読み取りのみ。data/by_source/<取得先>.dbを新規作成。prices/indicatorsはsource列で振り分け＝不明はunknownへ、margins等は分けられずその旨を明記）
│   ├── cache.py           原本キャッシュ。理念4（同じものを二度取らない）を全モードで効かせる。
│   ├── candidates.py      翌営業日のS高/S安候補（pick_up / pick_down）。v3ルールの①②④のみ機械判定（③材料・配分・手動追加は人の判断）。しきい値は台帳306件から逆算（①:sr≥0.90、②④:逆行の許容0.05）。JAX夜間の銘柄リストがあれば基準値段・ストップ値段を公式値で判定（権利落ち・値幅拡大に対応）。別日のリストは一致率で検出して使わない
│   ├── catalog.py         JPX配布ファイル目録を索引にした日付指定ダウンロード
│   ├── change_alerts.py   値の変化で知らせる（出来高急増・信用残の急増など）。
│   ├── chunk.py           大量抽出の分割保存と「続きから」。
│   ├── clean.py           HTML統計表の整形（空疎行・セル結合・指数表記の正規化）
│   ├── consolelog.py      start_all.bat で起動した本体の画面出力を logs/server_日付.log にも残す（時刻付き・秘密の値は***・14日分）
│   ├── dow.py             ダウ平均ほかS&P Global指数API(get-performance-data...dot)。ホルダー別にシート化＋657項目スキャン。既存テーブルに書かず出力のみ。保存JSON取込(dow_json_path)推奨/Cookie(dow_cookie)でライブ可/指数切替(dow_index)
│   ├── edinet.py          EDINET（edinet）。金融庁の書類一覧API v2（要APIキー）で日付ごとの全書類を取り、大量保有（350・360）・公開買付（240〜340）・自己株券買付状況報告書（220・230）のシートに分ける。EDINETコードリストで発行会社・対象会社の証券コードを付ける。キーは記録に残さない
│   ├── elliott.py         エリオット波動の日足候補。終値の反転率でピボットを確定する。
│   ├── estat.py           e-Stat（estat）。統計データ取得API 3.0（要アプリケーションID）。estat_queries の統計表を NEXT_KEY でページ送りし、CLASS_INF でコードに名前を付けて縦持ちの表に。IDは記録に残さない
│   ├── ewave.py           エリオット波動＋マーケットストラクチャの判定エンジン（Pine版 EW-MSS v2 の移植）。
│   ├── explore.py         データ目録と銘柄別ステータス（読み取りのみ。bulk_filesの原本＋DB4表を「ファイル×シート」に並べ、見出しは原本の先頭25行から判定。選択（AND）と期間で抽出しoutputへxlsx。見出し・本文はoutput/.explore_cacheにキャッシュ）
│   ├── exdaily.py         福証・札証の日報PDF（概算精算・相場表）と札証の月間相場表PDFを文字の位置から読む
│   ├── exporter.py        Excel / CSV / Parquet(zstd)・型最適化への書き出し
│   ├── extract.py         表の読み取り。表→JSON→画面 の自動切替と、列の取り違え検出
│   ├── features.py        特徴量生成（調整後終値・多期間リターン・ボラ・フラグ・Sharpe評価）
│   ├── feedfinder.py      組織のサイトからRSSを探す。
│   ├── fetchresults.py    取れなかった・該当なし・見送りの記録を、取得記録（manifest）から集めて見せる。
│   ├── fibo.py            フィボナッチ・リトレースメント抽出。Investing.com保存JSONから各銘柄の水準(既定 23.6/38.2/50/61.8/78.6%、fibo_ratiosで変更可)を計算し、現在値が±許容幅(fibo_tolerance)に乗る銘柄を抽出。スイング範囲は intraday/month/year(fibo_timeframe)。市場区分別に複数JSONを fibo_sources で一括取り込み(JP株/米株/FX/先物/ETF/仮想通貨)。外部通信なし
│   ├── fields.py          抽出する項目（列）を選ぶ。
│   ├── formats.py         原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）で取得対象を絞る。
│   ├── gsink.py           Google送信シンク（S1）。抽出結果をApps Script経由で抽出_<グループ>の同名タブへHMAC署名POST
│   ├── headers.py         崩れた見出しを組み直す（整形版 _整形 用。英訳・題・注記の行を除き段をつなぐ。名前の無い列は中身から推す）
│   ├── health.py          データの健康診断（DBを読むだけ・通信なし）。
│   ├── hyperliquid.py     Hyperliquid（hyperliquid）。公開 info API に JSON POST（読むだけ・キー不要）。全市場の作り手（HIP-3）の銘柄の値・建玉・資金調達率と、見る銘柄の足。売買はしない
│   ├── importer.py        手持ちデータの取り込み
│   ├── jaxquote.py        JAX（Japan Alternative Market）の株式相場表。銘柄別の四本値。
│   ├── jobs.py            実行中の仕事（ジョブ）の管理
│   ├── jpcal.py           東証の休場日カレンダー（土日・祝日〔振替・国民の休日・2019/2020/2021の特例込み〕・年末年始。外部ライブラリなし。2000〜2030年を祝日一覧と照合済み）
│   ├── jpx_limit_news.py  JPXのお知らせから制限値幅の拡大を読む（値段は推測しない）
│   ├── jpxdetail.py       JPX 上場会社詳細（JJK010030Action.do）自動取得モジュール。
│   ├── jpxpairrows.py     1社が上下2行に分かれたJPXの表（新規上場銘柄一覧）を1社1行にそろえた版「IPO_1社1行」を作る。元のシート・整形CSVは変えない
│   ├── jpxquote.py        JPX株価情報（quote.jpx.co.jp）の公式JSONから株価・日足・投資指標を取得する。
│   ├── jpxreference.py    公開ページの一覧・資料リンクを取得し、既存のJPX一括とは別に保存する。
│   ├── jpxregs.py         lexis-asone JPX 定款等諸規則 自動取得モジュール。
│   ├── jpxrules.py        JPX 規則改正 新旧対照表 自動取得モジュール。
│   ├── jpxsources.py      JPXの取得先一覧（1行足すと取得先が増える）
│   ├── jquants.py         J-Quants(JPX公式API)日足取得（認証キー要。prices J印）
│   ├── jquote.py          JPXクオートAPI（全上場銘柄の当日スナップ）
│   ├── jscc.py            JSCC（日本証券クリアリング機構）統計データ自動取得モジュール。
│   ├── kabutaiw.py        日本証券業協会「株券等貸借取引状況（週間）」を取る。
│   ├── ledger.py          予想台帳の取り込み・集計（的中率＝〇の数÷判定済み件数、損益＝前日終値×騰落率×100株、sr別の的中率）、予想を立てる時点の自動補完（前日終値だけをDBの日足から埋める。PTS等はDBに無いため対象外）、取引後の自動判定（4本値で的中・騰落率・結果。空欄のみ記入・記入済みは検算・15:45前の値は不使用。前場後場別の高安があればストップに触った立会も注記）
│   ├── lendstore.py       日証協「株券等貸借取引状況（週間）」の銘柄別明細を積んでおく場所。
│   ├── limitexpand.py     制限値幅の拡大（2営業日連続で該当した銘柄の、翌営業日の値幅）。
│   ├── listbatch.py       「ストップ高ストップ安予想 一覧」の8つの一括モードの定義（データだけ）
│   ├── manifest.py        取得記録（manifest）。1回の実行で保存したファイルの一覧を JSON で残す。
│   ├── market225.py       nikkei225jp.com（日本・米国市場＝独立ソース）の取得・解析・保存。5形式のJS文字列をevalせず括弧深度走査で読む＋f=1差分圧縮の復元。確定URL10本＋URL要検証（2026-11時点、404分を含む）を登録。既存のprices/margins/indicatorsには一切書かず market_* テーブルへ。意味未確定の列は c00.. / payload(JSON) で保持
│   ├── massive.py         Massive API（massive）。api.massive.comのREST（158+）。header/query認証・next_urlページ送り・results表化とmetaシート分離。要APIキー
│   ├── merge.py           証券コードで横につなぐ（マスター作成）
│   ├── nextstep.py        いまのDBの中身から「次にやること」を決める。
│   ├── normalize.py       表記ゆれを1か所で吸収する。
│   ├── operations.py      日次の取得状況と取り込み前の確認。
│   ├── operations_history.py DBに記録された原本・失敗の来歴と、日次運用レポート。
│   ├── pageguide.py       各ページの使い方説明。共通ヘッダーが page キーで引いて画面上部に出す。
│   ├── pdfconvert.py      PDFを自動解析してスプレッドシート(xlsx)に変換する
│   ├── pdflayout.py       PDFの統計表を文字の位置から読む（月報の表に列名を付ける・文書のPDFの見分け）
│   ├── pdfparse.py        JPXの相場表PDFを表にする。相場表はコードの後ろの注記記号（D/#/N/C/V/T。意味は未確認）も「注記」列に残す
│   ├── preferences.py     設定画面の項目・検証・画面に渡してよい値
│   ├── pricerange.py      値幅制限（東証公式ルール表・制限値幅/ストップ高安の純計算。低位株のストップ安は0.1円が下限）
│   ├── remote.py          遠隔トリガー(B層)。/api/trigger のHMAC検証・許可リスト・レート・監査・dataset→実モード対応（手法は持たない）
│   ├── runfile.py         動いている本体の管理情報 run/server.json（PID・ポート・フォルダ・起動時刻・終了の合言葉）と、フォルダごとに本体を1つにする鍵 run/server.lock
│   ├── runticket.py       統合運転の札を読む（予約の取得を見送るか）
│   ├── runner.py          ジョブを動かす。休憩・制限検知・連続失敗の打ち切り・異常からの復旧
│   ├── scheduler.py       自動トリガーと銘柄マスター月次更新の「いま動かすべきか」だけを決める。
│   ├── scrapers.py        Yahoo!ファイナンスの3モード。アクセス前スキップ
│   ├── screener.py        銘柄スクリーナー（自前DBに数値条件をかけて絞る・通信なし）。
│   ├── settings.py        理念の数値・モード定義・列定義・設定ファイルの読み書き
│   ├── shortpos.py        空売り残高（JPX 公衆縦覧・0.5%以上の報告）を積み上げて、銘柄ごとの総量を出す。
│   ├── srcledger.py       抽出先台帳の読み込み。
│   ├── stocklist.py       銘柄一覧ファイル（JPX形式・2列形式）の読み取り
│   ├── store.py           SQLiteのすべての読み書き
│   ├── stqbar.py          JPX日報「株式相場表」(stq_YYYYMMDD.pdf)を判定機能の公式株価元にする（前場後場別の四本値→日足に畳む・日付が合う行だけに使う）
│   ├── tdnet.py           TDnet（適時開示情報閲覧サービス）自動取得モジュール。
│   ├── techind.py         テクニカル指標の計算（DBの株価から・通信なし）。
│   ├── ticksize.py        呼値の単位（ティックサイズ）と、ストップ値段の丸め。
│   ├── tne.py             受け渡しフォルダ T_N_E（3つのツール共通）への保存。原本を T_N_E/抽出ロイド君out/Raw/<日付>原本、表を <日付>加工 に写す（output/ は残す。同じドライブならハードリンク）。セット（フォルダ作成）
│   ├── tvscan.py          TradingViewスクリーナー（tvscan）。scanner.tradingview.com/<市場>/scan にJSON POSTし全銘柄×任意指標を取得。TSE:コードを分解し列を日本語化。SSRF検証・1.5秒ゲート・429/403停止。キー不要
│   ├── tvfx.py            TradingView の為替（tvfx）。scanner の forex を1回で読み、選んだ通貨ペアを1ペア1行で。配信元は項目がいちばんそろうもの（同じなら OANDA）。tv_screener・統合マスターには入れない
│   ├── tvquote.py         ストップ予想の当日の4本値。TradingView を1回読み、無い銘柄だけ JPX に回す（jpxquote から呼ばれる）
│   ├── tvall.py           TradingView の10ジャンルから選んだ項目を取る（tvall）。選び方（おすすめ・ジャンル・カスタム・全部）の解釈もここ。300万マスを超えたら CSV の zip を自分で書く
│   ├── tvfind.py          書かれた言葉（ドル円・ビットコイン・7203）から TradingView の銘柄を選ぶ（tvall の「取る銘柄」）。通信しない
│   ├── data/tv_fields.json TradingView の項目の一覧（10ジャンル・1,298種類の日本語名と分類）
│   ├── twolevel.py        2段見出しの配布Excelを、1行の列名にほどく。
│   ├── unified.py         統合マスター。全ソースを正準スキーマ(約74列・同義語統合)1枚に突き合わせ。固定信用度優先表で機械裁定しJPX由来は上書き保護・JPX印セル着色。Excel年別シート出力。DB読取のみ・既存DB不変
│   ├── utils.py           コード整形・数値変換・日付・営業日・待ち時間・シート名
│   ├── version.py         いま動いているコードがいつのものかを示す。
│   ├── watch.py           JPXの更新見張り（サイト更新情報HTML／RSSを読み、更新された項目のモードだけ取り直す。同じ更新では二度実行しない・下限10分）
│   ├── ychart.py          Yahooチャート直JSONの軽量日足取得（Playwright不要。prices Y印。2y以上・maxは約1年ずつ分割取得、maxの起点は2000-01-01以降。JST基準。返却周期が1d以外／約1か月間隔の連続は保存拒否。東証の休場日の行（Yahooの埋め草）は保存しない）
│   ├── yminute.py         Yahooチャート直JSONの1分足（指定した銘柄・指定した1日だけ。待ち・停止は ychart の _fetch。pricesには書かない）
│   └── data/
│       └── jpx_catalog.csv JPX配布ファイルの目録（日付指定DLの索引。公式URL・更新日時・内容説明）
├── data/
│   ├── .gitkeep           空フォルダを残すための空ファイル
│   ├── stocks_seed.xlsx   JPXの上場銘柄一覧。初めて起動したとき自動で取り込む
│   └── raw/
│       └── jscc/
│           ├── 2026Q3_j.xlsx JSCC統計の見本（テストで使う実物）
│           └── irs_toukei_getuji_202611.xlsx JSCC統計の見本（テストで使う実物）
├── docs/
│   ├── API_REFERENCE.md       API仕様書（第10章の写しと、ほかのツールとの約束）
│   ├── ARCHITECTURE.md        全体構成（起動・終了・取得の流れ）
│   ├── BACKUP_RESTORE.md      DB・原本・設定の控えと戻し方
│   ├── CHANGELOG.md           変更履歴（Git の履歴から）
│   ├── CHANGE_IMPACT.md       変更ごとの影響の記録
│   ├── CONFIGURATION.md       設定の一覧（core/settings.py・core/preferences.py から）
│   ├── DATABASE.md            DBの表と列（空のDBから数えたもの）
│   ├── DECISIONS.md           設計判断の記録
│   ├── DEPENDENCIES.md        依存ライブラリと外のサービス
│   ├── DEVELOPMENT.md         開発者向けの手順
│   ├── FAQ.md                 よくある質問
│   ├── FEATURES.md            実装済み機能とモードの一覧
│   ├── FILE_REFERENCE.md      全ファイルの役割と関係
│   ├── KNOWN_ISSUES.md        見つけたが直していない問題
│   ├── MIGRATIONS.md          DBの列の足し方と今までの追加
│   ├── PROJECT_RULES.md       変更管理のルール（変えたら直す資料の表）
│   ├── PROJECT_STATUS.md      現在の状況
│   ├── README.md              管理資料の入口
│   ├── RELEASE_CHECKLIST.md   main に入れる前の確認
│   ├── RELEASE_NOTES.md       リリース情報
│   ├── ROADMAP.md             今後の計画（確認できた構想と課題）
│   ├── SCREEN_REFERENCE.md    画面の一覧とボタン
│   ├── SECURITY.md            安全管理（秘密の値・合言葉・取得先への配慮）
│   ├── SPECIFICATION.md       仕様の要約と索引（正はこの仕様書）
│   ├── TECHNICAL_REFERENCE.md 技術資料（決まり・仕組み・環境変数）
│   ├── TEST_REPORT.md         テスト結果（PASS／FAIL／NOT TESTED／BLOCKED）
│   ├── TODO.md                未完了事項
│   ├── TROUBLESHOOTING.md     トラブル対応
│   ├── USER_MANUAL.md         利用者向けの要点（くわしくは README）
│   ├── VERSION                版（core/version.py と同じ）
│   ├── 取得一覧.md            モードごとの出力ファイル名・シート名・列と、日付の見分け方（抽出先台帳・コード・実際の出力から作成）
│   ├── manual.html        HTML版の取扱説明書。README.md から tools/build_manual.py で生成（手では編集しない）
│   ├── 抽出先台帳_2026-12-11.csv 抽出先台帳（どこから何を取っているか）のCSV版
│   ├── 抽出先台帳_2026-12-11.md 抽出先台帳の読み物版
│   ├── 抽出先台帳_2026-12-15.csv 抽出先台帳のCSV版（2026-12-15 に利用者のパソコンで取った結果）
│   ├── 抽出先台帳_2026-12-15.md 抽出先台帳の読み物版（2026-12-15）
│   ├── 抽出先台帳_追加確認_2026-12-15.csv 直したあとのコードで7グループを取り直した記録（画面の台帳は読まない）
│   ├── 抽出先台帳_追加確認_2026-12-15.md 上の読み物版
│   ├── 抽出先台帳_追加確認_2026-12-16.csv 列名を直したあとのコードで24グループを取り直した記録（取得一覧はこれを読む）
│   └── 抽出先台帳_追加確認_2026-12-16.md 上の読み物版
├── logs/
│   └── .gitkeep           start_all.bat などの記録の置き場（中身は Git に載らない。4-2）
├── output/
│   ├── .gitkeep           空フォルダを残すための空ファイル
│   └── raw/               （空）
├── setup/
│   ├── git_bootstrap.ps1  Gitの初回準備（Git導入.bat から）
│   ├── git_save.ps1       変更をコミットしてGitHubへ送る（Git保存.bat から）
│   ├── git_setup.ps1      Gitの導入とリポジトリの用意（Git導入.bat から）
│   ├── git_update.ps1     GitHubの最新版を取り込む（Git更新.bat から）
│   ├── launch.ps1         起動.bat の実体（PowerShell）。使えるPython(3.10〜3.14)を探し、無ければwinget導入を試み、.venvが壊れていれば作り直し、requirements-core.txt を入れて app.py を起動。-SetupOnly（setup.bat・start_all.bat から）は起動せず、足りないライブラリだけ入れて tools/launcher.py check で確かめる（記録 logs/setup_日時.log）
│   ├── msg_no_python.txt  Python が見つからないときに stop_all.bat・health_check.bat が出す案内（BATに日本語を書かないため別ファイル）
│   └── zip_update.ps1     GitHubのZIPで最新版に更新する（Gitを使わない人向け。output・DB・settings.json は上書きしない）
├── static/
│   ├── anim.css           アニメ各ページ用にローカルビルドしたTailwind（CDN非依存＝オフラインでも確実に表示。/static/anim.css で配信）
│   ├── appearance.css     外観設定（色・文字・幅）を全ページに当てるCSS
│   ├── backtest.js        バックテスト画面の動き
│   ├── backups.js         DBの控え（バックアップ・戻す）画面の動き
│   ├── change-alerts.js   変化アラートの設定画面の動き
│   ├── feeds-editor.js    RSSの登録・試す画面の動き
│   ├── error-help.js      取れなかったファイルの中身と代わりのファイルの表示（一括抽出・取れなかった項目で共通）
│   ├── fibonacci.js       フィボナッチ画面の動き
│   ├── fields-editor.js   抽出する項目の選択画面の動き
│   ├── gen-art.js         見出しの背景の模様（自動生成）
│   ├── health.js          データの健康診断画面の動き
│   ├── job-view.js        実行中ジョブの進み具合・ログの表示（各ページ共通）
│   ├── manual-page.css    取扱説明書ページの見た目
│   ├── manual-page.js     取扱説明書ページの目次・文字の大きさ
│   ├── news-ticker.css    ニュースの流れる帯の見た目
│   ├── news-ticker.js     ニュースの流れる帯（RSSを読んで流す）
│   ├── operations-tools.js 運用ページの道具（取得プリセット・履歴・台帳）
│   ├── operations.css     運用ページの見た目
│   ├── operations.js      運用ページの動き（取得状況・取り直し）
│   ├── portal-tool.css    統合ポータルの各ツールの見た目
│   ├── preferences.js     設定画面の動き（入力・検証・保存）
│   ├── screener.js        スクリーナー画面の動き
│   ├── settings-legacy.js 旧設定画面の動き（後方互換）
│   ├── site-header.css    全ページ共通のヘッダーの見た目
│   ├── tradingview.css    TradingView の取得内容の画面の見た目
│   ├── tradingview.js     TradingView の取得内容の画面の動き
│   ├── watch-log.js       RSS見張りの記録画面の動き
│   ├── watchlist.js       ウォッチリスト画面の動き
│   ├── workspace-page.css 作業ページの見た目
│   └── layouts/
│       ├── compact.svg    外観設定の配置の見本図（詰める）
│       ├── dashboard.svg  外観設定の配置の見本図（ダッシュボード）
│       ├── focus.svg      外観設定の配置の見本図（集中）
│       ├── left.svg       外観設定の配置の見本図（左）
│       ├── right.svg      外観設定の配置の見本図（右）
│       └── top.svg        外観設定の配置の見本図（上）
├── templates/
│   ├── _data_subnav.html  「データの状態」の中のタブ（部品）
│   ├── _feeds_bottom.html ページ下のRSSの帯（部品）
│   ├── _header.html       全ページ共通のヘッダー（部品）
│   ├── _manual_body.html  取扱説明書の本文（README.md から tools/build_manual.py が作る）
│   ├── _next_steps.html   「次にやること」の案内（部品）
│   ├── analysis_base.html 分析ページの共通の枠
│   ├── appearance.html    外観設定のページ
│   ├── backtest.html      バックテスト（/backtest）
│   ├── errors.html        旧エラーページ（後方互換）
│   ├── fetch_results.html 取れなかった項目（/fetch-results）
│   ├── fibonacci.html     フィボナッチ（/fibonacci）
│   ├── health.html        データの健康診断（/health）
│   ├── index.html         画面（HTML・CSS・JavaScriptを1ファイルに全部入れている）
│   ├── manual.html        取扱説明書（/manual）
│   ├── operations.html    運用（/operations。取得状況・取得プリセット・履歴）
│   ├── scrape_test.html   スクレイプの下調べ（/scrape-test）
│   ├── screener.html      スクリーナー（/screener）
│   ├── settings.html      設定（/settings）
│   ├── tradingview.html   TradingView の取得内容を選ぶ（/tradingview）
│   ├── source_ledger.html 抽出先台帳（/source-ledger）
│   ├── suite.html         11機能統合ポータル（各機能をタブで切替。中央枠の幅は右端の取っ手をドラッグで可変＝localStorage保存。クライアントサイドで各APIを呼ぶ）
│   ├── technical.html     旧テクニカル分析（後方互換）
│   ├── watch_log.html     RSS見張りの記録（/watch-log）
│   ├── watchlist.html     ウォッチリスト（/watchlist）
│   ├── workspace_page.html 作業ページの共通の枠
│   └── tools/
│       ├── assoc.html     3色アソシエーション（ポータルのタブ）
│       ├── catalog.html   日付指定ダウンロード（ポータルのタブ）
│       ├── combine.html   シート結合（ポータルのタブ）
│       ├── convert.html   PDF解析投入（ポータルのタブ）
│       ├── explore.html   データ目録（ポータルのタブ）
│       ├── ledger.html    予想台帳（ポータルのタブ）
│       ├── market.html    市場データ225（ポータルのタブ）
│       ├── ml.html        ホワイトボックスAutoML（ポータルのタブ）
│       ├── sources.html   データソース一覧（ポータルのタブ）
│       ├── stock.html     銘柄別ステータス（ポータルのタブ）
│       └── viz.html       自動グラフ（ポータルのタブ）
├── tests/
│   ├── conftest.py        テスト全体の下敷き。
│   ├── test_audit_fixes.py 監査で挙がった事故を、実際の処理に通して起きないようにする。
│   ├── test_audit_kinds.py 抽出先台帳の「気になる点」の分け方（直すもの・整形版で解決・取得先のデータの形・異常ではない）。
│   ├── test_audit_sources.py 全抽出先の棚卸しツール。
│   ├── test_autoget.py    「更新されたら自動で抽出」（core/autoget.py）の判断・状態・API。通信しない。
│   ├── test_errorhelp.py  取れなかったファイルの中身・代わりのファイル・合う割合（core/errorhelp.py）。通信しない。
│   ├── test_freshness.py  更新待ちの取り直し（core/freshness.py）の判断・間かく・やめる条件。通信しない。
│   ├── test_oddshape.py   いつもと違う中身の見分け・4回でやめること（core/oddshape.py）。通信しない。
│   ├── test_marketday_and_outcome.py 何日の相場か・完了の判定・全銘柄の数・自動取得の記録。通信しない。
│   ├── test_batch_clock.py 一括抽出の合計経過時間（サイトが切り替わってもリセットしない）。
│   ├── test_batch_stop.py ストップ高・ストップ安予想専用の一括（batch_stop / batch_stop_pre）。
│   ├── test_build_manual.py 取説の見出しの飛び先とページの中のリンク（GitHub と同じ名前・飛び先の無いリンク・同じタブ）。読むだけ。
│   ├── test_cache.py      原本キャッシュ（core/cache.py）。理念4を1.5秒ルールを触らずに効かせる部分。
│   ├── test_catalog_merge.py クロール結果からJPX配布目録に足す道具（tools/catalog_merge.py）。
│   ├── test_change_rules.py 改修の決まり（docs/PROJECT_RULES.md 6章・7章）と PR の雛形の欄を見張る（読むだけ）。
│   ├── test_chunk.py      大量抽出の分割保存と「続きから」（core/chunk.py）。
│   ├── test_code_failures.py 銘柄ごとの取得失敗の記録と、一時的なエラーの取り直し（KI-24）。
│   ├── test_crawl_additions.py サイトのクロール結果（2026-12-11）で見つけた配布を取り込む。
│   ├── test_custom_batch.py カスタム一括と、一括の見直し（2026-12-12）。
│   ├── test_docs_consistency.py 資料とプログラムの食い違い（リンク・モードと設定の数・版・ファイルの数・KI と T の番号）を見張る（読むだけ）。
│   ├── test_domestic_filter.py 銘柄一覧（jlist）が市場区分の書き方を変えても、内国株の選び方が変わらないこと（KI-32）。
│   ├── test_edinet.py EDINET の書類一覧とコードリスト（種類ごとのシート・証券コード・キーを残さない・401/429で止める）。
│   ├── test_estat.py e-Stat の統計データ取得（ページ送り・名前付け・打ち切り・該当なし・IDを残さない）。
│   ├── test_ewave.py      エリオット波動＋マーケットストラクチャの判定（core/ewave.py）。
│   ├── test_ewave_vs_pine.py Pine版との突き合わせ道具。
│   ├── test_exdaily.py    福証・札証の日報・札証の月間相場表・SQ履歴の見出しを文字の位置から読む。
│   ├── test_exporter_limits.py Excelの行上限を超えたときに行を落とさないこと。
│   ├── test_exstats_pdf.py 表が無いページは、中身をPDFで配っている。
│   ├── test_feedfinder.py RSSの自動探索（core/feedfinder.py）。通信はすべて差し替える。
│   ├── test_feeds_recommended.py おすすめRSSと、JPX公式6本すべてを見ているかの確認。
│   ├── test_fetchresults.py 取れなかった項目の画面（core/fetchresults.py・/fetch-results）。
│   ├── test_fetchlock.py  取得は1度に1つ（core/fetchlock.py）。
│   ├── test_fields.py     抽出する項目の選択（core/fields.py）。
│   ├── test_fields_api.py 抽出する項目と途中から再開のAPI（/api/fields・/api/resume）。
│   ├── test_formats.py    原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）での絞り込み。
│   ├── test_git_scripts.py ダブルクリック用のGitスクリプトが壊れていないか。
│   ├── test_headers.py    崩れた見出しの組み直し。
│   ├── test_hyperliquid.py Hyperliquid の公開API（全銘柄・見る銘柄・足・429で止める）。実際の応答の一部を fixtures に置く。
│   ├── test_isolation.py  テストが本物の data/・output/・settings.json に書かないこと。
│   ├── test_jax_api.py    JAXのサイトの裏で使われているAPI（銘柄一覧 デイ・ナイト／相場表一覧）。
│   ├── test_jax_recent_file.py JAXの日付入り配布ファイルのさかのぼり（bulk._jax_recent_file）。
│   ├── test_jaxquote.py   JAXの株式相場表（銘柄別の四本値）。
│   ├── test_jlist_search.py JPX上場銘柄一覧（jlist）の検索。
│   ├── test_jpx_pair_rows.py JPX「新規上場銘柄一覧」の1社2行を1社1行にそろえた版（IPO_1社1行）。元のシートと jpx_新規上場銘柄一覧 の列が変わらないことも固定する。
│   ├── test_jpx_merge_tags.py JPXマスターの列名の頭がぶつかって値が消える件（KI-16）。
│   ├── test_jpxdetail.py  JPX 上場会社詳細モジュールのユニットテスト。
│   ├── test_jpxdetail_columns.py JPX銘柄詳細の表の列の並び（どの冊でも同じ並び。KI-23）。
│   ├── test_jpxquote.py   JPX株価情報（quote.jpx.co.jp の公式JSON）の取得・解析を固定する。
│   ├── test_jquote_detail.py JPXクオート詳細を公式JSONから取る（KI-03）。
│   ├── test_jpxregs.py    lexis-asone JPX 諸規則モジュールのユニットテスト。
│   ├── test_jpxrules.py   JPX 規則改正モジュールのユニットテスト。
│   ├── test_jscc.py       JSCC モジュールのユニットテスト。
│   ├── test_jscc_sections.py JSCCの統計Excelの区分ごとの2段見出しをほどく・表紙の文書を表にしない。
│   ├── test_kabutaiw.py   株券等貸借取引状況（週間）の取得（core/kabutaiw.py）。通信は差し替える。
│   ├── test_kabutan_layout.py 株探の表で列がずれないこと（2026-12-12 利用者のPCでの実行結果から）。
│   ├── test_kabutan_refused.py 株探に断られたら（403・405・429）残りを取りに行かずに止まる。
│   ├── test_kabutan_warn.py 株探の株価注意報（/warning/?mode=X・kabutan_warn モード）。
│   ├── test_launcher.py   起動・終了・点検の部品（ライブラリの判定・ログの回し方・管理情報・/api/shutdown・BATの形）。
│   ├── test_launcher_e2e.py 本体を一時フォルダで本当に起動して、起動・二重起動・点検・終了・取得中の終了・ポート使用中・起動失敗・子プロセスの片付け・同時2回・別フォルダを確かめる。
│   ├── test_lei.py        JPX-LEI 全件ファイルの読み取りと差分（tools/lei_import.py）。
│   ├── test_limitexpand.py 制限値幅の拡大（2営業日連続の判定）。
│   ├── test_listbatch.py  一覧の8つの一括モードと、JPX株価情報だけで JPXクオート詳細 と同じ値がそろうこと。
│   ├── test_log_fixes_20261212.py 2026-12-12 の実行ログで見つかった個別の失敗。
│   ├── test_manifest_results.py 取れなかったものを記録に残す。
│   ├── test_market_regressions.py 市場データの取り込みとJPXの日付のテスト（通信しない）
│   ├── test_merge_review_20261212.py まとめ（横結合・時系列・信用残・PTS）の見直し（2026-12-12）。
│   ├── test_nakayoshi_contract.py 仲良し君（ストップ高安予想ツール）との約束を固定する。
│   ├── test_normalize.py  表記ゆれの吸収（core/normalize.py）と、それを使った直しの固定。
│   ├── test_odx_report.py ODX日報を全シート読む。
│   ├── test_operations.py 運用ページの流れのテスト（一時DB）
│   ├── test_operations_browser.py 運用ページをブラウザで動かすテスト
│   ├── test_operations_tools.py 取得プリセット・履歴・台帳・Excel出力のテスト
│   ├── test_pdf_progress.py PDF解析中の進捗表示。
│   ├── test_pdflayout.py  PDFの統計表を文字の位置から読む。
│   ├── test_preferences.py 設定画面（単独・ポータル・旧データ・フィボナッチ）のテスト
│   ├── test_progress_display.py PowerShell と画面の「進み具合」がずれないこと（2026-12-12 の実行ログ）。
│   ├── test_raw_reuse_newest.py 原本の再利用でいちばん新しい版を読む・同じ中身の版を増やさない・原本を読んだだけの銘柄では待たない（KI-34・KI-35）。
│   ├── test_reuse_resume.py 原本の再利用・分割保存・続きからを、実際の抽出ループの中で確かめる。
│   ├── test_result_json.py 結果の1行・取得記録の版と sha256。
│   ├── test_yminute.py    Yahoo 1分足と cli.py minute（通信しない）。
│   ├── test_tradingview.py TradingView の株（列の並び・相場日・貯める日付）と為替（ペアの読み方・配信元の選び方・失敗の記録）。通信しない。
│   ├── test_tvquote.py    当日の株価を TradingView で先に取る（抜き取りの照合・JPX に任せる条件・出力の列）。通信しない。
│   ├── test_tvall.py      TradingView 全ジャンル（選び方・取り方・zip・画面の保存）。通信しない。
│   ├── test_runticket.py  統合運転の札（core/runticket.py）。
│   ├── test_stop_plan_button.py 仲良し君用の自動取得のボタンと、朝の追いかけ。
│   ├── test_scheduler.py  自動トリガーと銘柄マスター月次更新の判断（core/scheduler.py）。
│   ├── test_short_positions.py 空売り残高（JPX 公衆縦覧・日次 YYYYMMDD_Short_Positions.xls）の読み方。
│   ├── test_short_selling_pdf.py JPX 空売り集計（日次）のPDF（実物 2026/12/11 分）。
│   ├── test_shortpos.py   空売り残高の積み上げ（core/shortpos.py）と、さかのぼり取得（tools/shortpos_backfill.py）。
│   ├── test_site_crawl.py サイト巡回の道具（tools/site_crawl.py）。通信の代わりに作り物のサイトを渡して確かめる。
│   ├── test_skip_no_wait.py 取得済みで飛ばした銘柄（ページを開かなかった銘柄）では待たない・休まない・作り直さない。アクセスした銘柄は今までどおり待つ（KI-33）。
│   ├── test_srcledger.py  抽出先台帳の画面（/source-ledger）。
│   ├── test_ssrf_guard.py 任意URL取得のSSRF対策（_is_public_ip）を固定する。
│   ├── test_stop_pipeline.py ストップ高安予想へのつなぎ（取得記録・時刻ごとのモード・Japannext の待ち・TDnet の期間）。
│   ├── test_taisyaku_crawl.py 日証金（taisyaku.jp）のクロール結果で分かったこと。
│   ├── test_tdnet.py      TDnet モジュールのユニットテスト。
│   ├── test_ticksize.py   呼値の単位と、ストップ値段の丸め。
│   ├── test_tne.py        受け渡しフォルダ T_N_E（場所・セット・原本と加工への写し）。
│   ├── test_twolevel.py   2段見出しをほどく。
│   ├── test_usable_tables.py HTMLの表の選び方・JPXお知らせの索引・名証月報の年月の行。
│   ├── test_version.py    版の表示（core/version.py）。
│   ├── test_watch_rules.py RSS見張り（core/watch.py）の回帰防止。
│   ├── test_weekly_trigger.py 週次トリガー（曜日を決めて週1回）の判定。
│   ├── test_xls_and_lending.py 旧Excel（.xls）の読み込みと、日証協の貸借アーカイブの積み方。
│   └── fixtures/
│       ├── hyperliquid_meta_xyz.json テスト用の実物：Hyperliquid の xyz の全銘柄の応答（2026-12-17 取得。4銘柄だけ）
│       ├── jpx_arbitrage_261209.xls テスト用の実物：JPX裁定取引（日次）の .xls
│       ├── jpx_detail_1301.html テスト用の実物：JPX銘柄詳細ページ（1301）
│       ├── jpx_jlist_no_criteria_error.html テスト用の実物：上場銘柄検索の「条件なし」エラー
│       ├── jpx_new_listing_20261213.html テスト用の実物：JPX新規上場銘柄一覧の表（2026-12-13 保存。先頭6社）
│       ├── jpx_quote_1301.json テスト用の実物：JPX株価情報のJSON（1301）
│       ├── jpx_result_list.html テスト用の実物：上場銘柄検索の結果一覧
│       ├── jpx_search_form.html テスト用の実物：上場銘柄検索のフォーム
│       ├── jpx_short_selling_261211-g.pdf テスト用の実物：空売り集計（業種別）PDF
│       ├── jpx_short_selling_261211-m.pdf テスト用の実物：空売り集計（日次）PDF
│       ├── jpx_simple_search_form.html テスト用の実物：上場銘柄の簡易検索フォーム
│       ├── jscc_fmi_pdf2.html テスト用の実物：JSCC定量開示のページ
│       ├── jsda_kabutaiw_index.html テスト用の実物：日証協 株券等貸借（週間）の一覧ページ
│       ├── stat_table_sample.pdf テスト用の見本：月報に似た統計表のPDF（こちらで作ったもの）
│       ├── tdnet_list_001_20261208.html テスト用の実物：TDnetの一覧ページ
│       └── tdnet_main_00.html テスト用の実物：TDnetの入口ページ
└── tools/
    ├── __init__.py        空ファイル（tools をパッケージにする）
    ├── audit_docs.py      コードと README・画面の突き合わせ。記載漏れと「画面に出ていない機能」を探す。
    ├── audit_sources.py   全抽出先を実際に取得して、中身まで確認する棚卸し。
    ├── build_manual.py    README.md から HTML版取説（docs/manual.html）を生成する（外部ライブラリ不要）
    ├── catalog_merge.py   クロール結果から、JPX配布目録（core/data/jpx_catalog.csv）に新しいファイルを足す。
    ├── check_batch_clock_ui.py 一括抽出の全体時計を実ブラウザで確かめる。
    ├── check_batch_stop_ui.py ストップ予想の一括を実ブラウザで確かめる。
    ├── check_ewave_ui.py  テクニカル分析ページの「詳しい判定」を実ブラウザで確かめる。
    ├── check_feeds_ui.py  設定ページの「おすすめのRSS」を実ブラウザで確かめる。
    ├── check_fields_ui.py 「抽出する項目を選ぶ」と「途中から再開」を実ブラウザで確かめる。
    ├── check_gate_ui.py   設定でオンにしたモードが、一括抽出の画面にちゃんと出るかを実ブラウザで見る。
    ├── check_jpxquote_ui.py JPX株価情報の「日足の日付」パネルを実ブラウザで動かして確かめる。
    ├── check_errorhelp_ui.py エラーの中身・代わりのファイル・更新待ちの表を実ブラウザで動かして確かめる。
    ├── check_listbatch_ui.py 一覧の8つのボタンと自動抽出の入り切りを実ブラウザで動かして確かめる。
    ├── check_weekly_ui.py 週次トリガーの画面を実ブラウザで確かめる。
    ├── crawl_diff.py      サイトのクロール結果と、今の取得先を突き合わせる。
    ├── db_quarantine.py   pricesの不正な行（休場日の埋め草・壊れた行・取引日の欠損日）を「scan→判定列で承認→check→--applyでバックアップ後に隔離→restoreで戻す」で片付ける保守ツール（隔離した行は _prices_quarantine 表に全列JSONで残す）
    ├── ewave_vs_pine.py   TradingViewのPine版と core/ewave.py の判定を突き合わせる。
    ├── factcheck.py       仕様書とコードの食い違いを機械的に探す（第18章）
    ├── launcher.py        起動・終了・点検の本体（start / stop / health / check）。start_all.bat・stop_all.bat・health_check.bat・setup.bat から呼ばれる。標準ライブラリだけで動く（psutil があればプロセスも確かめる）
    ├── lei_import.py      JPX-LEI の全件ファイル（XML）を表に変換する。2本渡すと差分も出す。
    ├── selfcheck.py       配る前の最終確認。おかしいところだけ並べる。
    ├── shortpos_backfill.py 空売り残高（JPX 公衆縦覧）を過去にさかのぼって読み、積み上げに入れる。
    ├── simulate_jpx.py    東証(tseHpFront)の挙動を模したローカルサーバで JPX の取得を通しで試す。
    ├── simulate_trigger.py 自動トリガーと月次更新を、時刻を動かして試す。
    ├── simulate_watch.py  RSS見張りを、作ったフィードを食わせて試す。
    └── site_crawl.py      サイトを巡回して、ページ・配布ファイル・API の一覧をCSVに出す（手元のPCで動かす道具）。
```
Pythonファイルは合計 **241個**（`app.py`・`cli.py` ほか直下2個、`core/` の108個、`tools/` の27個、`tests/` の104個）。

### 4-2 使っているうちに自動でできるもの
```
quant_sniper/
├── settings.json                 設定を保存すると作られる
├── logs/
│   ├── launcher.log              start/stop/health/check の記録（日時・環境・ポート・成否・原因）。1MBで launcher.1.log… に回して5世代
│   ├── server_YYYYMMDD.log       start_all.bat で起動した本体の画面出力（1行ごとに時刻。APIキーなどの値は***）。14日分
│   └── setup_YYYYMMDD_HHMMSS.log setup.bat の記録。10本
├── run/
│   ├── server.json               動いている本体の管理情報（本体が書き、正常に終わると自分で消す。ウィンドウを閉じて落とすと残るが、次の start/stop が片付ける）
│   └── server.lock               フォルダごとに本体を1つにする鍵（OSのロック。本体が落ちればOSが外す）
├── data/
│   ├── quantsniper.db            ★蓄積データ本体。絶対に消さない
│   ├── quantsniper.db-wal        データベースの一時ファイル（自動）
│   ├── quantsniper.db-shm        データベースの一時ファイル（自動）
│   ├── backups_quarantine/       tools/db_quarantine.py が隔離・戻しの前に作るDBのバックアップ（整合性チェック済み）
│   ├── explore_aliases.json      データ目録の「同じ意味の項目名」のまとめ方（画面で編集。無ければ既定）
│   ├── short_positions.sqlite    空売り残高（0.5%以上の報告）を積み上げるDB（`core/shortpos.py`）。原本から作り直せる
│   ├── jsda_lending.sqlite       日証協の株券等貸借（週間）の銘柄別明細を積むDB（`core/lendstore.py`。全31本で約750MB）。原本zipから作り直せる
│   ├── backups/                  DBの控え（`cli.py backup`・画面の「DBの控え」。既定10世代）
│   ├── field_catalog.json        前回出力した列の記録（項目の選択画面で使う）
│   └── by_source/<取得先>.db     取得のたびに自動で追記される取得先別の履歴（`_mark.json`が前回の続き。snapshot/は`bysite --rebuild`の作り直し分）
└── output/
    ├── 抽出roid君1号_<モード>_<年月日_時分秒>.xlsx   出力ファイル
    ├── manifest/                  取得記録（extractor-manifest/1）。失敗した項目も「失敗」として残す
    └── raw/<年-月-日>/            一括ダウンロードした元ファイル（日付ごと）。過去の半期アーカイブなど変わらないものは日付を問わず使い回す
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
| `logs/` の中身 | よい | 記録だけ。古いものは自動で消える |
| `run/server.json` | 本体が止まっていればよい | 動いている間は stop_all.bat が本体を特定するのに使う |
| `__pycache__/` | よい | 自動で作り直される |

---

## 第5章 モード（取得の種類）

モードの定義は `core/settings.py` の `MODES` だけにある。画面のボタンもここから自動で作られる。

| キー | 画面の名前 | engine | 銘柄入力 | 期間入力 | 何をするか |
|---|---|---|---|---|---|
| `batch` | 一括抽出 | batch | 不要 | なし | 主要ソースを順に全取得→まとめ→特徴量→DB書き出しまで自動（jlist→jquote→jpx→jindex→jfut→taisyaku→pts→odx→jax→jpts→regional→exstats→jpxnews→offexch→pricerange→tdnet→kabutaiw→merge_margin→merge_pts→merge→merge_ts→features→株価/指標DB書き出し）。銘柄一覧（jlist）を先に取って、まとめに付ける銘柄名・市場区分を最新にする |
| `batch_jpx` | JPX系＋日証金 一括 | batch | 不要 | なし | JPX系＋日証金だけの一括（jlist→jquote→jpx→jindex→jfut→taisyaku→merge_margin→merge→merge_ts→株価/指標DB書き出し）。PTSは含めない |
| `batch_pts` | PTS系 一括 | batch | 不要 | なし | PTS系だけの一括（pts→odx→jax→jpts→merge_pts→merge_margin）。DB書き出しはしない（`batch_db_export: False`） |
| `daily` | 最新データ | browser | 必要 | なし | Yahooから指標（PER・PBRなど）と最新の株価を1行ずつ |
| `price_history` | 株価時系列 | browser | 必要 | あり | Yahooから始値・高値・安値・終値・出来高・調整後終値の履歴 |
| `margin_history` | 信用残高履歴 | browser | 必要 | あり | Yahooから週ごとの信用売残・買残の履歴 |
| `pts` | Japannext PTS | bulk | 不要 | なし | Japannextの取引データから値上がり・値下がり・出来高の上位50 |
| `taisyaku` | 日証金 一括DL | bulk | 不要 | なし | 貸借残高・品貸料率・対象銘柄・制限措置のCSV |
| `jpx` | JPX 一括DL | bulk | 不要 | なし | JPXの配布ファイル＋HTML表＋相場表PDFを取り、1枚にまとめる |
| `jquote` | JPX クオート一括 | bulk | 不要 | なし | JPXクオートAPIから全上場銘柄の当日スナップ（現値・前日比・PER/PBR/ROE） |
| `dow` | ダウ平均(S&P Global) | bulk | 不要 | なし | S&P Global(spglobal.com)の get-performance-data...dot(indexId+language_id=1)からダウ平均等の指数データを取得し、ホルダー別（指数基本情報・構成銘柄・日次指数・パフォーマンス・セクター・国別・リスク指標・QuickFacts等）にシート分割。657項目の全項目スキャンも添付。既存テーブルには書かず出力のみ。AkamaiのためCookie要＝既定は保存JSON取込(opts `dow_json_path`)推奨、`dow_cookie`でライブも可、`dow_index`で指数切替(dow/dow_tr/dow_ntr/sp500)。これらopts は `DEFAULT_SETTINGS` 非登録でjob.optsから直読み |
| `fibo` | フィボナッチ抽出 | bulk | 不要 | なし | Investing.comの保存JSONから銘柄quote(symbol/last/high/low/changeOneMonth/changeOneYear)を再帰で拾い、各銘柄のスイング高値・安値からフィボナッチ水準(既定 23.6/38.2/50/61.8/78.6%、`fibo_ratios`で任意比率に差し替え可)を計算。現在値が水準±許容幅(`fibo_tolerance`、既定0.5%)に乗ったら「効いている」判定。スイング範囲は `fibo_timeframe` = intraday(既定・当日high/low) / month(現+1M推定の3点) / year(現+1M+1Y推定の3点)。レンジ幅が `fibo_min_range`(既定0.5%)未満の銘柄はノイズとして除外。**複数市場を一括取り込み**: `fibo_sources` に `ラベル=パス` を改行区切りで並べる（JP株/米株/FX/先物/ETF/仮想通貨 等）。単一ソースは従来通り `fibo_json_path`。シート4枚＝効いている銘柄／全銘柄一覧／市場別サマリ／水準の意味。外部通信なし。これらopts は `DEFAULT_SETTINGS` 非登録でjob.optsから直読み |
| `jquote_detail` | JPX クオート詳細 | bulk | 必要 | なし | 指定銘柄のJPX公式詳細（現在値・時系列OHLC・投資指標）。詳細ページが値を入れるのに使う公式JSON（JPX株価情報と同じ）から取り、シートは `<コード>_現在値`・`<コード>_時系列`・`<コード>_投資指標`。JSONが無い銘柄だけ詳細ページのHTMLの表（`<コード>_詳細N`）。時系列は prices へ JPX印(source=J)で格納し同日はJPX優先 |
| `jlist` | JPX 上場銘柄一覧 | bulk | 不要 | なし | 公式検索(JJK010020)から全上場銘柄一覧（コード・銘柄名・市場区分・業種）を取得し銘柄マスター(stocks)を更新。標準UA・ホスト別1.5秒・429/403停止・ログイン無し（匿名セッションのみ）・生HTMLを全ページ保存 |
| `ychart` | Yahoo日足(軽量) | bulk | 必要 | なし | Yahooチャート直JSON(query1.finance.yahoo.com/v8)で日足OHLCを取得（Playwright不要・自宅IP向け）。prices(Y印)。標準UA・1.5秒・429停止・生JSON保存。既定オフ（設定 `ychart_enabled`） |
| `yminute` | Yahoo 1分足(指定銘柄) | bulk | 必要 | なし | Yahooチャート直JSONで、指定した銘柄の1日分の1分足を取得(直近30日ほど・自宅IP向け)。要・証券コード。DBには入れない。既定オフ。1銘柄1リクエスト・429停止・生JSON保存。原本の名前は `Yahoo1分足_<日付>_<コード>`（仲良し君が読む）。ゲートは `ychart_enabled` |
| `jquants` | J-Quants 日足 | bulk | 必要 | なし | JPX公式 J-Quants API(api.jquants.com)で日足OHLC。認証(リフレッシュトークン or メール+パスワード)が必要でUIから入力。prices(J印＝公式優先)。1.5秒・429停止・生JSON保存。既定オフ（設定 `jquants_enabled`） |
| `jindex` | JPX 指数値 | bulk | 不要 | なし | JPX公式配信JSONからTOPIX等の指数の準リアルタイム値（1回のみ取得。既定オフ。設定 `jindex_enabled`） |
| `jfut` | JPX 先物 | bulk | 不要 | なし | JPX先物ポータルの公式JSONから日経225/TOPIX等の先物を限月別に（日中/ナイト。デリバティブ＝証券コードなし。既定オフ。設定 `jfut_enabled`） |
| `merge` | 横結合マスター | local | 不要 | 基準日 | 集めたデータを証券コードでつなぐ（ネットにアクセスしない）。出力に『品質レポート』シートを添付し、同名列は捨てず一意化して保持・結合時の列衝突も#2,#3で保持・コード不正行の除外件数・5桁→4桁の正規化・キー重複の値競合・未来日を記録する（merge/merge_ts/merge_margin/merge_pts 共通。黙ってデータを捨てない） |
| `merge_ts` | 時系列マスター | local | 不要 | あり | 証券コード×日付で株価・信用残・指標を並べる（ネットにアクセスしない） |
| `merge_margin` | 信用残まとめ | local | 不要 | なし | 全ソースの信用残を証券コードで1枚に横結合（Yahoo週次・JPX制度/一般・日証金貸借残・ODX信用残） |
| `merge_pts` | PTSまとめ | local | 不要 | なし | 各PTSの取得データを証券コードで1枚に横結合（Japannext・ODX・JapanAlternativeX） |
| `master_unified` | 統合マスター | unified | 不要 | あり | 全銘柄×全期間を正準スキーマ(約74列・同義語は1列に統合)1枚に統合。情報源の固定信用度優先表で機械裁定し、JPX由来値は非JPXで上書きしない。JPX由来セルはブックで淡い青(JPX印)を付ける。出力はExcel(年ごとにシートタブ)。板情報/VWAP等は遅延公開値に無いため常に空。ネットにアクセスせずDBを読むだけ・既存DB不変 |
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
| `kabutan_night` | 株探ランキング | bulk | 不要 | なし | 株探(kabutan.jp)の `/warning/` 公開ランキング12種（売買代金・出来高・52週高値/安値更新・PTS昼/夜の値上がり率/値下がり率/売買代金/出来高）を `fetch_public_url`（ホスト別1.5秒・403/405/429で残りも止める・受信上限）で全ページ巡回し取得。各ランキングを1シートに出力。PTS 8表（昼/夜×値上がり率/値下がり率/売買代金/出来高）は前日比が絶対値＋%の2セル＋2段ヘッダーでズレるため**確認済み固定スキーマ**で位置対応（通常取引終値/PTS株価/前日比/前日比(%)/出来高or売買代金/PER/PBR/利回り）。非PTS/52週表は`<th>`からの**動的対応付けに自動フォールバック**。先頭2列（証券コード/銘柄名）は常に固定。**遅延の公開値のみ**（ログイン/リアルタイムには触れない）。確認済みスラッグのみ使用（未確認ランキングは推測追加しない）。既存テーブルには書かず出力のみ・生CSV保存。既定オフ。設定 `kabutan_enabled` |
| `kabutan_info` | 株探 情報系 | bulk | 不要 | なし | 株探(kabutan.jp)の情報系3種を取得し各1シートに出力：適時開示 `/disclosures/`（証券コード/会社名/市場/情報種別/タイトル/開示日時＋PDF）、決算速報 `/news/`（日時/種別/見出し＋記事リンク）、日本の大株主 `/holder/`（カテゴリ別の投資家・大株主名ディレクトリ）。`fetch_public_url`（ホスト別1.5秒・403/405/429で残りも止める・受信上限）で各1ページ取得。**公開値のみ**（ログイン/リアルタイム非接触）。既存テーブルには書かず出力のみ・生CSV保存。既定オフ。設定 `kabutan_info_enabled` |
| `jpxquote` | JPX株価情報 | bulk | 必要 | なし | JPX公式(quote.jpx.co.jp)の株価JSONを銘柄ごとに取得。現在値・日足約360営業日・PER/PBR/ROE/配当。日足は「すべて／ほしい日付／最新だけ」で絞れる。既定オン。`--jpx-latest`（CLI）で最新1日だけにできる。設定 `jpxquote_enabled` |
| `kabutan_chart` | 株探チャートAPI(未検証) | bulk | 不要 | なし | **機能枠のみ・未検証**。`funit.api.kabutan.jp/jp/chart` のパラメータ/スキーマ未確認のため、`chart_codes`（カンマ区切り）の各コードで GET し生レスポンス(JSON想定)を生保存するのみ（整形はスキーマ確認後）。既定オフ。設定 `kabutan_chart_enabled`・`chart_codes` |
| `alphav` | Alpha Vantage API | bulk | 不要 | なし | `alphavantage.co` の統一クエリAPIを function 名を変えて叩き130+データを取得。`alphav_requests`（1行1件 `ラベル=function=XXX&param=...`、apikey/datatype自動付与、#コメント）。時系列/GLOBAL_QUOTE/テクニカル/TOP_GAINERS_LOSERS(3分割)/NEWS feed/SYMBOL_SEARCH/経済data/MARKET_STATUS/ファンダの9系統を自動DataFrame化。Note/Information/Error Message検知で即停止。原本JSON保存・1.5秒ゲート・429/403停止。要APIキー `alphavantage_api_key`。既定オフ。設定 `alphav_enabled`・`alphavantage_api_key`・`alphav_requests` |
| `tvscan` | TradingViewスクリーナー | bulk | 不要 | なし | `scanner.tradingview.com/<市場>/scan` の公開スクリーナーAPIにJSON POST（`{columns,range,sort}`）し、対象市場の全銘柄×任意指標を一括取得。レスポンス `{"data":[{"s":"TSE:7203","d":[列値...]}],"totalCount":N}` を列と位置対応で表化し、`TSE:`接頭辞を証券コード/市場に分解、既定16列（最後の3列は始値・高値・安値）は日本語ヘッダ化。右端に銘柄ごとの相場日（`time_business_day`）を付け、`tv_screener` の日付にも使う。`tvscan_market`(既定japan)・`tvscan_columns`(空＝既定列・カンマ区切り)・`tvscan_limit`(0＝全件/上限1万)。SSRF検証・1.5秒ゲート・429/403停止・原本JSON保存。遅延/公開値のみ・キー不要・既定オフ。設定 `tvscan_enabled`・`tvscan_market`・`tvscan_columns`・`tvscan_limit` |
| `tvfx` | TradingView 為替 | bulk | 不要 | なし | `scanner.tradingview.com/forex/scan` に JSON POST（`filter` で名前を絞る・通信1回）し、`tvfx_pairs` の通貨ペアを1ペア1行で。シート `TradingView_為替`（ペア / 日本語名 / 現在値 / 始値 / 高値 / 安値 / 前日の終値 / 前日比 / 前日比(%) / 買値 / 売値 / 出来高 / 配信元 / 更新時刻(日本時間) / 相場日 / 取得時刻）。1ペアに約30の配信元があるので、項目がいちばんそろうものを1つ選ぶ（同じなら OANDA、FX_IDC の順）。いちばん新しい配信元より4日を超えて古いものは使わない。見つからないペアは失敗として記録。DBには入れない。既定オフ（設定 `tvfx_enabled`） |
| `tvall` | TradingView 全ジャンル | bulk | 不要 | なし | `scanner.tradingview.com/<入口>/scan` に JSON POST。ジャンルごとに記号の一覧を1回で取り、値を1,000記号×400項目ずつ（`symbols.tickers`）取って記号で突き合わせる。オプションだけは記号で絞れないので `range` で取る。その入口に無い項目があると 400 になるので、半分ずつに分けて見つけ、空にする。項目は `tvall_select`。シート `まとめ`・`項目の説明`・`TradingView_<ジャンル>`。300万マス超は CSV の zip。貯める先（DB）には入れない |
| `edinet` | EDINET（大量保有・TOB・自社株買い） | bulk | 不要 | なし | 金融庁 EDINET の書類一覧API v2（`api.edinet-fsa.go.jp/api/v2/documents.json?date=…&type=2`）を今日から `edinet_days` 日ぶん（既定3）1日1回取り、全書類を `EDINET_書類一覧` に。書類種別コードで `EDINET_大量保有`（350・360）・`EDINET_公開買付`（240〜340）・`EDINET_自己株買付`（220・230）に分ける。EDINETコードリスト（`Edinetcode.zip`・キー不要）で発行会社・対象会社の証券コードを付け、`証券コード` 列は大量保有＝発行会社・TOB＝対象会社・それ以外＝提出者。要APIキー `edinet_api_key`（無料登録）。キーはログ・取得記録・原本の来歴に残さない。401 と 403/429 で止める。0件の日は「該当なし」。既定オフ。設定 `edinet_enabled`・`edinet_api_key`・`edinet_days` |
| `estat` | e-Stat（国の統計） | bulk | 不要 | なし | e-Stat の統計データ取得API 3.0（`api.e-stat.go.jp/rest/3.0/app/json/getStatsData`）。`estat_queries`（1行1件 `名前=statsDataId=統計表ID&絞り込み…`、既定は 2025年基準 消費者物価指数 `0004052037` の全国）を `NEXT_KEY` でページ送り（1ページ10万件・`estat_max_pages` 既定5で打ち切り、打ち切りは取得記録に残す）。`CLASS_INF` でコードに名前を付け、次元ごとに「コード」「名前」の2列・単位・値・値の記号（NOTE）の縦持ちに。`e-Stat_統計表` に統計名・表題・更新日・件数。STATUS 1＝該当なし、100以上＝失敗。要アプリケーションID `estat_app_id`（無料登録）。IDは記録に残さない。既定オフ。設定 `estat_enabled`・`estat_app_id`・`estat_queries`・`estat_max_pages` |
| `hyperliquid` | Hyperliquid（夜間・土日の先物の値） | bulk | 不要 | なし | Hyperliquid の公開 info API（`api.hyperliquid.xyz/info` に JSON POST・キー不要・読むだけ）。`perpDexs` で市場の作り手（本体と HIP-3 の xyz・km など）を並べ、`metaAndAssetCtxs` で全銘柄の現在値・オラクル価格・前日の値・24時間の売買代金・建玉・資金調達率を `Hyperliquid_全銘柄` に。`hyperliquid_watch`（既定 xyz:JP225・km:JPN225・xyz:KIOXIA・xyz:SOFTBANK など）を `Hyperliquid_見る銘柄` に抜き出し、`candleSnapshot` でその足（`hyperliquid_interval` 既定1h・`hyperliquid_days` 既定7日）を `Hyperliquid_足_<間隔>` に。値はドル建て（USDC）の無期限先物で、株そのものではない。注文のAPIは使わない。1.5秒ゲート・429/403停止。既定オフ。設定 `hyperliquid_enabled`・`hyperliquid_watch`・`hyperliquid_interval`・`hyperliquid_days` |
| `massive` | Massive API | bulk | 不要 | なし | `api.massive.com` のREST（158+エンドポイント・全共通JSON `{status,results,count,next_url,request_id}`）。`massive_requests`（1行1件 `ラベル=path=/vN/...?a=1`、URL直書き可、#コメント）。認証は header(既定・Bearer)/query(`?apiKey=`) を `massive_auth_mode` で切替。`next_url` を `massive_pages_max`（既定1＝追わない）まで辿り縦結合。`results` を表化、メタは `_meta` シートに分離。`status!=OK` でページ送り停止。要APIキー `massive_api_key`。既定オフ。設定 `massive_enabled`・`massive_api_key`・`massive_requests`・`massive_auth_mode`・`massive_pages_max` |
| `catalog` | 日付指定DL | catalog | 不要 | なし | JPX配布ファイル目録(`core/data/jpx_catalog.csv`)を索引に、ほしい日付・期間・種類を選んで実在ファイルを直DL（公式のみ・1.5秒厳守・取得済みスキップ）。専用ページ `/catalog` で操作 |
| `batch_stop` | ストップ予想 大引け後 | batch | 不要 | なし | ストップ高安予想の材料を大引け後にまとめて取得（jlist→jpx→jindex→jax→tdnet→jpxquote）。jpxquote は当日の4本値を先に TradingView で取り、無い銘柄だけ JPX で取る（週の最後の営業日は全銘柄を JPX。`core/tvquote.py`）。jpx・jax は`batch_items` で項目を絞る。jpxquote には内国株式（`batch_tickers: domestic`）を渡す。DB書き出しはしない |
| `batch_stop_pre` | ストップ予想 予想直前 | batch | 不要 | なし | 翌朝、予想の直前に夜の間に出た値だけを取り直す（jpx→jax→tdnet→jpts）。TDnetは前営業日〜今日、Japannext詳細は前営業日のFSA四本値（夜・昼）が出るまで待つ。DB書き出しはしない |
| `batch_list` | 一覧 一括 | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 一覧の全部を、押した時点の内容でまとめて取得。最後にPTSまとめ・横結合マスターを作る。順番は `pts→kabutan_night→tvscan→tdnet→taisyaku→karauri→jpxnews→odx→jax→jpts→jpxquote→jpxdetail→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_evening` | 一覧 夕方 | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 18:30以降の目安。日証金・空売り機関・ODX・JAX・Japannextの昼の確定分・信用残・JPXニュース・TDnet→まとめ。順番は `pts→kabutan_night→tdnet→taisyaku→karauri→jpxnews→odx→jax→jpts→jpxquote→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_morning` | 一覧 翌朝 | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 6:00以降の目安。株探の夜・Japannextの夜の確定分・JAX・ODX・日証金・空売り機関・前営業日からのTDnet・JPX銘柄詳細→まとめ。順番は `kabutan_night→tdnet→taisyaku→karauri→jpxnews→odx→jax→jpts→jpxquote→jpxdetail→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_am_open` | 一覧 前場の始まり | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 9:20以降の目安（JPXは15分・TradingViewは20分遅れ）。PTS（Japannext・JAX・株探の昼）・TradingView・TDnet・JPX株価情報（証券コード欄の銘柄）→まとめ。順番は `pts→kabutan_night→tvscan→tdnet→jax→jpts→jpxquote→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_am_close` | 一覧 前場の終わり | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 11:50以降の目安。PTS（Japannext・JAX・株探の昼）・TradingView・TDnet・JPX株価情報（証券コード欄の銘柄）→まとめ。順番は `pts→kabutan_night→tvscan→tdnet→jax→jpts→jpxquote→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_pm` | 一覧 後場（始まり〜終わり） | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 12:50〜15:30の間、押した時点の値。PTS（Japannext・JAX・株探の昼）・TradingView・TDnet・JPX株価情報（証券コード欄の銘柄）→まとめ。順番は `pts→kabutan_night→tvscan→tdnet→jax→jpts→jpxquote→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_close` | 一覧 大引け | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 15:50以降の目安。PTS（Japannext・JAX・株探の昼）・TradingView・TDnet・JPX株価情報（証券コード欄の銘柄）→まとめ。順番は `pts→kabutan_night→tvscan→tdnet→jax→jpts→jpxquote→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_list_after` | 一覧 大引け後 | batch | 証券コード欄（空なら2つだけ飛ばす） | なし | 17:00以降の目安。PTS昼の最終値・TradingView・JPX株価情報・TDnet・空売り機関・JPXニュース→まとめ。順番は `pts→kabutan_night→tvscan→tdnet→karauri→jpxnews→jax→jpts→jpxquote→merge_pts→merge`。定義は `core/listbatch.py` |
| `batch_custom` | カスタム一括 | batch | 不要 | なし | 好きなモードを選び、選んだ順に1つずつ取る（`batch_include` の順）。選べるのは一括・日付指定DL・サイト調査・RSSを探す・フィボナッチ以外の全モード（`CUSTOM_EXCLUDE`）。何も選ばなければ何も取らない（`require_include`）。証券コードが要るモードは、画面の証券コード欄に入れたときだけ取る。組み合わせは取得プリセット（`acquisition_presets`）に名前を付けて保存できる。DB書き出しはしない |
| `jscc_disclosure` | 参照資料 JSCC 定量開示 | bulk | 不要 | なし | 制度・開示資料の掲載場所を控える（既定オフ）。設定 `jpxref_enabled` |
| `kabutan_warn` | 株探 株価注意報 | bulk | 不要 | なし | 株探の株価注意報（決算発表予定・信用残の増減ランキング・寄与度など約40種）。名前はトップのリンクから取る。遅延の公開値のみ・既定オフ（株探ランキングと同じ有効化）。設定 `kabutan_enabled` |
| `karauri` | 空売り機関(karauri.net) | bulk | 不要 | なし | karauri.netの機関別空売り（新規/増加/返済/解消）を証券コード×機関で取得。遅延の公開値のみ・既定オフ。設定 `karauri_enabled` |
| `jasdec_fol` | 外国人保有制限銘柄(JASDEC) | bulk | 不要 | なし | 証券保管振替機構(JASDEC)の外国人保有制限銘柄 期中公表CSVを取得（放送/航空/通信等の法定上限銘柄・公開値のみ・既定オフ）。設定 `jasdec_fol_enabled` |
| `tdnet` | TDnet適時開示 | bulk | 不要 | なし | TDnetから適時開示情報を取得（既定オフ）。設定 `tdnet_enabled` |
| `jpx_rules` | JPX規則改正 | bulk | 不要 | なし | JPX規則改正情報一覧を取得（既定オフ）。設定 `jpx_rules_enabled` |
| `jpx_regs` | JPX制度要綱 | bulk | 不要 | なし | JPX制度一覧・要綱ページを取得（既定オフ）。設定 `jpx_regs_enabled` |
| `ewscan` | エリオット波動スキャン | local | 不要 | なし | 保存済みの日足から波動カウントを判定して銘柄を絞る（通信しない）。設定 `ewscan_enabled` |
| `kabutaiw` | 株券等貸借 週間（日証協） | bulk | 不要 | なし | 日本証券業協会の株券等貸借取引状況（週間）。銘柄別の新規成約高と週末残高。設定 `kabutaiw_enabled` |
| `feedfind` | RSSを探す | bulk | 不要 | なし | リンク集の組織のサイトを順に開いてRSSの在りかを探す（既定オフ・調査用）。設定 `feedfind_enabled` |
| `jscc` | JSCC統計 | bulk | 不要 | なし | JSCC清算・決済統計データを取得（既定オフ）。設定 `jscc_enabled` |
| `jpxdetail` | JPX銘柄詳細 | bulk | 必要 | なし | JPX上場銘柄詳細ページを個別取得（既定オン・銘柄ごとに1.5秒空けるので全銘柄は時間がかかる）。設定 `jpxdetail_enabled` |

`engine` の意味：`browser`＝Playwrightでブラウザを動かす（遅い）／`bulk`＝ファイルを直接ダウンロード（速い）／`local`＝データベースの中だけで処理／`custom`＝任意URLの構造を調べて取得／`batch`＝複数モードを順番に自動実行／`catalog`＝目録から日付指定でダウンロード／`unified`＝DBを読んで統合マスターを作る。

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
`queued → running → (stopping) → done / partial / blocked / error`
| 状態 | 意味 |
|---|---|
| `done` | 正常終了 |
| `partial` | 一部だけ。取れなかった項目・まだ前の日の分だった項目があるか、途中で止めた。理由は `note`（2026-12-26〜） |
| `blocked` | アクセス制限で止まった。ここまでのデータは保存済み |
| `error` | 異常終了。連続失敗による打ち切り・1つも取れなかったとき・理由の分からない0行もここ |
同時に動けるジョブは1つだけ。2つ目は 409 エラー。

### 7-5 アクセス制限（WAF）の扱い【模擬確認】
1. 画面に `WAF_MARKERS` の文言（「ご覧になろうとしているページは現在表示できません」など）が出たら `BlockedError`
2. **60秒 → 180秒 → 600秒** 待って**同じ銘柄から**やり直す（`WAF_BACKOFF`）
3. 回数（`waf_retry`、初期値2）を使い切ったら `blocked` で止める
4. 残りの銘柄リストには**制限を受けた銘柄そのものも含める**

### 7-6 連続失敗の打ち切り【模擬確認】
連続で `fail_streak`（初期値10）件失敗したら `error` で止める。途中で1件でも成功したら数え直す。
（通信が切れたまま何千銘柄もタイムアウト待ちを続けるのを防ぐ）

JPX銘柄詳細（`jpxdetail`）と JPX株価（`jpxquote`）では、相手の一時的なエラー（HTTP 500・502・503・504、接続の切断、途中で切れた応答、SSL の切断、時間切れ）で取れなかった銘柄を、全銘柄のあとで**1回だけ**取り直す（待ち 30秒。`chunk.is_transient`）。403・429（アクセス制限）・連続失敗・停止ボタンで止めたときは取り直さない。取り直しても取れなかった銘柄は `job.fail` と取得記録（`manifest.failed`、シート名＝銘柄コード）に「失敗」として残し、画面の「失敗」の数と「失敗した銘柄だけ再実行」に出る（KI-24）。出力の Excel にはシートを足さない（仲良し君が読む冊のシート構成を変えない）。

JPX株価（`jpxquote`）は、「該当なし」が20銘柄続いたら止める（`NONE_STREAK_STOP`）。取得記録に失敗 `JPX株価_連続該当なし` を残し、その20銘柄は「済み」にしない（KI-04）。

Excel のシートが100枚を超えるとき（`core/exporter.py` の `MANY_SHEETS`）は、1行ずつ書く方法で書き出す。シート名・列・値はふつうの書き出しと同じにする（KI-44）。一時ファイルは1枚書くたびに閉じる（KI-50）。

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
- 飛ばした銘柄（ページを1回も開かなかった銘柄）では、1銘柄ごとの待ち（`sleep_min`〜`sleep_max`）・`bulk_every` 銘柄ごとの休止・`recycle_every` 銘柄ごとの作り直しをしない。数えるのはページを開いた銘柄（`BrowserSession.visits` が増えた銘柄）。ページを開いてから「新しいデータが無い」と分かった銘柄・失敗した銘柄・数えられないときは、今までどおり待つ（KI-33）
- 例（休業日 9/21〜23 設定時）：9/22 10時 → 株価は 9/18、信用残は 9/11。9/22 19時 → 信用残は 9/18

### 7-9 待ち方の自動切替（`browser.py`）【模擬確認】
1. 基本は「目的の表が出るまで待つ」。株価は `table:has-text("始値")`、信用残は `table:has-text("売残")`、最新ページは `h1`。上限 `wait_timeout_ms`（8000ミリ秒）
2. `wait_switch_after`（5）回続けてタイムアウトしたら、固定1.2秒の待機（`FIXED_WAIT_MS = 1200`）に切り替える
3. ブラウザを作り直すタイミングで基本の待ち方に戻して再挑戦する

### 7-10 ブラウザの作り直しと異常からの復旧（`browser.py`・`runner.py`）【模擬確認】
- `recycle_every`（50）銘柄ごとにコンテキストを作り直してメモリを解放する（ページを開いた銘柄で数える）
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

### 7-13 原本の再利用の細則（`core/cache.py`・`bulk._save_raw`）【模擬確認】
- 同じ日に同じものを取って中身が違えば、`<名前>__HHMMSS_<ハッシュ8桁>.<拡張子>` の版として両方残す（P0-01）。
- 読むとき（`cache.find`）は、その日の素の名前と版のうち**更新時刻がいちばん新しいもの**を返す。時刻が同じなら素の名前（2026-12-24。前は素の名前＝その日の最初の版を返していた）。
- 保存するとき（`_save_raw`）は、素の名前と**同じハッシュの版**の中に同じ中身があれば新しく書かず、その原本の更新時刻を今にする（いちばん新しい扱いになる）。
- JPX株価情報・JPX クオート詳細は、原本を読んだだけ（通信なし）の銘柄のあとでは待たない。通信した銘柄のあとは `sleep_min`（1.5秒以上）待つ（理念1は変わらない）。

---

## 第8章 データベース（`data/quantsniper.db`）

| テーブル | 主キー | 列 |
|---|---|---|
| `prices` | code, date | open, high, low, close, volume, adj_close, updated_at, source |
| `margins` | code, date | sell（売残）, buy（買残）, sell_wow, buy_wow, ratio（倍率）, updated_at |
| `indicators` | code, date | name, payload（JSON）, source（取得元 Y/J）, updated_at |
| `margin_detail` | code, date | payload（JSON。制度/一般の内訳）, updated_at |
| `tv_screener` | code, date | payload（JSON・TradingViewスクリーナー取得値・統合マスター連結用の専用テーブル・既存テーブルは不変）, updated_at |
| `stocks` | code | name, market（市場）, sector33, sector17, scale（規模）, listed_on（基準日）, updated_at |
| `bulk_files` | id | source, sheet, path, rows, fetched_on, fetched_at, sha256, source_url |
| `jobs` | id | mode, state, total, done, rows, started_at, finished_at, file, note |
| `failures` | なし | job_id, code, reason, at |
| `audit` | id | ts, email, dataset（汎用ID）, mode（実モード）, ip, ua, platform, lang, tz, screen, fp（簡易指紋）, nonce, job_id, verdict（受理/拒否理由）, flags |
| `watch` | key | seen_at, date, category, title, url, rule（当たったルール）, label, mode（取り直すモード）, fired（実行/未実行の理由）, job_id, note |
| `fetch_errors` | id | job_id, mode, url, source, reason, at |
| `market_source` | source_id | region, url, parser, url_status, enabled, note, updated_at |
| `market_fetch` | fetch_id | source_id, region, request_url, http_status, content_type, fetched_at, content_sha256, byte_len, parse_status, rows, error |
| `market_raw` | fetch_id | source_id, raw, recorded_at |
| `market_record` | id | fetch_id, source_id, region, session, trade_date, code, idx, payload（1件=1 JSON。意味未確定の列もここに生のまま）, recorded_at |
| `watchlist` | code | note（メモ）, added_at（足した日時） |
| `watch_runs` | id | at（見に行った時刻）, feeds（見たフィードの数）, total, hits（ルールに当たった数）, new, fired（実行したモード）, error |
| `acquisition_presets` | id | name（重複不可）, configuration（JSON：mode・tickers・options。カスタム一括の組み合わせもここ）, updated_at |
| `job_logs` | job_id | mode, state, total（全体）, done（済）, rows（行数）, started_at, finished_at, logs（JSON。ジョブのログ）, note |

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

配布ファイル（`JPX_FILE_TARGETS`、27件）【実物確認：ファイル名の形】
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
| 関連指数_期間投資収益率 | `/markets/indices/related/ratio/index.html` | `JP_ReturnOfTotalReturnIndicies.csv`（日付無し。配当込み指数の期間収益率） |
| 関連指数_週次レポート | `/markets/indices/related/report/index.html` | `weeklyindexreport_j.csv`（日付無し） |
| 関連指数_月次レポート | 同上 | `monthlyindexreport_j.csv`（日付無し） |

※ 関連指数の3本はページがJS描画だが、配布CSVへのリンクは静的HTMLにある（2026-12-15 に確かめた）。前は期間投資収益率をブラウザ描画で取ろうとして「表が見つかりません」になっていた（`JPX_JS_TARGETS` から外した）。関連指数_レポートのブラウザ描画は題名2行だけの表で、中身はこの週次・月次のCSVなので、ブラウザ描画の対象からも外した。

※ 清算値段・呼値制限値幅・建玉残高表はいずれも `/markets/derivatives/…/-att/` の静的リンク（既存19件と同じ扱い・Referer不要）【実物確認：2026/10/30 のHTMLでファイル名を確認】。先物のSQ・清算値は原資産（株価指数）に効くため取得（作者の指定）。

※ 取引最終日＝SQ日を決める一覧。**先物・オプションのSQは株価を動かすので必須**（作者の指定）。ファイル名は `<年>_<商品>_<1=取引最終日 / 2=取引開始日>_j.xlsx`。
※ **`{year}` の約束**：このページは同じ場所に今年分と来年分を並べて載せる【実物確認：2026/10/27 のHTMLに12本＝2026年分8本・2027年分4本】。年を取り違えると限月がまるごとズレるので、`pattern` に `{year}` と書き、`bulk._resolve_pattern` が実行時の「今年」に置き換える。置き換えた結果が無ければ素直に失敗させる（別の年のファイルで代用しない）。仕様書の表では `<年>` と書き、factcheck が今年に置き換えて突き合わせる。

| 空売り残高 | `/markets/public/short-selling/index.html` | `20261211_Short_Positions.xls` |
| 裁定取引_日次 | `/markets/statistics-equities/program/index.html` | `261209.xls` |
※ 空売り残高は1行＝1件の報告（0.5%以上）。銘柄別のまとめ（空売り残高_本日報告_銘柄別）と、毎日の報告を積み上げた総量（空売り残高_蓄積_銘柄別／_機関別。`core/shortpos.py`・`data/short_positions.sqlite`）を足す。過去分は `tools/shortpos_backfill.py`。
※ 裁定取引_日次はファイル名に年が無い（YYMMDD）ので目録（catalog）は使わない（`catalog: False`）。取引参加者別の表も 裁定取引_取引参加者別 として足す。
※ 旧「信用取引現在高_一般制度別(03.html)」「同_週次(06.html)」は 2026-09-25 に mtcurrent(04.html) へ一本化され配信停止のため削除。
※ 制限値幅の該当銘柄CSVは「本日拡大要件に該当した銘柄」。2営業日連続で該当すると翌営業日から値幅が拡大する＝ストップ値段が変わる。種別は 1:ストップ高 2:ストップ安 3:ストップ高気配 4:ストップ安気配。**【未実装】「2営業日連続」の判定**。本機能は取得・保存までで、連続判定はしていない。
※ 制限値幅CSVのファイル名は `MMDD`（4桁）で年が入らないため、最新日付の自動選択は効かない。同ページに該当CSVは2本だけなので正規表現だけで特定する（実HTMLで確認済み）。
※ 貸借猶予期間_ETF一覧のファイル名は公表のたび変わる固定IDなので、ページ内の唯一の xlsx として拾う。

automation JSON がファイル一覧を配信するページ（`JPX_JSON_FILE_TARGETS`、1件）
| シート名 | JSON | キー | 読み方 |
|---|---|---|---|
| オプション理論価格 | `/automation/markets/derivatives/option-price/json/option_theoretical_price.json` | date=`TradeDate` / file=`File` | csv |

**【重要・実物確認】JPXの `/automation/` 配下は `Referer` 無しだと「リファラを送信してください」エラーを返す。** そのため automation JSON/CSV の取得時は、その情報が載っている自分のページURLを `Referer` に付ける（`referer` キー）。これは Cookie・IP偽装ではなく、ブラウザが自然に送るヘッダと同じ（ODX・JAX でも既存実装で付けている）。理念1には触れない。

JS描画ページのうち、裏のJSONが「日付＋ファイルパス」の一覧を返すもの。JSONを1回読み、`TradeDate` が8桁の行で `File` が `-` でないものから**一番新しい日付の1本だけ**を落とす。JSONとファイルの間は SLEEP_FLOOR 以上待つ（理念1）。合計2リクエストでブラウザは不要（理念2：配布物が先）。
※ オプション理論価格は**毎営業日16:45頃に掲載されるCSV**。ページの静的HTMLには見出し行しか無く、上のJSONをJSが読んで表を組み立てる【実物確認：ページ内のJSにJSONのURLとキー名が書かれている】。**【未確認】CSVの中身の列**。祝日取引実施日のデータは掲載されない。

HTML表（`JPX_HTML_TARGETS`、24件）
立会外分売、自己株式立会外買付、日々公表銘柄、特別周知銘柄、信用規制銘柄、委託保証金率、売買停止情報、注意喚起情報、最終清算数値、売買高売買代金、指数_JPXプライム150、指数_TOPIX、指数_JPX日経400、指数_JPXスタートアップ100、指数_ラインナップ、制限値幅_ルール表、制度信用貸借_選定銘柄、制度信用貸借_選定取消銘柄、貸借猶予期間入り銘柄、呼値制限値幅OP表、新規上場銘柄一覧、TPM新規上場、市場区分の変更銘柄一覧、上場廃止銘柄一覧
※ 指数ページは静的HTMLの仕様・改定ニュース等の表。指数の「値」は `jindex` が realvalues/3.1.txt で取得。構成銘柄ウエイト一覧・ラインナップ等のPDF/Excel/CSVは `jpx_optional` ON時に `_fetch_jpx_index_files` が各指数ページから収集・DL・表化する。
※ 後ろ4件【実物確認：2026/10/30 時点のHTMLで `pandas.read_html` の行数を数えた】
| シート名 | ページ | 表 |
|---|---|---|
| 制限値幅_ルール表 | `/equities/trading/domestic/06.html` | 基準値段→値幅の公式表 35行2列。`core/pricerange.py` の表の出どころ |
| 制度信用貸借_選定銘柄 | `/listing/others/margin/index.html` | 制度信用選定119行＋貸借選定47行（各4列） |
| 制度信用貸借_選定取消銘柄 | `/listing/others/margin/01.html` | 制度信用選定取消110行＋貸借選定取消51行（各4列・上場廃止日付き） |
| 貸借猶予期間入り銘柄 | `/listing/others/margin/02.html` | 猶予期間入り＋解除（各2行4列）。貸借＝空売り可否が近々変わる銘柄 |
| 新規上場銘柄一覧 | `/listing/stocks/new/index.html` | 102行8列（2段見出し）。上場日・公募売出価格・売買単位。**1社が上下2行**（上：コード・仮条件・公募・売買単位、下：市場区分・公募売出価格・売出）なので、read_html では上下の見出しが1列に重なり（例「コード_市場区分」）列の意味が1行ごとに入れ替わる。元のシートと整形CSV `jpx_新規上場銘柄一覧`（仲良し君が読む）はそのまま残し、1社1行にそろえた版を別シート・別CSV **`IPO_1社1行`** として足す（`core/jpxpairrows.py`。市場区分・公募売出価格・売出とOA・上場承認日・各PDFのリンクも入る。形が想定と違えば作らずに理由をログに出す）【実物確認：2026-12-13 保存のページで59社】 |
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

PDF（`JPX_PDF_TARGETS`、29件）
| シート名 | ファイル名の形 | 読み方 |
|---|---|---|
| 空売り集計_日次 | `261211-m.pdf` | short_selling（市場全体。実注文・空売り〔価格規制あり／なし〕の売買代金と比率。`catalog: False`） |
| 空売り集計_業種別 | `261211-g.pdf` | short_selling（33業種＋その他。`catalog: False`） |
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

### 9-5c 更新されたら自動で抽出（`core/autoget.py`・2026-12-24）

9-6 の見張り（JPXのRSS）とは別の機能。既定オフ。`app.py` の `_scheduler_loop` から `_autoget_tick()` を呼ぶ。

**更新を見る先**（時間帯の中だけ、`autoget_interval_min` 分ごと。既定15・下限10）

| 見る先 | 見る時間帯 |
|---|---|
| TDnet適時開示 | 07:00〜23:30 |
| JPXニュース | 08:00〜20:00 |
| 日証金 | 08:00〜13:30・16:00〜23:50 |
| 空売り機関（karauri.net） | 17:00〜23:50 |
| ODX 日報・信用残 | 08:00〜10:00・16:00〜23:50 |
| JapanAlternativeX デイ | 07:00〜10:00 |
| JapanAlternativeX ナイト・信用残 | 16:30〜23:50 |
| Japannext 昼の確定分・信用残 | 17:00〜23:50 |
| Japannext 夜の確定分 | 02:00〜13:00 |

**決まった時刻に取るもの**（1日1回。取引時間中ずっと動く値は「更新」を見分けられないため）

| 時刻 | 取るもの |
|---|---|
| 06:20 | 株探ランキング・PTSまとめ・横結合マスター |
| 09:20 | Japannext PTS・株探ランキング・TradingViewスクリーナー・Japannext 詳細 |
| 11:50 | Japannext PTS・株探ランキング・TradingViewスクリーナー・Japannext 詳細・PTSまとめ・横結合マスター |
| 12:50 | Japannext PTS・株探ランキング・TradingViewスクリーナー・Japannext 詳細 |
| 15:50 | Japannext PTS・TradingViewスクリーナー・Japannext 詳細・PTSまとめ・横結合マスター |
| 16:50 | Japannext PTS・株探ランキング・Japannext 詳細 |
| 20:40 | PTSまとめ・横結合マスター |

- 軽いページか一覧を1回見て、前と違っていたら、その取得先だけを取る。はじめて見たときは「更新あり」とみなして1回取る
- 失敗したら3回まで。403・429 を受けた取得先は、その日は見に行かない（理念1）
- ほかの取得が動いている間は始めず、終わってから取る
- 銘柄は `autoget_codes`。空なら JPX株価情報・JPX銘柄詳細 は取らない。200件を超えると、JPX株価情報は 15:50 の1回だけ、JPX銘柄詳細は取らない
- 状態は `data/autoget_state.json`（消すと、次は「はじめて」と同じ動き）

【未確認】本物の取得先での見分け方と、各サイトの更新時刻（時間帯は公表の目安からの推測）。

### 9-5d 更新待ちの取り直し（`core/freshness.py`・2026-12-24）

`run_job` が1つ終わるたびに `check` が見て、全部終わったら `register` が更新待ちに入れる。`app.py` の `_autoget_tick`（20秒ごと）が `tick` を呼んで取り直す。自動抽出がオフでも動く（既定オン）。

「まだ更新されていない」と分かるもの（毎営業日かならず変わるものだけを見る）：

| 取得先 | ファイル | 見方 | その日の分が出る見込み（2026-12-24〜） |
|---|---|---|---|
| Japannext 詳細 | FSA四本値_昼 | シート名の日付 | その日の 18:00（18〜19時台） |
| Japannext 詳細 | FSA日報_株式・FSA四本値_夜 | シート名の日付 | 翌営業日の 12:30（時刻は未確認） |
| 日証金 | 銘柄別残高一覧（確報）・品貸料率一覧 | 申込日・貸借申込日の列 | 翌営業日の 12:00（品貸料率の時刻は未確認） |
| ODX | ODX日報_株券 | シート名の日付 | その日の 17:00（未確認） |
| JPX株価情報 | JPX株価_現在値 | 日付の列（200銘柄まで） | その日の 9:20 |
| karauri.net・Japannext PTS・TradingView・株探ランキング | 空売り_新規・全銘柄・TradingView・PTS昼／夜の8表 | 前の営業日に取ったものと中身が1つ残らず同じか | 決めていない（15分ごと） |

- 日付で見るファイルは、ボタンが狙う日の分が**いつ出る見込みか**（`core/freshness.py` の `PUBLISH`）で決める（2026-12-24〜・KI-37）
  - きょうのうちに出ない分は待たない。きょう出る見込みのいちばん新しい分で比べる（例：夕方に押した日証金の銘柄別残高一覧は、その日の分が翌営業日の12:00に出るので、前の営業日の分があれば新しい。土日は木曜の分でよい）
  - 出る見込みの時刻より前に押したときは、その時刻から取り直す（例：朝7:40 に押した日証金は 12:00 から）。それより前に何度取っても同じため
  - 見込みの時刻は、2026-12-16 の朝に実際に取ったデータ（どの日の分が出ていたか）と、松井証券の説明（証金残は翌営業日に発表・確報は翌営業日12:00ごろ）、取得記録から決めた。未確認の時刻は TODO T-28
- 一覧の8つのボタンと自動抽出で取ったものだけを見る。ほかのモードは今までと同じ
- 古かったファイルだけを `stale_retry_min` 分ごと（既定15・下限10）に取り直し、そろったら PTSまとめ・横結合マスターを作り直す
- やめるとき：その日が終わったら／40回取り直したら／403・429 を受けたら／「取り直しをやめる」を押したら。「停止」で止めた取得は更新待ちに入れない
- ツールを起動している間だけ動く。ほかの取得が動いている間は待つ。状態は `data/stale_state.json`
- **いつもと違う中身**も、同じように取り直す（`core/oddshape.py`・2026-12-25〜）。同じボタンで取った前の3日分と比べて
  - 行：いつもそろっている表（3日の行数の差が1.3倍まで・20行以上）が、半分より少ない。空も含む
  - 列：3日ともあった列が無い（列名の中の日付や番号の違いは見ない）
  - 4回取り直しても同じなら、取得先の形が変わったとみなしてやめ、表に「もう取り直しません」と出す。次の日からは、その形をふつうとする
  - 見ないもの：まだ3日分たまっていない表・休業日・日によって件数が変わるもの（TDnet・JPXニュース・空売りの新規など）の行・銘柄ごとに取るものの行
  - 状態は `data/shape_state.json`（消すと、また3日分たまるまで見ない）
- 日付の無い表は、はじめて取った日には古いかどうか分からない（比べる相手が無いため）

【未確認】本物の取得先で、公表の前と後を正しく見分けるか。

### 9-5f 何日の相場か・一部だけ・全銘柄の数・自動取得の記録（2026-12-26）

- **何日の相場か**：`output/raw/<取った日>/` と T_N_E のフォルダに `相場日一覧.csv` を置く。取得記録では各ファイルの `market_date` と `market_date_from`（どこで分かったか）。決め方は、日付を指定して取ったURL → 中身の日付の列 → シート名・ファイル名 → 取得元のファイル名の順。どれも無ければ「不明」（取った日では埋めない。JAX の CSV は不明になる）
- **一部だけ・失敗**：取れなかった項目が混じれば `partial`（一部だけ）、1つも取れなければ `error`（失敗）。理由は `note`。その日は該当が無いと分かっている0行は完了のまま
- **日報が前の日の分だったとき**（`batch_stop`・`batch_stop_pre`）：失敗に残す。30分以上たっていれば、一括の最後に1回だけ取り直す
- **全銘柄の数**：取得記録の `coverage` に、対象 `target`・取れた `got`・該当なし `none`・失敗 `failed`・未取得 `left`。内国株の対象が3,000未満なら完了にしない
- **自動取得の記録**：時刻で動く自動取得が、実行・見送り・動かず のどれだったかと理由を `data/trigger_log.json` に残し、`/fetch-results` に出す。ツールを閉じていた・スリープ中だった時刻は、次に起動したときに「動かず」と残る（7日前まで）
- 取得を始めたときに `state="running"` の取得記録を書き、終わったら書き直す。途中で閉じると `finished_at` が空のまま残る

### 9-5e 取れなかったファイルの中身と代わりのファイル（`core/errorhelp.py`・2026-12-24）

`capture` が、取得が1つ終わるたびに、表の代わりにエラーだけが入ったもの・失敗したURL・途中で止まった取得を取得記録（manifest の results）に足す。`load` がそれを読んで画面に返す。

- 出す所：一括抽出の画面のログの下（取得が終わると自動で、その取得の分）と「取れなかった項目」（`/fetch-results`）
- 1件ごとに：ファイル名・サイト名・URL・エラー・日時・列と中身の例（前に取れた表から。無ければ抽出先台帳の列名だけ）
- 代わりのファイル（3つまで）：ファイル名・サイト名・URL・列がそろう割合・値が同じ割合・足りない列・注意
- 候補は、同じ種類のデータとして手で決めた組（`core/errorhelp.py` の `FAMILIES`・18組）からだけ選ぶ。組に無いものは「代わりになるファイルは見つかりませんでした」と出す（例：日証金の銘柄別残高一覧）
- 列がそろう割合＝取れなかった表の列のうち、代わりに同じ意味の列がある割合。列名の言い換え（seccode＝証券コード など）は `_SAME`
- 値が同じ割合＝同じ日に両方取れていた保存済みの表を、証券コードで突き合わせて数える。その組が手元に無ければ「まだ比べられません」と出し、推測の数字は出さない
- 見るだけで、代わりを自動で取りに行くことはしない。通信しない

### 9-6 JPXの更新見張り（`core/watch.py`）

監視元（既定）は**JPXサイト更新情報のRSS** `https://www.jpx.co.jp/rss/site-updates.xml`【実物確認：2026-11-17 のRSSで52件すべて解析、ルール当たり30件（`jpx`/`taisyaku`/`jlist`）】。`watch_url` にHTMLの `https://www.jpx.co.jp/site-updates/index.html`（静的HTML・日付/分類/タイトル/リンク入り【実物確認：2026/10/30 のHTMLで50件解析】）を入れても同じ関数で読める。
トップページのお知らせ欄はJavaScriptで後から読み込むため静的HTMLに無く、**使えない**。
**RSSのフィードURL（確認済み）**：`https://www.jpx.co.jp/rss/site-updates.xml`。2026-11-17 に取得・解析を確認し、`WATCH_URL` の既定に採用した（`watch_url` 空のときこれを読む）。XML（RSS/Atom）もHTMLも同じ関数で解析できる。

やること：1回の見張りで監視元を**1リクエストだけ**読み、更新タイトルにルールが当たったものについて、その**モードだけ**取り直す。

**自動抽出まで動かすフィード（`WATCH_FEEDS`）**：`watch_url` が空のとき、見張りは次の3本を間隔1.5秒で順に読む。(1) `site-updates.xml`（サイト更新情報）、(2) `markets_news.xml`（マーケットニュース）、(3) `equities-suspended.xml`（売買停止・株式関連）。ティッカー表示用の `NEWS_FEEDS` はこれに `jpx-news.xml`（お知らせ）を足したもの。

**フィード単位ルール（`FEED_RULES`）**：売買停止フィードは項目タイトルが銘柄名のみ（例「ＫｅｙＨｏｌｄｅｒ（4712）」）で、下の内容ルール表のどの語にも当たらない。そこでURLに `equities-suspended` を含むフィードの各項目は、内容ルールが当たらなければフィード単位で `jpx`（売買停止・銘柄別）として記録・取り直す。jpx は「売買停止情報」ページ（`jpxsources.py`）を含むため整合する。【実物確認：2026-11-18 の売買停止RSSで株式関連の全項目が `jpx` に対応】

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
| 清算 | `jscc` | JSCC清算関連の更新（JSCCのRSS `jpx.co.jp/jscc/feed/` の項目） |

決まりごと：
- ルールは**上から順に見て最初に当たったもの**を使う。`exclude` に挙げた語がタイトルに入っていたらそのルールは当たらず次へ進む
- 同じモードは1回の見張りで**1回だけ**実行する（`jpx` が13件当たっても実行は1回）
- 同じ更新では**二度実行しない**。鍵は `sha256(日付|タイトル|リンク)` の先頭32文字で `watch` テーブルに記録（理念3）
- **実行中・休業日は見送り**、理由を履歴に残す
- 間隔の下限は `WATCH_MIN_INTERVAL`＝10分。設定でこれより短くしても10分より下がらない
- 429/403を受けたらその場で止める（理念1）。外部送信はしない（理念5）

【実物確認：2026/10/30 のサイト更新情報】50件を読み、ルール当たり28件（`jpx` 25・`jlist` 2・通知のみ1）。初回は `jpx`・`jlist` を各1回実行。同じページを2回目に読むと新規0件・実行0件。

---

## 第10章 API一覧（`app.py`、全150本）

| パス | 方法 | 送るもの | 返るもの |
|---|---|---|---|
| `/` | GET | なし | 画面（10機能統合ポータル suite.html） |
| `/manual` | GET | なし | 取扱説明書（docs/manual.html を表示。ヘッダの📖取説ボタンから開く。未生成なら404で生成方法を案内） |
| `/extract` | GET | なし | フル一括抽出UI（モード選択＋項目チェック＋実行。旧メイン index.html。`?embed=1`でポータル埋め込み時に重複ヘッダ/JPXバーを隠す） |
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
| `/api/autoget` | POST | `{"enabled": true/false, "codes": ["7203", ...], "cancel_pending": true}`（どれも省略できる） | 「更新されたら自動で抽出」の入り切りと、使う銘柄を保存する。`cancel_pending` で更新待ちの取り直しを全部やめる。返るのは status と同じ形。コードの形をしていないものは捨てる。`enabled` が true・false でなければ 400 |
| `/api/autoget/status` | GET | なし | 「更新されたら自動で抽出」の今の状態。`{enabled, codes(件数), heavy_codes, watches:[{label, windows, checked_at, ran_at, result}], times:[{time, label, ran_at, result}], retry_enabled, retry_min, pending:[{button, site, sheet, why, tries, last_at, next_at}]}`（pending は更新待ち）。通信しない |
| `/api/status/<job_id>` | GET | なし | 進み具合 |
| `/api/stop/<job_id>` | POST | なし | `{ok: true}` |
| `/api/shutdown` | POST | ヘッダ `X-EDN1-Token`（run/server.json の合言葉）、`{stop_jobs}` | 本体を安全に止める（stop_all.bat から）。合言葉が違えば 403。取得中で stop_jobs が無ければ 409 と `jobs`。受け付けたら 202。以後は新しい取得を始めず（POSTは503）、取得の保存と取得記録の書き出しが済んでから本体が自分で終わる |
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

**フィボナッチ計算器＋対話プレビュー・パネル（`#fiboPanel`）**：ティッカー直下に折り畳みパネルで表示（`templates/suite.html` / `templates/index.html`。既定は閉）。左に Investing.com 日本提供のフィボナッチ計算器 iframe（`https://ssltools.investing.com/fibonacci-calculator/index.php?force_lang=11`、幅545px×高650px、`loading="lazy"`、クレジット表示付き）、右に **対話プレビュー**（範囲・許容幅・最小レンジ・比率を変えて `/api/fibo/preview` を叩き、効いている銘柄を即差し替え）。計算はサーバ側で保存JSONを読むだけ＝**外部通信なし**。
| `/explore-dl` | GET | なし | データ目録（explore_dl.html。ポータルのデータ目録タブに埋め込み） |
| `/stock-dl` | GET | `?code=`（任意。あれば開いた時点で表示） | 銘柄別ステータス（stock_dl.html。ポータルの銘柄ステータスタブに埋め込み） |
| `/api/explore/catalog` | GET | `?budget=`（秒。既定15・1〜60） | 取得済みの全**ファイル名**（`header_groups`＝同じ意味の項目をまとめた一覧、`aliases`＝今のまとめ方も返す）（一括DL原本は同じ配布物の別日・別版を1つにまとめる＋`quantsniper.db`）・**シートタブ名**（bulk_files.sheet＋DB4表）・**ヘッダー項目**（原本の見出し行／DB列とpayloadの項目名）の一覧と、取得日の範囲・状態（原本なし／表なし／読込中）。見出しの読み込みは1回budget秒まで、残りは`pending`件として返し画面が再度呼ぶ。読み取りのみ |
| `/api/explore/extract` | POST | `{files, sheets, headers, period:{mode:all/range/day, from, to, day}, preview, merge_alias(既定true), wide, date_basis(trade/fetch。既定trade)}` | 選んだファイル名・シートタブ名・ヘッダー項目（選択どうしはAND）のデータを抽出。原本は取得日、DBは日付列で期間を絞る。ヘッダーを選ぶとその列＋証券コード・取得日だけ。`merge_alias`＝同じ意味の項目名（まとめ方の組＋全角半角・空白の違い）を同じ項目として拾い、列名を選んだ名前にそろえる。`wide`＝シートごとの表に加え「証券コード×日付」で横に並べた1表（同名の列は「列名｜シート名」。コード列の無いシートは入れない）。`date_basis`＝横並びの日付：`trade`＝取引日（原本は①「日付」の組に当たる列（年月日・基準日等。Excelシリアル値も可）→②見出しより上の表題の日付（西暦・和暦・YYYYMMDD）→③ファイル名の日付→④無ければ取得日で代用。DBは日付列）／`fetch`＝取得日（原本は取得日、DBは`updated_at`の日付＝入れた／最後に更新した日）。原本の各シートには「取得日・取引日・ファイル」列、DBの表には「取得日」列が付き、シートごとに取引日の根拠の件数（`trade_basis`）を返す。`{datasets(シートごとの先頭行), wide, skipped(除外理由), file(outputに保存したxlsx。目次→横並び→各シート), total_rows}`。元データは不変 |
| `/api/explore/aliases` | POST | `{text}`（1行1組「正式名 = 別名, 別名」。空で既定に戻す） | 同じ意味の項目名のまとめ方を `data/explore_aliases.json` に保存（同じ別名を2組に入れたらエラー）。既定は 証券コード（コード・銘柄コード等）／銘柄名（銘柄名称・会社名等）／日付（年月日・基準日等）。一覧の`header_groups`と抽出の`merge_alias`に使う |
| `/api/explore/stock` | GET | `?code=&mode=&from=&to=&day=&scope=latest/period&offset=`（`save=1`でxlsx保存） | 銘柄別ステータス。銘柄マスター・DB4表（株価/信用残高/指標/内訳）・取得先別履歴で同じ日付の値が変わった記録・取得失敗の記録と、一括DL原本のその銘柄の行（5桁コードも一致）。原本は20秒ごとに区切り`next_offset`で続きを返す（画面が自動で続ける）。読み取りのみ |
| `/market-dl` | GET | なし | 市場データ225（market_dl.html。ポータルの市場データタブに埋め込み。別枠） |
| `/api/errors/urls` | GET | `?job=&limit=` | 抽出中に失敗した**実URL**の一覧（新しい順。クリックで開いて調査する用）。`_get`/`fetch_public_url`/ychart/market の失敗時に記録。読み取りのみ |
| `/api/errors/detail` | GET | `?job=&days=`（どちらも省略できる。日数は1〜90・既定14） | 取れなかったファイルの詳しい中身と、代わりのファイル。`{items:[{sheet, file, site, url, reason, at, codes, columns:[{name, example}], alternatives:[{sheet, file, site, url, percent, matched, total, missing, columns, values:{percent, codes, day}\|null}]}], total, days, ready}`。通信しない |
| `/api/errors/clear` | POST | `?job=` | 失敗URL一覧を消す（job指定でそのジョブ分、無指定で全部） |
| `/api/market/status` | GET | なし | nikkei225jp.com 市場データの登録ソースと取り込み状況（market_datasets）。読み取りのみ |
| `/api/market/ingest` | POST | `file`（点検JSON） | アップロードした点検JSONを取り込む（ingest_inspection_bundle）。ローカル完結・ネットに出ない。既存DBには書かない |
| `/api/market/fetch` | POST | `{sources?}` | 確定URLのソースをサイトから直接取得（fetch_live。直列1.5秒・403/429で全停止）。ローカルから実行 |
| `/api/market/records` | GET | `?source=<ソース名>&all=` | そのソースの取り込み済みレコード（既定は最新取得ぶん。payloadはJSONで展開）。未知ソースは400。読み取りのみ |
| `/api/market/export` | GET | `?all=` | 取り込み済み市場データを xlsx で書き出してダウンロード（exporter.export_market。先頭に _sources サマリー＋ソース別シート、payloadは列展開）。既定は最新取得ぶん、`all=`で全取得ぶん。データが無ければ400。読み取りのみ |
| `/api/backtest/run` | POST | JSON（本文） | 条件を過去に当てはめて勝率・平均損益・最大ドローダウンを出す。 |
| `/api/change-alerts/check` | POST | JSON（本文） | いま該当する銘柄を調べる。`send=true` を付けると通知も送る。 |
| `/api/change-alerts/rules` | GET | なし | 使える条件の一覧（設定画面のプルダウン用）。 |
| `/api/db/backup` | POST | JSON（本文） | いますぐ控えを取る。SQLiteのバックアップAPIで整合性を保ち、検査もする。 |
| `/api/db/backups` | GET | なし | 取ってあるバックアップの一覧（新しい順）。 |
| `/api/db/restore` | POST | JSON（本文） | バックアップからDBを戻す。戻す前に「今のDB」も自動で控える。 |
| `/api/feeds/fetch` | GET | なし | 設定に登録したRSSを1本読む。`?url=`（設定済みのものに限る）と `?limit=`。 |
| `/api/feeds/found` | GET | なし | モード「RSSを探す」が見つけたRSSの一覧（最後の結果のファイルから読む）。 |
| `/api/feeds/recommended` | GET | なし | おすすめRSSの一覧。すでに足しているものには added を付けて返す。 |
| `/api/feeds/test` | POST | JSON（本文） | 設定画面の「試す」ボタン用。未保存のURLでも1回だけ読んで中身を見せる。 |
| `/api/fetch-results` | GET | なし | 取れなかった・該当なし・見送りの記録（`?days=` 1〜90日） |
| `/api/fields` | GET | なし | 抽出する項目の選択（モード→表→列）と、前回出力した列の記録 |
| `/api/fields` | POST | JSON（本文） | 抽出する項目の選択を保存する |
| `/api/health/gaps` | GET | なし | 銘柄ごとの抜けの多い順。`?table=prices／margins`。 |
| `/api/health/overview` | GET | なし | 全体の健康状態。`?stale_days=` で「止まっている」の判定日数を変えられる。 |
| `/api/health/refill` | POST | JSON（本文） | 止まっている銘柄を Yahoo日足(ychart) で取り直す。実際の取得はジョブで走る。 |
| `/api/jobs/active` | GET | なし | いま動いているジョブ（無ければ空） |
| `/api/logs` | GET | なし | 保存されたジョブログの一覧（新しい順）。 |
| `/api/logs/<job_id>` | GET | パスの値 | 指定ジョブのログ詳細。 |
| `/api/operations` | GET | なし | その日の取得状況（モードごと・取得先ごと） |
| `/api/operations/history/bulk` | GET | なし | 一括ダウンロードの原本の履歴（`bulk_files`） |
| `/api/operations/history/jobs/<job_id>` | GET | パスの値 | 1つのジョブの記録とログ |
| `/api/operations/history/market/<source>` | GET | パスの値 | 市場データ225の取得先ごとの履歴 |
| `/api/operations/import` | POST | JSON（本文） | 手持ちのファイルを蓄積DBへ取り込む |
| `/api/operations/presets` | GET | なし | 取得プリセットの一覧（カスタム一括の組み合わせも含む）と選べるモード |
| `/api/operations/presets` | POST | JSON（本文） | 取得プリセットを保存する（`{name, mode, tickers?, options}`。同じ名前は409） |
| `/api/operations/presets/<int:preset_id>/run` | POST | JSON（本文） | 保存した取得プリセットを実行する。 |
| `/api/operations/report.xlsx` | GET | なし | その日の取得状況をExcelで持ち出す。中身はDBに残っているものだけ。 |
| `/api/operations/retry-source` | POST | JSON（本文） | 取得先を1つ選んで取り直す |
| `/api/resume` | GET | なし | 途中で止まったジョブの続きの情報 |
| `/api/resume/clear/<mode>` | POST | JSON（本文） | そのモードの「続きから」の記録を消す |
| `/api/scrape/test` | POST | JSON（本文） | 自作コードでテストスクレイプ。URL＋CSSセレクタ＋属性でテーブルやテキストを抜き出す。 |
| `/api/screener/fields` | GET | なし | 条件に使える項目と演算子の一覧。 |
| `/api/screener/run` | POST | JSON（本文） | 条件をすべて満たす銘柄を返す（AND）。 |
| `/api/settings/backup` | GET | なし | 設定（settings.json）をファイルで持ち出す |
| `/api/stop-plan` | POST | なし | 「仲良し君用の自動取得を入れる」。朝5:30の `batch_stop_pre` と夕方17:30の `batch_stop` を `trigger_plan` に入れ、自動トリガーをオンにし、`batch`（一括抽出）の時刻を外す。ほかの予定は残す |
| `/api/tne` | GET | なし | 受け渡しフォルダ T_N_E の場所（`root`）・あるか（`exists`）・保存するか（`enabled`）・抽出ロイド君out の場所（`out`） |
| `/api/tne/setup` | POST | なし | 「セット」。T_N_E と 抽出ロイド君in・抽出ロイド君out/Raw を作る（あるものは触らない）。作れなければ 400 |
| `/api/settings/migrate` | POST | JSON（本文） | 古い設定を今の形に移す |
| `/api/settings/reset` | POST | JSON（本文） | 設定を初期値に戻す |
| `/api/settings/restore` | POST | JSON（本文） | 持ち出した設定を戻す |
| `/api/source-ledger` | GET | なし | 抽出先台帳をJSONで返す。画面の絞り込みはブラウザ側でやる。 |
| `/api/source-ledger.csv` | GET | なし | 台帳をCSVで落とす。Excelで開けるようBOM付きにする。 |
| `/api/technical/elliott` | GET | なし | エリオット波動分析API。証券コードと反転率を受け取りJSON結果を返す。 |
| `/api/technical/ewave` | GET | なし | 詳しいエリオット波動API。ダイアゴナル・フラット・トライアングル・複合波まで見る。 |
| `/api/tradingview` | POST | JSON（本文） | TradingView の取得内容の選択を保存する（設定 tvall_select）。 |
| `/api/version` | GET | なし | いま動いているコードがいつのものか。`pid`・`port`・`closing`（終了処理中か）も返す（stop_all.bat・health_check.bat が本体を確かめるのに使う） |
| `/api/watch/pending` | GET | なし | RSSで見つけたのに取れていない更新の一覧。 |
| `/api/watch/retry` | POST | JSON（本文） | 取れていない更新を取り直す。body: {"key": "<更新のキー>"} |
| `/api/watch/status` | GET | なし | 見張りがいま動いているか、最後に見たのはいつかを返す。 |
| `/api/watchlist` | GET | なし | 登録銘柄と、その最新の数値をまとめて返す。 |
| `/api/watchlist` | POST | JSON（本文） | 銘柄を足す。`codes` でまとめて足せる（カンマ区切りも可）。 |
| `/backtest` | GET | なし | スクリーナーの条件を過去に当てはめて検証する。通信しない。 |
| `/errors` | GET | なし | 旧エラーページ（後方互換）。 |
| `/explore` | GET | なし | データ目録のページ |
| `/fetch-results` | GET | なし | 取れなかった・該当なし・見送りの記録（取得記録 manifest の results）。 |
| `/fibonacci` | GET | なし | フィボナッチのページ |
| `/health` | GET | なし | どのデータが抜けているか・止まっているかを見る。通信しない。 |
| `/index.html` | GET | なし | 画面（`/` と同じ） |
| `/market` | GET | なし | 市場データ225ページ。 |
| `/operations` | GET | なし | 運用のページ（取得状況・取得プリセット・履歴） |
| `/scrape-test` | GET | なし | 自作コードを書く前の下調べ用。URLを叩いてセレクタと表の当たりを見る。 |
| `/screener` | GET | なし | 自前DBに数値条件をかけて銘柄を絞る。通信しない。 |
| `/settings` | GET | なし | 設定のページ |
| `/source-ledger` | GET | なし | 抽出先台帳。どこから何を取っているかを1行1シートで見る。 |
| `/stock` | GET | なし | 銘柄別ステータスのページ |
| `/suite` | GET | なし | 画面（`/` と同じ。統合ポータル） |
| `/suite.html` | GET | なし | 画面（`/` と同じ。統合ポータル） |
| `/tradingview` | GET | なし | TradingView の10ジャンルから、取る項目を選んで抽出する。 |
| `/technical` | GET | なし | 旧テクニカル分析ページ（後方互換）。suite.html 内のタブから使う。 |
| `/watch-log` | GET | なし | RSS見張りの状態と記録。「データの状態」の見方のひとつ。 |
| `/watchlist` | GET | なし | 登録した銘柄の株価・信用残・指標を1画面に並べる。通信しない。 |

データ目録・銘柄別ステータス（`core/explore.py`）：本番DB・原本ともに**読み取りのみ**でネット通信なし。キャッシュ（`output/.explore_cache/`。見出し＝headers.json、本文＝*.pkl）は原本の更新時刻・サイズが変われば自動で読み直し、消しても次回作り直すだけ。目安（300シート×2000行で実測）：一覧の初回6.5秒→2回目以降0.01秒、銘柄ステータスの初回24秒（2回に分けて進捗表示）→2回目以降1秒。

`options` に入れられるもの：`settings.json` の全キー（第12章）＋ `start_date`、`end_date`、`as_of`、`fetched_on`、`batch_include`

`scan_base`/`scan_js`/`scan_seeds`/`scan_max_pages`/`scan_depth`：サイト調査(`sitescan`)の設定。画面では「サイト調査を有効化」直下のパネル（基点URL=福証/札証/名証/任意、JS描画トグル、ページ上限、深さ）から渡す。`scan_base` 未指定で福証。

`batch_include`：一括モード（`batch`/`batch_jpx`/`batch_pts`/`batch_stop`/`batch_stop_pre`/`batch_list` で始まる8つ/`batch_custom`）で**実行する子モードを選ぶ**。`batch_custom` は必須で、渡した順に実行する（画面では選んだ順に番号が付く）。実行したいモードキーのリスト（例 `["jpx","taisyaku"]`）を渡すと、そのバッチの構成のうち選ばれたものだけを元の順序で実行する（`core/runner.run_batch`）。未指定または全選択なら従来どおり全項目。画面では実行ログ付近の「一括で取得する項目を選ぶ」のチェックで指定（全チェック時は送らない）。

---
## 第11章 コマンド（`cli.py`、サブコマンド11つ）

| サブコマンド | 主なオプション |
|---|---|
| `run` | `--mode`（必須）、`--file`、`--tickers`、`--all`、`--market`、`--sector`、`--sector17`、`--scale`、`--domestic`、`--format`、`--start`、`--end`、`--as-of`、`--jpx-latest`（jpxquote：日足を最新1日だけにする）、`--result-json`（最後の1行に結果を JSON で出す） |
| `export` | `--what`（prices/margins/indicators）、`--tickers`、`--start`、`--end`、`--format` |
| `stocks` | `--file`、`--sectors` |
| `import` | ファイル（複数可）、`--policy`（skip/overwrite） |
| `refill` | `--days`（既定3）、`--range`（省略時は抜けている日数から自動）、`--include-missing`、`--dry-run` |
| `minute` | `--tickers`（必須）、`--date`（省略時は今日）、`--result-json` |
| `market` | `--list`、`--ingest` <点検JSON｜フォルダ>、`--fetch` [ソース名,...]、`--export`、`--all` |
| `bysite` | `--rebuild`（追記ではなく今の姿を作り直す）、`--sources`（`--rebuild`時のみ。カンマ区切り） |
| `schedule` | `--at`、`--modes` |
| `backup` | `--list`、`--restore`（控えからDBを戻す。戻す前に今のDBも控える）、`--keep`（残す世代数。既定10） |
| `tne-setup` | `--root`（T_N_E の場所。この回だけ。保存するなら設定 `tne_root`） |

`run`・`refill`・`minute`・`market --fetch` は、画面か別のコマンドが取得中なら、始めずに理由を出して**終了コード3**で終わる（`core/fetchlock.py`。設定 `fetch_lock_enabled`）。0＝完了・一部だけ、1＝失敗は変わらない。

`run --result-json` の1行（`extractor-result/1`・半角文字だけ）：`mode`、`state`（done／partial／error／blocked。始めなかったときは not_started）、`manifest`（output/ からの取得記録の場所。無ければ null）、`started_at`、`finished_at`、`files`（ファイル数）、`market_date`（いちばん新しい相場日。分からなければ null）、`market_dates`（全部）、`missing`（失敗の数。「該当なし」は数えない）、`note`。値は取得記録と同じ。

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
| sleep_min | 2.0 | 待ち時間の下限（秒）。**1.5未満は自動で1.5になる**。Yahoo の3モードでは、ページを開いた銘柄のあとだけ待つ |
| sleep_max | 4.0 | 待ち時間の上限（秒） |
| bulk_every | 50 | 何銘柄ごとに長めの休憩を入れるか（Yahoo の3モードでは、ページを開いた銘柄で数える） |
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
| kabutan_enabled | false | 株探ランキングモードを有効化するか（オフ＝ボタン非表示・実行不可） |
| kabutan_info_enabled | false | 株探 情報系モード（適時開示/決算速報/大株主）を有効化するか（オフ＝ボタン非表示・実行不可） |
| jpxquote_enabled | true | JPX株価情報モードを有効化するか（オフ＝ボタン非表示・実行不可）。PR #77「JPX株価詳細・株価情報を初期表示に」で false から変更 |
| kabutan_chart_enabled | false | 株探チャートAPIモード（未検証・機能枠）を有効化するか（オフ＝ボタン非表示・実行不可） |
| chart_codes |  | 株探チャートAPIで取得する証券コード（カンマ区切り。例 7203,6758） |
| alphav_enabled | false | Alpha Vantage APIモードを有効化するか（オフ＝ボタン非表示・実行不可） |
| alphavantage_api_key |  | Alpha Vantage APIキー（公式サイトで無料取得可。ログ・プリセットには残さない） |
| alphav_requests |  | Alpha Vantage リクエスト（1行1件 `ラベル=function=XXX&param=value...`。#はコメント） |
| massive_enabled | false | Massive APIモードを有効化するか（オフ＝ボタン非表示・実行不可） |
| massive_api_key |  | Massive APIキー（ログ・プリセットには残さない） |
| massive_requests |  | Massive リクエスト（1行1件 `ラベル=path=/vN/...?a=1`。#はコメント） |
| massive_auth_mode | header | Massive 認証モード（header＝Bearer推奨／query＝?apiKey= レガシー互換） |
| massive_pages_max | 1 | Massive ページ送り上限（既定1＝next_urlを追わない） |
| tvscan_enabled | false | TradingViewスクリーナーモードを有効化するか（オフ＝ボタン非表示・実行不可） |
| tvscan_market | japan | tvscan 対象市場（scanner.tradingview.com の市場スラッグ。例 japan/america） |
| tvscan_columns |  | tvscan 取得列（カンマ区切り。空＝既定列。TradingViewのスクリーナー列名） |
| tvscan_limit | 0 | tvscan 取得上限件数（0＝全件／上限1万） |
| tvfx_enabled | false | TradingView 為替モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| tvfx_pairs | USDJPY,EURJPY,GBPJPY,AUDJPY,EURUSD | TradingView 為替の通貨ペア（カンマ区切り。USDJPY・USD/JPY・ドル円 のどれでも） |
| tvall_enabled | false | TradingView 全ジャンルを一括抽出の画面のボタンにも出すか（`/tradingview` はオフでも使える） |
| tvall_select | {} | tvall で取る内容（`/tradingview` で選ぶ。空＝おすすめ1） |
| edinet_enabled | false | EDINET モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| edinet_api_key |  | EDINET の APIキー（EDINET の API 利用登録で無料。ログ・取得記録には残さない） |
| edinet_days | 3 | EDINET 何日ぶんの書類一覧を取るか（今日を含む） |
| estat_enabled | false | e-Stat モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| estat_app_id |  | e-Stat のアプリケーションID（e-Stat の API 利用登録で無料。ログ・取得記録には残さない） |
| estat_queries | 消費者物価指数_全国=statsDataId=0004052037&cdArea=00000 | e-Stat 取る統計（1行1件 `名前=statsDataId=統計表ID&絞り込み…`） |
| estat_max_pages | 5 | e-Stat 1つの統計で取る最大ページ数（1ページ10万件） |
| hyperliquid_enabled | false | Hyperliquid モードを有効化するか（オフ＝ボタン非表示・実行不可） |
| hyperliquid_watch | xyz:JP225,km:JPN225,xyz:KIOXIA,xyz:SOFTBANK,xyz:ADVANTEST,xyz:IBIDEN,xyz:EWJ,xyz:JPY | Hyperliquid 見る銘柄（カンマ区切り） |
| hyperliquid_interval | 1h | Hyperliquid 足の間隔 |
| hyperliquid_days | 7 | Hyperliquid 足を何日ぶん取るか |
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
| autoget_enabled | false | 「ストップ高ストップ安予想 一覧」の取得先を順に見て、更新されていたらそこだけ取る。本体を起動している間だけ動く |
| autoget_interval_min | 15 | 更新を見に行く間隔（分）。10分より短くはならない |
| autoget_codes | [] | 自動抽出で JPX株価情報・JPX銘柄詳細 を取る銘柄。空ならこの2つは自動では取らない。200件を超えると、JPX株価情報は 15:50 の1回だけ、JPX銘柄詳細は自動では取らない |
| stale_retry_enabled | true | 一覧のボタンと自動抽出で取ったものがまだ前の日の中身だったとき、出るまでそのファイルだけを取り直す |
| stale_retry_min | 15 | 取り直す間隔（分）。10分より短くはならない |
| ewscan_enabled | true | 「エリオット波動スキャン」モードを使う（オンで画面に出て、実行できる） |
| kabutaiw_enabled | true | 「株券等貸借 週間（日証協）」モードを使う（オンで画面に出て、実行できる） |
| kabutaiw_weeks | 1 | 株券等貸借：さかのぼる週数（さかのぼる週数（1〜52）） |
| kabutaiw_timeseries | true | 株券等貸借：時系列（2011年から）も取る（週次集計の時系列（1ファイル・約830週）も取る） |
| kabutaiw_archives | 0 | 株券等貸借：半期アーカイブの本数（1本15〜40MB）（半期アーカイブzipを何本さかのぼるか（1本約40MB）） |
| feedfind_enabled | false | 「RSSを探す」モードを使う（オンで画面に出て、実行できる） |
| feedfind_pages | [] | RSSを探すときに見るページ（空＝既定のリンク集） |
| reuse_raw | true | 原本を再利用して通信しない（2回目が速い） |
| reuse_raw_days | 0 | 原本を使う日数（0＝当日のみ）（何日前の原本まで使うか（0＝当日のみ）） |
| chunk_rows | 300000 | この行数で一旦保存して続ける（0で無効） |
| resume_enabled | true | 途中で止まったら続きから取る（途中で止まったら、次回は済みの銘柄を飛ばして続きから） |
| output_prefix |  | 出力ファイル名の接頭辞（出力ファイル名の接頭辞（空＝既定の「抽出roid君1号」）） |
| fields | {} | 抽出する項目の選択（抽出する項目の選択 {"モード": {"表名": ["列", ...]}}。空＝全項目） |
| formats | {} | 原本の形式での絞り込み {モード: [形式, …]}。空＝全部 |
| weekly_enabled | false | 週次トリガー（曜日を決めて週1回）を使う |
| weekly_rules | [] | 週次トリガーの予定（[["木","09:00","kabutaiw"], …]） |
| weekly_holiday | shift | 週次トリガーが休業日に当たったら（休業日のとき shift=次の営業日/skip=見送る/run=実行） |
| trigger_catchup_min | 10 | 時刻トリガーに遅れたとき、何分以内なら追いかけて実行するか |
| trigger_plan | [] | 時刻トリガーの予定（画面で編集） |
| jpts_wait_until | 06:15 | Japannext詳細で前営業日のFSA四本値が出るまで待つ最終時刻 |
| jpts_wait_every_min | 5 | Japannext 前営業日分を取り直す間隔（分）（待つ間に取り直す間隔（分）。2分より短くはならない） |
| run_ticket_enabled | true | 統合運転の札（T_N_E/連携/運転の札.json）が有効な間、予約の取得を見送る（core/runticket.py） |
| fetch_lock_enabled | true | 取得は1度に1つ。画面とコマンドが別のプロセスでも守る（core/fetchlock.py） |
| manifest_enabled | true | 取得記録（output/manifest/）を出す |
| manifest_hash_enabled | true | 取得記録の全ファイルに sha256 を付ける（オフなら原本だけ） |
| tne_enabled | true | T_N_E のフォルダがあるとき、原本を T_N_E/抽出ロイド君out/Raw/<日付>原本 に、表を <日付>加工 に写す（output/ は残す） |
| tne_root |  | T_N_E の場所。空ならデスクトップの T_N_E |
| jpxref_enabled | false | 「参照資料 JSCC 定量開示」モードを使う（オンで画面に出て、実行できる） |
| kabutan_warn_modes | [] | 株価注意報で取る種類（空＝株探のメニューにある全部） |
| kabutan_warn_pages | 1 | 株価注意報の1種類あたりのページ数 |
| karauri_enabled | false | 「空売り機関(karauri.net)」モードを使う（オンで画面に出て、実行できる） |
| jasdec_fol_enabled | false | 「外国人保有制限銘柄(JASDEC)」モードを使う（オンで画面に出て、実行できる） |
| jpxquote_range | all | JPX株価情報の日足の範囲（all＝取れる日付すべて／range＝下の期間） |
| jpxquote_tv_first | true | 一括「ストップ予想 大引け後」で、当日の4本値を TradingView で先に取り、無い銘柄だけ JPX で取る（オフ＝毎日全銘柄を JPX で取る） |
| jpxquote_from |  | JPX株価情報の期間の始め（YYYY-MM-DD） |
| jpxquote_to |  | JPX株価情報の期間の終わり（YYYY-MM-DD） |
| tdnet_enabled | false | 「TDnet適時開示」モードを使う（オンで画面に出て、実行できる） |
| jpx_rules_enabled | false | 「JPX規則改正」モードを使う（オンで画面に出て、実行できる） |
| jpx_regs_enabled | false | 「JPX制度要綱」モードを使う（オンで画面に出て、実行できる） |
| jscc_enabled | false | 「JSCC統計」モードを使う（オンで画面に出て、実行できる） |
| jpxdetail_enabled | true | 「JPX銘柄詳細」モードを使う（オンで画面に出て、実行できる） |
| jquants_enabled | false | 「J-Quants 日足」モードを使う（オンで画面に出て、実行できる） |
| jquants_refresh_token |  | J-Quants のリフレッシュトークン（秘密。画面には出さない） |
| jquants_mailaddress |  | J-Quants のメールアドレス（秘密） |
| jquants_password |  | J-Quants のパスワード（秘密） |
| dow_enabled | false | ダウ平均の取得を使う |
| dow_cookie |  | S&P Global のCookie（ライブ取得用。秘密） |
| dow_index | dow | ダウ平均モードの指数（dow / dow_tr / dow_ntr / sp500） |
| ychart_enabled | false | 「Yahoo日足(軽量)」モードを使う（オンで画面に出て、実行できる） |
| ychart_range | 1y | Yahoo日足(軽量)の期間（1mo/3mo/6mo/1y/2y/max） |
| fibo_sources |  | フィボナッチの取り込み元（`ラベル=パス` を改行区切り） |
| fibo_json_path |  | フィボナッチの取り込み元（1つだけのとき） |
| fibo_tolerance | 0.5 | 水準に乗ったとみなす幅（%） |
| fibo_timeframe | intraday | スイングの範囲（intraday／month／year） |
| fibo_min_range | 0.5 | 値幅がこれ未満（%）の銘柄はノイズとして除く |
| fibo_ratios |  | 水準の比率（空＝23.6/38.2/50/61.8/78.6） |
| gspread_key |  | Google送信の鍵（秘密） |
| gsheet_name |  | Google送信先のシート名 |
| jpxdata_catalog_path |  | 日付指定DLの目録ファイル（空＝core/data/jpx_catalog.csv） |
| jlist_monthly_enabled | false | 上場銘柄一覧を毎月1回自動で取る |
| jlist_monthly_day | 1 | 上場銘柄一覧を自動で取る日（毎月） |
| price_limit_auto_news | false | JPXのお知らせから制限値幅の拡大を自動で読む |
| price_limit_eligibility_path |  | 制限値幅の拡大要件のファイル（手で置く場合） |
| price_limit_notices_path |  | 制限値幅のお知らせのファイル（手で置く場合） |
| ui_layout | top | 画面の配置（top／left／right／focus／compact／dashboard） |
| ui_theme | dark | 色の系統（dark／light） |
| ui_palette | gold | 色の組み合わせ |
| ui_font | system | 文字の種類 |
| ui_font_size | 14 | 文字の大きさ（px） |
| ui_width | 100 | 画面の幅（%） |
| ui_bg | #0b0d14 | 背景の色 |
| ui_ink | #e4ebf7 | 文字の色 |
| ui_accent | #e8c26a | 強調の色 |
| ui_sticky | true | ヘッダーを固定する（既定でヘッダーを画面上部に固定する（従来の挙動）） |
| ui_sound | true | 操作音を鳴らす（操作音（押した・終わった・失敗した の短い音）） |
| manual_width | 860 | 取説の本文幅（px） |
| manual_font_size | 15 | 取説の文字サイズ（px）（取説の文字の大きさ（px）） |
| manual_line_height | 1.9 | 取説の行間（取説の行の間隔） |
| manual_toc | true | 取説に目次を出す（取説の左に目次を出す） |
| guide_mode | closed | 各ページの「使い方」の出し方（各ページの使い方 open=開いた状態 closed=折りたたみ off=出さない） |
| ui_button_padding | 8 | ボタンの余白（px） |
| ui_spacing | 16 | 部品の間隔（px） |
| ui_table_spacing | 8 | 表の行の間隔（px） |
| ui_tab_order | [] | タブの並び順 |
| ui_hidden_tabs | [] | 隠すタブ |
| ui_start | suite | 「/」を開いたときのページ（「/」を開いたときに出すページ） |
| ui_start_migrated | false | 旧既定(extract)を一度だけ統合ポータルへ寄せた印 |
| ui_migrated | false | 古い外観設定を今の形に移した印（内部用） |
| ui_art | auto | 見出しの背景の模様（auto／off ほか） |
| ticker_enabled | true | ニュースの流れる帯を出す |
| ticker_size | 12 | JPX新着の文字サイズ（px）（文字サイズ(px)） |
| ticker_speed | 60 | JPX新着の流れる速さ（秒）（端から端まで流れきる秒数。大きいほどゆっくり） |
| change_alert_rules | [] | 変化アラートの条件 |
| change_alert_after_job | false | 取得が終わるたびに変化アラートを調べる |
| custom_feeds | [] | 自分で足したRSS |
| auto_download | true | 完了時に自動ダウンロード |
| desktop_notify | false | 完了時にデスクトップ通知 |
| gsave | false | 抽出結果をGoogleに送る |
| gmode | append | Googleへの書き込み方式（append＝足す／replace＝置き換え） |
| max_upload_mb | 512 | 取り込みで受け付けるファイルの上限（MB） |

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

## 第14章 作成途中（まだできていないこと）

| # | 内容 | 状態 |
|---|---|---|
| 1 | 年間の市場休業日 | 2026-09-21〜23 の3日しか入っていない。JPXのカレンダーを見て `holidays` に足す必要がある |
| 2 | 新しい設定5つ（freshness_skip など）の画面 | 画面に入力欄がない。`settings.json` で変える |
| 3 | JPX上場銘柄一覧（月1更新）の自動取り込み | 無い。今は手で `data_j.xls` を取り込む |
| 3b | ToSTNeT超大口約定情報 | **対応済**。実HTMLでURLを確認し `jpxsources.py` に追加（9-3）。ただし取得したExcelの中身の列は【未確認】 |
| 3c | 制限値幅の「2営業日連続で該当」判定 | 該当銘柄CSVの取得までは実装（9-3）。連続判定とストップ値段への反映は未実装 |
| 4 | 分析機能（業種平均との比較など） | 無い。`analysis.py` を作る案のみ |
| 5 | daily の出力を「基本・指標」「株価」などのシートに分ける | 無い（1シート） |
| 6 | exe化（PyInstaller） | 作らない方針。他人に配る必要が出たら検討 |
| 7 | 旧型フォルダのデータ取り込み | 修正版を作ったが、作者の環境で再実行していない。旧型にDBが無い可能性が高い |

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
| 11 | `setup.bat`・`start_all.bat`・`stop_all.bat`・`health_check.bat` と `setup/launch.ps1 -SetupOnly` を Windows の実機で動かした結果 【中身の `tools/launcher.py` は Linux で本体を本当に起動して確かめた（`tests/test_launcher_e2e.py`）。BAT・PowerShell・新しいウィンドウでの起動・.venv の中継役・msvcrt のロックは未確認】 | setup.bat → start_all.bat → health_check.bat → stop_all.bat の順に実行し、各窓の「結果: OK / 注意 / NG」と logs/launcher.log を見る |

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
| ツリー | 第4章のツリー ⇔ 配布物（Gitで追跡しているファイル。Gitが無いときはフォルダを歩き、使っているうちにできるもの〔第4-2章・`.gitignore`〕を除く）、Pythonファイルの数 |
| API | 第10章の表 ⇔ `app.py` のルート（パスとGET/POST）、見出しの本数 |
| 設定 | 第12章の表 ⇔ `DEFAULT_SETTINGS`（キーと初期値）、画面に無い設定5つ |
| モード | 第5章の表 ⇔ `MODES`（名前・engine・銘柄入力・期間入力） |
| CLI | 第11章の表 ⇔ `cli.py <サブコマンド> --help` の実際のオプション、見出しのサブコマンド数 |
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
