"""ダブルクリック用のGitスクリプトが壊れていないか。

Windowsでしか動かないので中身は実行できない。代わりに、
事故につながる作りになっていないかを文字列として確かめる。
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SETUP = ROOT / "setup" / "git_setup.ps1"
SAVE = ROOT / "setup" / "git_save.ps1"
BATS = {"Git導入.bat": "git_setup.ps1", "Git保存.bat": "git_save.ps1"}


class TestFilesExist:
    def test_4本そろっている(self):
        for name in BATS:
            assert (ROOT / name).exists(), f"{name} が無い"
        assert SETUP.exists() and SAVE.exists()

    def test_batはASCIIだけ(self):
        # 日本語を入れると既定の文字コードで化ける。既存の 起動.bat と同じ作り
        for name in BATS:
            raw = (ROOT / name).read_bytes()
            assert all(b < 128 for b in raw), f"{name} に非ASCIIがある"

    def test_batはCRLF(self):
        for name in BATS:
            raw = (ROOT / name).read_bytes()
            assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")

    def test_batが正しいps1を呼ぶ(self):
        for name, ps1 in BATS.items():
            body = (ROOT / name).read_text(encoding="ascii")
            assert f"setup\\{ps1}" in body
            assert "-ExecutionPolicy Bypass" in body, "実行ポリシーで止まる"

    def test_ps1はBOM付きUTF8(self):
        # BOMが無いとPowerShellが日本語を化かす（既存の launch.ps1 と同じ）
        for f in (SETUP, SAVE):
            assert f.read_bytes()[:3] == b"\xef\xbb\xbf", f"{f.name} にBOMが無い"


class TestSafety:
    """消す・失う方向の操作が入っていないか。"""

    FORBIDDEN = ("reset --hard", "clean -fd", "push --force ", "push -f",
                 "Remove-Item", "rmdir", "del /", "checkout --orphan",
                 "filter-branch", "gh pr merge")

    def test_危ない操作を使っていない(self):
        for f in (SETUP, SAVE):
            body = f.read_text(encoding="utf-8-sig")
            for bad in self.FORBIDDEN:
                assert bad not in body, f"{f.name} に {bad} がある"

    def test_pushはforce_with_lease(self):
        # 素の --force は他の人の履歴を消す
        body = SAVE.read_text(encoding="utf-8-sig")
        assert "--force-with-lease" in body

    def test_自分でマージしない(self):
        # PRを作るところまで。マージは本人が画面で決める
        assert "gh pr create" in SAVE.read_text(encoding="utf-8-sig")

    def test_導入は上書きしない(self):
        body = SETUP.read_text(encoding="utf-8-sig")
        assert "Test-Path $NEW" in body, "clone先が既にある場合の確認が無い"
        assert '$NEW -eq $OLD' in body, "同じフォルダを指定された場合の確認が無い"


class TestExclusions:
    """収集した原本をコミットに混ぜないこと。"""

    def test_saveがdata_rawとoutputを外す(self):
        body = SAVE.read_text(encoding="utf-8-sig")
        assert ':(exclude)data/raw' in body
        assert ':(exclude)output' in body

    def test_addに必ず除外を渡している(self):
        # 画面に出す説明文の中の「git add」は対象外。実行している行だけ見る
        body = SAVE.read_text(encoding="utf-8-sig")
        cmds = [ln.strip() for ln in body.splitlines()
                if ln.strip().startswith(("git add", "git status", "git stash"))]
        assert cmds, "addする行が見つからない"
        for ln in cmds:
            if ln.startswith("git status") and '"data/raw"' in ln:
                continue                      # 除外した側を見せるための status
            assert "$EXCLUDE" in ln, f"除外なし: {ln}"

    def test_gitignoreにも日付フォルダがある(self):
        # スクリプトを使わず手で add -A しても入らないように二重で防ぐ
        ign = (ROOT / ".gitignore").read_text()
        assert "data/raw/20??-??-??/" in ign

    def test_settings_jsonはgitignore(self):
        ign = (ROOT / ".gitignore").read_text()
        assert re.search(r"^settings\.json$", ign, re.M)

    def test_見本は追跡対象のまま(self):
        assert (ROOT / "settings.sample.json").exists()


class TestDocumented:
    def test_READMEに載っている(self):
        body = (ROOT / "README.md").read_text()
        for name in BATS:
            assert name in body, f"{name} がREADMEに無い"
        assert "setup\\\\git_save.ps1" in body or "setup\\git_save.ps1" in body
