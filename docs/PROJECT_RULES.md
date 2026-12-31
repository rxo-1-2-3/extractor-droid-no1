# 変更管理のルール（PROJECT_RULES）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。
> 2026-12-20：main `b029dda` までの変更（PR #152〜#159）に合わせて直した（[CHANGELOG](CHANGELOG.md)）。

この docs/ は 2026-12-13 に、その時点の main `e2a0b50` を**初期ベースライン**として作った。これより前の変更は Git の履歴が唯一の記録で、ここに書いていない理由・日付を作らない。

2026-12-20 に、利用者の「03｜既存機能保護・機能追加・改修指示書」を 6章・7章として組み込んだ。**機能の追加・改修・不具合の修正のどれでも、6章の手順と7章の報告の形を守る。** GitHub の画面で PR を作ると [.github/pull_request_template.md](../.github/pull_request_template.md) の欄が本文に入るので、それを埋める（`gh api` などで PR を作るときも、雛形の欄を写して書く）。

同じ日に、利用者の「06｜完全ドキュメント同期・変更管理指示書」を 9章として組み込んだ。**main に入れる前に、9章の19の資料を確かめ、プログラムと合わせる。**

## 1. 変更の前に
- 何を変えるか、どこに影響するかを [CHANGE_IMPACT](CHANGE_IMPACT.md) に書く。
- 次は先に利用者に聞く：削除・移動・DB の構造・ライブラリの更新・起動方法・BAT・設定ファイルの形・仲良し君が読む名前と列。
- **ファイル名・シート名・列名を変えるときは、変える前に利用者（仲良し君の側）へ知らせ、返事を待つ**（2026-12-26 仲良し君からの依頼）。足すだけのときも、PR の本文に足したものを全部書く。

## 2. 変えたら直す資料

| 変えたもの | 直す資料 |
|---|---|
| 機能を足した・消した | FEATURES・取得一覧（出力が変わるとき）・CHANGELOG・RELEASE_NOTES・PROJECT_STATUS・USER_MANUAL |
| 仕様を変えた | SPECIFICATION・SPEC_PROMPT.md の該当章 |
| 操作を変えた | USER_MANUAL（README も） |
| 画面 | SCREEN_REFERENCE・USER_MANUAL（README も） |
| API・コマンド | API_REFERENCE・SPEC 第10章／第11章 |
| 設定 | CONFIGURATION・SPEC 第12章 |
| DB | DATABASE・MIGRATIONS・BACKUP_RESTORE・SPEC 第8章 |
| ファイル構成を変えた | FILE_REFERENCE・ARCHITECTURE・SPEC 4-1 |
| 依存 | DEPENDENCIES・SPEC 第3章 |
| 起動・終了・BAT | USER_MANUAL・TROUBLESHOOTING・TECHNICAL_REFERENCE |
| 取得先 | FEATURES・SPEC 第9章・抽出先台帳 |
| 安全に関わる | SECURITY |
| 不具合を見つけた | KNOWN_ISSUES・TODO |
| 不具合を直した | CHANGELOG・TEST_REPORT・KNOWN_ISSUES（消さずに「解決：日付・PR」） |
| 設計を決めた | DECISIONS |
| テストした | TEST_REPORT |
| 版を上げた | VERSION・`core/version.py`・CHANGELOG |
| リリースした（main に入れた） | RELEASE_NOTES |
| やり残しがある | TODO |
| 出力のファイル名・シート名・列が変わった | 取得一覧（作り直す）・仲良し君への影響を CHANGE_IMPACT に |

**直さなくてよかった資料は、なぜ要らないかを PR に1行書く**（例：「画面は変えていないので SCREEN_REFERENCE はそのまま」）。

## 3. テストの書き方
- PASS は実際に動かして合格したものだけ。コードを読んだだけ・推測では書かない。
- 動かせない時は BLOCKED（理由つき）、動かしていない時は NOT TESTED。
- 不合格は FAIL。環境のせいでも、原因と再実行の結果を書く。

## 4. 書き方
- 日本語。確かめていないことは「未確認」。
- 過去の日付や経緯を作らない。Git・PR・会話の記録にあることだけ。
- 一覧（全ファイル・設定・API・画面・DB）はコードと SPEC から作る。SPEC・README と同じことを二重に書かず、リンクする。

## 5. 版の付け方
`MAJOR.MINOR.PATCH`（今は 1.0.0）。
- PATCH：不具合の修正・資料。
- MINOR：機能を足した（名前と列は変えない）。
- MAJOR：仲良し君などとの約束（名前・列・取得記録の形）を変えた時だけ。先に利用者の承認。
- **版の判定は PR ごとにする。** PR の本文と CHANGELOG の「未リリース」の行に「版の判定: PATCH／MINOR／MAJOR」を書く。版を上げる時期は利用者が決める（2026-12-20 時点は 1.0.0 のまま、未リリースにためている）。上げるときは、未リリースの中でいちばん大きい判定で上げる（MAJOR が1つでもあれば MAJOR）。

## 6. 改修の手順（03｜既存機能保護・機能追加・改修指示書）

利用者の指示書（2026-12-20）の項目と、このリポジトリで実際にやることの対応。左の項目は指示書の言葉のまま。

### 6.1 作業前（調べてから書く）

| 指示書の項目 | このリポジトリでやること |
|---|---|
| 現在のソースコードを調査する | main を取り込んでから始める（`git fetch origin main`）。触るファイルと、それを import・呼び出している所を `grep` で実際に読む。存在しないファイルを前提にしない。利用者は ZIP で使うので、main に入った時点で配られる（[DEVELOPMENT](DEVELOPMENT.md)） |
| 既存機能を把握する | [FEATURES](FEATURES.md) の関係する行、SPEC_PROMPT.md の該当章、出力の形は [取得一覧](取得一覧.md) |
| 関連ファイルを特定する | [FILE_REFERENCE](FILE_REFERENCE.md) の「関係（依存）」の欄と、[CHANGE_IMPACT](CHANGE_IMPACT.md) の前の変更 |
| データベースへの影響を調査する | `data/quantsniper.db`・`data/jsda_lending.sqlite`・`data/short_positions.sqlite`・`settings.json` → [DATABASE](DATABASE.md)・[MIGRATIONS](MIGRATIONS.md)・[BACKUP_RESTORE](BACKUP_RESTORE.md)。DB の構造を変えるときは先に利用者に聞く（1章） |
| APIへの影響を調査する | Flask の `/api/*`（[API_REFERENCE](API_REFERENCE.md)・SPEC 第10章）、`cli.py` のコマンド（SPEC 第11章）、取得記録 `output/manifest/`（extractor-manifest/1）。**仲良し君が読むファイル名・シート名・列**は `tests/test_nakayoshi_contract.py` と取得一覧で確かめる |
| 他機能への影響を調査する | FILE_REFERENCE の「使われる」、一括（batch 系のモード）から呼ばれるか、T_N_E への写し（`core/tne.py`） |
| 起動・終了処理への影響を調査する | `起動.bat`・`setup.bat`・`start_all.bat`・`stop_all.bat`・`health_check.bat`・`setup/launch.ps1`・`tools/launcher.py`・`app.py` の起動時の控え（`core/version.py`）と終了の口に触れるか。触れるなら `tests/test_launcher.py`・`tests/test_launcher_e2e.py`・`tests/test_version.py` を流す |

### 6.2 実装時

| 指示書の項目 | このリポジトリでやること |
|---|---|
| 既存機能を壊さない | 既定の設定でのふるまいを変えない。新しい取得先・機能は設定でオンにする形にし、既定はオフ（例：`edinet_enabled`）。仲良し君が読む名前と列は変えない（D-08） |
| 不要なコードを削除しない | 使わなくなった所も、消すのは利用者が決めたときだけ（1章：削除・移動は先に聞く）。使わないものは FILE_REFERENCE の「状態」に書く。既存のファイルを勝手に消さない・上書きしない |
| 既存データとの互換性を維持する | 設定の項目を足すときは `DEFAULT_SETTINGS` に既定値を入れ、古い `settings.json` でも動くようにする。DB は表・列を足すだけにし、既存の行は消さない（理念3）。見出しを直すときは元を残して別のシート・ファイルを足す（D-08）。取得記録は毎回出し、失敗も「失敗」として残す |
| 同じ処理を重複実装しない | 書く前に同じことをする関数を探す（例：取得は `bulk.fetch_public_url`〔1ホスト1.5秒・SSRF 対策・403/429 で止める〕、失敗の記録と一時的なエラーの判定は `core/chunk.py` の `record_failure`・`is_transient`、取得記録は `core/manifest.py`、書き出しは `core/exporter.py`、.xls は `utils.read_excel_frames`、休場日は `core/jpcal.py`、T_N_E は `core/tne.py`） |
| エラー処理を実装する | 失敗は `job.fail` と取得記録に残し、画面の「失敗 N 件」に出す。403/429 は回り込まずに止める。一時的なエラー（500・502・503・504・接続の切断など）は最後に1回だけ取り直す（KI-24） |
| ログを適切に残す | `logs/` とジョブのログに残す。キー・ID（`edinet_api_key`・`estat_app_id` など）は `job.redact` で隠し、ログ・取得記録・原本の来歴に残さない（[SECURITY](SECURITY.md)） |
| 必要なテストを追加する | `tests/` に足す。本物の `settings.json`・DB・デスクトップに書かない（`core/settings.py` の `_test_home` と `tests/conftest.py` が一時フォルダに切り替える）。取得先の解析を変えたら、実物の原本を `tests/fixtures/` に入れてテストする |
| 将来の拡張性を考慮する | 取得先は表に1行足せば増える形にする（`core/jpxsources.py`・`MODES`・`DEFAULT_SETTINGS`）。数字はコードに書かず設定へ。速くするための変更（並列・待ち時間を下げる・回り込み）はしない（SPEC 第19章） |

### 6.3 実装後

| 指示書の項目 | このリポジトリでやること |
|---|---|
| 追加機能をテストする | 足したテストを流す。画面なら `tools/check_*_ui.py` で実際のブラウザで確かめる。取得先なら本物に1回つないで確かめる（つなげないときは BLOCKED、試していないときは NOT TESTED） |
| 関連する既存機能を再テストする | FILE_REFERENCE の「使われる」にあるテストと、一括から呼ばれるならその一括のテストを流す |
| 回帰テストを実施する | 全テスト `python -m pytest -q`、`python tools/factcheck.py`、`python tools/selfcheck.py`。落ちたら、この変更の前の main でも落ちるかを確かめて書き分ける。終わったら `git checkout -- data/raw/` |
| ドキュメントを更新する | 2章の表どおり。直さない資料は理由を PR に1行書く |
| バージョン番号を判定する | 5章の決まりで PATCH／MINOR／MAJOR を判定し、PR の本文と CHANGELOG に書く。MAJOR は先に利用者の承認 |
| CHANGELOG.mdを更新する | 「未リリース」に1行（いつも） |
| FEATURES.mdを更新する | 機能が増えた・変わった・動作確認が変わったら直す。機能に変わりが無ければ、その理由を PR の「資料」の欄に書く |
| TEST_REPORT.mdを更新する | 流したテストと結果を書く（いつも）。試していないことは NOT TESTED、この環境でできないことは BLOCKED |
| 必要に応じてREADMEや操作説明書も更新する | 操作が変わったら README.md・[USER_MANUAL](USER_MANUAL.md)。README を直したら `python tools/build_manual.py`。出力の名前・シート・列が変わったら [取得一覧](取得一覧.md) |

あわせて [CHANGE_IMPACT](CHANGE_IMPACT.md) に変更を1件書く（1章）。

## 7. 変更内容の報告

PR の本文と、利用者への完了の報告には、次の6つを必ず書く。

| 欄 | 書くこと |
|---|---|
| 変更前 | 変える前のふるまい（どの画面・モード・コマンド・出力ファイルで、どうなっていたか） |
| 変更後 | 変えた後のふるまい |
| 変更理由 | なぜ変えたか（利用者の依頼・不具合・既知の問題 KI-xx・やり残し T-xx の番号） |
| 変更ファイル | 変えた・足したファイルの一覧（`git diff origin/main --stat`） |
| 影響範囲 | 6.1 で調べた結果（DB・API・出力の名前と列・他機能・起動終了・仲良し君と erume・取得先への負荷）。影響が無いと判断したものはその根拠 |
| テスト結果 | 流したテストと件数、PASS / FAIL / NOT TESTED / BLOCKED |

- **既存機能への影響が確認できない場合は、完了にしない。「未確認のこと」の欄に書いて報告する**（例：Windows の実機、本物のキーでの取得）。
- 既存機能の保護と新機能の正常動作の両方が確かめられたときだけ「完了」と書く。

## 8. このルールの変え方

このファイルを変える PR を出し、[DECISIONS](DECISIONS.md) に1行足す。

## 9. 資料の同期（06｜完全ドキュメント同期・変更管理指示書）

利用者の指示書（2026-12-20）。変更ごとに、次の19の資料を確かめてプログラムと合わせる。

| 対象資料 |
|---|
| README.md・[USER_MANUAL](USER_MANUAL.md)・[FEATURES](FEATURES.md)・[SPECIFICATION](SPECIFICATION.md)・[ARCHITECTURE](ARCHITECTURE.md)・[TECHNICAL_REFERENCE](TECHNICAL_REFERENCE.md)・[FILE_REFERENCE](FILE_REFERENCE.md)・[API_REFERENCE](API_REFERENCE.md)・[DATABASE](DATABASE.md)・[CONFIGURATION](CONFIGURATION.md)・[DEPENDENCIES](DEPENDENCIES.md)・[TEST_REPORT](TEST_REPORT.md)・[KNOWN_ISSUES](KNOWN_ISSUES.md)・[CHANGELOG](CHANGELOG.md)・[RELEASE_NOTES](RELEASE_NOTES.md)・[PROJECT_STATUS](PROJECT_STATUS.md)・[TODO](TODO.md)・[ROADMAP](ROADMAP.md)・このファイル |

| 指示書のルール | このリポジトリでやること |
|---|---|
| 変更と無関係な資料は不要な修正をしない | 2章の表で当たる資料だけ直す。検査で見つけた食い違いは、直すか KNOWN_ISSUES に書く（勝手に書き換えない） |
| 更新不要とした資料も確認結果を報告する | PR の「資料」の欄に、19の資料ごとに「直した／直さなかった（理由）」を書く |
| 過去の記録を消さず、履歴を残す | CHANGELOG・TEST_REPORT・RELEASE_NOTES は書き足すだけ。解決した問題は消さずに「解決：日付・PR」。直した資料は冒頭の「基準」の下に「いつ・どの PR までに合わせたか」を1行足す |
| 実装していない機能を実装済みと記載しない | FEATURES の状態（実装済み／一部実装／未実装／未確認）をコードとテストで確かめてから書く。実物で試していないことは「未確認」 |
| ファイル構成・バージョン・リンク・機能説明・操作説明の矛盾を検査する | `python -m pytest -q tests/test_docs_consistency.py`（リンク・モードと設定の数・全モードが FEATURES にあるか・版・ファイルの数・KI と T の番号）、`python tools/factcheck.py`（SPEC とコード）、`python tools/audit_docs.py`（README・画面とコード） |
| 最後にドキュメント更新漏れ監査を実施する | 19の資料ごとの確認結果の表を作り、PR の本文と利用者への報告に入れる |
