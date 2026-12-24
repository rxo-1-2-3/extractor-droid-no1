# 現在の状況（PROJECT_STATUS）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## ひとことで
**稼働中**。利用者の Windows PC で GitHub の ZIP を展開して使っている（Git は使っていない）。開発は GitHub `rxo-1-2-3/extractor-droid-no1` の main に PR をまとめて入れている。

| 項目 | 状況 |
|---|---|
| 版 | 1.0.0（`core/version.py`）。資料の管理は 2026-12-13 から（初期ベースライン） |
| main | PR #165 まで（2026-12-24。資料の基準は `e2a0b50`、#152 以降の分は 2026-12-20・12-23・12-24 に反映） |
| 開いている PR | #134「Feat/remote contract v2」・#63「feat(jasdec): 外国人保有制限銘柄(JASDEC)モードを追加（既定オフ）」・#62「統合画面の修正と設定・フィボナッチの分離」（どれも未マージ・中身は未確認。2026-12-20 に GitHub で確認） |
| 取得モード | 66個（[FEATURES](FEATURES.md)。2026-12-24 に「ストップ高ストップ安予想 一覧」の一括7つを足した） |
| 画面の口・API | 画面41・API 144本（[SCREEN_REFERENCE](SCREEN_REFERENCE.md)・[API_REFERENCE](API_REFERENCE.md)） |
| 設定 | 184項目（[CONFIGURATION](CONFIGURATION.md)） |
| ファイル | 配布366個（Python 209個。docs/ の40個を含む）（[FILE_REFERENCE](FILE_REFERENCE.md)） |
| テスト | 2026-12-24：2,027 合格・2 飛ばし・0 不合格（1回目は起動のテスト1件が落ちて 2,026 合格。流すたびにときどき落ちる：KI-31。[TEST_REPORT](TEST_REPORT.md)） |
| 照合（factcheck） | 2026-12-24：233/233 合格 |
| Windows 実機 | この調査では確かめられない（BLOCKED）。利用者の報告では、2026-12-13 に「JPX株価情報・JPXクオート一括・JPXクオート詳細が動いた」 |

## つながっているツール
- **仲良し君**（`yamadataroudesu432-lang/nakayoshikun`）：ストップ高安予想。抽出ロイド君の出力を、名前と列名で読む。
- **erume**（`rxo-1-2-3/erume`）：エルメッセージへの配信画像の登録。仲良し君の画像を使う。
- 3つは デスクトップの `T_N_E` で受け渡す（相手in に置く／相手out を探す）。抽出ロイド君の側は PR #137。
