"""公開ページの一覧・資料リンクを取得し、既存のJPX一括とは別に保存する。"""

import io
import json
from datetime import datetime
from pathlib import Path, PurePosixPath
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


_JSCC_SIGNATURES = {".pdf": b"%PDF-", ".xlsx": b"PK\x03\x04",
                    ".xls": bytes.fromhex("D0CF11E0A1B11AE1"), ".zip": b"PK\x03\x04"}


def _parse_jscc(page, url, kind):
    records = []
    for table_no, table in enumerate(page.select("table"), start=1):
        heading = table.find_previous(["h2", "h3", "h4"])
        section = heading.get_text(" ", strip=True) if heading else f"表 {table_no}"
        for row in table.select("tr"):
            cells = row.find_all("td", recursive=False)
            if not cells:
                continue
            item = cells[0].get_text(" ", strip=True)
            if kind == "jscc_notices" and len(cells) >= 2:
                title = cells[1].get_text(" ", strip=True)
                if item and title:
                    records.append({"区分": section, "日付": item, "お知らせ": title,
                                    "URL": "\n".join(_links(cells[1], url))})
                continue
            for number, cell in enumerate(cells, start=1):
                for link in _links(cell, url):
                    dest = urlsplit(link)
                    name = PurePosixPath(dest.path).name
                    if (dest.netloc != "www.jpx.co.jp" or not dest.path.startswith("/jscc/")
                            or PurePosixPath(name).suffix.lower() not in _JSCC_SIGNATURES):
                        continue
                    records.append({"表番号": table_no, "資料欄": number, "区分": section, "掲載行": item,
                                    "資料名": name, "URL": link, "原本": ""})
    return pd.DataFrame(records).drop_duplicates()


def _save_jscc_latest(job, frame, fetch_bytes, save_raw):
    """各表の資料欄に並ぶ配布ファイルのうち、先頭のファイルを取得する。"""
    first = frame.drop_duplicates(subset=["表番号", "資料欄"])
    saved = {}
    for record in first.to_dict("records"):
        if job.stop_flag.is_set():
            break
        url = record["URL"]
        if url in saved:
            continue
        name = record["資料名"]
        suffix = PurePosixPath(name).suffix.lower()
        # 通信制限に当たった場合はこの取得ジョブをそこで止める。
        try:
            raw = fetch_bytes(url)
        except (OSError, RuntimeError) as exc:
            job.log("warn", f"{name}: 原本取得を中断しました: {exc}")
            break
        if not raw.startswith(_JSCC_SIGNATURES[suffix]):
            job.log("warn", f"{name}: 配布ファイルの形式を確認できませんでした")
            continue
        storage_name = f"{record['表番号']}_{record['資料欄']}_{name}"
        path = save_raw(job.mode, storage_name, suffix, raw, 0)
        saved[url] = PurePosixPath(path.replace("\\", "/")).name
    frame["原本"] = frame["URL"].map(saved).fillna("")


_ISSUE_COLUMNS = ("カテゴリ", "データ名", "内容", "掲載料金", "収録期間")


def _parse_portal_snapshot(raw, url):
    capture = json.loads(raw)
    data = capture.get("data", {}) if isinstance(capture, dict) else {}
    if not isinstance(data, dict) or not isinstance(data.get("basic"), dict) or not isinstance(data.get("dom"), dict):
        raise ValueError("PageDataExtractorのJSONを指定してください")
    page_url = urlsplit(data.get("basic", {}).get("url", ""))
    expected = urlsplit(url)
    if (page_url.scheme, page_url.netloc, page_url.path.rstrip("/")) != (
        expected.scheme, expected.netloc, expected.path
    ):
        raise ValueError("JPxData Portalの銘柄情報ページから保存したJSONを指定してください")
    try:
        captured_at = datetime.fromisoformat(capture.get("at", "")).isoformat()
    except (ValueError, TypeError):
        captured_at = ""
    records = []
    for table in data.get("dom", {}).get("tables", []):
        if not table or len(table[0]) != 12:
            continue
        header = table[0]
        if not all(isinstance(header[i], str) and token in header[i] for i, token in
                   enumerate(("Category", "DataName", "Contents", "Price", "HistoricalData"), 1)):
            continue
        for row in table[1:]:
            if len(row) != len(header) or not all(isinstance(cell, str) for cell in row[1:6]):
                continue
            values = [cell.strip() for cell in row[1:6]]
            if not values[0] or not values[1]:
                continue
            values = ["'" + value if value.startswith(("=", "+", "-", "@")) else value for value in values]
            records.append({**dict(zip(_ISSUE_COLUMNS, values)), "記録日時": captured_at})
    return pd.DataFrame(records).drop_duplicates()


def parse(raw, mode):
    label, url, kind = JPX_REFERENCE_SOURCES[mode]
    if kind == "menu":
        return {label: _parse_site_menu(raw, url)}
    if kind == "portal_snapshot":
        return {label: _parse_portal_snapshot(raw, url)}
    page = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    if kind.startswith("jscc_"):
        return {label: _parse_jscc(page, url, kind)}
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
    from .bulk import _GET_MAX_BYTES, _get, _save_raw

    label, url, kind = JPX_REFERENCE_SOURCES[job.mode]
    extension = ".xml" if kind == "menu" else ".html"
    if job.stop_flag.is_set():
        return {}
    snapshot = kind == "portal_snapshot"
    if snapshot:
        path = job.opts.get("jpxdata_catalog_path", "").strip()
        if not path:
            raise ValueError("設定で jpxdata_catalog_path に保存JSONのパスを指定してください")
        with Path(path).open("rb") as source:
            raw = source.read(_GET_MAX_BYTES + 1)
        if len(raw) > _GET_MAX_BYTES:
            raise ValueError("保存JSONが読み込み上限を超えています")
        payload = {name: df for name, df in parse(raw, job.mode).items() if not df.empty}
    else:
        raw = _get(url)
        try:
            payload = {name: df for name, df in parse(raw, job.mode).items() if not df.empty}
        except Exception:
            _save_raw(job.mode, label, extension, raw, 0)
            raise
    job.rows = sum(len(df) for df in payload.values())
    if not snapshot:
        _save_raw(job.mode, label, extension, raw, job.rows)
    if not payload:
        # 例外で落とすと画面に Traceback が出るだけで、何が起きたか分かりにくい。
        # 取得記録に「失敗」として残し、理由を表にして返す
        from . import manifest
        why = "ページは開けたが、資料の表が見つからない（ページの作りが変わった可能性）"
        job.log("error", f"{label}: {why}（{url}）")
        manifest.failed(label, reason=why, url=url, source=job.mode)
        return {label: pd.DataFrame([{"エラー": why, "URL": url}])}
    for name, frame in payload.items():
        if kind == "jscc_files":
            try:
                _save_jscc_latest(job, frame, _get, _save_raw)
            except (OSError, RuntimeError) as exc:
                job.log("warn", f"原本の取得を中断しました。配布リンク一覧は保存します: {exc}")
        frame["取得元URL"] = url
        _save_raw(job.mode, name, ".csv", frame.to_csv(index=False).encode("utf-8-sig"), len(frame))
        job.log("success", f"{name}: {len(frame)} 行")
    return payload
