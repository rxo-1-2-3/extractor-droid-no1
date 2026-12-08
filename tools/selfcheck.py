"""配る前の最終確認。おかしいところだけ並べる。

見るのは次の7つ。どれも手元だけで済む（外部通信なし）。
  1. Pythonの版と必要なライブラリ
  2. core の全モジュールが読み込めるか
  3. モード定義の不備（ゲートが設定に無い・一括の構成に存在しないモード等）
  4. 設定の不備（画面に出ない項目・既定値の型）
  5. 画面とAPIが開くか（引数の要るものは除く）
  6. CLIの全サブコマンド
  7. いま動いているコードの版（ZIPで配る場合はここが確認の手がかり）

使い方: python tools/selfcheck.py        （NGがあれば終了コード1）
"""

import importlib
import pkgutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_ng = []
_warn = []


def ng(where, what):
    _ng.append(f"{where}: {what}")


def warn(where, what):
    _warn.append(f"{where}: {what}")


def head(n, title):
    print(f"\n{n}. {title}")


def ok(msg):
    print(f"   {msg}")


def check_python():
    head(1, "Pythonと必要なライブラリ")
    v = sys.version_info
    ok(f"Python {v.major}.{v.minor}.{v.micro}")
    if v < (3, 10):
        ng("Python", f"3.10以上が必要です（いま {v.major}.{v.minor}）")
    need = ("pandas", "flask", "openpyxl")
    optional = {"playwright": "画面の自動確認", "pdfplumber": "PDFの表の取り込み",
                "lxml": "HTML表の読み取りを速くする"}
    for mod in need:
        try:
            m = importlib.import_module(mod)
            ok(mod)
        except Exception as e:
            ng(mod, f"読み込めません（{e}）")
    for mod, why in optional.items():
        try:
            importlib.import_module(mod)
        except Exception:
            warn(mod, f"入っていません（{why}。無くても動きます）")


def check_modules():
    head(2, "core のモジュール")
    import core
    names = sorted(x.name for x in pkgutil.iter_modules(core.__path__))
    bad = 0
    for name in names:
        try:
            importlib.import_module(f"core.{name}")
        except Exception as e:
            bad += 1
            ng(f"core.{name}", f"{type(e).__name__}: {e}")
    ok(f"{len(names)}個、読み込み失敗 {bad}個")


def check_modes():
    head(3, "モード定義")
    from core.bulk import MODE_ITEMS
    from core.settings import DEFAULT_SETTINGS, MODES
    for key, m in MODES.items():
        for field in ("label", "desc", "tickers", "engine"):
            if field not in m:
                ng(f"MODES[{key}]", f"{field} が無い")
        gate = m.get("gate")
        if gate and gate not in DEFAULT_SETTINGS:
            ng(f"MODES[{key}]", f"gate {gate} が DEFAULT_SETTINGS に無い")
        if not isinstance(m.get("sec_per_item", 0), (int, float)):
            ng(f"MODES[{key}]", "sec_per_item が数値でない")
        for child in (m.get("batch_modes") or []):
            if child not in MODES:
                ng(f"MODES[{key}]", f"batch_modes の {child} が存在しない")
        for child, items in (m.get("batch_items") or {}).items():
            if child not in MODES:
                ng(f"MODES[{key}]", f"batch_items の {child} が存在しない")
                continue
            known = MODE_ITEMS.get(child)
            for name in items:
                if known and name not in known:
                    ng(f"MODES[{key}]", f"batch_items[{child}] の「{name}」は {child} に無い")
        if m.get("batch_tickers") and not any(
                MODES[c]["tickers"] for c in (m.get("batch_modes") or []) if c in MODES):
            warn(f"MODES[{key}]", "batch_tickers があるが、銘柄コードを要る子モードが無い")
    ok(f"{len(MODES)}モード")


def check_settings():
    head(4, "設定")
    from core.preferences import settings_fields
    from core.settings import DEFAULT_SETTINGS, load_settings
    try:
        groups = settings_fields()
        shown = {f["key"] for fields in groups.values() for f in fields}
    except Exception as e:                     # 画面の組み立てが壊れていたら致命的
        ng("設定画面", f"項目一覧を作れません（{type(e).__name__}: {e}）")
        return
    for title, fields in groups.items():
        for f in fields:
            if f["key"] not in DEFAULT_SETTINGS:
                ng(f"設定画面[{title}]", f"{f['key']} は既定値に無い")
    internal = _internal_keys()
    missing = sorted(k for k in DEFAULT_SETTINGS if k not in shown and k not in internal)
    if missing:
        warn("設定画面", f"画面に出ない項目 {len(missing)}個: {'・'.join(missing[:8])}"
                         + ("…" if len(missing) > 8 else ""))
    cfg = load_settings()
    for key, default in DEFAULT_SETTINGS.items():
        if key in cfg and default is not None and cfg[key] is not None:
            if isinstance(default, bool) and not isinstance(cfg[key], bool):
                warn(f"設定[{key}]", f"真偽値のはずが {type(cfg[key]).__name__}")
            elif isinstance(default, (int, float)) and not isinstance(default, bool) \
                    and not isinstance(cfg[key], (int, float)):
                warn(f"設定[{key}]", f"数値のはずが {type(cfg[key]).__name__}")
    ok(f"既定 {len(DEFAULT_SETTINGS)}項目 / 画面に出る {len(shown)}項目")


def _internal_keys():
    try:
        from core.preferences import INTERNAL, SECRETS
        return set(INTERNAL) | set(SECRETS)
    except Exception:
        return set()


def check_routes():
    head(5, "画面とAPI")
    import app as appmod
    client = appmod.app.test_client()
    rules = [r for r in appmod.app.url_map.iter_rules()
             if "GET" in r.methods and not r.arguments
             and r.rule != "/static/<path:filename>"]
    pages, apis, bad = 0, 0, 0
    for rule in sorted(rules, key=lambda r: str(r.rule)):
        path = str(rule.rule)
        try:
            code = client.get(path).status_code
        except Exception as e:
            bad += 1
            ng(path, f"{type(e).__name__}: {e}")
            continue
        if code >= 500:
            bad += 1
            ng(path, f"HTTP {code}")
        elif code >= 400 and not path.startswith("/api/"):
            bad += 1
            ng(path, f"HTTP {code}（画面は開けるべき）")
        if path.startswith("/api/"):
            apis += 1
        else:
            pages += 1
    ok(f"画面 {pages}個 / API {apis}個 / 不具合 {bad}個"
       "（APIの400・404は引数が要るもの。異常ではありません）")


def check_cli():
    head(6, "CLI")
    import subprocess
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run([sys.executable, "cli.py", "--help"], cwd=root,
                         capture_output=True, text=True, check=False)
    if out.returncode != 0:
        ng("cli.py --help", out.stderr.strip()[:200])
        return
    text = out.stdout
    inside = text.split("{", 1)[1].split("}", 1)[0] if "{" in text else ""
    subs = [s.strip() for s in inside.split(",") if s.strip()]
    bad = 0
    for sub in subs:
        r = subprocess.run([sys.executable, "cli.py", sub, "--help"], cwd=root,
                           capture_output=True, text=True, check=False)
        if r.returncode != 0:
            bad += 1
            ng(f"cli.py {sub}", r.stderr.strip()[:160])
    ok(f"サブコマンド {len(subs)}個 / 不具合 {bad}個")


def check_version():
    head(7, "いま動いているコードの版")
    from core.version import build_info, stale_hint
    info = build_info()
    ok(info["label"])
    ok(f"実行フォルダ: {info['root']}")
    if info["from_zip"]:
        ok(f"ZIP配布（gitなし）。ソース更新 {info['source_at']}（{info['newest_file']}）")
    hint = stale_hint(info)
    if hint:
        warn("版", hint)


def main():
    print("抽出ロイド君1号 自己点検")
    for fn in (check_python, check_modules, check_modes, check_settings,
               check_routes, check_cli, check_version):
        try:
            fn()
        except Exception as e:                 # 点検自体の失敗も表に出す
            ng(fn.__name__, f"点検が失敗しました（{type(e).__name__}: {e}）")
    print()
    for line in _warn:
        print(f"  注意  {line}")
    for line in _ng:
        print(f"  NG    {line}")
    print()
    if _ng:
        print(f"NG {len(_ng)}件・注意 {len(_warn)}件")
        return 1
    print(f"NGなし・注意 {len(_warn)}件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
