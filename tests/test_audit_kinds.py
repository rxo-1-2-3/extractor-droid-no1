"""抽出先台帳の「気になる点」の分け方（tools/audit_sources.py issue_kind・2026-12-15）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tools.audit_sources as a  # noqa: E402


def k(note, tidy=""):
    return a.issue_kind({"取得内容": "x", "概要": note, "整形版": tidy})


def test_指摘なし():
    assert k("ずれは見つからなかった") == ""


def test_1件だけ・該当なしは異常ではない():
    assert k("1行だが列は揃っている（その日の該当が1件という読み方でよい）") == "異常ではない"
    assert k("見出しの行だけ（その日は該当なし）") == "異常ではない"


def test_整形版があれば見出しの指摘は解決():
    assert k("見出しが取れていない列が2個（Unnamed: 0, Unnamed: 1）", "あり") == "整形版で解決"
    assert k("見出しが取れていない列が2個（Unnamed: 0, Unnamed: 1）") == "直すもの"


def test_取得先の書き方そのもの():
    assert k("日付の書き方が混在: YYYY/MM/DD・YYYYMMDD") == "取得先のデータの形"
    assert k("銘柄名で全角英字と半角英字が混在（全角127/半角7）") == "取得先のデータの形"


def test_取れなかったものは直すもの():
    assert k("取得できていない") == "直すもの"


def test_見出しの行だけの1行表は該当なしにする():
    r = a.refine({"取得内容": "特別周知銘柄", "行数": 1, "ヘッダー項目すべて": "0 / 1 / 2",
                  "概要": "見出しが取れていない列が3個（0, 1, 2）"})
    assert r["確認済み"] == "該当なし" and r["概要"].startswith("見出しの行だけ")


def test_目録の見出しを覚え書きと取り違えない():
    assert not a.meta_header("Date / file")
    assert a.meta_header("Market / セッション / Date / Update Time")
