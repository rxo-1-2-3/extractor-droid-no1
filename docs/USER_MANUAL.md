# 利用者向け説明書（USER_MANUAL）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

くわしい取説は README（画面の「📖取説」、`docs/manual.html`）。ここは要点。

## 0. 起動と終了の一覧

| 項目 | 内容 |
|---|---|
| 必要な環境 | Windows（PowerShell 5.1）。Python 3.10〜3.14（無ければ setup.bat が winget で入れようとする）。ブラウザが要るモード用に Chromium（setup.bat が入れる）。Linux・macOS は Python があれば `python app.py` で動く |
| 使用ポート | 5000（この端末だけで受ける。試験用に環境変数 `EDN1_PORT` で変えられる） |
| アクセスURL | http://127.0.0.1:5000 |
| 起動の順番 | 初回だけ `setup.bat` → `start_all.bat`（ブラウザが自動で開く）。2回目からは `start_all.bat` だけ |
| 一括起動 | `start_all.bat`（中身は `tools/launcher.py start`）。準備が足りなければ先に setup を走らせ、応答を確かめてからブラウザを開く。二重には起動しない |
| 個別起動 | `起動.bat`（`setup/launch.ps1` を通して本体を起こす。前からある起動方法）。または `.venv` の Python で `python app.py`。画面なしで1モードだけ動かすなら `python cli.py run --mode <モード>` |
| 一括終了 | `stop_all.bat`（中身は `tools/launcher.py stop`）。取得中なら区切りまで待ってから止める |
| 個別終了 | 本体の黒い画面で Ctrl+C。または `python tools/launcher.py stop` |
| 点検 | `health_check.bat`（中身は `tools/launcher.py health`）。何も変えない・取得先には出ない |
| エラーのとき | まず `health_check.bat`。記録は `logs/launcher.log`・`logs/server_日付.log`・`logs/setup_日時.log`。症状ごとの対応は [TROUBLESHOOTING](TROUBLESHOOTING.md) |

ほかのツール（仲良し君・erume）を起動する順番の決まりは無い。受け渡しは T_N_E のファイルだけで、同時に動かしてもよい（同時に動かした確かめは未確認）。
`python cli.py run` を画面の本体と同時に動かしたときの振る舞いは確かめていない（未確認）。

## 1. 入れる（最初の1回）
1. GitHub の ZIP を展開する。
2. `setup.bat` をダブルクリック。Python・`.venv`・ライブラリ・Chromium を用意する。終わると点検の結果が出る。
   - 記録：`logs/setup_日時.log`

## 2. 起動する
- `start_all.bat` をダブルクリック。準備が足りなければ先に setup を走らせる。応答を確かめてからブラウザで `http://127.0.0.1:5000` を開く。
- すでに動いていれば、二つ目は起こさずにブラウザだけ開く。
- 前からの `起動.bat` も使える（setup/launch.ps1 を呼ぶ）。

## 3. 取る
1. 画面の「一括抽出」でモードを選ぶ（例：JPX株価情報・JPXクオート一括）。
2. 銘柄が要るモードは証券コードを入れる（ウォッチリストからも選べる）。
3. 「実行」。進み具合とログが出る。止めたいときは「停止」（ここまでは保存される）。
4. 結果は `output/`（表）と `output/raw/<日付>/`（原本）。T_N_E が有効なら `デスクトップ\T_N_E\抽出ロイド君out\Raw\<日付>原本`・`<日付>加工` にも写る。

## 4. 受け渡しフォルダ T_N_E
- 設定画面の T_N_E の欄で「セット」を押すと、`デスクトップ\T_N_E\抽出ロイド君in`・`抽出ロイド君out` を作る。場所は設定で変えられる。
- `T_N_E` フォルダがある時だけ写す。`output/` の中身は消えない。
- 決まり：ほかのツールに渡すときは「ツール名in」に置く。もらうときは「ツール名out」を見る。

## 5. 止める
- `stop_all.bat` をダブルクリック。取得中なら区切りまで待ってから止める。
- 黒い画面を閉じても止まるが、取得の途中だと区切りまで保存されない場合がある（未確認）。

## 6. 点検する
- `health_check.bat`。何も変えない・取得先には出ない。NG が出たら [TROUBLESHOOTING](TROUBLESHOOTING.md)。

## 7. 更新する
- **先にツールを閉じる**（黒い画面を閉じるか `stop_all.bat`）。動かしたまま上書きすると、古いコードと新しいコードが混ざる。2026-12-16 からは、起動したあとでファイルが入れ替わっていると取得を始めずに「起動し直してください」と出る。
- 新しい ZIP を展開して上書きする。`settings.json`・`data/`・`output/` は残す。そのあと `setup.bat` を1回。起動し直す。

## 8. EDINET・e-Stat・Hyperliquid を使う（2026-12-17 から）
- 3つとも既定はオフ。設定（`/settings`）でオンにすると、取得モードの「開示・国の統計・夜間の先物（API）」に出る。
- **EDINET**（大量保有・TOB・自社株買い）：EDINET の API 利用登録で APIキーを無料で取り、設定の `EDINET APIキー` に貼る。今日から3日ぶんの書類一覧を取る（`EDINET 何日ぶん取るか` で変えられる）。
- **e-Stat**（国の統計）：e-Stat の API 利用登録でアプリケーションIDを無料で取り、設定の `e-Stat アプリケーションID` に貼る。取る統計は `e-Stat 取る統計` に1行ずつ書く（既定は消費者物価指数の全国）。
- **Hyperliquid**（夜間・土日の先物の値）：キーは要らない。値を見るだけで、売買はしない。見る銘柄は `Hyperliquid 見る銘柄` で変えられる。
- キーとIDは、ログ・取得記録・原本の来歴に残さない。

