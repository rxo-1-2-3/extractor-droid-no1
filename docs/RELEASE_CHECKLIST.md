# リリース前確認（RELEASE_CHECKLIST）

> 基準: main `e2a0b50`（2026-12-13 調査）。調べたこと・確かめたことだけを書く。確かめられないことは「未確認」。

main に入れる前（＝利用者に配る前）に確かめる。結果は PASS／FAIL／NOT TESTED／BLOCKED で TEST_REPORT に書く。

## 必ず
- [ ] `python -m pytest -q`（別の `app.py` を止めてから）
- [ ] `python tools/selfcheck.py`
- [ ] `python tools/factcheck.py`（KI-01 が直るまでは写しで）
- [ ] `git checkout -- data/raw/`（テストが書き換える追跡ファイルを戻す）
- [ ] 仲良し君が読むファイル名・シート名・列名が変わっていない（テストが固定しているものは自動。新しいものは手で）
- [ ] 取得記録（`extractor-manifest/1`）が出る・失敗も残る
- [ ] 1.5秒の下限・403/429 で止まる仕組みを外していない
- [ ] 秘密の値が記録・画面・Git に出ていない
- [ ] CHANGELOG・CHANGE_IMPACT・必要な資料（PROJECT_RULES の表）を直した
- [ ] README を直したら `python tools/build_manual.py`

## 変更によって
- [ ] BAT・PowerShell を変えた → 英数字だけ・CRLF。Windows 実機で試す（できなければ BLOCKED と書く）
- [ ] DB を変えた → 古いDBで起動できる。先に控え。MIGRATIONS
- [ ] 画面を変えた → 画面41個が開く・JS エラー無し
- [ ] 取得先を変えた → 実物の原本で解析テスト（`tests/fixtures/`）
- [ ] 依存を変えた → `requirements-core.txt`・`requirements.txt`・DEPENDENCIES

## 配ったあと
- [ ] RELEASE_NOTES に「利用者がすること」（setup.bat を1回など）
