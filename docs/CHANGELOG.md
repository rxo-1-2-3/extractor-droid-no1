# 変更履歴（CHANGELOG）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

Git の履歴（main・217コミット、2026-11-16 〜 2026-12-13）から作った。PR 番号のあるものはその題名、無いものはコミットの題名。**この資料より前の変更は、Git の履歴が唯一の記録**。


## 未リリース

- 2026-12-16 崩れた列名を直した（KI-19・KI-20）。どれも元のシートの名前と列は変えず、整形版（_整形）を足すか作り直した（仲良し君が読むもの）。
  - 見出しの組み直しを `core/headers.py` に足した：英訳の行・題・日付・単位の行を除き、2〜4段の見出しをつなぐ。名前の無い列は中身から推す（コード・銘柄名・日付・番号・値の右の％・株数/金額・左端の区分、JAX・ODXの信用残の銘柄欄の記号はファイルの注記の意味で名前を付ける）。表の下の注記を落とし、1銘柄2行（株数・金額）を1行にする。前の作り方より列名が良いときだけ使う
  - 整形版の列名から英訳を落とす（「日付_Date」→「日付」、「公表日/Publication Date」→「公表日」）。日本語どうしの折り返しはつなぐ（「当日_建玉残高」→「当日建玉残高」）。**整形版の列名が変わったシートがある**
  - オプション理論価格：見出しの無いCSVに、JPXが配っている見出しの行で名前を付けた版（オプション理論価格_整形）
  - 月間_株式相場表詳細版：表の上の注記が29列すべての列名になっていた。PDFの見出しの行から名前を付けた版（_整形）
  - 日報_概算精算表：債券のページの列が C1… の仮の名前だった。単位の行で列に分けた版（_整形）
  - 日証協の貸借の時系列（4表）：列1〜列20 だった。4段の見出しをつないだ版（_整形）
  - 配布Excelの見出しが3段以上・空行をはさむもの（日証協の外国株式信用取引など）は、原本から組み直した版を足す。「年月」がExcelの日付の通し番号（46023）なら 2026-01 にする
  - PDFを文字の位置から読み直した表：1ページに上下2つの表があるとき、下の表の値に上の表の列名が付いていた（月報03 の 3-6・3-7、月報14。2026-12-15 の #145 で入った誤り）。見出しの行で分けて、同じ年月の行は横につなぐ
  - 同じく：12月のあとの年の無い月が前の年のままだった（名証の月報債券）。項目（売買高・売買代金）がまとまりの途中から付いていた（名証の月報参考統計）。右端にくり返した年月の列を落とす。折り返した業種名（証券、商品先物取引業・その他金融業）をまとめの見出しと取り違えない
  - 罫線から読んだPDFの元の表（読み直した版があるもの）からは、列名が細切れの整形版を作らない。指数のファクトシートの文章を表と取り違えたものは表にしない
  - `tools/audit_sources.py`：読み直した版がある元の表は「整形版で解決」に分ける。ブラウザで描くページだけを取ったときの小さな JPXマスター が、本物の JPXマスター を台帳の上で上書きしていたのを直した
  - 資料：`docs/抽出先台帳_追加確認_2026-12-16.csv/.md` を入れ、取得一覧を作り直した。KNOWN_ISSUES KI-19〜21、TODO T-19
- 2026-12-15 PDFの表の列名を直した（KI-18）：JPX月報・名証月報のPDFを文字の位置から読み直した版（`月報XX_<表番号>`・`月報16_…_一覧`・`月報17_…_一覧`・`名証_月報…_p<ページ>`）を足した。指数の資料PDFは構成銘柄の一覧と数字の表だけ表にし、文書のPDF（算出要領・ロゴの手引きなど）は表にしない（原本は残す）。構成銘柄の一覧の2段組みを1段にした版・旧/新の列名を直した版。元のシートの名前と列は変えていない（仲良し君が読むもの）。`core/pdflayout.py`・`tests/test_pdflayout.py` を足した
- 2026-12-15 取得一覧の「分かっていないこと」を片付けた：JPXマスターの列名の衝突で値が消えるのを直した（KI-16）。JPXクオート詳細を公式JSONから取るようにした（KI-03）。Japannext 信用残高_合計（週1回）のさかのぼりを21日にした。株探 情報系で読めなかったページを残す。JPXの関連指数（期間投資収益率・週次/月次レポート）を配布CSVで取る（ブラウザ描画の関連指数_レポートは外した）。1行の日の表とメニューの並びの扱い。JPXお知らせの索引を1件1行にした版（検索索引_一覧）。関連指数の値の最新月CSV（指数_関連指数の値_最新月）。JSCCの統計Excelをほどいた版・表紙の文書は表にしない。名証 月報の表7を文字の行から読んだ版（名証_月報株式投信_売買高売買代金・名証_月報参考統計_発行済株式数増減）。整形版（_整形）を名前の無い列・カンマ付きの数・全行が空の列・年の見出し・複数シートを積んだ表にも足す（上限60枚→400枚）。台帳の「気になる点」を 直すもの／整形版で解決／取得先のデータの形／異常ではない に分けた。`tools/audit_sources.py --group extra` を足した。`tools/factcheck.py` のハイフンの件（KI-01）。元のシートの名前と列は変えていない（仲良し君が読むもの）
- 2026-12-15 資料だけ：利用者のパソコンで作り直した抽出先台帳（`docs/抽出先台帳_2026-12-15.csv`／`.md`・622シート）を入れ、取得一覧をこれで作り直した。台帳に無い項目は理由を書いた（KI-15 解決）。JPXマスター の列名がぶつかって値が消えることを KI-16 に記録。プログラムは変えていない
- 2026-12-15 JPX クオート一括（jquote）の項目選択が効かなかったのを直した（表の名前を出力のシート名「JPXクオート」にそろえた。前の名前で保存した選択も効く）。出力の名前と列は変えていない（PR #142）
- 2026-12-15 資料：取得一覧に、台帳に無いシート43個を「台帳に無い」として足した（KI-15）
- 2026-12-14 資料だけ：遠隔トリガーとフロント「抽出ルーム」（v2）の取り決めが合わないことを KNOWN_ISSUES KI-14・TEST_REPORT・SECURITY に記録
- 2026-12-14 資料だけ：docs/取得一覧.md を追加（モードごとのファイル名・シート名・列・日付の見分け方）。起動と終了の一覧、自動で動くもの、FILE_REFERENCE の主な処理を足した。プログラムは変えていない


## 1.0.0（`core/version.py` の版。いつ 1.0.0 にしたかは記録が無く未確認）


### 2026-12-13（2コミット）

- T_N_E の決まりで保存する：原本を Raw/<日付>原本、表を Raw/<日付>加工 に置く・セットでフォルダを作る・場所を設定で変えられる (#137)
- JPX新規上場銘柄一覧の1社2行を1社1行にそろえた版（IPO_1社1行）を足す (#136)

### 2026-12-12（16コミット）

- 一括起動・終了・点検のBATを追加（setup / start_all / stop_all / health_check） (#135)
- 仕様書（SPEC_PROMPT.md）を今のコードに合わせる。ファクトチェック 不一致22→0 (#133)
- ファクトチェックで見つけた誤りを直す (#132)
- カスタム一括：チェックした順番の番号を各項目の横に出す (#131)
- まとめ4種・一括5種の見直しとカスタム一括 (#130)
- xlsが読めない・進み具合のずれ・停止・個別の失敗を直す（2026-12-12の実行ログから） (#129)
- 株探の表で銘柄名(th)が抜けて列がずれていたのを直す (#128)
- 空売り残高の総量・空売り集計・株探の株価注意報・取れなかった項目の画面 (#127)
- 空売り残高の銘柄別まとめと裁定取引（日次）を足す (#126)
- JAXのサイトの裏のAPIを使えるようにする（銘柄一覧デイ・ナイト／相場表一覧） (#125)
- JAXのクロール結果を突き合わせ、配布Excelのさかのぼりを1.5秒あけに直す (#124)
- site_crawl: 止まって見える問題を直す（進み具合・Ctrl+Cで保存・待ち時間） (#123)
- サイト巡回の道具 tools/site_crawl.py を足す (#122)
- JPX・札証のクロール結果から取得先を足す（空売り残高ほか） (#121)
- 見張り: JSCCのRSSを jpx.co.jp/jscc/feed/ に移す (#120)
- 日証金: 制限措置等一覧を7列で読む・お知らせ一覧を足す (#119)

### 2026-12-11（6コミット）

- クロール結果と突き合わせて取得先を4件足す (#118)
- 列名を整えた版を全モードに足す（見出しの問題 143→93枚） (#117)
- 台帳の「取れなかった32件」と「見出しに問題143件」を直す (#116)
- 抽出先台帳を画面でも見られるようにする（/source-ledger） (#115)
- 見出しの状態を数え、覚え書き行を見出しに採っている17枚を見つけた (#114)
- 台帳の7列がほとんど空だったのを直す (#113)

### 2026-12-10（13コミット）

- 全抽出先を1度ぜんぶ取って中身を確かめる棚卸しを足す (#112)
- 長いPDFの解析進捗を出す＋ODX日報の四本値を毎回捨てていたのを直す (#111)
- ewave を Pine版と初めて突き合わせた。一致していない (#110)
- zipで更新する道を足す。あわせて「zip直取りは不可」の記述を訂正 (#109)
- まるごと導入の単体スクリプトを足す（ダウンロード→デスクトップ配置） (#108)
- Git更新.bat を足す（最新版にする） (#107)
- 値幅拡大が通常に戻る日を判定する（告示の実例で検算） (#106)
- JAXの夜間四本値を取れるようにする（株式相場表のPDF） (#105)
- CSVの見出し判定でJAXの列名が1行目のデータになっていたのを直す (#104)
- ストップ値段を呼値の単位に合わせる（告示との数円のずれを解消） (#103)
- 相場情報（全銘柄の四本値）を足す。日次CSVより早く夜間が取れる (#102)
- Japannextのセッション別に17通り取りこぼしていたのを埋める (#101)
- Gitをダブルクリックで済むようにする（Git導入.bat / Git保存.bat） (#100)

### 2026-12-09（20コミット）

- ファクトチェックで見つけた自分の誤りを直す（半期アーカイブは動いていなかった） (#99)
- 日証協の15系列を全部確認し、READMEの誤りを直して2本足す (#98)
- 株券等貸借：過去データに届いていなかったのを直す (#97)
- CDATAのタイトルが読めずRSSが0件になるのを直し、ODXのお知らせを足す (#96)
- ODXの銘柄・信用まわり4本を取りこぼしていたのを直す (#95)
- Japannextの信用情報で、貸借と解除を取りこぼしていたのを直す (#94)
- 夜間PTSのシート名から昼夜の別が落ちるのを直す (#93)
- 原本の形式（PDF・xlsx・xls・CSV・JSON・HTML）で選んで取得できるようにする (#92)
- 設定の見本を足し、効いていない認証の手順をREADMEから消す (#91)
- ファクトチェックで見つかった3件を直す (#90)
- 画面に出ていなかった機能を出し、値幅拡大の判定を実装する (#89)
- ストップ予想の取得を予想ツールにつながる形に直す（時刻ごとのモード・取得記録・夜間PTSの待ち） (#87)
- 棚卸し：記載漏れを埋め、画面に出ていない機能を直す (#88)
- 週次トリガー（曜日を決めて週1回）を足す (#86)
- エリオット波動：Pine版の分析手法を移植して詳しい判定を足す (#85)
- feat: 株券等貸借 週間（日証協）の取得モードを追加 (#84)
- feat: 探索を実行して見つかった7本のRSSをおすすめに追加／日付の読み取りを修正 (#83)
- feat: JPX-LEI 全件ファイルの変換ツール（2本渡すと差分） (#82)
- feat: RSSを自分で探すモードを追加（組織一覧を総当たりで調査） (#81)
- feat: RSSに「おすすめ」を追加（公的機関の公式RSSを1クリックで足せる） (#80)

### 2026-12-08（19コミット）

- fix: 表記ゆれで結果だけ静かに間違う箇所を直す（監査の指摘を検証して対応） (#79)
- feat: 原本の再利用・分割保存・続きから・抽出項目の選択 (#78)
- feat: 一括抽出の合計経過時間を出す。JPX株価詳細・株価情報を初期表示に (#77)
- ほか PR 番号の無いコミット 16 件

### 2026-12-07（18コミット）

- feat: 新規5モジュールのUI設定トグルを追加 (#66)
- feat: add 5 scraping modules (tdnet, jpx_rules, jpx_regs, jscc, jpxdetail) (#65)
- ほか PR 番号の無いコミット 16 件

### 2026-12-05（9コミット）

- feat: RSSで見つけたのに取れていない更新を一覧に出す
- feat: RSS見張りの状態と記録を見られる画面を追加
- feat: 何もしなかった設定7件を実装し、設定画面では折りたたみに入れる
- fix: 設定にあるのに何も起きない項目のうち3件を実際に効くようにする
- fix: 隠れて操作できなくなっていた機能を戻し、重複マークアップを撤去
- feat: ナビをやることで5つに束ね、確認場所を1つにまとめ、入口に次の一手を出す
- feat: 取説をサイト内ページにし、全24ページに使い方説明を付ける
- fix: 失敗していたテスト20件を実装で解消し、見つかった不具合を直す
- fix: 外観設定を全ページに適用し、レイアウト6種とRSS追加を実際に動くようにする

### 2026-12-04（18コミット）

- docs: 新しい6機能を取説に追記
- feat: バックテストを追加（6機能すべて完了）
- feat: 値の変化で知らせる通知を追加
- feat: データの健康診断ページを追加
- feat: ウォッチリストを追加
- feat: DBのバックアップと復元を配線（理念3）
- feat: テクニカル指標と銘柄スクリーナーを追加
- docs: 取説を現在の作りに合わせて更新
- feat: 設定項目の日本語化、ティッカー調整、背景選択、RSSの追加と表示場所
- refactor: タブをページ移動方式にし、入れ子と見た目の崩れを根本解消
- fix: アート描画・見出し重複・ヘッダーを修正し、iframeを全廃
- feat: ページ別ジェネレイティブアート追加・ヘッダー統一・入れ子枠を解消
- ほか 6 コミット（`git log --since=2026-12-04 --until=2026-12-04`）

### 2026-12-03（2コミット）

- feat(jasdec): 外国人保有制限銘柄(JASDEC)モードを追加（既定オフ）
- Merge pull request #61 from rxo-1-2-3/claude/friendly-knuth-l1ikpy

### 2026-12-02（2コミット）

- feat(karauri): 空売り機関(karauri.net)モードを追加（既定オフ）
- Add PageDataExtractor PRO script

### 2026-11-29（21コミット）

- feat(ui): 取説ボタン(/manual)追加＋埋め込み時の窓枠(重複ヘッダ)を解消 (#60)
- feat(unified): tvscanを統合マスターへ連結（tv_screener専用テーブル） (#59)
- feat(tvscan): TradingViewスクリーナー モードを追加 (#58)
- feat(api): Alpha Vantage(alphav)・Massive(massive) モードを実装 (#56)
- feat(unified): 統合マスター（master_unified）を追加 (#55)
- UI: ポータル埋め込み画面の「窓枠」を外しフラット表示 (#54)
- Docs/fibo overseas (#48)
- UI: 設定トグルを7グループに視覚的に再編成 (#45)
- feat: JPX株価検索モード（公式全銘柄一覧）＋株探チャートAPI機能枠 (#44)
- fix(kabutan): PTS表の前日比2セル/2段ヘッダーの1列ズレを固定スキーマで修正 (#43)
- feat(kabutan): 情報系モード追加（適時開示・決算速報・日本の大株主） (#42)
- feat(kabutan): 株探ランキングを/warning/公開12種へ拡張＋動的ヘッダーパーサ (#41)
- feat(kabutan): 株探PTSナイト騰落率ランキング取得モードを追加 (#40)
- ほか PR 番号の無いコミット 8 件

### 2026-11-27（3コミット）

- docs: reconcile PR #39 with current main documentation
- Merge pull request #39 from rxo-1-2-3/docs/detailed-manual
- docs: resolve PR #39 conflicts preserving current manual and API sections

### 2026-11-24（9コミット）

- docs(readme,manual): 新機能(alphav/massive/operations/fibo改修)を取説に反映 (#36)
- chore(gitignore): .pytest_cache/ を無視対象に追加 (#35)
- docs(spec): 仕様書を現状コードに完全同期＋factcheck不一致9件を0件に (#34)
- feat(massive): Massive REST API統合モード追加＋Alpha Vantage MCP接続案内 (#33)
- feat(alphav): Alpha Vantage API 統合モードを追加 (#32)
- ほか PR 番号の無いコミット 4 件

### 2026-11-21（14コミット）

- Merge pull request #29 from rxo-1-2-3/codex/operations-provenance-presets-report
- Merge pull request #28 from rxo-1-2-3/codex/acquisition-operations
- Merge pull request #26 from rxo-1-2-3/codex/offline-regression-and-docs
- Merge pull request #25 from rxo-1-2-3/codex/complete-saved-market-imports
- Merge pull request #24 from rxo-1-2-3/codex/jpx-price-limit-news
- Merge pull request #23 from rxo-1-2-3/codex/complete-extractor-operations
- Merge pull request #31 from rxo-1-2-3/codex/verify-live-feed-once
- Run isolated read-only checks against two market data endpoints
- Merge pull request #30 from rxo-1-2-3/codex/capture-integrity-and-legacy-import
- Display interrupted legacy captures as incomplete
- Preserve data provenance, recover interrupted captures, and protect legacy imports
- Add acquisition provenance, saved presets, and daily Excel reports
- ほか 2 コミット（`git log --since=2026-11-21 --until=2026-11-21`）

### 2026-11-20（6コミット）

- Align the price limit reference section with the implementation
- Add offline regressions and synchronize operational documentation
- Import saved Dow, US market and Fibonacci data directly
- Collect date-verified JPX price limit notices from RSS
- Complete scheduler, quote output, limit checks and remote authentication
- Restore extraction controls and scope JPX RSS jobs

### 2026-11-19（16コミット）

- docs: 説明書を全機能・全モード網羅の詳細版に拡張（目次つき） (#21)
- feat(index): dow/fiboをUIから実用化（保存JSONパス・Cookie・指数の入力欄） (#20)
- docs: 取得モード9件・coreモジュール7件の記載漏れを補完しfactcheck整合 (#19)
- docs(manual): HTML版取説を追加しREADMEから自動生成（tools/build_manual.py） (#18)
- docs(readme): フィボナッチ抽出・海外指数(ダウ)・計算器/ティッカーを追記 (#17)
- feat(fibo,jpx): フィボ多市場+対話UI / JPX派生URL修正 / 404分類ガイド (#15)
- feat(fibo): フィボナッチ抽出モード & ヘッダー下にフィボナッチ計算器iframe (#14)
- feat(watch): 売買停止RSSを自動抽出対象に（フィード単位ルール） (#13)
- feat(index): 一括オンオフ・ログ拡大/記録・一括抽出の合計時間・UIズーム (#11)
- chore(lint): 未使用importとデッドコードを除去（挙動変更なし） (#10)
- ほか PR 番号の無いコミット 6 件

### 2026-11-18（5コミット）

- feat(watch): JPX複数RSS対応＋ヘッダー直下の右→左ティッカー
- chore(lint): 未使用importとデッドコードを除去（挙動変更なし）
- feat(dow): 出力シートに日本語を併記（英語は残す）
- fix(dow): _概要が別変種(NTR等)を拾う問題を修正
- feat(dow): ダウ平均ほかS&P Global指数の取得モード dow を追加

### 2026-11-17（16コミット）

- Merge pull request #6 from rxo-1-2-3/fix/playwright-browser-missing
- fix(playwright): ブラウザ本体未導入でも落ちないように＋ランチャーの導入判定を堅く
- Merge pull request #5 from rxo-1-2-3/feat/watch-rss-default
- feat(watch): JPX更新見張りの既定元を確認済みRSSに（更新を自動抽出）
- Merge pull request #4 from rxo-1-2-3/fix/app-import-json
- fix(app): import json 追加（/api/market/ingest の json.loads 未定義を修正）
- Merge pull request #3 from rxo-1-2-3/fix/windows-setup
- Merge remote-tracking branch 'origin/main' into fix/windows-setup
- feat(market): 市場データ(nikkei225jp.com)をExcelでダウンロードできるように
- fix(market225): 404になった5ソースを verify(既定オフ)へ降格
- Refactor virtual environment creation logic
- Update comments in 起動.bat for clarity
- ほか 4 コミット（`git log --since=2026-11-17 --until=2026-11-17`）

### 2026-11-16（2コミット）

- fix(factcheck): git管理下でも「不一致0」になるよう整合チェックを修正
- 初回コミット: 抽出ロイド君1号 本体一式（コードのみ・DB/出力は除外）
