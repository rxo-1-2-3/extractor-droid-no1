# トラブル対応（TROUBLESHOOTING）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

まず `health_check.bat` を実行し、記録（`logs/launcher.log`・`logs/server_日付.log`・`logs/setup_日時.log`）を見る。

| 症状 | 原因の候補 | やること |
|---|---|---|
| setup.bat で「Python が見つからない」 | Python 3.10〜3.14 が無い | 案内（`setup/msg_no_python.txt`）どおりに入れる。winget があれば自動で試す |
| start_all.bat でブラウザが開かない | 本体が起動中に落ちた | `logs/server_日付.log` の最後を見る。`health_check.bat` |
| 「ポート5000が使われている」 | 別のソフトか、前の本体が残っている | `stop_all.bat`。それでもなら他のソフトを止める |
| stop_all.bat で止まらない | 取得中で区切り待ち | しばらく待つ。止まらなければ launcher が pid で止める |
| 「別の取得が動いています」（409） | 取得は1度に1つ | 終わるのを待つか停止する |
| 取得がすぐ止まる（blocked） | 相手から 403/429・WAF 検知 | 回り込まない。時間をおく（理念1） |
| 全部「該当なし」 | コードの書式・JSONの形の変化、相手の断り | 原本を見る（KNOWN_ISSUES KI-04） |
| 表が見つかりません（JPX） | JavaScript で描くページ・当日データなし | SPEC 第15章 #27 |
| .xls が読めない | xlrd の版 | `xlrd==1.2.0`（setup.bat で入る） |
| DB が開けない・壊れた | 同期フォルダ・WAL | 同期フォルダに置かない。控えから戻す（[BACKUP_RESTORE](BACKUP_RESTORE.md)） |
| T_N_E に写らない | `T_N_E` フォルダが無い・設定がオフ | 設定で「セット」。場所の設定を確かめる |
| 画面の字体が変わる | オフライン（外の字体が読めない） | 動作に影響なし（KI-07） |

起きた問題と対策の一覧は SPEC_PROMPT.md 第15章（#1〜）。
