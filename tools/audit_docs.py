"""コードと README・画面の突き合わせ。記載漏れと「画面に出ていない機能」を探す。

目で追うと必ず取りこぼすので、次を機械的に照合する。

  A. core/ の各モジュール  → README に出てくるか
  B. MODES の各モード      → README / 画面（一括抽出のボタン）に出るか
  C. DEFAULT_SETTINGS の各項目 → 設定画面に出るか / 説明があるか / README にあるか
  D. Flask の各ページ      → 画面のどこかからリンクされているか / README にあるか
  E. 各API                 → README か取説にあるか
  F. templates/ の各ファイル → どこかから参照されているか
  G. tools/ の各スクリプト  → README にあるか

使い方:
  python tools/audit_docs.py            … 要約だけ
  python tools/audit_docs.py --full     … 全件並べる
  python tools/audit_docs.py --json     … 機械で読む形
"""

import ast
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

README = (ROOT / "README.md").read_text(encoding="utf-8")
MANUAL = ""
_m = ROOT / "templates" / "_manual_body.html"
if _m.exists():
    MANUAL = _m.read_text(encoding="utf-8")

# 画面のテンプレートを全部つないだもの（リンクや文言を探す用）
TPL = {str(p.relative_to(ROOT / "templates")): p.read_text(encoding="utf-8", errors="ignore")
       for p in (ROOT / "templates").rglob("*.html")}
TPL_ALL = "\n".join(TPL.values())
JS_ALL = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                  for p in (ROOT / "static").glob("*.js"))
SCREEN = TPL_ALL + "\n" + JS_ALL

PY_ALL = {}
for p in list((ROOT / "core").glob("*.py")) + [ROOT / "app.py", ROOT / "cli.py"]:
    PY_ALL[str(p.relative_to(ROOT))] = p.read_text(encoding="utf-8", errors="ignore")
PY_TEXT = "\n".join(PY_ALL.values())


def in_readme(*words):
    return any(w in README for w in words if w)


def in_manual(*words):
    return any(w in MANUAL for w in words if w)


def in_screen(*words):
    return any(w in SCREEN for w in words if w)


# ── A. core/ のモジュール ────────────────────────────────────────────────
def _import_graph():
    """どのモジュールがどこから import されているか。AST で辿る。

    正規表現だと `from . import x, y` や `import core.x as z` を取りこぼして、
    生きているモジュールを「使われていない」と誤判定する。
    """
    mods = {p.stem for p in (ROOT / "core").glob("*.py")} - {"__init__"}
    files = (list((ROOT / "core").glob("*.py")) + [ROOT / "app.py", ROOT / "cli.py"]
             + list((ROOT / "tools").glob("*.py")) + list((ROOT / "tests").glob("*.py")))
    used = {}
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            names = []
            if isinstance(n, ast.Import):
                names = [a.name.split(".")[-1] for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                if n.module:
                    names.append(n.module.split(".")[-1])
                names += [a.name for a in n.names]
            for nm in names:
                if nm in mods and f.stem != nm:
                    used.setdefault(nm, set()).add(str(f.relative_to(ROOT)))
    return used


def audit_readme_ghosts():
    """READMEが名前を挙げているのに実在しないファイル。

    消したファイルの記載が残ると、次に読む人が探して見つからず混乱する。
    「READMEに無いファイル」だけ見ていると、この向きの抜けを取りこぼす。
    """
    # 引用（> で始まる行）は「以前こうだった」という訂正の覚書なので、
    # 消したファイルの名前が出てきて当然。検査からは外す。
    body = "\n".join(l for l in README.splitlines() if not l.lstrip().startswith(">"))
    out = []
    for path in sorted(set(re.findall(r"`((?:core|tools|templates|static)/[\w./-]+)`", body))):
        out.append({"path": path, "exists": (ROOT / path).exists()})
    return out


def audit_modules():
    used = _import_graph()
    out = []
    for path in sorted((ROOT / "core").glob("*.py")):
        if path.name == "__init__.py":
            continue
        stem = path.stem
        src = path.read_text(encoding="utf-8", errors="ignore")
        doc = ast.get_docstring(ast.parse(src)) or ""
        where = used.get(stem, set())
        # 本体（core/ app.py cli.py）から使われているか。
        # テストと tools からしか使われていないものは「繋がっていない」。
        live = any(not (w.startswith("tests") or w.startswith("tools")) for w in where)
        out.append({
            "file": f"core/{stem}.py",
            "lines": len(src.splitlines()),
            "doc": doc.splitlines()[0] if doc else "",
            "in_readme": in_readme(f"core/{stem}.py", f"`{stem}`"),
            "imported": live,
        })
    return out


# ── B. モード ────────────────────────────────────────────────────────────
def audit_modes():
    from core.settings import DEFAULT_SETTINGS, MODES
    out = []
    for key, meta in MODES.items():
        gate = meta.get("gate")
        out.append({
            "mode": key,
            "label": meta["label"],
            "engine": meta.get("engine", ""),
            "gate": gate or "",
            "gate_default": DEFAULT_SETTINGS.get(gate) if gate else None,
            "in_readme": in_readme(f"`{key}`", f"（{key}）", f"({key})", meta["label"]),
            "readme_label": meta["label"] in README,
            "in_manual": in_manual(f"<code>{key}</code>", f"（{key}）", meta["label"]),
            # 画面は BOOT.modes から組み立てるので、個別の文字列は無い。
            # ゲートが設定に無いと画面に出せないので、そこを見る。
            "gate_known": (gate in DEFAULT_SETTINGS) if gate else True,
        })
    return out


# ── C. 設定 ──────────────────────────────────────────────────────────────
def audit_settings():
    from core.preferences import HELP, INTERNAL, settings_fields
    from core.settings import DEFAULT_SETTINGS
    shown = {f["key"] for fs in settings_fields().values() for f in fs}
    out = []
    for key in DEFAULT_SETTINGS:
        has_help = bool(HELP.get(key))
        in_rm = f"`{key}`" in README or key in README
        out.append({
            "key": key,
            "shown": key in shown,
            "internal": key in INTERNAL,
            "has_help": has_help,
            "in_readme": in_rm,
            # どちらかに書いてあれば調べようがある。両方無いのが本当の抜け。
            "explained": has_help or in_rm,
            "in_manual": f"<code>{key}</code>" in MANUAL,
        })
    return out


# ── D. ページ ────────────────────────────────────────────────────────────
def _is_redirect(appmod, endpoint):
    """その画面が転送するだけか（旧URLの引っ越し先案内）。"""
    fn = appmod.app.view_functions.get(endpoint)
    try:
        import inspect
        return "redirect(" in inspect.getsource(fn)
    except (OSError, TypeError):
        return False


def _reachable():
    """画面から辿れるURLの集合。

    ナビは TAB_LINKS（Python側）から組み立てるので、テンプレートの href を
    見るだけでは足りない。href="{{ href }}" のような Jinja 変数経由のリンクも
    あるため、テンプレートに直書きされた文字列リテラルも拾う。
    """
    from core.preferences import TAB_LINKS
    urls = set(TAB_LINKS.values())
    urls |= set(re.findall(r'href=["\']([^"\'#?{]+)', SCREEN))
    urls |= set(re.findall(r'location(?:\.href)?\s*=\s*["\']([^"\'?]+)', SCREEN))
    urls |= set(re.findall(r'window\.open\(["\']([^"\'?]+)', SCREEN))
    # Jinja のループで URL をリテラル配列に書いているもの（_data_subnav.html など）
    urls |= set(re.findall(r"'(/[a-z0-9\-/]+)'", SCREEN))
    return urls


def audit_pages():
    import app as appmod
    reach = _reachable()
    # 同じ関数に複数のURLが付いている場合、どれか1つが辿れれば辿れる扱い
    by_endpoint = {}
    for rule in appmod.app.url_map.iter_rules():
        by_endpoint.setdefault(rule.endpoint, []).append(str(rule))
    out = []
    for rule in appmod.app.url_map.iter_rules():
        path = str(rule)
        if path.startswith("/api/") or path.startswith("/static") or "<" in path:
            continue
        if "GET" not in rule.methods:
            continue
        out.append({
            "path": path,
            "endpoint": rule.endpoint,
            # 画面のどこかから辿れるか（href かJSの遷移）
            # 別名URL（/stock と /stock-dl のように同じ関数）はどれか1つで足りる。
            # 転送するだけの旧URLは、ナビに出さないのが正しいので対象外。
            "linked": (any(u in reach for u in by_endpoint.get(rule.endpoint, [path]))
                       or _is_redirect(appmod, rule.endpoint)),
            "in_readme": path in README,
            "in_manual": path in MANUAL,
        })
    return sorted(out, key=lambda r: r["path"])


# ── E. API ───────────────────────────────────────────────────────────────
def audit_apis():
    import app as appmod
    out = []
    for rule in appmod.app.url_map.iter_rules():
        path = str(rule)
        if not path.startswith("/api/"):
            continue
        base = re.sub(r"<[^>]+>", "", path).rstrip("/")
        out.append({
            "path": path,
            "methods": sorted(rule.methods - {"HEAD", "OPTIONS"}),
            "used_by_screen": in_screen(base),
            "in_readme": base in README,
            "in_manual": base in MANUAL,
        })
    return sorted(out, key=lambda r: r["path"])


# ── F. テンプレート ──────────────────────────────────────────────────────
def audit_templates():
    out = []
    for name in sorted(TPL):
        referenced = (f'"{name}"' in PY_TEXT or f"'{name}'" in PY_TEXT
                      or f'"{name}"' in TPL_ALL or f"'{name}'" in TPL_ALL
                      or f'extends "{name}"' in TPL_ALL
                      or f'include "{name}"' in TPL_ALL)
        out.append({"file": f"templates/{name}",
                    "lines": len(TPL[name].splitlines()),
                    "referenced": referenced})
    return out


# ── G. tools/ ────────────────────────────────────────────────────────────
def audit_tools():
    out = []
    for path in sorted((ROOT / "tools").glob("*.py")):
        if path.name == "__init__.py":
            continue
        src = path.read_text(encoding="utf-8", errors="ignore")
        doc = ast.get_docstring(ast.parse(src)) or ""
        out.append({"file": f"tools/{path.name}",
                    "doc": doc.splitlines()[0] if doc else "",
                    "in_readme": f"tools/{path.name}" in README,
                    "in_manual": f"tools/{path.name}" in MANUAL})
    return out


SECTIONS = [
    ("A. core/ のモジュール", audit_modules, "file",
     [("in_readme", "READMEに無い"), ("imported", "どこからも使われていない")]),
    ("B. モード", audit_modes, "mode",
     [("in_readme", "READMEに無い"), ("gate_known", "ゲートが設定に無い（画面に出せない）")]),
    ("C. 設定", audit_settings, "key",
     [("shown", "設定画面に出ない"),
      ("explained", "画面にもREADMEにも説明が無い（本当の抜け）"),
      ("has_help", "画面に説明が無い（READMEには有る）"),
      ("in_readme", "READMEに無い（画面の説明は有る）")]),
    ("D. ページ", audit_pages, "path",
     [("linked", "画面から辿れない"), ("in_readme", "READMEに無い")]),
    ("E. API", audit_apis, "path",
     [("used_by_screen", "画面から呼ばれていない"), ("in_readme", "READMEに無い")]),
    ("F. テンプレート", audit_templates, "file",
     [("referenced", "どこからも参照されていない")]),
    ("G. tools/", audit_tools, "file",
     [("in_readme", "READMEに無い")]),
    ("H. READMEが挙げるファイル", audit_readme_ghosts, "path",
     [("exists", "READMEに書いてあるが実在しない")]),
]


def main():
    full = "--full" in sys.argv
    as_json = "--json" in sys.argv
    data = {}
    for title, fn, key, checks in SECTIONS:
        data[title] = fn()
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return 0

    total_miss = 0
    for title, fn, key, checks in SECTIONS:
        rows = data[title]
        print(f"\n{'=' * 70}\n{title}（{len(rows)}件）\n{'=' * 70}")
        for field, label in checks:
            # 内部用の設定は、画面に出ないのも説明が無いのも正しいので除く
            bad = [r for r in rows if not r.get(field)
                   and not (r.get("internal")
                            and field in ("shown", "explained", "has_help", "in_readme"))]
            total_miss += len(bad)
            mark = "OK" if not bad else f"{len(bad)}件"
            print(f"  [{mark:>5}] {label}")
            if bad:
                show = bad if full else bad[:25]
                for r in show:
                    extra = ""
                    if "lines" in r:
                        extra = f"  ({r['lines']}行)"
                    if r.get("label"):
                        extra = f"  {r['label']}"
                    print(f"          - {r[key]}{extra}")
                if len(bad) > len(show):
                    print(f"          … ほか{len(bad) - len(show)}件（--full で全部）")
    print(f"\n{'=' * 70}\n要確認 合計 {total_miss} 件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
