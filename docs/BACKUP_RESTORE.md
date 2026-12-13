# バックアップ・復元（BACKUP_RESTORE）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## 何を守るか
| もの | 大事さ | 控え |
|---|---|---|
| `data/quantsniper.db` | 最も大事（取り直しに時間がかかる） | 自動・手動（下） |
| `data/jsda_lending.sqlite`・`data/short_positions.sqlite` | 大事 | 自動の控えは無い。手でフォルダごと写す |
| `output/raw/`（原本）・`output/manifest/` | 大事（取得の証拠） | 自動の控えは無い。手で写す |
| `settings.json` | 設定 | 設定画面の「バックアップを保存」（秘密は入らない） |

## DB の控え（`data/backups/`、新しい10世代を残す）
- 自動：取り込み（注入）の前、検品の取り込みの前、戻す前。
- 手動：`python cli.py backup`（整合性を検査してから控える）。一覧は `python cli.py backup --list`。
- 画面：設定画面の「いま控えを取る」（`/api/db/backups`）。

## 戻す
1. `stop_all.bat` で止める（推奨）。
2. `python cli.py backup --list` で名前を見る。
3. `python cli.py backup --restore <名前>`。戻す前の状態も自動で控える。
- 画面からも戻せる（`/api/db/restore`）。名前は一覧にあるものしか受けない。

## 設定を戻す
設定画面の「バックアップから復元」（`/api/settings/restore`）。秘密の値は入っていないので入れ直す。

## 更新の時
新しい ZIP で上書きしても `settings.json`・`data/`・`output/`・`logs/`・`run/` は残す（`setup/zip_update.ps1` も残す）。念のため先に `python cli.py backup`。
