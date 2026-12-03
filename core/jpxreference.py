"""公開ページの一覧・資料リンクを取得し、既存のJPX一括とは別に保存する。"""

import io
from urllib.parse import urljoin, urlsplit

import pandas as pd
from bs4 import BeautifulSoup
from lxml import etree

from .jpxsources import JPX_REFERENCE_SOURCES


def _links(element, url):
    destinations = {}
    for anchor in element.select("a[href]"):
        href = anchor["href"].strip()
        if not href or href.startswith("#"):
            continue
        resolved = urljoin(url, href)
        if urlsplit(resolved).scheme != "https":
            continue
        label = anchor.get_text(" ", strip=True)
        image = anchor.find("img")
        if not label and image:
            label = image.get("alt", "")
        destinations.setdefault(resolved, label)
    return destinations


def _parse_revisions(page, url):
    records = []
    for table in page.select("table"):
        for row in table.select("tr"):
            cells = row.find_all("td", recursive=False)
            if len(cells) != 4 or not cells[1].get_text(strip=True):
                continue
            published, title, summary, comparison = cells
            records.append({
                "公表日": published.get_text(" ", strip=True),
                "内容": title.get_text(" ", strip=True),
                "概要URL": "\n".join(_links(summary, url)),
                "新旧対照表URL": "\n".join(_links(comparison, url)),
            })
    return pd.DataFrame(records)


def _parse_directory(page, url, kind):
    records = []
    if kind == "rules":
        for entry in page.select("dd"):
            for link, title in _links(entry, url).items():
                if "/jpx/rule/" in urlsplit(link).path:
                    records.append({"名称": title, "掲載文": entry.get_text(" ", strip=True), "URL": link})
    elif kind == "institutional":
        for card in page.select(".column3-box-subIn"):
            note = card.select_one(".column-note")
            for link, title in _links(card, url).items():
                records.append({"名称": title, "掲載文": note.get_text(" ", strip=True) if note else "", "URL": link})
    else:
        for link, title in _links(page, url).items():
            if urlsplit(link).hostname == "jpxsystem.com":
                records.append({"名称": title, "URL": link})
    return pd.DataFrame(records).drop_duplicates()


def _parse_site_menu(raw, url):
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(raw, parser)
    if root.tag != "menu_list" or root.getroottree().docinfo.doctype:
        raise ValueError("JPXサイトメニューのXML形式が不正です")
    records = []
    for section in root.findall("menu"):
        category = (section.findtext("second_name") or "").strip()
        for node, level, prefix in [
            (section, 2, "second"),
            *((child, 3, "third") for child in section.findall("menu_list/menu")),
        ]:
            title = (node.findtext(f"{prefix}_name") or "").strip()
            href = (node.findtext(f"{prefix}_url") or "").strip()
            link = urljoin(url, href)
            if title and href.startswith("/") and urlsplit(link).netloc == urlsplit(url).netloc:
                records.append({"階層": level, "分類": category, "項目": title, "URL": link})
    return pd.DataFrame(records)


def parse(raw, mode):
    label, url, kind = JPX_REFERENCE_SOURCES[mode]
    if kind == "menu":
        return {label: _parse_site_menu(raw, url)}
    page = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    if kind == "revision":
        return {label: _parse_revisions(page, url)}
    if kind in {"rules", "institutional"}:
        return {label: _parse_directory(page, url, kind)}

    payload = {}
    headers = ("証券会社名",) if kind == "rfq" else ("コード",)
    for table in page.select("table"):
        first_row = table.find("tr")
        if first_row is None or not all(h in first_row.get_text(" ", strip=True) for h in headers):
            continue
        frame = pd.read_html(io.StringIO(str(table)), flavor="lxml")[0]
        if isinstance(frame.columns, pd.MultiIndex):
            frame.columns = ["_".join(dict.fromkeys(str(part) for part in col
                                                   if not str(part).startswith("Unnamed")))
                             for col in frame.columns]
        name = label if not payload else f"{label}_{len(payload) + 1}"
        payload[name] = frame
    if kind == "listing":
        archive_links = [
            {"年": option.get_text(" ", strip=True), "URL": destination}
            for option in page.select("select.backnumber option[value]")
            if (destination := urljoin(url, option["value"].strip())) != url
            and option["value"].strip()
            and urlsplit(destination).scheme == "https"
            and urlsplit(destination).netloc == urlsplit(url).netloc
            and urlsplit(destination).path.startswith(urlsplit(url).path.rsplit("/", 1)[0] + "/")
        ]
        if archive_links:
            payload[f"{label}_過去年"] = pd.DataFrame(archive_links).drop_duplicates()
        links = [
            {"掲載行": row.get_text(" ", strip=True), "名称": title, "URL": link}
            for row in page.select("table tr")
            for link, title in _links(row, url).items()
        ]
        if links:
            payload[f"{label}_資料"] = pd.DataFrame(links).drop_duplicates()
    if kind == "rfq":
        payload[f"{label}_資料"] = _parse_directory(page, url, kind)
    return payload


def fetch(job):
    from .bulk import _get, _save_raw

    label, url, kind = JPX_REFERENCE_SOURCES[job.mode]
    extension = ".xml" if kind == "menu" else ".html"
    if job.stop_flag.is_set():
        return {}
    raw = _get(url)
    try:
        payload = {name: df for name, df in parse(raw, job.mode).items() if not df.empty}
    except Exception:
        _save_raw(job.mode, label, extension, raw, 0)
        raise
    job.rows = sum(len(df) for df in payload.values())
    _save_raw(job.mode, label, extension, raw, job.rows)
    if not payload:
        raise ValueError(f"{label}: 公開ページから対象データを抽出できませんでした")
    for name, frame in payload.items():
        frame["取得元URL"] = url
        _save_raw(job.mode, name, ".csv", frame.to_csv(index=False).encode("utf-8-sig"), len(frame))
        job.log("success", f"{name}: {len(frame)} 行")
    return payload
