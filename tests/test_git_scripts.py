"""ダブルクリック用のGitスクリプトが壊れていないか。

Windowsでしか動かないので中身は実行できない。代わりに、
事故につながる作りになっていないかを文字列として確かめる。
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
SETUP = ROOT / "setup" / "git_setup.ps1"
SAVE = ROOT / "setup" / "git_save.ps1"
UPDATE = ROOT / "setup" / "git_update.ps1"
BOOT = ROOT / "setup" / "git_bootstrap.ps1"
ZIP = ROOT / "setup" / "zip_update.ps1"
BATS = {"Git導入.bat": "git_setup.ps1", "Git保存.bat": "git_save.ps1",
        "Git更新.bat": "git_update.ps1"}


class TestFilesExist:
    def test_6本そろっている(self):
        for name in BATS:
            assert (ROOT / name).exists(), f"{name} が無い"
        assert SETUP.exists() and SAVE.exists() and UPDATE.exists()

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
        for f in (SETUP, SAVE, UPDATE, BOOT, ZIP):
            assert f.read_bytes()[:3] == b"\xef\xbb\xbf", f"{f.name} にBOMが無い"


class TestSafety:
    """消す・失う方向の操作が入っていないか。"""

    FORBIDDEN = ("reset --hard", "clean -fd", "push --force ", "push -f",
                 "Remove-Item", "rmdir", "del /", "checkout --orphan",
                 "filter-branch", "gh pr merge")

    def test_危ない操作を使っていない(self):
        for f in (SETUP, SAVE, UPDATE, BOOT):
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


class TestUpdate:
    """Git更新.bat。手元の編集を捨てないこと。"""

    def _body(self):
        return UPDATE.read_text(encoding="utf-8-sig")

    def test_編集が残っていたら中止する(self):
        # 黙って上書きしたり stash したりしない
        body = self._body()
        assert "git status --porcelain" in body
        assert "Git保存.bat で保存" in body
        assert "stash" not in body, "stash で隠すと編集が行方不明になる"

    def test_収集物は編集として数えない(self):
        body = self._body()
        assert ":(exclude)data/raw" in body and ":(exclude)output" in body

    def test_pullはrebase(self):
        # merge コミットを増やさない
        assert "git pull --rebase" in self._body()

    def test_ぶつかったときの戻し方を出す(self):
        assert "git rebase --abort" in self._body()

    def test_前後の版を見せる(self):
        body = self._body()
        assert "git rev-parse HEAD" in body
        assert "git log --oneline" in body

    def test_ライブラリの変更を知らせる(self):
        assert "requirements-core.txt" in self._body()

    def test_勝手にコミットやpushをしない(self):
        body = self._body()
        for bad in ("git commit", "git push", "git add"):
            assert bad not in body, f"{bad} が入っている"


class TestBootstrap:
    """まるごと導入。リポジトリが手元に無くても単体で動くこと。"""

    def _body(self):
        return BOOT.read_text(encoding="utf-8-sig")

    def test_ある(self):
        assert BOOT.exists()

    def test_リポジトリ内のファイルに依存しない(self):
        # 手元にリポジトリが無い状態で貼って動かすので、
        # setup\ の他のファイルや core\ を読んではいけない
        body = self._body()
        for bad in ("git_setup.ps1", "git_save.ps1", "git_update.ps1",
                    "Import-Module", ". .\\", "core\\"):
            assert bad not in body, f"{bad} に依存している"

    def test_デスクトップに置く(self):
        body = self._body()
        # OneDriveに移されていても正しい場所を返す書き方
        assert 'GetFolderPath("Desktop")' in body
        assert "USERPROFILE" in body, "取れなかったときの逃げ道が無い"

    def test_cloneで落とす(self):
        # 非公開なのでzipのURL直取りはできない
        body = self._body()
        assert "gh repo clone" in body
        assert "archive/refs/heads" not in body, "zip直取りは非公開リポジトリで失敗する"

    def test_既にあれば何もしない(self):
        assert "Test-Path $NEW" in self._body()

    def test_今までのフォルダを消さない(self):
        body = self._body()
        assert "今までのフォルダは残してあります" in body
        for bad in ("Remove-Item", "rmdir", "del /"):
            assert bad not in body, f"{bad} が入っている"

    def test_運ぶのは3つ(self):
        body = self._body()
        assert "settings.json" in body and '"data", "output"' in body

    def test_探索を深追いしない(self):
        # ディスク全体を舐めると終わらない
        assert "-Depth 2" in self._body()

    def test_PATHを読み直す(self):
        # winget で入れた直後は PATH が古い
        assert "Refresh-Path" in self._body()


class TestZipUpdate:
    """zipで更新。gitを使わない道。"""

    def _body(self):
        return ZIP.read_text(encoding="utf-8-sig")

    def test_ある(self):
        assert ZIP.exists()

    def test_API経路で落とす(self):
        # github.com の archive URL は Authorization ヘッダでは404になる。
        # ブラウザ（ログイン済みセッション）では通るので、案内だけ出す
        body = self._body()
        assert "zipball/main" in body, "API経路を使っていない"
        assert "Invoke-WebRequest" not in body, "ヘッダ認証では404になる"

    def test_ブラウザ用のURLは案内に出す(self):
        assert "archive/refs/heads/main.zip" in self._body()

    def test_手元のものを触らない(self):
        body = self._body()
        for keep in ("settings.json", "data", "output", ".venv", ".git"):
            assert f'"{keep}"' in body, f"{keep} を除外していない"
        assert "/XD" in body and "/XF" in body, "robocopyの除外を渡していない"

    def test_消えたファイルを勝手に消さない(self):
        body = self._body()
        assert "/PURGE" not in body and "/MIR" not in body, "手元を削る指定が入っている"
        assert "自動では消しません" in body

    def test_残り物を知らせる(self):
        body = self._body()
        assert "zipに無いファイル" in body

    def test_自動生成物は残り物に数えない(self):
        # __pycache__ の .pyc だけで百件単位になる
        body = self._body()
        assert "__pycache__" in body
        assert '".pyc"' in body

    def test_gitのフォルダには警告する(self):
        body = self._body()
        assert 'Test-Path (Join-Path $dst ".git")' in body
        assert "Git更新.bat の方が安全" in body

    def test_zipを名前で探す(self):
        # 実際に落ちてくる名前はブラウザによって違う
        #   extractor-droid-no1-main.zip  （github.com の archive URL）
        #   main.zip / main (1).zip        （名前を変えた・2回目）
        #   rxo-1-2-3-extractor-droid-no1-<SHA>.zip （API経路）
        import re
        body = self._body()
        m = re.search(r"\$_\.Name -match '([^']+)'", body)
        assert m, "zipを名前で探していない"
        pat = re.compile(m.group(1))
        for name in ("extractor-droid-no1-main.zip", "main.zip", "main (1).zip",
                     "rxo-1-2-3-extractor-droid-no1-8f693b4.zip"):
            assert pat.search(name), f"{name} を拾えない"
        for name in ("maintenance.zip", "notes.zip", "写真.zip"):
            assert not pat.search(name), f"{name} まで拾っている"

    def test_探す場所が複数(self):
        body = self._body()
        assert "Downloads" in body and 'GetFolderPath("Desktop")' in body

    def test_新しい順に出す(self):
        assert "Sort-Object LastWriteTime -Descending" in self._body()

    def test_弱いところを書いてある(self):
        # 消えたファイルが残る、という性質を隠さない
        assert "消えたファイルが残る" in self._body()
