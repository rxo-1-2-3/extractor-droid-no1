# 市場データの取得元と検証状況

保存データを使った確認結果です。取得元の画面、実際に検証した保存形式、抽出ロイド君1号への取り込み可否を記録しています。

| 取得元・入口 | 保存に使う方法 | 確認した内容と残り |
|---|---|---|
| [S&P Global・ダウ平均](https://www.spglobal.com/spdji/en/indices/equity/dow-jones-industrial-average/) | 公式ページで使う `/spdji/en/util/redesign/index-data/get-performance-data-for-datawidget-redesign.dot` の保存JSON。価格指数の確認時は `indexId=1720081`、`language_id=1` | ロイドの `dow` で原本、`originalResponse`、`indexData` を直接読み込み。手元の原本は日次指数2,526行、構成銘柄10行、リターン指標あり。構成30銘柄すべての取得は未確認。 |
| [nikkei225jp.com](https://nikkei225jp.com/) | ブラウザの一括保存JSONや点検JSONを「市場データ225」に指定 | 日経225構成銘柄225行と時系列を確認。米国株ページの新形式は下記参照。旧 `country_ny` 系URLの復旧は未確認。 |
| [Investing.com](https://www.investing.com/markets/) | ブラウザ保存JSONを市場データ抽出ツールで整理 | 米国版市場ページで指数・株価28行と時系列203点。日本版で検証した別の保存ファイルは株価30行あり、フィボナッチの日中計算に必要な高値・安値は未取得。 |
| [Yahoo!ファイナンス日本版](https://finance.yahoo.co.jp/stocks/us) | 保存HTMLの埋め込み状態を含むJSON | 米国指数と銘柄ランキングをブラウザ版で抽出。ロイドのYahooライブ取得の検証は別途必要。 |
| [Yahoo Finance米国版](https://finance.yahoo.com/markets/world-indices/) | 画面の株価表と値表示の属性を保存したJSON | 世界の指数の保存例で数値の価格61行。複数の値が連結され価格を特定できない場合は除外。 |
| [Bloomberg](https://www.bloomberg.com/jp/markets/stocks) | 保存JSONを市場データ抽出ツールで整理 | 指数・株価37行。保存時のHTTP 404が20件。 |
| [世界の株価](https://sekai-kabuka.com/pc-index.html) | PC版HTMLの表を含む保存JSON | 指数・為替など47件。サブドメインの保存例2件は取得データが空。 |
| [株探](https://kabutan.jp/) | ブラウザ版で銘柄コード、銘柄名、株価などを持つJSONを読み込み | サンプル形式に対応。株価・業績・決算・ランキングをまとめた実データの一括取得は未検証。 |
| [225225.jp](https://225225.jp/)・[w-index.com](https://www.w-index.com/) | 過去の会話にブラウザ取得・保存の記録あり | 専用の取り込みと件数照合は未検証。 |

## nikkei225jp.com 米国株ページの保存形式

[米国株ページ](https://nikkei225jp.com/nasdaq/stock.php)の一括保存JSONを、そのままロイドの「市場データ225」へ渡せます。

- `/_data/_nfsDATA/json_us/ajax_us_stock_init.json` は初期気配642銘柄。
- `/_data/_nfsDATA/json_us/ajax_us_stock_chart.json` はチャート38銘柄。差分圧縮された値と時刻を復元して格納します。
- `/_data/_nfsDATA/ajaxindex/ajax_us_stock_now.json` は場中現在値642銘柄。同じ保存ファイルの初期気配と銘柄数・銘柄順の照合値・市場状態が一致した場合に格納します。単独の現在値配列ではティッカーを確定できません。

## フィボナッチへの受け渡し

市場データ抽出ツールの「JSONをダウンロード」で保存したファイルを、ロイドの `fibo_sources` または `fibo_json_path` で指定できます。日中モードの計算には、同じ行に銘柄コード・現在値・高値・安値が必要です。ロイドは入力可能件数と計算用データ不足等の件数を表示します。
