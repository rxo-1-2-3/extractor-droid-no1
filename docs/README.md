# 抽出ロイド君1号 管理資料（docs/）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

日本株のデータを、公式の配布ファイル・公式API・公開ページ・PTS から集め、1つのSQLiteにためて、Excel/CSV/JSON に取り出すローカル専用のツール。Flask の本体をこの端末（`http://127.0.0.1:5000`）で動かし、ブラウザから操作する。ストップ高安予想ツール「仲良し君」と配信ツール「erume」に、受け渡しフォルダ `T_N_E` でデータを渡す。

- 版：**1.0.0**（`core/version.py` の `APP_VERSION`。[VERSION](VERSION)）
- 状況：[PROJECT_STATUS.md](PROJECT_STATUS.md)
- 資料の直し方の決まり：[PROJECT_RULES.md](PROJECT_RULES.md)

## 導入と起動（Windows）
1. GitHub の ZIP を展開する（例 `C:\Users\User\Desktop\extractor-droid-no1-main`）。
2. `setup.bat` をダブルクリック（Python を探し、`.venv` と足りないライブラリを入れる）。
3. `start_all.bat` で起動。ブラウザで `http://127.0.0.1:5000` が開く。止めるときは `stop_all.bat`。
詳しくは [USER_MANUAL.md](USER_MANUAL.md)。Linux・macOS は `python app.py`。

## 資料の一覧

| 分類 | 資料 |
|---|---|
| 基本 | [VERSION](VERSION)・[CHANGELOG](CHANGELOG.md)・[RELEASE_NOTES](RELEASE_NOTES.md)・[PROJECT_STATUS](PROJECT_STATUS.md)・[FEATURES](FEATURES.md)・[ROADMAP](ROADMAP.md)・[TODO](TODO.md) |
| 利用者向け | [USER_MANUAL](USER_MANUAL.md)・[FAQ](FAQ.md)・[TROUBLESHOOTING](TROUBLESHOOTING.md)・[SCREEN_REFERENCE](SCREEN_REFERENCE.md) |
| 取得の中身 | [取得一覧](取得一覧.md)（モードごとのファイル名・シート名・列・日付の見分け方） |
| 技術 | [SPECIFICATION](SPECIFICATION.md)・[ARCHITECTURE](ARCHITECTURE.md)・[TECHNICAL_REFERENCE](TECHNICAL_REFERENCE.md)・[API_REFERENCE](API_REFERENCE.md)・[DATABASE](DATABASE.md)・[CONFIGURATION](CONFIGURATION.md)・[DEPENDENCIES](DEPENDENCIES.md)・[FILE_REFERENCE](FILE_REFERENCE.md)・[DEVELOPMENT](DEVELOPMENT.md) |
| 品質・安全 | [TEST_REPORT](TEST_REPORT.md)・[KNOWN_ISSUES](KNOWN_ISSUES.md)・[SECURITY](SECURITY.md)・[BACKUP_RESTORE](BACKUP_RESTORE.md)・[MIGRATIONS](MIGRATIONS.md)・[CHANGE_IMPACT](CHANGE_IMPACT.md)・[DECISIONS](DECISIONS.md)・[RELEASE_CHECKLIST](RELEASE_CHECKLIST.md) |
| ルール | [PROJECT_RULES](PROJECT_RULES.md) |

## 前からある資料（重ねて作らず、こちらを正とする）

| 資料 | 中身 | この docs との関係 |
|---|---|---|
| `../README.md` | 使い方の全部（取説 `docs/manual.html` の元） | USER_MANUAL は要点と道案内。細かい操作は README |
| `../SPEC_PROMPT.md` | 仕様書（全ファイル・全モード・API・設定・DB・取得先ごとの仕様） | SPECIFICATION は要約と索引。正は SPEC。`tools/factcheck.py` がコードと照合 |
| `../BUILD_PROMPT.md` | ゼロから作り直すための構築プロンプト | 参照のみ |
| `../REMOTE_DESIGN.md` | 遠隔運用化の設計（構想） | ROADMAP から参照。**未実装** |
| `manual.html` | README から作った取説（画面の「📖取説」） | 手で直さない |
| `抽出先台帳_2026-12-15.md`／`.csv` | どこから何を取っているか（2026-12-15 に全部取った結果。前の版は `_2026-12-11`） | FEATURES・SPECIFICATION・取得一覧 から参照 |
| `抽出先台帳_追加確認_2026-12-15.md`／`.csv` | 直したあとのコードで7グループを取り直した記録 | 取得一覧 から参照 |
