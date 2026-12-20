"""資料とプログラムの食い違いを見張る（docs/PROJECT_RULES.md 9章・利用者の「06｜完全ドキュメント同期・変更管理指示書」）。

ファイル構成・版・リンク・機能説明の数が、コードと資料で合っていることを確かめる。
読むだけのテスト（ファイルを書かない・通信しない）。Git が無い ZIP の環境では、配布ファイルの数の確認だけ飛ばす。
"""
import glob
import os
import re
import subprocess
import urllib.parse
from pathlib import Path

import pytest

from core import version
from core.settings import DEFAULT_SETTINGS, MODES

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

# 先が無いと分かっていて、KNOWN_ISSUES に書いてあるリンク（直したら消す）
KNOWN_BROKEN_LINKS = {
    ("README.md", "docs/market-sources.md"),   # KI-29
}


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def _md_files():
    files = ["README.md", "SPEC_PROMPT.md"]
    files += sorted(os.path.relpath(p, ROOT).replace("\\", "/") for p in glob.glob(str(DOCS / "*.md")))
    return files


def test_relative_links_resolve():
    broken = []
    for rel in _md_files():
        text = re.sub(r"```.*?```", "", _read(rel), flags=re.S)
        for m in re.finditer(r"\]\(([^)\s]+)\)", text):
            target = m.group(1)
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path = urllib.parse.unquote(target.split("#")[0])
            if not path:
                continue
            full = (ROOT / rel).parent / path
            if not full.exists() and (rel, target) not in KNOWN_BROKEN_LINKS:
                broken.append(f"{rel} → {target}")
    assert not broken, "先の無いリンク: " + "、".join(broken)


def test_known_broken_links_are_still_listed_in_known_issues():
    issues = _read("docs/KNOWN_ISSUES.md")
    for rel, target in KNOWN_BROKEN_LINKS:
        assert target in issues, f"{rel} の {target} を KNOWN_ISSUES に書く（直したらこの一覧から消す）"


def test_mode_counts_match_code():
    n = len(MODES)
    m = re.search(r"^## 取得モード（(\d+)個）", _read("docs/FEATURES.md"), re.M)
    assert m and int(m.group(1)) == n, f"FEATURES の取得モードの数がコード（{n}）と違う"
    m = re.search(r"^\| 取得モード \| (\d+)個", _read("docs/PROJECT_STATUS.md"), re.M)
    assert m and int(m.group(1)) == n, f"PROJECT_STATUS の取得モードの数がコード（{n}）と違う"


def test_every_mode_is_in_features():
    text = _read("docs/FEATURES.md")
    missing = [k for k in MODES if f"| `{k}` |" not in text]
    assert not missing, "FEATURES に無いモード: " + "、".join(missing)


def test_setting_counts_match_code():
    n = len(DEFAULT_SETTINGS)
    m = re.search(r"項目は \*\*(\d+)個\*\*", _read("docs/CONFIGURATION.md"))
    assert m and int(m.group(1)) == n, f"CONFIGURATION の設定の数がコード（{n}）と違う"
    m = re.search(r"^\| 設定 \| (\d+)項目", _read("docs/PROJECT_STATUS.md"), re.M)
    assert m and int(m.group(1)) == n, f"PROJECT_STATUS の設定の数がコード（{n}）と違う"


def test_version_matches():
    v = version.APP_VERSION
    assert _read("docs/VERSION").strip() == v
    m = re.search(r"^\| 版 \| (\d+\.\d+\.\d+)", _read("docs/PROJECT_STATUS.md"), re.M)
    assert m and m.group(1) == v, f"PROJECT_STATUS の版が core/version.py（{v}）と違う"


def test_issue_and_todo_ids_exist():
    issues = set(re.findall(r"^\| (KI-\d+) \|", _read("docs/KNOWN_ISSUES.md"), re.M))
    todos = set(re.findall(r"^\| (T-\d+) \|", _read("docs/TODO.md"), re.M))
    missing = []
    for rel in _md_files():
        text = _read(rel)
        missing += [f"{rel}:{k}" for k in set(re.findall(r"\bKI-\d+\b", text)) if k not in issues]
        missing += [f"{rel}:{k}" for k in set(re.findall(r"\bT-\d+\b", text)) if k not in todos]
    assert not missing, "KNOWN_ISSUES・TODO に無い番号: " + "、".join(sorted(missing))


def _git_files():
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files"], cwd=ROOT,
                           capture_output=True, text=True, encoding="utf-8", timeout=30)
    except Exception:
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    return [f for f in r.stdout.splitlines() if f]


def test_file_counts_match_git():
    files = _git_files()
    if files is None:
        pytest.skip("Git が無い（ZIP で使っている）")
    n, py = len(files), len([f for f in files if f.endswith(".py")])
    m = re.search(r"ファイルは \*\*(\d+)個\*\*", _read("docs/FILE_REFERENCE.md"))
    assert m and int(m.group(1)) == n, f"FILE_REFERENCE の配布ファイルの数が Git（{n}）と違う"
    m = re.search(r"配布(\d+)個（Python (\d+)個", _read("docs/PROJECT_STATUS.md"))
    assert m and (int(m.group(1)), int(m.group(2))) == (n, py), \
        f"PROJECT_STATUS のファイルの数が Git（{n}・Python {py}）と違う"
    listed = set(re.findall(r"^\| `([^`]+)` \|", _read("docs/FILE_REFERENCE.md"), re.M))
    missing = [f for f in files if f not in listed]
    assert not missing, "FILE_REFERENCE に無いファイル: " + "、".join(missing)
