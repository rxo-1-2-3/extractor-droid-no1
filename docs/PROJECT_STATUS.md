# 現在の状況（PROJECT_STATUS）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## ひとことで
**稼働中**。利用者の Windows PC で GitHub の ZIP を展開して使っている（Git は使っていない）。開発は GitHub `rxo-1-2-3/extractor-droid-no1` の main に PR をまとめて入れている。

| 項目 | 状況 |
|---|---|
| 版 | 1.0.0（`core/version.py`）。資料の管理は 2026-12-13 から（初期ベースライン） |
| main | `f9b8a62`（PR #139 まで。資料の基準は `e2a0b50`） |
| 開いている PR | #134「Feat/remote contract v2」（未マージ・中身は未確認） |
| 取得モード | 56個（[FEATURES](FEATURES.md)） |
| 画面の口・API | 画面41・API 144本（[SCREEN_REFERENCE](SCREEN_REFERENCE.md)・[API_REFERENCE](API_REFERENCE.md)） |
| 設定 | 173項目（[CONFIGURATION](CONFIGURATION.md)） |
| ファイル | 配布331個（Python 183個。docs/ の資料31個を含む）（[FILE_REFERENCE](FILE_REFERENCE.md)） |
| テスト | 1,791件のうち 1,789 合格・2 は同時に別の本体を動かしていたため不合格、単独で再実行して合格（[TEST_REPORT](TEST_REPORT.md)） |
| 照合（factcheck） | **ツールが止まる**（`tne-setup` を読めない。[KNOWN_ISSUES](KNOWN_ISSUES.md) KI-01）。直した写しでは 220/220 |
| Windows 実機 | この調査では確かめられない（BLOCKED）。利用者の報告では、2026-12-13 に「JPX株価情報・JPXクオート一括・JPXクオート詳細が動いた」 |

## つながっているツール
- **仲良し君**（`yamadataroudesu432-lang/nakayoshikun`）：ストップ高安予想。抽出ロイド君の出力を、名前と列名で読む。
- **erume**（`rxo-1-2-3/erume`）：エルメッセージへの配信画像の登録。仲良し君の画像を使う。
- 3つは デスクトップの `T_N_E` で受け渡す（相手in に置く／相手out を探す）。抽出ロイド君の側は PR #137。
