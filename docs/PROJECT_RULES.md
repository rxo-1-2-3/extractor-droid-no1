# 変更管理のルール（PROJECT_RULES）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

この docs/ は 2026-12-13 に、その時点の main `e2a0b50` を**初期ベースライン**として作った。これより前の変更は Git の履歴が唯一の記録で、ここに書いていない理由・日付を作らない。

## 1. 変更の前に
- 何を変えるか、どこに影響するかを [CHANGE_IMPACT](CHANGE_IMPACT.md) に書く。
- 次は先に利用者に聞く：削除・移動・DB の構造・ライブラリの更新・起動方法・BAT・設定ファイルの形・仲良し君が読む名前と列。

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
