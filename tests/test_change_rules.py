"""改修の決まり（docs/PROJECT_RULES.md 6章・7章）と PR の雛形がそろっていること。

利用者の「03｜既存機能保護・機能追加・改修指示書」の報告の形（変更前・変更後・変更理由・
変更ファイル・影響範囲・テスト結果）と未確認の欄が、PR の雛形から消えないように見張る。
読むだけのテスト（ファイルを書かない・通信しない）。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / ".github" / "pull_request_template.md"
RULES = ROOT / "docs" / "PROJECT_RULES.md"

REPORT = ["変更前", "変更後", "変更理由", "変更ファイル", "影響範囲", "テスト結果"]

INSTRUCTION_ITEMS = [
    # 作業前
    "現在のソースコードを調査する", "既存機能を把握する", "関連ファイルを特定する",
    "データベースへの影響を調査する", "APIへの影響を調査する", "他機能への影響を調査する",
    "起動・終了処理への影響を調査する",
    # 実装時
    "既存機能を壊さない", "不要なコードを削除しない", "既存データとの互換性を維持する",
    "同じ処理を重複実装しない", "エラー処理を実装する", "ログを適切に残す",
    "必要なテストを追加する", "将来の拡張性を考慮する",
    # 実装後
    "追加機能をテストする", "関連する既存機能を再テストする", "回帰テストを実施する",
    "ドキュメントを更新する", "バージョン番号を判定する", "CHANGELOG.mdを更新する",
    "FEATURES.mdを更新する", "TEST_REPORT.mdを更新する",
    "必要に応じてREADMEや操作説明書も更新する",
]


def _headings(text):
    return re.findall(r"^## (.+?)\s*$", text, flags=re.M)


def test_pr_template_has_report_sections():
    heads = _headings(TEMPLATE.read_text(encoding="utf-8"))
    for name in REPORT + ["未確認のこと", "版の判定", "資料"]:
        assert name in heads, f"PR の雛形に「{name}」の欄が無い"
    # 報告の6つは指示書の順に並べる
    pos = [heads.index(n) for n in REPORT]
    assert pos == sorted(pos)


def test_pr_template_names_this_tools_promises():
    text = TEMPLATE.read_text(encoding="utf-8")
    for doc in ["CHANGELOG.md", "FEATURES.md", "TEST_REPORT.md", "CHANGE_IMPACT.md", "取得一覧.md"]:
        assert doc in text
    # 仲良し君が読む出力・取得記録・取得先への負荷は、毎回確かめる欄として残す
    for word in ["仲良し君", "extractor-manifest/1", "1.5秒", "403/429", "settings.json"]:
        assert word in text, f"PR の雛形に「{word}」が無い"


def test_rules_cover_instruction_03():
    text = RULES.read_text(encoding="utf-8")
    for sec in ["### 6.1 作業前", "### 6.2 実装時", "### 6.3 実装後", "## 7. 変更内容の報告"]:
        assert sec in text
    for item in INSTRUCTION_ITEMS:
        assert f"| {item} |" in text, f"指示書の「{item}」が PROJECT_RULES に無い"
    for name in REPORT:
        assert f"| {name} |" in text
    assert "完了にしない" in text
    assert "pull_request_template.md" in text
    assert "版の判定は PR ごと" in text


def test_paths_named_in_rules_exist():
    text = RULES.read_text(encoding="utf-8")
    for rel in ["core/chunk.py", "core/manifest.py", "core/exporter.py", "core/jpcal.py",
                "core/tne.py", "core/version.py", "core/jpxsources.py", "tools/launcher.py",
                "tests/conftest.py", "tests/test_nakayoshi_contract.py", "tests/test_launcher.py",
                "tests/test_launcher_e2e.py", "tests/test_version.py", "setup/launch.ps1"]:
        assert rel in text
        assert (ROOT / rel).is_file(), f"PROJECT_RULES に書いた {rel} が無い"


def test_required_docs_exist():
    for name in ["CHANGELOG.md", "FEATURES.md", "TEST_REPORT.md", "CHANGE_IMPACT.md",
                 "DECISIONS.md", "取得一覧.md"]:
        assert (ROOT / "docs" / name).is_file()
