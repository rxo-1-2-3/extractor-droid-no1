"""Read published limits from supported JPX market notices, without inferring prices."""

from datetime import date, timedelta
from decimal import Decimal
import re
import unicodedata


FEED = "https://www.jpx.co.jp/rss/markets_news.xml"
_ARTICLE = re.compile(r"https://www\.jpx\.co\.jp/news/1030/(20\d{2})(\d{2})(\d{2})-\d{2}\.html")
_TITLE = re.compile(r"制限値幅の拡大\s*:\s*([1-9]\d*)\s*銘柄")
_CODE = re.compile(r"\(\s*コード\s*[:：]?\s*(\d{3}[0-9A-Z])\s*\)")
_DATE = re.compile(r"翌営業日\s*\(\s*(?:(\d{1,2})\s*月\s*)?(\d{1,2})\s*日\s*\)")
_NUMBER = r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*円"
_PRICES = re.compile(r"基準値段\s*:\s*" + _NUMBER + r"\s*[,、]\s*ストップ高\s*:\s*" +
                     _NUMBER + r"\s*[,、]\s*ストップ安\s*:\s*" + _NUMBER)


def _text(value):
    return unicodedata.normalize("NFKC", value).strip()


def parse_notice(raw, url, expected_count, holidays=None):
    from lxml import etree, html
    from .utils import is_business_day

    article = _ARTICLE.fullmatch(url)
    if not article:
        raise ValueError("JPX告示のURL形式が対象外です")
    published = date(*map(int, article.groups()))
    effective = published + timedelta(days=1)
    while not is_business_day(effective, holidays):
        effective += timedelta(days=1)

    try:
        root = html.fromstring(raw.decode("utf-8-sig"))
    except (etree.LxmlError, UnicodeError) as exc:
        raise ValueError("公式告示のHTMLを読み取れません") from exc
    visible = _text(" ".join(root.xpath("//body//text()[not(ancestor::script or ancestor::style)]")))
    start = _CODE.search(visible)
    if not start:
        raise ValueError("銘柄コードを読み取れません")
    date_fields = _DATE.findall(visible[:start.start()])
    if len(date_fields) != 1:
        raise ValueError("告示の適用日を一意に確認できません")
    month, day = date_fields[0]
    if int(day) != effective.day or (month and int(month) != effective.month):
        raise ValueError("告示の適用日が翌営業日と一致しません")

    matched = list(_CODE.finditer(visible))
    out = {}
    for index, code in enumerate(matched):
        end = matched[index + 1].start() if index + 1 < len(matched) else len(visible)
        groups = _PRICES.findall(visible[code.end():end])
        if len(groups) != 1:
            raise ValueError(f"{code[1]}の公式価格を一意に確認できません")
        base, upper, lower = (Decimal(raw_price.replace(",", "")) for raw_price in groups[0])
        if not 0 < lower < base < upper:
            raise ValueError(f"{code[1]}の公式価格が不正です")
        out[(effective.isoformat(), code[1])] = {
            "基準値段": float(base), "ストップ高": float(upper), "ストップ安": float(lower), "告示URL": url,
        }
    if len(out) != expected_count or len(matched) != expected_count:
        raise ValueError("告示の銘柄数と価格の件数が一致しません")
    return out


def fetch_limits(get, today, holidays=None, stop_flag=None):
    """Fetch recent notices serially. Reject incomplete or conflicting automatic results."""
    from .watch import parse_updates

    entries = parse_updates(get(FEED))
    if not entries:
        raise ValueError("JPXニュースRSSを読み取れません")
    lower = today - timedelta(days=7)
    selected = {}
    for entry in entries:
        title = _text(entry["title"])
        if "制限値幅" not in title or not any(word in title for word in ("拡大", "変更", "取消", "訂正")):
            continue
        try:
            published = date.fromisoformat(entry["date"])
        except ValueError as exc:
            raise ValueError("告示の公開日を確認できません") from exc
        if not lower <= published <= today:
            continue
        pattern = _TITLE.fullmatch(title)
        article = _ARTICLE.fullmatch(entry["url"])
        if not pattern or not article or date(*map(int, article.groups())) != published:
            raise ValueError(f"公式値を安全に採用できない告示があります: {title}")
        selected[entry["url"]] = int(pattern[1])
    if len(selected) > 8:
        raise ValueError("対象のJPX告示が取得上限8件を超えています")

    result = {}
    for url, count in selected.items():
        if stop_flag is not None and stop_flag.is_set():
            raise ValueError("JPX告示の取得を中断しました")
        for key, row in parse_notice(get(url), url, count, holidays).items():
            old = result.get(key)
            if old and any(old[field] != row[field] for field in ("基準値段", "ストップ高", "ストップ安")):
                raise ValueError(f"同一日・銘柄のJPX告示が矛盾しています: {key}")
            result[key] = row
    return result
