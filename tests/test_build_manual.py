"""取説（README.md から作る /manual・docs/manual.html）の、ページの中のリンク（KI-30）。

README の目次のリンクは GitHub と同じ見出しの名前（#理念 など）を使う。取説の見出しにも同じ名前の
飛び先を置き、ページの中のリンクは新しいタブで開かないことを確かめる。ファイルは書かない。
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_manual as bm  # noqa: E402


def _ids(html):
    return re.findall(r'id="([^"]+)"', html)


def _hrefs(html):
    return re.findall(r'href="#([^"]+)"', html)


def _generated():
    """build() と同じ組み立てで、サイドバーと本文の HTML を作る（書き出さない）。"""
    sections = bm.md_to_sections((ROOT / "README.md").read_text(encoding="utf-8"))
    nav = "".join('<a href="#%s" data-t="%s"></a>' % (sid, sid) for _, sid, _ in sections)
    content = "".join("".join(body) for _, _, body in sections)
    return nav, content


def test_slug_is_the_same_as_github():
    # 2026-12-20 に GitHub が README に付けた飛び先（user-content-…）から写した
    cases = {
        "抽出ロイド君1号（Quant Sniper Engine PRO）": "抽出ロイド君1号quant-sniper-engine-pro",
        "理念": "理念",
        "株券等貸借 週間（日証協）― モード `kabutaiw`": "株券等貸借-週間日証協-モード-kabutaiw",
        "エリオット波動（詳しい判定）― モード `ewscan` / `/technical`": "エリオット波動詳しい判定-モード-ewscan--technical",
        "RSSを探す（モード `feedfind`・既定オフ）": "rssを探すモード-feedfind既定オフ",
        "起動・終了・点検（start_all.bat など）": "起動終了点検start_allbat-など",
        "Alpha Vantage API（alphav モード）": "alpha-vantage-apialphav-モード",
        "開示・国の統計・夜間の先物（API）": "開示国の統計夜間の先物api",
    }
    for text, want in cases.items():
        assert bm.gh_slug(text) == want, text


def test_same_heading_twice_gets_a_number():
    slug = bm._Slugger()
    assert [slug("使い方"), slug("使い方"), slug("使い方")] == ["使い方", "使い方-1", "使い方-2"]


def test_every_in_page_link_has_a_target():
    nav, content = _generated()
    ids = set(_ids(nav + content))
    missing = [h for h in _hrefs(nav + content) if h not in ids]
    assert not missing, "飛び先の無いページの中のリンク: " + "、".join(missing[:10])
    assert len(_ids(content)) == len(set(_ids(content))), "見出しの飛び先が重なっている"


def test_readme_toc_links_are_in_the_manual():
    readme = re.sub(r"```.*?```", "", (ROOT / "README.md").read_text(encoding="utf-8"), flags=re.S)
    toc = re.findall(r"\]\(#([^)\s]+)\)", readme)
    assert toc, "README に目次のリンクが無い"
    _, content = _generated()
    ids = set(_ids(content))
    assert [t for t in toc if t not in ids] == []


def test_in_page_links_open_in_the_same_tab():
    assert bm._inline("[理念](#理念)") == '<a href="#理念">理念</a>'
    out = bm._inline("[FEATURES](docs/FEATURES.md)")
    assert 'target="_blank"' in out and 'rel="noopener"' in out
    _, content = _generated()
    assert not re.search(r'href="#[^"]*"[^>]*target=', content)


def test_intro_section_has_its_sidebar_target():
    nav, content = _generated()
    if 'data-t="sec-0"' in nav:
        assert 'id="sec-0"' in content


def test_committed_manual_files_have_no_dead_in_page_links():
    # README を直したら python tools/build_manual.py で作り直す。作り直し忘れもここで分かる
    for rel in ("docs/manual.html", "templates/_manual_body.html"):
        html = (ROOT / rel).read_text(encoding="utf-8")
        ids = set(_ids(html))
        missing = [h for h in _hrefs(html) if h not in ids]
        assert not missing, f"{rel} に飛び先の無いリンク: " + "、".join(missing[:10])


def test_manual_page_serves_the_anchors():
    from app import app
    page = app.test_client().get("/manual").get_data(as_text=True)
    assert 'id="理念"' in page and 'href="#理念"' in page
    assert not re.search(r'href="#理念"[^>]*target=', page)
