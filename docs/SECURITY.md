# 安全管理（SECURITY）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

## 前提
**この端末だけで使う道具**。`127.0.0.1` でしか受けない（理念5）。ログインは無い。同じ PC のほかのソフトからは API を呼べる。

## 秘密の値
| 項目 | 置き場所 |
|---|---|
| `alert_webhook`・`alphavantage_api_key`・`dow_cookie`・`edinet_api_key`・`estat_app_id`・`jquants_mailaddress`・`jquants_password`・`jquants_refresh_token`・`massive_api_key`（9個） | `settings.json`（Git に入れない）か環境変数 |

- 画面には値を出さない。設定の書き出し（`/api/settings/backup`）にも入らない。
- 記録（`logs/server_日付.log`）では `***` に置き換える（`core/consolelog.py`）。
- `settings.json` を人に渡さない・GitHub に上げない（`.gitignore` 済み）。

## 終了の合言葉
`/api/shutdown` は `run/server.json` の合言葉が要る（ほかのソフトから勝手に止められないように）。`run/` は Git に入らない。

## 取得先への配慮（理念1・2）
- ホストごとに最低1.5秒待つ。並列にしない。
- 403・429 を受けたら止まる。ヘッダー・IP・Cookie を変えて回り込まない（405 も同じ）。
- 405 は、その1件を失敗にするが、全体は止めない（共通の `_get`）。株探の3つの取得だけは、405 でも残りを取りに行かずに止まる（KI-46）。
- robots.txt を見るのは、サイト巡回の道具（`tools/site_crawl.py`）だけ。robots.txt が 403/429/5xx なら、そのサイトには入らない。毎日の取得（`core/`）は robots.txt を見ない。
- 公式の配布があればそれを使う。
- 例外の記録：KNOWN_ISSUES KI-02（quote.jpx の Referer）。

## 遠隔トリガー（外から依頼を受ける口）
`POST /api/trigger`（`core/remote.py`）は、フロント「抽出ルーム」（Google Apps Script）からの署名付きの依頼を受ける。署名（`TRIGGER_SECRET`）・時刻（±5分）・nonce・許可リスト（`REMOTE_ALLOW_EMAILS`）を確かめる。いまの main では許可リストが空だと**全員を通す**（KI-14）。本体は 127.0.0.1 でだけ受けるので、外から届くのはトンネル（Cloudflare Tunnel）を作ったときだけ（設定したかは未確認）。

## 自動で外を読むもの
画面を開いている間、ニュースのティッカーが JPX の RSS を読む（既定オン・5分に1回まで。[TECHNICAL_REFERENCE](TECHNICAL_REFERENCE.md)「自動で動くもの」）。データを送るものではない。止めるには設定 `ticker_enabled` をオフ。

## 外へ出るもの
初期値では無い。自分で設定した時だけ：アラートの Webhook・Google の受け皿・APIキーのサービス。画面の紙吹雪・字体（KI-07）。

## 気をつけること
- `host="0.0.0.0"` にしない（外から入れるようになる）。
- 取得したデータの扱いは取得先の利用条件に従う（例：quote.jpx.co.jp は蓄積・加工を禁じている）。
