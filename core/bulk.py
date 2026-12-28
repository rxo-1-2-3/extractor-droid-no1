# -*- coding: utf-8 -*-
"""
一括ダウンロード系。理念2：公式が配布しているファイルはスクレイピングせず直接取る。

  taisyaku : 日本証券金融（貸借残高・品貸料率・制限措置）
  jpx      : 日本取引所グループ（空売り規制・信用取引残高表）
  pts      : Japannext PTS（公開JSからランキングを自前計算）
"""

import hashlib
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from html.parser import HTMLParser
import http.cookiejar

import pandas as pd

from . import manifest as _manifest
from . import marketdate as _marketdate
from . import store


def _current_job():
    from . import jobs
    return jobs.get_current()


def _note_error_url(url, reason, source=None):
    """失敗した実URLを、いま動いているジョブに控える（赤文字→クリック調査用）。ジョブ外なら何もしない。"""
    try:
        from . import jobs
        j = jobs.get_current()
        if j is not None:
            j.note_error_url(url, reason, source)
    except Exception:
        pass

from .jquote import fetch_jquote, fetch_jquote_detail
from .ychart import fetch_ychart
from .yminute import fetch_yminute
from .jquants import fetch_jquants
from .settings import RAW_DIR, UA
from .utils import clean_file_stem, safe_sheet_name, to_num

HEADERS = {"User-Agent": UA}

# P0-04 アクセス間隔の一元管理：_get を通る全取得でホスト別に最低1.5秒を保証する（理念1）。
# 並列化はしない前提だが、どの経路から呼ばれても同一ホストへの開始間隔が詰まらないようにする。
# P1-04 入力検証：1ファイルの受信上限（ZIP爆弾・巨大ファイル防御）。
_HOST_LOCK = threading.Lock()
_HOST_LAST = {}
_HOST_MIN_INTERVAL = 1.5
_GET_MAX_BYTES = 120 * 1024 * 1024        # 受信(圧縮時)上限 120MB

# 展開爆弾対策（zip/xlsx）：圧縮前のサイズだけでは不十分なので、展開後の合計・単一・件数・圧縮比を検査する。
_ZIP_MAX_ENTRIES = 5000
_ZIP_MAX_TOTAL = 800 * 1024 * 1024        # 展開後合計 800MB
_ZIP_MAX_ONE = 300 * 1024 * 1024          # 単一エントリ 300MB
_ZIP_MAX_RATIO = 250                      # 圧縮比(展開後/圧縮時)上限


def _zip_bomb_guard(raw):
    """zip/xlsx をメモリ展開する前に、ヘッダ記載の展開後サイズ・件数・圧縮比を検査する。
    ヘッダは詐称され得るため、実読み出し側でも上限で打ち切ること。違反は RuntimeError。"""
    import zipfile
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        if len(infos) > _ZIP_MAX_ENTRIES:
            raise RuntimeError(f"ZIPエントリ過多({len(infos)}>{_ZIP_MAX_ENTRIES})")
        total_u = sum(i.file_size for i in infos)
        total_c = sum(i.compress_size for i in infos) or 1
        if total_u > _ZIP_MAX_TOTAL:
            raise RuntimeError(f"展開後合計が大きすぎ({total_u // 1024 // 1024}MB>{_ZIP_MAX_TOTAL // 1024 // 1024})")
        if any(i.file_size > _ZIP_MAX_ONE for i in infos):
            raise RuntimeError("展開後に巨大な単一エントリ")
        if total_u / total_c > _ZIP_MAX_RATIO:
            raise RuntimeError(f"圧縮比が異常({int(total_u / total_c)}:1>{_ZIP_MAX_RATIO})")


def _zip_safe_first_bytes(raw):
    """ガードを通した上でZIP先頭エントリを安全に読む。実読み出しも上限で打ち切る（ヘッダ詐称対策）。"""
    import zipfile
    _zip_bomb_guard(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        if not names:
            raise RuntimeError("ZIPが空です")
        with z.open(names[0]) as fh:
            data = fh.read(_ZIP_MAX_ONE + 1)
        if len(data) > _ZIP_MAX_ONE:
            raise RuntimeError("展開サイズが単一上限を超過")
        return data


def _throttle(url):
    """ホスト別に最低 _HOST_MIN_INTERVAL 秒の開始間隔を空ける（P0-04）。"""
    host = urllib.parse.urlparse(url).hostname or ""
    with _HOST_LOCK:
        now = time.time()
        wait = max(0.0, _HOST_MIN_INTERVAL - (now - _HOST_LAST.get(host, 0.0)))
        _HOST_LAST[host] = now + wait       # 次回のために予約（連続呼び出しが詰まらない）
    if wait > 0:
        time.sleep(wait)


# P1-05 任意URL(/api/fetch-url)のSSRF対策：ホスト名をDNS解決し、内部/プライベート宛を拒否する。
#  リダイレクトは自動追従せず1ホップずつ検証して追う（公開→内部への踏み台を防ぐ）。
def _embedded_ipv4(a):
    """IPv6アドレスに埋め込まれたIPv4を取り出す。無ければ None。

    ・::ffff:a.b.c.d    … IPv4射影アドレス
    ・64:ff9b::a.b.c.d  … NAT64/DNS64（RFC 6052の既定プレフィックス）。
      IPv6側から見える公開サイトのアドレスがこの形になる。下位32bitが本来のIPv4。
    """
    import ipaddress
    if a.version != 6:
        return None
    mapped = a.ipv4_mapped
    if mapped is not None:
        return mapped
    if a in ipaddress.IPv6Network("64:ff9b::/96"):
        return ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
    return None


def _is_public_ip(ip):
    """このIPへ繋いでよいか。内部/プライベート宛を拒否する。

    IPv4を埋め込んだIPv6は、埋め込まれたIPv4で判定する。
    NAT64(64:ff9b::/96)を Python は is_reserved と判定するため、そのまま弾くと
    DNS64環境では公開サイトにも繋がらない（quote.jpx.co.jp が
    64:ff9b::1241:9405 で返り、全モードが失敗した）。
    かといって範囲を素通しにすると 64:ff9b::7f00:1（=127.0.0.1）で内部へ
    届いてしまうので、中身のIPv4を取り出して同じ基準で判定する。
    6to4(2002::/16)・Teredo(2001::/32) も内部宛を包めるので中身を見る。
    """
    import ipaddress
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 6:
        embedded = _embedded_ipv4(a)
        if embedded is not None:
            return _is_public_ip(str(embedded))      # 実際の宛先はこのIPv4
        for v4 in (a.sixtofour, *(a.teredo or ())):
            if v4 is not None and not _is_public_ip(str(v4)):
                return False
    return not (a.is_private or a.is_loopback or a.is_link_local
                or a.is_reserved or a.is_multicast or a.is_unspecified)


def _assert_public_url(url):
    """http(s)のみ・解決先IPがすべてグローバルであることを保証。違反は ValueError。"""
    import socket
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https"):
        raise ValueError("http(s) のURLのみ許可します")
    host = p.hostname
    if not host:
        raise ValueError("ホスト名が不正です")
    port = p.port or (443 if p.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port)
    except OSError as e:
        raise ValueError(f"名前解決に失敗: {host} ({e})")
    ips = {i[4][0] for i in infos}
    bad = [ip for ip in ips if not _is_public_ip(ip)]
    if bad or not ips:
        raise ValueError(f"内部/プライベート宛へのアクセスは禁止: {host} -> {sorted(ips)}")
    return ips


def _pin_ip(ips):
    """検証済みIPから接続先を1つ選ぶ（IPv4優先。無ければIPv6）。"""
    v4 = sorted(ip for ip in ips if ":" not in ip)
    return v4[0] if v4 else sorted(ips)[0]


class _PublicHTTPError(RuntimeError):
    def __init__(self, status, retry_after):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after


def _retry_transient_get(read):
    """一時障害の場合だけ、元のGETを一度再試行する。"""
    try:
        return read()
    except urllib.error.HTTPError as e:
        if e.code not in (408, 500, 502, 503, 504) or (e.headers and e.headers.get("Retry-After")):
            raise
        e.close()
    except _PublicHTTPError as e:
        if e.status not in (408, 500, 502, 503, 504) or e.retry_after:
            raise
    except urllib.error.URLError as e:
        if not isinstance(e.reason, (TimeoutError, ConnectionError)):
            raise
    except (TimeoutError, ConnectionError):
        pass
    from .jobs import get_current
    job = get_current()
    if job is not None and job.stop_flag.is_set():
        raise RuntimeError("停止要求により再取得を中止")
    return read()


def fetch_public_url(url, timeout=30, max_hops=4, headers=None):
    try:
        return _retry_transient_get(lambda: _fetch_public_url(url, timeout, max_hops, headers))
    except Exception as e:
        _note_error_url(url, str(e))
        raise


def _fetch_public_url(url, timeout, max_hops, headers):
    """任意URLを安全に1回取得する。SSRF対策を『検証したIPに実際に接続する』ところまで徹底する。
    - http(s)のみ・解決先IP(v4/v6)が全てグローバルであることを検証（_assert_public_url）
    - 検証で得たIPへ**ピン留め接続**（検証後に別IPへ化けるDNSリバインディングを無効化）
    - httpsは server_hostname でSNI/証明書を元ホスト名に対して検証（IP接続でも正当性を担保）
    - 自動リダイレクト無効。Location は毎ホップ再検証して追う。受信サイズ上限。
    - プロキシは経由しない（プロキシ起点のSSRFを避けるため直結）。"""
    import http.client
    import socket
    import ssl

    for _ in range(max_hops):
        ips = _assert_public_url(url)         # 毎ホップ：http(s)＋全解決IPがグローバル
        p = urllib.parse.urlparse(url)
        host = p.hostname
        port = p.port or (443 if p.scheme == "https" else 80)
        ip = _pin_ip(ips)
        path = (p.path or "/") + (("?" + p.query) if p.query else "")
        _throttle(url)
        sock = socket.create_connection((ip, port), timeout=timeout)  # 検証したIPへ直結
        try:
            if p.scheme == "https":
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(sock, server_hostname=host)    # 証明書は元ホスト名で検証
            conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.sock = sock                  # ピン留め済みソケットを使わせる（再解決させない）
            conn.request("GET", path, headers={**HEADERS, **(headers or {}), "Host": host})
            res = conn.getresponse()
            status = res.status
            if status in (301, 302, 303, 307, 308):
                loc = res.getheader("Location")
                res.read(); conn.close()
                if not loc:
                    raise RuntimeError(f"リダイレクト先が不明({status})")
                url = urllib.parse.urljoin(url, loc)
                continue
            if status in (429, 403):
                ra = res.getheader("Retry-After")
                res.read(); conn.close()
                raise RuntimeError(f"アクセス制限({status})。Retry-After={ra or '不明'}")
            if status >= 400:
                retry_after = res.getheader("Retry-After")
                conn.close()
                raise _PublicHTTPError(status, retry_after)
            raw = res.read(_GET_MAX_BYTES + 1)
            conn.close()
            if len(raw) > _GET_MAX_BYTES:
                raise RuntimeError(f"受信サイズ上限超過のため中止: {url}")
            return raw
        finally:
            try:
                sock.close()
            except Exception:
                pass
    raise RuntimeError("リダイレクトが多すぎます（踏み台の疑い）")


def _get(url, timeout=20, referer=None):
    # Referer は「そのファイルが載っている自分のページ」を送るだけ（ブラウザと同じ挙動）。
    #  JPXの /automation/ 配下は Referer 無しだと「リファラを送信してください」エラーを返す。
    #  Cookie・IP偽装ではないので理念1には触れない（ODX/JAX でも同様に付けている既存実装あり）。
    hdr = {**HEADERS, "Referer": referer} if referer else HEADERS
    req = urllib.request.Request(url, headers=hdr)
    def read():
        _throttle(url)
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.read(_GET_MAX_BYTES + 1)

    try:
        raw = _retry_transient_get(read)
    except urllib.error.HTTPError as e:     # 429/403 はアクセス制限とみなし停止（理念1）
        if e.code in (429, 403):
            ra = e.headers.get("Retry-After") if e.headers else None
            _note_error_url(url, f"アクセス制限({e.code})")
            raise RuntimeError(f"アクセス制限({e.code})を検知。Retry-After={ra or '不明'}。取得を停止します")
        _note_error_url(url, f"HTTP {e.code}")
        raise
    except Exception as e:                  # タイムアウト・接続エラー等も実URLを控える
        _note_error_url(url, f"{type(e).__name__}: {str(e)[:80]}")
        raise
    if len(raw) > _GET_MAX_BYTES:           # P1-04：巨大ファイル防御
        _note_error_url(url, "受信サイズ上限超過")
        raise RuntimeError(f"受信サイズ上限({_GET_MAX_BYTES // 1024 // 1024}MB)超過のため中止: {url}")
    return raw


def _get_text(url, encoding="utf-8", timeout=20, bust=False):
    if bust:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}_t={int(time.time())}"
    return _get(url, timeout).decode(encoding, errors="ignore")


def _decode_csv(raw):
    """日本の公式CSVはShift_JISが多い。UTF-8優先で順に試す。"""
    for enc in ("utf-8-sig", "cp932", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace")


def _header_only(raw, ext=""):
    """見出し1行だけのCSV（その日は該当が無い日に配られる形）か。"""
    if not raw or (ext and str(ext).lower().lstrip(".") != "csv") or len(raw) > 4096:
        return False
    try:
        text = _decode_csv(raw)
    except Exception:
        return False
    lines = [ln for ln in text.splitlines() if ln.strip().strip(",")]
    return len(lines) == 1


def _same_content_warning(job, sheet, digest):
    """同じ取得の中で、中身が1バイトも違わないファイルが2つ出たら知らせる。

    実際に起きていたこと：
      ・jax_全銘柄_ナイト が jax_全銘柄_デイ と完全一致（夜間のデータが無い）
      ・jsda 債券関係 の 12/03 と 12/04 が完全一致（日付指定が効いていない）
    どちらも名前は違うのに中身は同じで、エラーも出ないので気づけない。
    ハッシュが衝突したときだけログに出す（取得は止めない。原本は両方残す）。
    """
    if job is None or not digest:
        return
    seen = getattr(job, "_raw_digests", None)
    if seen is None:
        seen = {}
        try:
            job._raw_digests = seen
        except Exception:
            return
    first = seen.get(digest)
    if first is None:
        seen[digest] = sheet
        return
    if first == sheet:
        return
    try:
        job.log("warn", f"中身が同一：『{sheet}』は『{first}』と1バイトも違いません。"
                        f"取得元が同じ内容を返している（URLの取り違えか、"
                        f"日付指定が効いていない）可能性があります")
    except Exception:
        pass


def _same_raw(d, stem, ext, raw, digest):
    """その日の原本（素の名前と、同じハッシュの版）から、中身が raw と同じものを返す。無ければ None。"""
    cands = [os.path.join(d, f"{stem}{ext}")]
    try:
        cands += sorted(os.path.join(d, n) for n in os.listdir(d)
                        if n.startswith(stem + "__") and n.endswith(f"_{digest[:8]}{ext}"))
    except OSError:
        pass
    for p in cands:
        try:
            if os.path.getsize(p) != len(raw):
                continue
            with open(p, "rb") as f:
                if f.read() == raw:
                    return p
        except OSError:
            continue
    return None


def _save_raw(source, sheet, ext, raw, rows, source_url=None, job=None, market_date="", market_date_from=""):
    """原本を保存する。P0-01：既存を上書きしない。
    同一内容なら再利用、内容が異なれば時刻+ハッシュで版を分けて両方残す。
    書き込みは tmp→fsync→rename の原子的確定で、途中停止でも壊れた原本を残さない。
    source_url は取得元URL（P1-01の来歴）。省略可。
    market_date は「何日の相場か」が分かっているときだけ渡す。省略すると中身・名前・URLから決める。
    market_date_from はその日付がどこで分かったか（相場日一覧の「日付の出どころ」）。"""
    on = date.today().isoformat()
    day, how = (market_date, market_date_from or "取得するときに指定した日付") if market_date else \
        _marketdate.find(sheet, url=source_url, raw=raw, ext=ext)
    _marketdate.note(job or _current_job(), "JPX株価" if source == "JPX株価" else sheet, day)
    d = os.path.join(RAW_DIR, on)
    os.makedirs(d, exist_ok=True)
    digest = hashlib.sha256(raw).hexdigest()        # P1-01：来歴にハッシュを残す
    if not _header_only(raw, ext):                  # 見出しだけのCSVは同じで当たり前
        _same_content_warning(job, sheet, digest)   # 名前違い・中身同じを見つける
    # 名前を整える（二重拡張子・元名の _csv 残留・末尾の _ ・空白・閉じ忘れ括弧）
    stem = clean_file_stem(f"{source}_{safe_sheet_name(sheet)}", ext)
    path = os.path.join(d, f"{stem}{ext}")
    if os.path.exists(path):
        # 同一内容＝再取得しただけ。参照のみ更新。素の名前だけでなく、同じハッシュの版も見る
        # （cache.find はその日のいちばん新しい版を返すので、読み直して保存し直すと
        #   同じ中身の版がもう1つ増えていた）。使った版は更新時刻を今にして「いちばん新しい」にする。
        same = _same_raw(d, stem, ext, raw, digest)
        if same:
            try:
                os.utime(same, None)
            except OSError:
                pass
            store.register_bulk_file(source, sheet, same, rows, on,
                                     sha256=digest, source_url=source_url)
            _manifest.record(same, kind="raw", source=source, sheet=sheet, rows=rows,
                             sha256=digest, url=source_url or "", reused=True,
                             market_date=day, market_date_from=how)
            return same
        base, e = os.path.splitext(path)            # 内容が違う＝別版。消さずに併存させる
        path = f"{base}__{time.strftime('%H%M%S')}_{digest[:8]}{e}"
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)                           # 原子的に確定
    store.register_bulk_file(source, sheet, path, rows, on,
                             sha256=digest, source_url=source_url)
    _manifest.record(path, kind="raw", source=source, sheet=sheet, rows=rows,
                     sha256=digest, url=source_url or "", market_date=day, market_date_from=how)
    return path


def _save_unparsed_page(source, sheet, raw, job=None):
    """ページは取れたのに表が読めなかったとき、そのページを残す（原因を後から確かめるため）。
    output/raw/<日付>/<取得先>_<シート名>_読めなかったページ.html。台帳・横結合には登録しない。"""
    try:
        d = os.path.join(RAW_DIR, date.today().isoformat())
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, f"{source}_{safe_sheet_name(sheet)}_読めなかったページ.html")
        if os.path.exists(path):
            base, e = os.path.splitext(path)
            path = f"{base}__{time.strftime('%H%M%S')}{e}"
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
        if job is not None:
            job.log("info", f"{sheet}: 表が読めなかったページを残しました（{os.path.basename(path)}）")
        return path
    except Exception as e:
        if job is not None:
            job.log("warn", f"{sheet}: 読めなかったページを残せませんでした（{e}）")
        return None


def _date_from_name(name):
    """ファイル名の YYYYMMDD（例 20261001_mtdaily.xlsx）を 2026-10-01 にする。無ければ None。"""
    m = re.search(r"(20\d{2})(\d{2})(\d{2})", str(name))
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def _save_parsed_csv(source, sheet, df, market_date=""):
    """解析済みの表（証券コード付き）を、merge が読めるCSVとしても保存・登録する。
    PDF原本は merge が読めないため、横結合マスターに載せたい表はここでCSV化する。"""
    on = date.today().isoformat()
    d = os.path.join(RAW_DIR, on)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{source}_{safe_sheet_name(sheet)}.csv")
    with open(path, "w", encoding="cp932", errors="replace", newline="") as f:
        df.to_csv(f, index=False)
    store.register_bulk_file(source, sheet, path, len(df), on)
    day, how = (market_date, "元のファイルの日付") if market_date else ("", "")
    if not day:
        with open(path, "rb") as f:
            day, how = _marketdate.find(sheet, raw=f.read(), ext=".csv")
    _manifest.record(path, kind="parsed", source=source, sheet=sheet, rows=len(df),
                     market_date=day, market_date_from=how)
    return path


# 個別銘柄信用取引残高表（mtdaily）の固定列レイアウト（0始まり列番号 → 列名）
# 注記行が約30行続いた後、「市場…コード…」の見出し行、英語副見出し行、以降データ。
# コード列は 4桁コード×10（例 44400=4440, 36560=3656）で入っている。
_MTDAILY_COLS = {
    5: "銘柄種別",
    8: "合計売残高", 9: "合計売残高_前日比", 10: "合計売残高_上場比",
    11: "合計買残高", 12: "合計買残高_前日比", 13: "合計買残高_上場比",
    14: "取組比率",
    15: "一般売残高", 16: "一般売残高_前日比",
    17: "制度売残高", 18: "制度売残高_前日比",
    19: "一般買残高", 20: "一般買残高_前日比",
    21: "制度買残高", 22: "制度買残高_前日比",
}


# 空売り残高（JPX 公衆縦覧・日次 YYYYMMDD_Short_Positions.xls）の見出し → 出力の列名。
# 見出しは日本語の行と英語の行の2段。日本語の行の文字で列を決める（列の位置は信じない）。
SHORT_POS_COLS = (
    ("計算年月日", "計算年月日"),
    ("銘柄コード", "銘柄コード"),
    ("銘柄名", "銘柄名"),
    ("商号・名称・氏名", "空売り者"),
    ("住所・所在地", "空売り者_住所"),
    ("委託者・投資一任契約の相手方の商号", "委託者"),
    ("委託者・投資一任契約の相手方の住所", "委託者_住所"),
    ("信託財産・運用財産の名称", "信託財産"),
    ("空売り残高割合", "空売り残高割合(%)"),
    ("空売り残高数量", "空売り残高数量"),
    ("空売り残高売買単位数", "空売り残高売買単位数"),
    ("直近計算年月日", "直近計算年月日"),
    ("直近空売り残高割合", "直近空売り残高割合(%)"),
    ("備考", "備考"),
)


def parse_short_positions(raw):
    """空売り残高（0.5%以上の報告）を 1報告1行の表にする。

    元の表は、銘柄名が日本語・英語の2列に分かれ、見出しも日英の2段。
    日付はExcelの日付、割合は 0.0174 のような小数（Excelの表示は 1.74%）。
    ここで 日付→YYYY-MM-DD、割合→%（1.74）、コード→文字（130A も崩さない）に揃える。
    英語の銘柄名は 銘柄名_英語 として残す（捨てない・理念3）。
    見出しが見つからなければ None（呼び出し側で汎用の読み方に任せる）。
    """
    from .utils import read_excel_frames
    try:
        df = read_excel_frames(raw, sheet_name=0, header=None, dtype=object)
    except Exception:
        return None
    hdr = None
    for i in range(min(len(df), 20)):
        cells = [str(v).strip() for v in df.iloc[i].tolist()]
        if "銘柄コード" in cells and any(c.startswith("計算年月日") for c in cells):
            hdr = i
            break
    if hdr is None:
        return None
    head = [str(v).replace("\n", "").strip() if pd.notna(v) else "" for v in df.iloc[hdr].tolist()]
    pub = ""
    for i in range(hdr):
        row = df.iloc[i].tolist()
        for j, v in enumerate(row):
            if isinstance(v, str) and v.startswith("公表年月日"):
                nxt = next((x for x in row[j + 1:] if pd.notna(x) and str(x).strip()), "")
                pub = _short_pos_date(nxt)
    used, where = set(), {}
    for key, name in SHORT_POS_COLS:
        for j, h in enumerate(head):
            if j in used or not h.startswith(key):
                continue
            # 「直近計算年月日」が「計算年月日」に吸われないよう、より長い見出しを先に避ける
            if key == "計算年月日" and h.startswith("直近"):
                continue
            where[name] = j
            used.add(j)
            break
    if "銘柄コード" not in where:
        return None
    en_col = where.get("銘柄名", -9) + 1
    body = df.iloc[hdr + 1:]
    out = []
    for _, r in body.iterrows():
        vals = r.tolist()
        code = _short_pos_code(vals[where["銘柄コード"]])
        if not code:
            continue                                     # 英語の見出し行・空行・注記
        rec = {"公表日": pub}
        for _, name in SHORT_POS_COLS:
            j = where.get(name)
            v = vals[j] if j is not None and j < len(vals) else None
            if name == "銘柄コード":
                v = code
            elif name.endswith("年月日"):
                v = _short_pos_date(v)
            elif name.endswith("(%)"):
                try:
                    v = round(float(v) * 100, 4)
                except (TypeError, ValueError):
                    v = None
            elif name in ("空売り残高数量", "空売り残高売買単位数"):
                try:
                    v = int(float(v))
                except (TypeError, ValueError):
                    v = None
            else:
                v = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
            rec[name] = v
            if name == "銘柄名":
                en = vals[en_col] if 0 <= en_col < len(vals) and en_col not in used else None
                rec["銘柄名_英語"] = "" if en is None or (isinstance(en, float) and pd.isna(en)) else str(en).strip()
        out.append(rec)
    return pd.DataFrame(out)


SHORT_POS_DAY_SHEET = "空売り残高_本日報告_銘柄別"


def summarize_short_positions(df):
    """空売り残高（1報告1行）を銘柄ごとに1行にまとめる。

    **その日のファイルに載った報告だけの集計**であって、その銘柄の空売り残高の総量ではない。
    日々のファイルは「その日に報告（新規・0.1%以上の増減・0.5%割れ）があった分」だけが載る。
    何か月も動いていない機関の残高はその日のファイルには出てこない。名前に「本日報告」と入れてある。
    同じ機関が委託者・信託財産ごとに別の行で出ることがあるので、件数と機関数を分けて出す。
    """
    if df is None or df.empty or "銘柄コード" not in df.columns:
        return None
    rows = []
    for code, g in df.groupby("銘柄コード", sort=False):
        ratio = pd.to_numeric(g["空売り残高割合(%)"], errors="coerce")
        prev = pd.to_numeric(g["直近空売り残高割合(%)"], errors="coerce")
        top = g.loc[ratio.idxmax()] if ratio.notna().any() else g.iloc[0]
        rows.append({
            "銘柄コード": code,
            "銘柄名": g["銘柄名"].iloc[0],
            "公表日": g["公表日"].iloc[0],
            "報告件数": len(g),
            "報告した機関数": g["空売り者"].nunique(),
            "割合の合計(%)": round(float(ratio.sum()), 4),
            "前回の割合の合計(%)": round(float(prev.sum()), 4),
            "前回比(ポイント)": round(float(ratio.sum() - prev.sum()), 4),
            "0.5%割れの報告": int((ratio < 0.5).sum()),
            "割合が最大の機関": top["空売り者"],
            "最大の割合(%)": None if pd.isna(top["空売り残高割合(%)"]) else float(top["空売り残高割合(%)"]),
            "最新の計算年月日": max(x for x in g["計算年月日"] if x) if any(g["計算年月日"]) else "",
        })
    out = pd.DataFrame(rows)
    return out.sort_values("割合の合計(%)", ascending=False).reset_index(drop=True)


def _shortpos_accumulate(job, payload, shortpos, fname):
    """今日の空売り残高を積み上げ（core/shortpos.py）、総量の表を足す。
    積み上げに失敗しても今日の表は出す（補助なので止めない）。"""
    try:
        from . import shortpos as sp
        path = (getattr(job, "opts", {}) or {}).get("shortpos_db") or None
        summ, hold, (start, last, nfiles) = sp.ingest_and_summarize(shortpos, fname, path)
        if not summ.empty:
            payload[sp.SUMMARY_SHEET] = summ          # 1銘柄1行 → JPXマスターにも載る
            payload[sp.HOLDERS_SHEET] = hold
        job.log("info", f"空売り残高を積み上げました（{start}〜{last}・{nfiles}ファイル）。"
                        f"今も残っている空売り {len(hold)} 件・{len(summ)} 銘柄。"
                        "積み上げを始める前から動いていない残高は入っていません"
                        "（tools/shortpos_backfill.py で過去1年分を読めます）")
    except Exception as e:
        job.log("warn", f"空売り残高の積み上げをスキップ（今日の表は出します）: {str(e)[:100]}")


ARB_SHEET = "裁定取引_日次"
ARB_FIRMS_SHEET = "裁定取引_取引参加者別"
_ARB_DATE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")
_ARB_MD = re.compile(r"(\d{1,2})月(\d{1,2})日")


def _arb_cells(row):
    return [(j, v) for j, v in enumerate(row) if v is not None and not (isinstance(v, float) and pd.isna(v))
            and str(v).strip()]


def _arb_nums(row, start):
    out = []
    for _, v in _arb_cells(row)[start:]:
        try:
            out.append(float(str(v).replace(",", "")))
        except ValueError:
            out.append(None)
    return out


def parse_arbitrage(raw):
    """裁定取引の日次の様式（YYMMDD.xls）を (日次1行, 取引参加者別) の2表にする。

    様式は表ではなく帳票なので、列の位置ではなく見出しの文字で探す。
      １．裁定取引に係る現物株式の売買（12月9日売買分） … 株数の行に 売付・買付（千株）
      ２．裁定取引に係る現物ポジション（12月9日現在）   … 株数・前日比の行に
                                                          売り(当限・翌限以降・合計)・買い(同)（千株）
      取引参加者別（売買高上位15社）… 証券会社名・売付株数・比率・買付株数・比率・合計・比率
    前日比の「▲」は Excel の表示形式で、値そのものは負の数で入っている。
    形が違えば None。
    """
    from .utils import read_excel_frames
    try:
        df = read_excel_frames(raw, sheet_name=0, header=None, dtype=object)
    except Exception:
        return None
    rows = [r.tolist() for _, r in df.iterrows()]
    text = lambda r: " ".join(str(v) for _, v in _arb_cells(r))      # noqa: E731
    pub = None
    for r in rows[:6]:
        m = _ARB_DATE.search(text(r))
        if m:
            pub = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
            break
    if pub is None:
        return None

    def _md(t):
        m = _ARB_MD.search(t)
        if not m:
            return ""
        mo, d = int(m.group(1)), int(m.group(2))
        y = pub[0] - 1 if mo > pub[1] else pub[0]            # 1月公表で12月分のとき
        return f"{y}-{mo:02d}-{d:02d}"

    sec1 = next((i for i, r in enumerate(rows) if "裁定取引に係る現物株式の売買（" in text(r)), None)
    sec2 = next((i for i, r in enumerate(rows) if "裁定取引に係る現物ポジション（" in text(r)), None)
    if sec1 is None or sec2 is None:
        return None
    rec = {"公表日": f"{pub[0]}-{pub[1]:02d}-{pub[2]:02d}",
           "売買日": _md(text(rows[sec1])), "ポジション基準日": _md(text(rows[sec2]))}
    shares = lambda a, b: next((r for r in rows[a:b] if text(r).replace("\u3000", "").startswith("株数")), None)  # noqa: E731
    r1 = shares(sec1, sec2)
    if r1 is None:
        return None
    n1 = _arb_nums(r1, 1)
    rec["現物売付(千株)"], rec["現物買付(千株)"] = (n1 + [None, None])[:2]
    r2 = shares(sec2, sec2 + 6)
    if r2 is None:
        return None
    cols = ["売りポジション_当限", "売りポジション_翌限以降", "売りポジション_合計",
            "買いポジション_当限", "買いポジション_翌限以降", "買いポジション_合計"]
    for c, v in zip(cols, (_arb_nums(r2, 1) + [None] * 6)[:6]):
        rec[f"{c}(千株)"] = v
    i2 = rows.index(r2)
    nxt = rows[i2 + 1] if i2 + 1 < len(rows) else []
    if "前日比" in text(nxt):
        for c, v in zip(cols, (_arb_nums(nxt, 1) + [None] * 6)[:6]):
            rec[f"{c}_前日比(千株)"] = v
    daily = pd.DataFrame([rec])

    firms = []
    h = next((i for i, r in enumerate(rows) if "証券会社名" in text(r)), None)
    if h is not None:
        for r in rows[h + 1:]:
            t = text(r)
            if not t or t.startswith("比率"):
                continue
            if t.startswith("（注）") or "Copyright" in t:
                break
            cells = _arb_cells(r)
            name = str(cells[0][1]).strip()
            if name in ("-", "－"):
                continue                                   # 15社に満たない空き行
            n = (_arb_nums(r, 1) + [None] * 6)[:6]
            firms.append({"売買日": _md(text(rows[sec1])), "証券会社名": name.replace("\u3000", ""),
                          "売付株数(千株)": n[0], "売付比率(%)": n[1], "買付株数(千株)": n[2],
                          "買付比率(%)": n[3], "合計(千株)": n[4], "合計比率(%)": n[5]})
    return daily, pd.DataFrame(firms)


def _short_pos_code(v):
    """1360.0 → '1360'、'604A' → '604A'。コードの形でなければ空。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    return s if re.fullmatch(r"\d{3}[0-9A-Z]", s) else ""


def _short_pos_date(v):
    """Excelの日付・'2026-12-09 00:00:00'・'2026/12/09' → '2026-12-09'。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip()
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s


def parse_mtdaily(raw_df):
    """個別銘柄信用取引残高表（多段ヘッダー）を 1銘柄1行の整形表にする。
    入力は header=None で読んだ DataFrame。証券コードは ×10 を戻す。"""
    import re as _re

    def _c(v):
        return "" if v is None else str(v).replace("\n", " ").strip()

    hdr = None
    for i in range(min(40, len(raw_df))):
        row = [_c(x) for x in raw_df.iloc[i].tolist()]
        if "市場" in row and "コード" in row:
            hdr = i
            break
    if hdr is None:
        return pd.DataFrame()

    rows = []
    for i in range(hdr + 1, len(raw_df)):
        r = [_c(x) for x in raw_df.iloc[i].tolist()]
        code_raw = r[6] if len(r) > 6 else ""
        m = _re.fullmatch(r"(\d{4,5})(?:\.0)?", code_raw)
        if not m:
            continue
        n = int(m.group(1))
        code = str(n // 10) if (n % 10 == 0 and n >= 1000) else str(n)   # ×10 を戻す
        if not _re.fullmatch(r"\d{3}[0-9A-Z]|\d{4}|\d{5}", code):
            continue
        rec = {"証券コード": code}
        for idx, name in _MTDAILY_COLS.items():
            rec[name] = r[idx] if len(r) > idx else None
        rows.append(rec)
    return pd.DataFrame(rows).drop_duplicates(subset=["証券コード"]) if rows else pd.DataFrame()


# P0-03 見出し候補のヒント語（公式CSVの列名によく出る語）。注記行の誤認を避けるために使う。
_CSV_HEAD_HINT = ("コード", "銘柄", "名称", "日付", "年月", "申込", "基準", "市場", "業種",
                  "区分", "数量", "株数", "価格", "残高", "売", "買", "比率", "単元", "順位")
_CSV_NUM_RE = re.compile(r"^[-+]?[\d.,%／/△▲\-　\s]+$")
_CSV_HEAD_MAXLEN = 16      # 見出しのラベルらしい長さの上限
_CSV_FIRST_BONUS = 0.5     # 1行目の下駄（注記が無いCSVでは見出しは1行目）
# 証券コードの形（4桁数字、または3桁数字＋英字1つ。新しいコードは130Aなど）
_CSV_CODE_RE = re.compile(r"^\d{3}[0-9A-Z]$")


def _df_from_csv_text(text):
    """見出し行の位置が一定でないため、見出しらしさをスコアで判定する（P0-03）。
    『最も列数の多い行＝見出し』だと、注記や説明行の列数が多い場合に列名とデータがずれるため、
    ヒント語・非数値率・列の埋まり具合で最良の行を見出しに選ぶ。該当が弱ければ従来どおり最大列数行。"""
    import csv
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return pd.DataFrame()
    width = max(len(r) for r in rows)

    def _score(r):
        # ヒント語は「個数」ではなく「割合」で見る。
        # 個数で数えると、銘柄名にヒント語が1つ入っているだけのデータ行が
        # 本物の見出しを上回ってしまう。実際に JAX の全銘柄一覧で起きていた：
        #   見出し  id,symbol,name,name_en,margin_class,…   → 3.000
        #   データ  13,1328,ＮＥＸＴ ＦＵＮＤＳ 金価格連動型上場投信,… → 4.667
        # 「価格」1語で勝ってしまい、列名が1行目のデータになっていた。
        # 割合にすると 3.000 対 2.000 で見出しが勝つ。
        cells = [c.strip() for c in r if c.strip()]
        if not cells:
            return -1.0
        nonnum = sum(1 for c in cells if not _CSV_NUM_RE.match(c))
        # 見出しは「短いラベル」。長い文の中のヒント語は数えない。
        # 「金融商品取引所における新規上場銘柄のため」のような理由文に
        # 「銘柄」が入っているだけでデータ行が見出しに勝っていた。
        hint = sum(1 for c in cells
                   if len(c) <= _CSV_HEAD_MAXLEN and any(h in c for h in _CSV_HEAD_HINT))
        return (hint / len(cells)) * 3 + (nonnum / len(cells)) * 2 + (len(r) / width)

    # 先頭25行から見出しを探す。引き分けや紙一重のときは先頭の行を選ぶ
    # （注記が無いCSVでは見出しは1行目。「東証整理銘柄」のように短くて
    #  ヒント語を含むデータ行が、英語だけの本物の見出しに勝つのを防ぐ）。
    scan = list(range(min(25, len(rows))))
    # 見出しは表の幅の大半にまたがる。1セルだけの表題や注記の行は候補から外す。
    # 日証金の制限措置等一覧は「表題・注記3行・見出し」の順で、表題の
    # 「貸借取引銘柄別制限措置等一覧」が1セルしかないのにヒント語「銘柄」の
    # 割合が100%になって勝ち、369行が1列に潰れていた（2026-12-12）。
    need = max(2, (width + 1) // 2)
    wide = [i for i in scan if sum(1 for c in rows[i] if c.strip()) >= need]
    if wide:
        scan = wide
    hidx = max(scan, key=lambda i: _score(rows[i]) + (_CSV_FIRST_BONUS if i == 0 else 0))
    if _score(rows[hidx]) < 1.0:                        # 見出しらしさが弱い→従来規則(最大列数行)
        hidx = next((i for i, r in enumerate(rows) if len(r) == width), 0)
    # 見出し行が無いCSVもある（Japannextの Web信用情報 は TIME 行の次から
    # いきなり "1301","KYOKUYO",100.0,"LOAN" が並ぶ）。選んだ行に数値が多ければ
    # それはデータなので、見出しとして食べずに連番の列名を振る。
    # 食べていたせいで、毎回1銘柄が消えて列名もその日の1銘柄の値になっていた。
    chosen = [c.strip() for c in rows[hidx] if c.strip()]
    # 「130A」のような英字入りの銘柄コードも中身側の印として数える。
    # 数字だけ見ていると、1行目が130Aの日に見出しと取り違えて1銘柄消える。
    if chosen and sum(1 for c in chosen
                      if _CSV_NUM_RE.match(c) or _CSV_CODE_RE.match(c)) / len(chosen) >= 0.3:
        hw = max(len(r) for r in rows)
        head = [f"col_{i + 1}" for i in range(hw)]
        body = [(r + [""] * hw)[:hw] for r in rows[hidx:]]
        return pd.DataFrame(body, columns=head)

    hw = len(rows[hidx])                                # 本文は見出し行の列数にそろえる
    head, used = [], set()
    for i, h in enumerate(rows[hidx]):
        h = (h or "").strip() or f"col_{i}"
        while h in used:
            h = f"{h}_{i}"
        used.add(h)
        head.append(h)
    body = [(r + [""] * hw)[:hw] for r in rows[hidx + 1:]]
    return pd.DataFrame(body, columns=head)


# ── 日証金 ────────────────────────────────────────────────────────────────
TAISYAKU_BASE = "https://www.taisyaku.jp"
TAISYAKU_FALLBACK = {
    "銘柄別残高一覧": "/data/zandaka.csv",
    "品貸料率一覧": "/data/shina.csv",
    "貸借取引対象銘柄一覧": "/data/meigara.csv",
    "制限措置等一覧": "/data/seigenichiran.csv",
}


def _taisyaku_targets(job):
    """配布情報JSONから当日のファイルパスを解決。失敗したら既知パスにフォールバック。"""
    try:
        text = _get_text(f"{TAISYAKU_BASE}/data/download_info.json", bust=True)
        info = json.loads(text)
        found = {}

        def walk(node, label=None):
            if isinstance(node, dict):
                name = node.get("name") or node.get("title") or label
                for k, v in node.items():
                    if isinstance(v, str) and v.lower().endswith((".csv", ".zip")):
                        found[str(name or k)] = v
                    else:
                        walk(v, name or label)
            elif isinstance(node, list):
                for v in node:
                    walk(v, label)

        walk(info)
        if found:
            job.log("info", f"配布情報から {len(found)} 件のファイルを解決しました")
            return found
    except Exception as e:
        job.log("warn", f"配布情報の取得に失敗（既知URLで続行）: {e}")
    return dict(TAISYAKU_FALLBACK)


# お知らせの一覧。CSVの「制限措置等一覧」は申込停止と注意喚起しか持たず、
# 増担保金徴収・選定取消・権利入札の結果は載らない。お知らせはその履歴。
# 一覧はページのJSに JSON.stringify({...}) の形で埋め込まれている（<table>は無い）。
# PDFの中身は取らない。制限措置の銘柄はCSVと重なるので（理念2）。
TAISYAKU_NEWS = (
    ("制限措置等", "/news/restrictive/"),
    ("選定関係", "/news/cancel/"),
    ("権利処理", "/news/tender/result/"),
)
TAISYAKU_NEWS_SHEET = "日証金_お知らせ一覧"
_TAISYAKU_NEWS_OBJ = re.compile(r"JSON\.stringify\((\{.*?\})\)", re.S)


def _taisyaku_news(html, base=TAISYAKU_BASE):
    """お知らせページのJSから一覧を取り出す。[{日付, 区分, 表題, URL, サイズ}]。"""
    out = []
    for m in _TAISYAKU_NEWS_OBJ.finditer(html or ""):
        try:
            it = json.loads(m.group(1))
        except (ValueError, TypeError):
            continue
        if not isinstance(it, dict) or not it.get("title"):
            continue
        url = str(it.get("url") or "")
        out.append({
            "日付": str(it.get("datetime") or it.get("date") or ""),
            "区分": str(it.get("label") or ""),
            "表題": str(it.get("title") or ""),
            "URL": urllib.parse.urljoin(base, url) if url else "",
            "サイズ": str(it.get("file_size") or ""),
        })
    return out


def fetch_taisyaku_news(job, payload):
    """日証金のお知らせ3種を1枚の一覧にする。返り値は件数。"""
    rows, failed = [], []
    for i, (label, path) in enumerate(TAISYAKU_NEWS):
        url = urllib.parse.urljoin(TAISYAKU_BASE, path)
        if i:
            time.sleep(_HOST_MIN_INTERVAL)          # 理念1：続けて叩かない
        try:
            html = fetch_public_url(url, timeout=60).decode("utf-8", errors="replace")
        except Exception as e:
            failed.append(f"{label}: {_short_err(e)}")
            _manifest.failed(f"{TAISYAKU_NEWS_SHEET}_{label}", reason=_short_err(e),
                             url=url, source="taisyaku")
            continue
        got = _taisyaku_news(html)
        if not got:
            job.log("warn", f"{TAISYAKU_NEWS_SHEET}: {label} のお知らせを読めませんでした"
                            "（ページの作りが変わった可能性）")
            _manifest.failed(f"{TAISYAKU_NEWS_SHEET}_{label}", url=url, source="taisyaku",
                             reason="JSの一覧が見つからない")
            continue
        rows.extend(got)
        job.log("info", f"{TAISYAKU_NEWS_SHEET}: {label} {len(got)}件")
    if not rows:
        payload[TAISYAKU_NEWS_SHEET] = pd.DataFrame(
            [{"結果": "取得できませんでした（" + "／".join(failed or ["一覧なし"]) + "）"}])
        return 0
    # ページのJSは「最新20件」と「全件」の両方に同じ記事を持っているので二重になる
    df = (pd.DataFrame(rows).drop_duplicates(subset=["日付", "表題", "URL"])
          .sort_values(["日付", "区分"], ascending=[False, True], kind="stable")
          .reset_index(drop=True))
    payload[TAISYAKU_NEWS_SHEET] = df
    job.log("success", f"{TAISYAKU_NEWS_SHEET} — {len(df)}件")
    return len(df)


def _split_tally(df):
    """表の末尾に付いた件数の行を本体から分ける。

    日証金の制限措置等一覧は、銘柄の行のあとに「注意喚起,60」「申込停止,302」の
    ような件数が並ぶ。本体に残すと 銘柄コード の列に 60 や 302 が入ってしまう。
    末尾から見て「2列目が数字だけ・3列目から先が全部空」の行が続くあいだを
    件数として切り出す（途中の行は見ない。捨てずに別の表で返す）。
    """
    if df is None or df.empty or df.shape[1] < 3:
        return df, None
    vals = df.astype(str).apply(lambda col: col.str.strip())
    n = len(df)
    i = n
    while i > 0:
        row = vals.iloc[i - 1]
        rest_empty = all(v in ("", "nan", "None") for v in row.iloc[2:])
        if rest_empty and re.fullmatch(r"\d+", row.iloc[1] or "") and row.iloc[0] not in ("", "nan"):
            i -= 1
        else:
            break
    if i == n or i == 0:
        return df, None
    tally = pd.DataFrame({"区分": vals.iloc[i:, 0].tolist(),
                          "件数": pd.to_numeric(vals.iloc[i:, 1]).tolist()})
    return df.iloc[:i].reset_index(drop=True), tally


def fetch_taisyaku(job):
    job.log("info", "日本証券金融から貸借取引情報を取得します")
    payload, total = {}, 0
    for sheet, path in _taisyaku_targets(job).items():
        url = path if path.startswith("http") else urllib.parse.urljoin(TAISYAKU_BASE, path)
        try:
            raw = _get(url)
            if url.lower().endswith(".zip"):
                raw = _zip_safe_first_bytes(raw)        # 展開爆弾ガード付きで先頭エントリを読む
            df = _df_from_csv_text(_decode_csv(raw))
            _save_raw("taisyaku", sheet, ".csv", raw, len(df), job=job)
            df, tally = _split_tally(df)
            payload[sheet] = df
            total += len(df)
            job.log("success", f"{sheet} — {len(df)} 行")
            if tally is not None:
                payload[f"{sheet}_件数"] = tally
                job.log("info", f"{sheet} の末尾の件数{len(tally)}行は {sheet}_件数 に分けました")
        except Exception as e:
            job.log("error", f"{sheet} の取得に失敗: {e}")
            payload[sheet] = pd.DataFrame([{"エラー": str(e)}])
            _manifest.failed(sheet, reason=str(e)[:200], url=url, source="taisyaku")
        if job.stop_flag.is_set():
            break
    if not job.stop_flag.is_set() and _included(job, TAISYAKU_NEWS_SHEET):
        time.sleep(_HOST_MIN_INTERVAL)
        total += fetch_taisyaku_news(job, payload)
    job.rows = total
    return payload


# ── JPX ──────────────────────────────────────────────────────────────────
# 取得先は core/jpxsources.py のレジストリで管理する。
SHORT_POS_SHEET = "空売り残高"
from .jpxpairrows import PAIR_TARGETS                    # noqa: E402  1社2行の表を1社1行に
from .jpxsources import (JPX_FILE_TARGETS, JPX_HTML_TARGETS, JPX_JS_TARGETS,
                         JPX_JSON_FILE_TARGETS, JPX_PDF_TARGETS, JSDA_FILE_TARGETS)


# 分かりにくい名前を直したときの読み替え表（旧名で保存された項目選択を効かせるため）。
# 名前を変えても、利用者が前に外した項目が勝手に復活しないようにする。
RENAMED_SHEETS = {
    "銘柄ディレクトリ_昼U": "銘柄ディレクトリ_Uマーケット昼",
    "FSA四本値_昼U": "FSA四本値_Uマーケット昼",
}


def _included(job, name):
    """項目選択フィルタ。項目名と、原本の形式（PDF・CSVなど）の両方で絞る。

    opts['include'] が空なら名前では絞らない。指定があればその名前だけ取得する。
    名前を変えた項目は、旧名で保存された選択でも通す（後方互換）。
    opts['formats'] に形式を指定すると、さらにその形式のものだけに絞る
    （「PDFだけ」「CSVだけ」という選び方をしたいため）。
    """
    opts = getattr(job, "opts", {}) or {}
    if not _format_ok(opts, getattr(job, "mode", ""), name):
        return False
    inc = opts.get("include")
    if not inc:
        return True
    names = set(inc)
    if name in names:
        return True
    olds = [o for o, new in RENAMED_SHEETS.items() if new == name]
    return any(o in names for o in olds)


def _format_ok(opts, mode, name):
    """原本の形式で絞る。指定が無ければ全部通す。"""
    if not (opts or {}).get("formats"):
        return True
    try:
        from . import formats
        return formats.allows(opts, mode, name)
    except Exception:
        return True        # 形式の表が読めないときに取得を止めない


def _dedup_keep(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out

DATE8_RE = re.compile(r"(20\d{6})")               # YYYYMMDD
DATE6_RE = re.compile(r"(20\d{4})")               # YYYYMM（月間相場表 st_202608 等）
YYMM_RE = re.compile(r"[a-z](\d{2})(\d{2})\.pdf$", re.I)  # 統計月報 06_perpbr2607.pdf 等
CODE_COL_KEYS = ("コード", "証券コード", "銘柄コード", "銘柄", "Code", "Local Code")


def _file_date_key(fname):
    """ファイル名から日付を取り出して並べ替え専用の8桁キーにする（最新ファイル選択用）。
    これは『新しい順』の比較キーであって対象日(effective_date)ではない。月次には末尾 "99" を
    付け、その月の全日(01〜31)より後ろに並べる＝月末扱い。"99" は実在日でないので、将来この値を
    誤って実日付と解釈してもすぐ気づける（P1-03：擬似日付 "…31" を廃止）。対象日が要るときは
    別途 YYYY-MM として扱うこと。"""
    m = DATE8_RE.search(fname)
    if m:
        return m.group(1)
    m = DATE6_RE.search(fname)
    if m:
        return m.group(1) + "99"                   # 月次：その月の末尾に並べるソート番兵
    m = YYMM_RE.search(fname)                      # 例: perpbr2607 → 2026-07
    if m:
        return f"20{m.group(1)}{m.group(2)}99"
    return ""


def _pick_by_pattern(html, page_url, pattern):
    """href のファイル名が pattern に一致するリンクのうち、最も新しいものを返す。"""
    from bs4 import BeautifulSoup
    rx = re.compile(pattern, re.I)
    soup = BeautifulSoup(html, "html.parser")
    hits = []
    for a in soup.find_all("a", href=True):
        href = a["href"].split("?")[0]
        fname = href.rsplit("/", 1)[-1]
        if rx.search(fname):
            hits.append((_file_date_key(fname), urllib.parse.urljoin(page_url, a["href"]), fname))
    if not hits:
        return None, None
    hits.sort(key=lambda x: x[0], reverse=True)   # 日付入りなら最新、無ければ掲載順
    return hits[0][1], hits[0][2]


def _short_err(e):
    """例外を短い理由文にする（404は明示）。"""
    s = str(e)
    if "404" in s or "Not Found" in s:
        return "404（ファイルが存在しない）"
    if "timed out" in s or "timeout" in s.lower():
        return "タイムアウト"
    return s[:60]


def _catalog_matches(pattern):
    """同梱の配布目録(jpx_catalog.csv)から pattern に一致するファイルを新しい順に返す。
    [(日付, ファイル名, URL), …]。目録が無ければ空。"""
    try:
        from . import catalog as cat
        rx = re.compile(pattern, re.I)
        out = [(r["date"], r["name"], r["url"]) for r in cat.load_catalog()
               if rx.search(r["name"])]
        out.sort(reverse=True)
        return out
    except Exception:
        return []


def _fetch_dist_file(pattern, page_url, page_cache, back=14, use_catalog=True):
    """配布ファイルを「成功可能性の高い順」に複数手法で試す。
      1. 掲載ページのリンク（最新・最も確実。ただしJS描画だと空になる）
      2. 配布目録(jpx_catalog.csv)が知っている正確なURL（ページがJSでもこれで取れる）
      3. 目録のフォルダに最新日付を当てて遡る（-attフォルダ固定型のとき有効）
    返り値 (url, fname, raw, method)。全滅時は試した手法と理由を連ねた RuntimeError。"""
    reasons = []
    # 手法1：掲載ページのリンク
    try:
        html = page_cache.setdefault(page_url, _get_text(page_url))
        url, fname = _pick_by_pattern(html, page_url, pattern)
        if url:
            try:
                return url, fname, _get(url, timeout=60), "掲載ページのリンク"
            except Exception as e:
                reasons.append(f"ページのリンクは有るが取得不可（{_short_err(e)}）")
        else:
            reasons.append("掲載ページに該当リンクが無い（JavaScript描画の可能性）")
    except Exception as e:
        reasons.append(f"掲載ページを取得できない（{_short_err(e)}）")

    # 手法2＋3：配布目録
    #  ファイル名だけでは他のページの物と見分けられない種類（例 261209.xls）は使わない
    if not use_catalog:
        raise RuntimeError("取得不可。試した手法と理由：" + " ／ ".join(reasons))
    cands = _catalog_matches(pattern)
    if not cands:
        reasons.append("配布目録(jpx_catalog.csv)にも該当ファイルが無い")
        raise RuntimeError("取得不可。試した手法と理由：" + " ／ ".join(reasons))

    for d, name, url in cands[:3]:                 # 手法2：目録の既知URL
        try:
            return url, name, _get(url, timeout=60), f"配布目録の既知URL({d})"
        except Exception as e:
            reasons.append(f"目録URL {name} が取得不可（{_short_err(e)}）")

    d0, name0, url0 = cands[0]                      # 手法3：フォルダ＋日付遡り
    m = re.search(r"\d{8}", name0)
    if m:
        folder = url0.rsplit("/", 1)[0]
        tmpl = folder + "/" + name0[:m.start()] + "{ymd}" + name0[m.end():]
        u, f, raw = _recent_pdf_by_date(tmpl, back=back)
        if u:
            return u, f, raw, "目録フォルダ＋日付遡り"
        reasons.append("目録フォルダに直近の日付ファイルが見つからない")
    raise RuntimeError("取得不可。試した手法と理由：" + " ／ ".join(reasons))


class PdfStopped(Exception):
    """PDFの解析中に停止を押された。ほかのパーサで読み直さずに止まる。"""


def pdf_progress(job, label="", every_sec=5.0):
    """PDF解析の進捗を出す関数を作る。job が無ければ None。

    **長いPDFは本当に長い。** 日報の株式相場表（stq_YYYYMMDD.pdf）は421ページで
    約100秒、JAXの株式相場表は72ページ。途中で何も出ないと壊れたと思われるので、
    画面（job.current）には毎回、ログには every_sec 秒に1回だけ出す。
    ログを出しすぎると他の記録が流れて読めなくなるため、間隔を空けてある。
    """
    if not job:
        return None
    import time
    name = label or "PDF"
    state = {"last": None}          # 起動直後は monotonic() が小さいので 0.0 にはしない

    def _progress(done, total):
        if getattr(job, "stop_flag", None) is not None and job.stop_flag.is_set():
            raise PdfStopped(f"{name}: 停止要求により解析を途中でやめました（{done}/{total}ページ）")
        try:
            job.current = f"{name} 解析中 {done}/{total}ページ"
        except Exception:
            pass
        now = time.monotonic()
        first = state["last"] is None
        if first or done >= total or now - state["last"] >= every_sec:
            state["last"] = now
            pct = int(done / total * 100) if total else 0
            job.log("info", f"{name}：PDFを解析中 {done}/{total}ページ（{pct}%）")

    return _progress


def _parse_pdf_best(raw, prefer, job=None, sheet=""):
    """PDFを「読める可能性の高い順」に複数パーサで試す。最初に表が取れたものを返す。
    返り値 (df, parser名)。全部空なら (空df, None)。

    job を渡すと解析中の進捗を出す。**長いPDFは本当に長い。**
    日報の株式相場表（stq_YYYYMMDD.pdf）は421ページで約100秒。
    何も出ないと壊れたと思われるので、ページの進みを画面とログに出す。
    """
    from .pdfparse import PARSERS
    order, seen = [], set()
    for p in (prefer, "tables", "quotes", "raw"):
        if p in PARSERS and p not in seen:
            seen.add(p)
            order.append(p)
    _progress = pdf_progress(job, sheet)
    for p in order:
        try:
            try:
                df = PARSERS[p](raw, progress=_progress) if job else PARSERS[p](raw)
            except TypeError:
                df = PARSERS[p](raw)          # progress を受けないパーサ
        except PdfStopped:
            raise
        except Exception:
            if job is not None and job.stop_flag.is_set():
                raise PdfStopped(f"{sheet or 'PDF'}: 停止要求により解析をやめました")
            continue
        if df is not None and not df.empty:
            return df, p
    return pd.DataFrame(), None


def _read_excel_bytes(raw, ext):
    """配布Excelを読む。拡張子は信用せず、先頭のマジックバイトで実体を判定する
    （.xls なのに中身が xlsx(zip) / HTML / PDF、という取り違えが多いため）。
    判定: PK=xlsx(zip) / D0CF11E0=旧xls(OLE) / %PDF=PDF / '<'=HTML表 / それ以外=CSV。"""
    from .utils import read_excel_bytes
    errors = []
    head = raw[:8]
    if head[:2] == b"PK":                               # xlsx=zip：展開前に爆弾ガード
        _zip_bomb_guard(raw)

    def _html():
        low = raw[:512].lstrip().lower()
        if low[:1] == b"<" or b"<html" in low or b"<table" in low or b"<!doc" in low:
            try:
                from . import clean as _clean
                return _clean.best_html_table(raw)       # メタ/ナビ表を避け、データ表を選ぶ
            except Exception as e:
                errors.append(f"html: {e.__class__.__name__}")
        return None

    def _csv():
        try:
            txt = _decode_csv(raw)
            if txt and ("," in txt or "\t" in txt) and "\n" in txt:
                return _df_from_csv_text(txt)
        except Exception as e:
            errors.append(f"csv: {e.__class__.__name__}")
        return None

    # 1) マジックバイトで本命エンジンを決める
    if head[:4] == b"PK\x03\x04":                       # zip → xlsx/xlsm
        try:
            return read_excel_bytes(raw, "x.xlsx", header=None)
        except Exception as e:
            errors.append(f"xlsx: {e.__class__.__name__}")
    elif head[:4] == b"\xd0\xcf\x11\xe0":               # OLE → 旧xls
        try:
            return read_excel_bytes(raw, "x.xls", header=None)
        except ImportError:
            errors.append("xlrd: 未導入（pip install xlrd==1.2.0）")
        except Exception as e:
            errors.append(f"xls: {e.__class__.__name__}")
    elif head[:5] == b"%PDF-":
        raise RuntimeError("実体はPDFでした（Excelではない）。PDFとして取得・解析してください")
    else:                                               # マジック不明：まずHTML/CSVを疑う
        df = _html()
        if df is None:
            df = _csv()
        if df is not None:
            return df

    # 2) 本命で読めなければ総当たり（両エンジン→HTML→CSV）
    for fn in ("x.xlsx", "x.xls"):
        try:
            return read_excel_bytes(raw, fn, header=None)
        except Exception as e:
            errors.append(f"{fn}: {e.__class__.__name__}")
    df = _html()
    if df is None:
        df = _csv()
    if df is not None:
        return df
    raise RuntimeError("Excelを読めませんでした → " + " / ".join(errors[:5]))


def _resolve_pattern(pattern):
    """pattern の {year} を「今年」に置き換える。
    取引最終日の一覧のように、同じページに今年分と来年分が並ぶファイルで年を取り違えないため。
    置き換えた結果が無ければ素直に失敗させる（別の年のファイルで代用しない）。"""
    if "{year}" not in (pattern or ""):
        return pattern
    return pattern.replace("{year}", str(date.today().year))


def _fetch_jpx_files(job, payload, page_cache, targets=None, source="jpx"):
    opt_on = bool(getattr(job, "opts", {}).get("jpx_optional", False))
    for t in (targets if targets is not None else JPX_FILE_TARGETS):
        sheet = t["sheet"]
        if not _included(job, sheet):                 # 項目選択で外されたものは取得しない
            continue
        if job.stop_flag.is_set():
            return
        job.current = f"{source} {sheet}"
        if t.get("optional") and not opt_on:          # 旧・重複ターゲットは既定オフ
            job.log("info", f"{sheet}: スキップ（任意項目。設定でオンにすると取得）")
            continue
        try:
            url, fname, raw, method = _fetch_dist_file(
                _resolve_pattern(t["pattern"]), t["url"], page_cache,
                use_catalog=t.get("catalog", True))
            if method != "掲載ページのリンク":
                job.log("info", f"{sheet}: 代替手法で取得（{method}）")
            ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower() or ".dat"
            df = _df_from_csv_text(_decode_csv(raw)) if ext == ".csv" else _read_excel_bytes(raw, ext)
            # 個別銘柄信用取引残高表は多段ヘッダーなので専用整形し、
            # 横結合マスターに正しく載るよう整形CSVを登録する（生Excelは原本として別名保存）
            special = parse_mtdaily(df) if sheet == "個別銘柄信用取引残高表" else None
            shortpos = parse_short_positions(raw) if sheet == SHORT_POS_SHEET else None
            arb = parse_arbitrage(raw) if sheet == ARB_SHEET else None
            if shortpos is not None and not shortpos.empty:
                # 原本は名前を変えずそのまま残し、表は整えたものを出す
                _save_raw(source, sheet, ext, raw, len(shortpos), source_url=url, job=job)
                payload[sheet] = shortpos
                job.log("success", f"{sheet} — {len(shortpos)} 件・{shortpos['銘柄コード'].nunique()} 銘柄 ({fname})")
                day = summarize_short_positions(shortpos)
                if day is not None and not day.empty:
                    payload[SHORT_POS_DAY_SHEET] = day      # 1銘柄1行なので JPXマスターにも載る
                _shortpos_accumulate(job, payload, shortpos, fname)
            elif arb is not None and not arb[0].empty:
                daily, firms = arb
                _save_raw(source, sheet, ext, raw, 1, source_url=url, job=job)
                payload[sheet] = daily
                if not firms.empty:
                    payload[ARB_FIRMS_SHEET] = firms
                d = daily.iloc[0]
                job.log("success", f"{sheet} — {d['売買日']}売買分・買いポジション合計 "
                                   f"{d.get('買いポジション_合計(千株)')}千株 ({fname})")
            elif special is not None and not special.empty:
                on = date.today().isoformat()
                d = os.path.join(RAW_DIR, on)
                os.makedirs(d, exist_ok=True)
                keep = os.path.join(d, f"{source}_{safe_sheet_name(sheet)}_原本{ext}")
                with open(keep, "wb") as f:
                    f.write(raw)                       # 原本は保存のみ（merge登録はしない）
                _manifest.record(keep, kind="raw", source=source, sheet=f"{sheet}_原本", url=url,
                                 market_date=_date_from_name(fname) or "", market_date_from="元のファイルの日付")
                _save_parsed_csv(source, sheet, special,   # 整形CSVを登録 → merge が読む
                                 market_date=_date_from_name(fname) or "")
                payload[sheet] = special
                # 制度/一般の内訳を「申込日」付きでDB蓄積（時系列マスター用）
                mdate = _date_from_name(fname)
                if mdate:
                    n = 0
                    for rec in special.to_dict("records"):
                        code = rec.get("証券コード")
                        if not code:
                            continue
                        pl = {k: v for k, v in rec.items() if k != "証券コード"}
                        store.upsert_margin_detail(code, mdate, pl)
                        n += 1
                    job.log("info", f"信用残高内訳を蓄積：{n} 銘柄（{mdate} 申込分）")
                else:
                    job.log("warn", f"{sheet}: 申込日を特定できず、時系列蓄積はスキップ")
                job.log("success", f"{sheet} — {len(special)} 行（整形）({fname})")
            else:
                _save_raw(source, sheet, ext, raw, len(df), source_url=url, job=job)
                payload[sheet] = _promote_header(df)       # タイトル・注記行で見出しがずれるのを補正
                # 見出しが3段以上・空行をはさむ配布Excel（日証協の外国株式信用取引など）は、
                # 読んだ表からでは上の段が分からない。原本から組み直した版を足す（2026-12-16）
                if t.get("no_tidy"):
                    payload[sheet].attrs["no_tidy"] = True     # 行列の形の表。整形版は作らない
                elif ext in (".xlsx", ".xls", ".xlsm"):
                    from . import twolevel
                    if twolevel.needs_tidy(payload[sheet].columns, payload[sheet]):
                        add_tidy_sheet(job, payload, sheet, raw, ext)
                job.log("success", f"{sheet} — {len(payload[sheet])} 行 ({fname})")
        except Exception as e:
            job.log("error", f"{sheet}: {e}")
            _manifest.failed(sheet, reason=str(e), url=t.get("url", ""), source=source)
        if job.stop_flag.is_set():
            return


import re as _re_code
_CODE_RE = _re_code.compile(r"^(?:\d{3}[0-9A-Za-z]|\d{4}|\d{5})$")
# セル内のどこかにある証券コードを拾う（「銘柄名（7203）」「7203 トヨタ」などに対応）
_CODE_IN = _re_code.compile(r"(?<![0-9A-Za-z])(\d{3}[0-9A-Z]|\d{5}|\d{4})(?![0-9A-Za-z])")


def _extract_code(v):
    m = _CODE_IN.search(str(v))
    return m.group(1) if m else None


# ── 見出し繰り上げ：先頭のタイトル・注記行を飛ばして本来の列名行を見出しにする ──────
_HDR_HINTS = ("コード", "銘柄", "銘柄名", "申込", "決済", "日付", "数量", "株数", "残高", "比率",
              "区分", "始値", "高値", "安値", "終値", "売買", "価格", "時価", "業種", "料率",
              "貸借", "約定", "出来高", "前日比", "名称")
_NUM_ONLY = re.compile(r"^[-+]?[\d.,]+%?$")
_NOTE_HEAD = re.compile(r"^\s*[（(]注[）)]|^\s*[※*]")


def _hint_count(cells):
    filled = [str(c).strip() for c in cells if str(c).strip() and str(c).strip().lower() != "nan"]
    return sum(1 for c in filled if any(h in c for h in _HDR_HINTS))


def _promote_header(df, max_scan=15):
    """先頭にタイトル・注記行がある表で、本来の列名行（コード・銘柄名・申込日…）を見出しに繰り上げる。
    すでに先頭行が見出しらしい（＝列名ヒントを2つ以上含む）場合や、見つからない場合は何もしない。"""
    if df is None or getattr(df, "empty", True) or len(df) < 2:
        return df
    rows = df.astype(str).values.tolist()
    if _hint_count(rows[0]) >= 2:                        # 先頭が既に見出し＝触らない
        return df
    best_i, best = None, 0
    for i in range(min(max_scan, len(rows) - 1)):
        h = _hint_count(rows[i])
        if h < 2:
            continue
        nxt = [c for c in rows[i + 1] if str(c).strip() and str(c).strip().lower() != "nan"]
        nxt_num = sum(1 for c in nxt if _NUM_ONLY.match(str(c).replace(",", "").replace(" ", "")))
        score = h * 3 + (1 if nxt_num >= 1 else 0)
        if score > best:
            best, best_i = score, i
    if not best_i:                                       # 0 or None → 繰り上げ不要
        return df
    header, seen, cols = rows[best_i], {}, []
    for k, c in enumerate(header):
        name = str(c).strip() or f"列{k + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 0
        cols.append(name)
    width = len(cols)
    body = []
    for r in rows[best_i + 1:]:
        filled = [c for c in r if str(c).strip() and str(c).strip().lower() != "nan"]
        if len(filled) <= 1 and any(_NOTE_HEAD.match(str(c)) for c in r):   # 注記のみの行は除去
            continue
        body.append((list(r) + [""] * width)[:width])
    return pd.DataFrame(body, columns=cols)


def _consolidate_tables(sheets):
    """PDF等から得た多数の表を、同じ列構成ごとに縦結合して断片シートの乱立を防ぐ。
    どの断片（ページ/表）由来かを先頭『出所』列で残す。"""
    by_sig = {}
    for key, df in sheets.items():
        if df is None or getattr(df, "empty", True):
            continue
        by_sig.setdefault(tuple(str(c) for c in df.columns), []).append((key, df))
    out = {}
    single = len(by_sig) == 1
    for n, items in enumerate(by_sig.values(), 1):
        parts = []
        for key, df in items:
            d = df.copy()
            d.insert(0, "出所", key)
            parts.append(d)
        out["" if single else f"表{n}"] = pd.concat(parts, ignore_index=True)
    return out


def _html_code_col(df):
    """HTML表の中から証券コード列を探す。見出し名→だめなら値の形で判定。見つからなければ None。"""
    # 1) 見出し名で判定（「コード」「銘柄コード」などを含む列）
    for c in df.columns:
        cc = str(c).replace("\n", "").replace(" ", "")
        if any(k in cc for k in ("証券コード", "銘柄コード", "コード", "Code")):
            return c
    # 2) 値の7割以上から証券コードが取れる列
    for c in df.columns:
        vals = [str(v).strip() for v in df[c].tolist() if str(v).strip() not in ("", "nan", "None")]
        if vals and sum(bool(_extract_code(v)) for v in vals) >= len(vals) * 0.7:
            return c
    return None


def _jpx_extra(items, keys):
    """設定の追加ターゲット（[[シート, URL, パターン], …] など）を dict 化する。"""
    out = []
    for it in (items or []):
        if isinstance(it, dict) and all(k in it for k in keys):
            out.append({k: it[k] for k in keys})
        elif isinstance(it, (list, tuple)) and len(it) >= len(keys):
            out.append(dict(zip(keys, [str(x) for x in it[:len(keys)]])))
    return out


def _store_html_tables(job, payload, sheet, tables, via="", source="jpx"):
    """HTML表（pandas.read_html の結果）を payload に格納し、コード列があれば整形CSVも登録する。
    _fetch_jpx_html（静的）・_fetch_jpx_js（ブラウザ描画）・fetch_exstats（取引所統計）で共通利用。
    source は整形CSVの保存先（取引所別に分ける）。"""
    saved = 0
    for i, df in enumerate(tables[:6]):
        if isinstance(df.columns, pd.MultiIndex):          # 2段見出しを「親_子」で1段に
            df.columns = ["_".join(str(c) for c in col if "Unnamed" not in str(c)).strip("_")
                          for col in df.columns]
        name = sheet if len(tables) == 1 else f"{sheet}_{i + 1}"
        df = df.astype(str)
        try:
            from . import clean as _clean
            df = _clean.clean_table(df)                    # 公表資料の空疎行・結合・指数表記を整形
        except Exception:
            pass
        if df.shape[1] < 2 and re.fullmatch(r"\d{1,2}|Unnamed:.*", str(df.columns[0]) if len(df.columns) else "0"):
            # 空の列を除くと1列だけで、見出しも無い＝ページのメニューの並び（「月間 / 年間 / 年度」
            # 「2026年 / 2025年」「検索」など）。表ではないので出さない（2026-12-15 の台帳で
            # 「見出しが取れていない列」と出ていた）。見出しのある1列（年月・日付の一覧）は今までどおり出す。
            # 番号（_1・_2）は他の表と変わらない
            job.log("info", f"{name}: 見出しの無い1列だけの並び（ページのメニュー）なので表にしません")
            continue
        payload[name] = df
        ccol = _html_code_col(df)                          # コード列があれば横結合マスターへ
        if ccol is not None:
            codes = df[ccol].map(_extract_code)
            if codes.notna().sum() >= max(3, len(df) * 0.5):
                out = df.copy()
                out.insert(0, "証券コード", codes)
                out = out.loc[:, ~out.columns.duplicated()]
                out = out[out["証券コード"].notna()]
                try:
                    _save_parsed_csv(source, name, out)
                    saved += 1
                except Exception as e:
                    job.log("warn", f"{name}: CSV保存に失敗（取り込みは次回）: {e}")
    tail = f"／うち{saved}表をマスター取込" if saved else ""
    job.log("success", f"{sheet} — {len(tables)} 表 / 計 "
                       f"{sum(len(d) for d in tables)} 行{via}{tail}")


def _add_official_head(job, payload, sheet, head):
    """見出しの無いCSVに、取得先が配っている見出しの行で列名を付けた版を足す（元はそのまま）。
    列の数が合わないとき（形が変わったとき）は何もしない。"""
    from . import headers, twolevel
    df = payload.get(sheet)
    if df is None or len(head[0]) != len(df.columns):
        if job and df is not None:
            job.log("warn", f"{sheet}: 列の数が配布の見出し（{len(head[0])}列）と合わないので、列名を付けた版は作りません")
        return False
    names = headers.build([list(r) for r in head], list(range(len(head))), len(head[0]))
    out = df.copy()
    out.columns = names
    for c in twolevel.numeric_columns(out, skip=lambda n: "コード" in str(n)):
        out[c] = [twolevel.to_number(v) for v in out[c]]
    payload[twolevel.tidy_name(sheet, set(payload))] = out
    return True


def _fetch_jpx_json_files(job, payload, targets=None, source="jpx"):
    """automation JSON が「日付＋ファイルパス」の一覧を配信するページから、最新の1本を取る。
    JSONを1回＋ファイルを1回＝2リクエスト。ブラウザは使わない（理念2：配布物が先）。
    日付が読めない行は捨て、一番新しい日付の行のファイルだけ落とす。"""
    from .settings import SLEEP_FLOOR
    from .utils import sleep_interruptible
    wait = max(float((getattr(job, "opts", {}) or {}).get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    for t in (targets if targets is not None else JPX_JSON_FILE_TARGETS):
        sheet = t["sheet"]
        if not _included(job, sheet):
            continue
        ref = t.get("referer")               # /automation/ はReferer必須（無いとリファラエラー）
        try:
            try:
                raw = _get(t["json"], timeout=60, referer=ref)
            except Exception as e:
                raise RuntimeError(f"JSONを取得できません（{_short_err(e)}）")
            try:
                obj = json.loads(raw.decode("utf-8-sig", errors="replace"))
            except Exception as e:
                raise RuntimeError(f"JSONを読めません（{_short_err(e)}）")
            rows = obj.get("TableDatas") if isinstance(obj, dict) else None
            if not isinstance(rows, list):                 # キー名が変わった場合の保険
                df0 = _json_to_df(raw)
                rows = df0.to_dict("records") if df0 is not None else []
            dk, fk = t["date"], t["file"]
            cands = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                d, f = str(r.get(dk, "")), str(r.get(fk, "") or "")
                if re.fullmatch(r"\d{8}", d) and f and f != "-":
                    cands.append((d, f))
            if not cands:
                raise RuntimeError(f"JSONに有効な行がありません（{dk}/{fk} が読めない、"
                                   f"または掲載が無い。行数{len(rows)}）")
            cands.sort(reverse=True)
            d, path = cands[0]
            url = urllib.parse.urljoin(t["json"], path)
            sleep_interruptible(wait, job.stop_flag)   # 理念1：JSONの直後に連続で叩かない
            try:
                fraw = _get(url, timeout=60, referer=ref)
            except Exception as e:
                raise RuntimeError(f"ファイルを取得できません（{_short_err(e)}）: {path}")
            fname = path.rsplit("/", 1)[-1]
            ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower() or ".dat"
            df = (_df_from_csv_text(_decode_csv(fraw)) if ext == ".csv"
                  else _read_excel_bytes(fraw, ext))
            _save_raw(source, sheet, ext, fraw, len(df), source_url=url, job=job,
                      market_date=f"{d[:4]}-{d[4:6]}-{d[6:]}")
            payload[sheet] = _promote_header(df)
            if t.get("head"):
                _add_official_head(job, payload, sheet, t["head"])
            job.log("success", f"{sheet} — {len(payload[sheet])} 行 ({fname}／"
                               f"{d[:4]}-{d[4:6]}-{d[6:]} 分・全{len(cands)}日掲載)")
        except Exception as e:
            job.log("error", f"{sheet}: {e}")
            _manifest.failed(sheet, reason=str(e), url=t.get("json", ""), source=source)
        if job.stop_flag.is_set():
            return


def _fetch_jpx_html(job, payload, page_cache, targets=None):
    for t in (targets if targets is not None else JPX_HTML_TARGETS):
        sheet = t["sheet"]
        if not _included(job, sheet):
            continue
        try:
            try:
                html = page_cache.setdefault(t["url"], _get_text(t["url"]))
            except Exception as e:
                raise RuntimeError(f"ページを取得できません（{_short_err(e)}）")
            try:
                tables = pd.read_html(io.StringIO(html), flavor="lxml")
            except Exception:
                tables = []
            tables = _usable_tables(tables)
            if not tables:
                # ページは取れたが表が無い＝JavaScript描画の可能性が高い
                raise RuntimeError("静的HTMLに表がありません"
                                   "（JavaScriptで描画するページ。この方式では取得不可）")
            _store_html_tables(job, payload, sheet, tables)
            if t.get("no_tidy"):
                for k in list(payload):
                    if k == sheet or str(k).startswith(sheet + "_"):
                        payload[k].attrs["no_tidy"] = True
            if sheet in PAIR_TARGETS:
                _add_pair_rows(job, payload, sheet, html)
        except Exception as e:
            job.log("error", f"{sheet}: {e}")
            _manifest.failed(sheet, reason=str(e), url=t.get("url", ""), source="jpx")
        if job.stop_flag.is_set():
            return


def _add_pair_rows(job, payload, sheet, html):
    """1社が上下2行の表を、1社1行にそろえた版を別のシート・別の整形CSVとして足す。
    元のシートと整形CSV（仲良し君が読む）には触らない。作れなければ理由をログに出すだけ。"""
    spec = PAIR_TARGETS[sheet]
    try:
        df, why = spec["parse"](html)
    except Exception as e:                                   # 足す版の失敗で元の取得は止めない
        df, why = None, _short_err(e)
    if df is None:
        job.log("warn", f"{sheet}: 1社1行の版は作りませんでした（{why}）。元のシートはそのまま")
        return
    payload[spec["out"]] = df
    try:
        _save_parsed_csv("jpx", spec["out"], df)
    except Exception as e:
        job.log("warn", f"{spec['out']}: CSV保存に失敗（取り込みは次回）: {e}")
    job.log("success", f"{spec['out']} — {sheet} を1社1行にそろえた版（{why}・{df.shape[1]}列）。"
                       "元のシートはそのまま")


def _usable_tables(tables):
    """読んだ表のうち使うもの。2行以上・2列以上の表を使う。
    それが1つも無いときだけ、見出しのある1行の表も使う（その日の該当が1件の日。
    分割比率調整銘柄・価格調整銘柄が2026-12-15 にこれで落ちていた）。
    2行以上の表がある日は今までと同じなので、シート名の番号（_1・_2）は変わらない。"""
    many = [d for d in tables if len(d) > 1 and d.shape[1] > 1]
    if many:
        return many

    def _has_header(d):
        return any(not str(c).strip().isdigit() and not str(c).startswith("Unnamed") for c in d.columns)
    return [d for d in tables if len(d) == 1 and d.shape[1] > 1 and _has_header(d)]


def _fetch_jpx_js(job, payload, targets=None):
    """JavaScriptで描画されるJPXページを、ヘッドレスブラウザ(Playwright)で描画後に取得する。
    静的HTMLに表が出ない売買代金ランキング・権利調整などが対象。理念1：1.5秒間隔・WAFで停止。"""
    tgts = targets if targets is not None else JPX_JS_TARGETS
    tgts = [t for t in tgts if _included(job, t["sheet"])]   # 項目選択フィルタ
    if not tgts:
        return
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        job.log("warn", f"Playwright未導入のためJS描画ページはスキップ（{_short_err(e)}）")
        for t in tgts:
            _manifest.skipped(t["sheet"], reason="Playwright が入っていません", url=t["url"], source="jpx")
        return
    from .settings import PAGE_TIMEOUT, SLEEP_FLOOR, WAF_MARKERS
    from .utils import sleep_interruptible
    wait = max(float(job.opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    tmo = int(job.opts.get("wait_timeout_ms", 8000) or 8000)
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=bool(job.opts.get("headless", True)),
                                        args=["--disable-blink-features=AutomationControlled"])
        except Exception as e:                           # ブラウザ本体未導入/不一致はスキップして続行
            job.log("warn", "ブラウザ(Chromium)が未導入のためJS描画ページはスキップします"
                            "（取得するには `python -m playwright install chromium`）："
                            f"{_short_err(e)}")
            for t in tgts:
                _manifest.skipped(t["sheet"], reason="ブラウザ（Chromium）が入っていません", url=t["url"], source="jpx")
            return
        ctx = browser.new_context(locale="ja-JP", user_agent=UA)
        page = ctx.new_page()
        try:
            for i, t in enumerate(tgts):
                if job.stop_flag.is_set():
                    break
                sheet = t["sheet"]
                try:
                    page.goto(t["url"], timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                    try:
                        page.wait_for_selector(t.get("wait", "table"), timeout=tmo)
                    except Exception:
                        pass                                 # 表が出なくても下で判定
                    html = page.content()
                    if any(m in html for m in WAF_MARKERS):
                        job.log("error", f"{sheet}: アクセス制限を検知。JS取得を停止します")
                        for x in tgts[i:]:
                            _manifest.failed(x["sheet"], reason="アクセス制限を検知して止めました", url=x["url"], source="jpx")
                        break
                    try:
                        tables = pd.read_html(io.StringIO(html), flavor="lxml")
                    except Exception:
                        tables = []
                    tables = _usable_tables(tables)
                    if not tables:
                        raise RuntimeError("描画後も表が見つかりません（取得先の仕様変更の可能性）")
                    _store_html_tables(job, payload, sheet, tables, via="（ブラウザ描画）")
                except Exception as e:
                    job.log("error", f"{sheet}: {_short_err(e)}")
                    _manifest.failed(sheet, reason=_short_err(e), url=t["url"], source="jpx")
                if i < len(tgts) - 1 and not job.stop_flag.is_set():
                    sleep_interruptible(wait, job.stop_flag)   # 理念1：必ず待つ
        finally:
            try:
                ctx.close(); browser.close()
            except Exception:
                pass


def _recent_pdf_by_date(template, back=12):
    """日付で決まる固定URLのPDFを、直近営業日からさかのぼって最初に存在した日を取る。
    template は {ym}=YYYYMM, {ymd}=YYYYMMDD を含む。見つからなければ (None, None, None)。"""
    from datetime import date, timedelta
    d = date.today()
    for _ in range(back + 1):
        if d.weekday() < 5:                      # 平日のみ試す（祝日は404で自動的に前日へ）
            url = template.format(ym=d.strftime("%Y%m"), ymd=d.strftime("%Y%m%d"))
            try:
                raw = _get(url, timeout=60)       # 404等は例外。成功＝その日のPDF
                return url, url.rsplit("/", 1)[-1], raw
            except Exception:
                pass
        d -= timedelta(days=1)
    return None, None, None


def _add_named_pdf_version(job, payload, sheet, t, raw):
    """列の並びは正しいのに名前が崩れるPDFの表に、名前を付けた版（_整形）を足す。元はそのまま。
    ・月間_株式相場表詳細版：PDFの見出しの行から写した名前（jpxsources の names）
    ・日報_概算精算表：債券のページを単位の行で列に分けた版（元は C1… の仮の名前）"""
    from . import twolevel
    df = payload.get(sheet)
    try:
        if t.get("names"):
            names = t["names"]
            if df is None or len(df.columns) != len(names):
                job.log("warn", f"{sheet}: 列の数がPDFの見出し（{len(names)}列）と合わないので、名前を付けた版は作りません")
                return False
            out = df.copy()
            out.columns = names
            # 英語の業種名が長いと、続き（「stry」）が隣の「銘柄属性」に入る。業種名_英語につなぐ
            if "銘柄属性" in out.columns and "業種名_英語" in out.columns:
                spill = out["銘柄属性"].astype(str).str.match(r"^[a-z]")
                out.loc[spill, "業種名_英語"] = out.loc[spill, "業種名_英語"].astype(str) + out.loc[spill, "銘柄属性"].astype(str)
                out.loc[spill, "銘柄属性"] = ""
        else:
            from .pdfparse import parse_estset
            out = parse_estset(raw, bond_units=True)
            if out is None or out.empty or not any(str(c).startswith("C") for c in df.columns):
                return False                  # 債券のページが無い日・元に仮の名前が無い日は足さない
        for c in twolevel.numeric_columns(out, skip=twolevel.is_code_column):
            out[c] = [twolevel.to_number(v) for v in out[c]]
        payload[twolevel.tidy_name(sheet, set(payload))] = out
        df.attrs["no_tidy"] = True
        job.log("info", f"{sheet}: 列に名前を付けた版を足しました（{len(out)}行）。元のシートはそのまま")
        return True
    except Exception as e:
        job.log("warn", f"{sheet}: 名前を付けた版を作れませんでした（{_short_err(e)}）")
        return False


def _add_layout_tables(job, payload, sheet, raw):
    """統計PDF（JPX・名証の月報）を文字の位置から読み直した版を、表ごとに別のシートで足す。
    罫線から読んだ元のシートは列名が細切れになる（2026-12-15）。元はそのまま残す。
    月報16・17 は一覧の形なので、行ごとに読む「<名前>_一覧」。横結合（JPXマスター）には入れない。"""
    from . import pdflayout as L
    try:
        if sheet.startswith("月報16"):
            got = [("一覧", L.read_event_list(raw))]
        elif sheet.startswith("月報17"):
            got = [("一覧", L.read_rights_list(raw))]
        else:
            got = [(L.table_key(title, i), L.known_names(L.table_key(title, i), df))
                   for i, (title, df) in enumerate(L.read_pdf(raw))]
    except Exception as e:
        job.log("warn", f"{sheet}: 文字の位置から読み直せませんでした（{_short_err(e)}）")
        return 0
    n = 0
    for key, df in got:
        if df is None or df.empty:
            continue
        name = base = safe_sheet_name(f"{sheet}_{key}")
        k = 2
        while name in payload:
            name = safe_sheet_name(f"{base}_{k}")
            k += 1
        df = df.astype(str).replace({"nan": ""})
        df.attrs["no_merge"] = True
        payload[name] = df
        n += 1
    if n:
        job.log("info", f"{sheet}: 文字の位置から読み直した表を {n} 枚足しました（列名は見出しから付けた）")
    return n


def _add_char_header_table(job, payload, sheet, raw):
    """見出しの字が詰まった表（SQ履歴_指数国債金利）を、見出しのセルの罫線と字の位置から読んだ版
    「<名前>_表」を足す（core/pdflayout.read_char_header）。元のシートは残す。足せたら 1。"""
    from . import pdflayout as L
    try:
        df = L.read_char_header(raw)
    except Exception as e:
        job.log("warn", f"{sheet}: 見出しを字の位置から読めませんでした（{_short_err(e)}）")
        return 0
    if df is None or df.empty:
        return 0
    df.attrs["no_merge"] = True
    df.attrs["no_tidy"] = True
    payload[safe_sheet_name(f"{sheet}_表")] = df
    job.log("info", f"{sheet}: 見出しを字の位置から読んだ版を足しました（{len(df)} 行・{len(df.columns)} 列）")
    return 1


def _fetch_jpx_pdf(job, payload, page_cache):
    from .pdfparse import PARSERS
    for t in JPX_PDF_TARGETS:
        sheet = t["sheet"]
        if not _included(job, sheet):
            continue
        if job.stop_flag.is_set():
            return
        job.current = f"PDF {sheet}"
        try:
            if t.get("direct"):                  # 日付でURLを直接組み立てる日報PDF
                url, fname, raw = _recent_pdf_by_date(t["direct"])
                if not url:                       # 直取り失敗 → 目録フォルダの既知URLで代替
                    base = t["direct"].rsplit("/", 1)[-1].replace("{ymd}", r"\d{8}")
                    cands = _catalog_matches(base + "$")
                    if cands:
                        url, fname, raw = cands[0][2], cands[0][1], _get(cands[0][2], timeout=60)
                        job.log("info", f"{sheet}: 代替手法で取得（配布目録の既知URL {cands[0][0]}）")
                    else:
                        raise RuntimeError("直近約2週間に配信が無く、配布目録にも該当なし（この日付は未配信の可能性）")
                else:
                    job.log("info", f"{sheet} ← {fname}")
            else:                                # ページ→目録→フォルダ遡り の順で試す
                url, fname, raw, method = _fetch_dist_file(
                _resolve_pattern(t["pattern"]), t["url"], page_cache,
                use_catalog=t.get("catalog", True))
                if method != "掲載ページのリンク":
                    job.log("info", f"{sheet}: 代替手法で取得（{method}）")
                else:
                    job.log("info", f"{sheet} ← {fname}")
            _save_raw("jpx", sheet, ".pdf", raw, 0, source_url=url, job=job)
            # job を渡すと解析中のページ進捗が画面とログに出る
            df, used = _parse_pdf_best(raw, t["parser"], job=job,
                                       sheet=t.get("sheet", ""))
            if df.empty:
                raise RuntimeError("PDFは取得できたが表として解釈できません"
                                   "（画像のみのPDF、または想定と違う形式の可能性）")
            if used != t["parser"]:
                job.log("warn", f"{sheet}: {t['parser']} では読めず {used} で抽出しました")
            payload[sheet] = df
            if t.get("names") or t["parser"] == "estset":
                _add_named_pdf_version(job, payload, sheet, t, raw)
            if t.get("char_header") and _add_char_header_table(job, payload, sheet, raw):
                df.attrs["no_tidy"] = True
            if sheet.startswith("月報") and _add_layout_tables(job, payload, sheet, raw):
                # 罫線から読んだ元の表は列名が細切れ。読み直した版があるので整形版は作らない
                df.attrs["no_tidy"] = True
            # 証券コードを持つ相場表（quotes：前場/後場四本値・VWAP）は
            # 横結合マスターに載せられるよう、CSVとしても保存・登録する
            if used == "quotes" and "証券コード" in df.columns:
                try:
                    _save_parsed_csv("jpx", sheet, df, market_date=_date_from_name(fname) or "")
                except Exception as e:
                    job.log("warn", f"{sheet}: CSV保存に失敗（マスター取り込みは次回）: {e}")
            job.log("success", f"{sheet} — {len(df)} 行")
        except PdfStopped as e:
            job.log("warn", str(e))
            return
        except Exception as e:
            job.log("error", f"{sheet}: {e}")
            _manifest.failed(sheet, reason=str(e), url=t.get("url", ""), source="jpx")
        if job.stop_flag.is_set():
            return


def _code_column(df):
    for c in df.columns:
        if str(c).strip().replace("\n", "") in CODE_COL_KEYS:
            return c
    return None


XL_MAX_COLS = 16384                                   # Excel(.xlsx)の列上限


def _merge_by_code(job, payload):
    """証券コードを持つ表を1枚に横結合する。出力のシート数を抑えるのが目的。"""
    from .utils import bare_code
    master, used, tags = None, [], set()
    for sheet, df in list(payload.items()):
        if not isinstance(df, pd.DataFrame) or df.empty:
            continue
        if df.attrs.get("no_merge"):
            continue                       # 読み直した版（元の表と同じ中身）は横結合に入れない
        col = _code_column(df)
        if col is None:
            # 配布Excelは見出しなしで読んでいるため、上から20行を走査して見出し行を探す
            from .merge import _find_header
            found = _find_header(df)
            if found is not None:
                df = found
                col = _code_column(df)
        if col is None:
            continue
        d = df.copy()
        # 4桁に「0」を付けた5桁（13010・281A0）は4桁にそろえる。以前は英字入りの
        # 281A0 が「コードでない」と落ち、13010 と 1301 が別の銘柄になっていた。
        # 末尾が0でない5桁（25935 などの優先株・種類株）は本物のコードなのでそのまま
        from .merge import _canon_code
        d["証券コード"] = d[col].map(lambda v: _canon_code(str(v).strip()))
        d = d[d["証券コード"].str.match(r"^(?:\d{3}[0-9A-Za-z]|\d{5})$", na=False)]
        if d.empty:
            continue
        if col != "証券コード":
            d = d.drop(columns=[col], errors="ignore")
        if d["証券コード"].duplicated().any():
            # 1銘柄に何行もある表（空売り残高・売買停止・ToSTNeT など）を1銘柄1行に
            # 潰すと行が消える（理念3）。横結合には入れず、そのまま個別シートで残す。
            job.log("info", f"{sheet}: 1銘柄に複数行ある表（{len(d)}行・{d['証券コード'].nunique()}銘柄）"
                            "なので横結合に入れず、個別シートでそのまま残します")
            continue
        d = d.drop_duplicates(subset=["証券コード"])
        # 重複ラベルは横結合を指数的に膨張させる（同名列×同名列でクロス）ので先に解消
        d = d.loc[:, ~d.columns.duplicated()]
        body_cols = [c for c in d.columns if c != "証券コード"]
        if len(body_cols) > 80:                       # 1表が極端に広い＝解析崩れ。横結合に載せず個別シートへ
            job.log("warn", f"{sheet}: 列が{len(body_cols)}と多すぎるため横結合に含めません（個別シートで保存）")
            continue
        # 列名の頭は表の名前（記号を除いて12文字まで）。頭12文字が同じ表（制度信用貸借_選定銘柄_1 と _2 など）は
        # 列名がぶつかり、後の表の値が捨てられていた（KI-16）。ぶつかるときだけ、切らない名前（それでも同じなら番号）を使う。
        # 最初の表の列名は今までと同じ。
        full = re.sub(r"[^\wぁ-んァ-ヶ一-龠]", "", sheet)
        tag = full[:12]
        if tag in tags:
            tag = full if full not in tags else next(f"{full}{n}" for n in range(2, 1000) if f"{full}{n}" not in tags)
        d = d.rename(columns={c: f"{tag}_{c}" for c in body_cols})
        if master is None:
            master = d
        else:
            add = [c for c in d.columns if c == "証券コード" or c not in master.columns]
            if len(add) == 1:
                # 列が全部もうある＝結合しても値が入らない。消さずに個別シートで残す（理念3）
                job.log("warn", f"{sheet}: 列名がすべて既存の表とぶつかるため横結合に入れず、個別シートで残します")
                continue
            master = master.merge(d[add], on="証券コード", how="outer")
            if master.shape[1] > XL_MAX_COLS:          # 念のための上限ガード（Excel列上限）
                job.log("warn", f"横結合の列数が上限({XL_MAX_COLS})に達したため以降の表は個別シートに残します")
                break
        used.append(sheet)
        tags.add(tag)
    if master is None:
        return None, []
    master = master.sort_values("証券コード").reset_index(drop=True)
    cols = ["証券コード"] + [c for c in master.columns if c != "証券コード"]
    return master[cols], used


# 指数の情報ページ。構成銘柄ウエイト一覧・ラインナップ等のPDF/Excel/CSVがリンクされている。
_JPX_INDEX_PAGES = [
    "https://www.jpx.co.jp/markets/indices/jpx-prime150/index.html",
    "https://www.jpx.co.jp/markets/indices/topix/index.html",
    "https://www.jpx.co.jp/markets/indices/jpx-nikkei400/index.html",
    "https://www.jpx.co.jp/markets/indices/jpx-startup100/index.html",
    "https://www.jpx.co.jp/markets/indices/line-up/index.html",
]


def _fetch_jpx_index_files(job, payload, page_cache, cap=40):
    """各指数ページから構成銘柄ウエイト・ラインナップ等の PDF/Excel/CSV を集めてDL・表化する。
    リンク先は jpx.co.jp 公式のみ。1.5秒間隔・停止対応。任意項目（jpx_optional）で有効化。"""
    from bs4 import BeautifulSoup
    from .settings import SLEEP_FLOOR
    from .utils import sleep_interruptible, safe_sheet_name
    wait = max(float((getattr(job, "opts", {}) or {}).get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    links, seen = [], set()
    for page in _JPX_INDEX_PAGES:
        if job.stop_flag.is_set():
            break
        try:
            html = page_cache.get(page) or _get_text(page)
            page_cache[page] = html
        except Exception as e:
            job.log("warn", f"指数ページ取得失敗（{_short_err(e)}）")
            continue
        for a in BeautifulSoup(html, "html.parser").find_all("a"):
            href = (a.get("href") or "").strip()
            low = href.lower().split("?")[0]
            if not low.endswith((".pdf", ".xls", ".xlsx", ".xlsm", ".csv")):
                continue
            u = urllib.parse.urljoin(page, href)
            if urllib.parse.urlparse(u).netloc != "www.jpx.co.jp" or u in seen:
                continue
            seen.add(u)
            label = (a.get_text() or "").strip() or low.rsplit("/", 1)[-1]
            links.append((label, u, low.rsplit(".", 1)[-1]))
        sleep_interruptible(wait, job.stop_flag)
    if not links:
        job.log("info", "指数構成ファイル：ダウンロード可能なファイルが見つかりませんでした")
        return
    job.log("info", f"指数構成ファイルを {min(len(links), cap)} 件ダウンロード・表化します")
    for i, (label, u, ext) in enumerate(links[:cap]):
        if job.stop_flag.is_set():
            break
        job.current = f"指数構成 {i + 1}/{min(len(links), cap)} {label[:20]}"
        try:
            raw = _get(u, timeout=60)
            _save_raw("jpx", f"指数_{label[:24]}", "." + ext, raw, 0, job=job)
            if ext == "csv":
                df = _df_from_csv_text(_decode_csv(raw))
            elif ext.startswith("xls"):
                df = _read_excel_bytes(raw, "." + ext)
            else:
                # 指数のPDFは、構成銘柄の一覧・数字の表・文書（算出要領・ロゴの手引き）が混ざる。
                # 文書を罫線から読むと列名が「指 数 で す 。」のように細切れになっていた（2026-12-15）。
                #  1) 証券コードの一覧 → そのまま（横に組が並ぶ一覧は縦に並べ直す）
                #  2) 数字の表 → 文字の位置から読んだ表（指数F_<名前>_<番号>）
                #  3) どちらでもない → 文書なので表にしない（原本のPDFは保存済み）
                from .pdfparse import parse_tables, parse_raw
                from . import pdflayout as L
                df = parse_tables(raw)
                if df is None or df.empty:
                    df = parse_raw(raw)
                stacked = None
                if df is not None and not df.empty:
                    stacked = L.unstack_code_groups(df)
                    if stacked is None:
                        stacked = L.fix_old_new_columns(df)
                if stacked is not None:
                    df = stacked
                elif df is None or df.empty or _code_column(df) is None or L.looks_like_document(df):
                    # 見出しが付かない列ばかりの表（ファクトシートの図の数字など）は表にしない
                    tables = [(t, d) for t, d in L.read_pdf(raw, min_rows=3) if L.named_share(d) >= 0.6]
                    for ti, (title, tdf) in enumerate(tables):
                        name = safe_sheet_name(f"指数F_{label[:14]}_{L.table_key(title, ti)}")
                        while name in payload:
                            name = safe_sheet_name(name[:28] + f"_{ti + 2}")
                        payload[name] = tdf.astype(str).replace({"nan": ""})
                        job.rows += len(tdf)
                    if not tables:
                        job.log("info", f"{label}: 文書のPDFなので表にしません（原本は output/raw に保存）")
                    df = None
            if df is not None and not df.empty:
                name = safe_sheet_name(f"指数F_{label[:18]}")
                base, k = name, 2
                while name in payload:
                    name = f"{base}_{k}"; k += 1
                payload[name] = _promote_header(df.astype(str))
                job.rows += len(payload[name])
        except Exception as e:
            job.log("warn", f"{label}: 取得失敗（{_short_err(e)}）")
        if i < min(len(links), cap) - 1 and not job.stop_flag.is_set():
            sleep_interruptible(wait, job.stop_flag)
    job.log("success", "指数構成ファイルの取得が完了しました")


def fetch_jpx(job):
    job.log("info", "JPX・JSDAの配布ファイル・HTML表・PDFをまとめて取得します")
    payload, page_cache = {}, {}
    opts = getattr(job, "opts", {}) or {}
    # 組み込み＋設定で足した追加ターゲット（目録から任意URLを追加できる）
    file_targets = list(JPX_FILE_TARGETS) + _jpx_extra(opts.get("jpx_extra_files"), ("sheet", "url", "pattern"))
    html_targets = list(JPX_HTML_TARGETS) + _jpx_extra(opts.get("jpx_extra_html"), ("sheet", "url"))
    js_on = opts.get("jpx_browser_pages", True)
    phases = [
        ("配布ファイル", lambda: _fetch_jpx_files(job, payload, page_cache, file_targets)),
        ("日次JSON", lambda: _fetch_jpx_json_files(job, payload)),   # automation JSON＋日次ファイル
        ("HTML表", lambda: _fetch_jpx_html(job, payload, page_cache, html_targets)),
    ]
    if js_on:                                            # JS描画ページをブラウザで取得
        js_targets = list(JPX_JS_TARGETS) + _jpx_extra(opts.get("jpx_extra_js"), ("sheet", "url"))
        phases.append(("ブラウザ描画", lambda: _fetch_jpx_js(job, payload, js_targets)))
    phases += [
        ("PDF", lambda: _fetch_jpx_pdf(job, payload, page_cache)),
        ("日証協ファイル", lambda: _fetch_jpx_files(job, payload, page_cache, JSDA_FILE_TARGETS,
                                              source="jsda")),
    ]
    if opts.get("jpx_optional"):                          # 任意項目ONのとき指数構成ファイルも収集
        phases.append(("指数構成ファイル", lambda: _fetch_jpx_index_files(job, payload, page_cache)))
    # 進み具合は「段階」で数える（PowerShell と画面に 3/7 のように出る）。
    # **停止を押したら次の段階に進まない。** 以前は各段階が1件ずつ処理してから
    # 戻っていたので、停止してもPDF（420ページ・約100秒）まで進んでいた。
    job.total, job.done = len(phases), 0
    for i, (label, run) in enumerate(phases):
        if job.stop_flag.is_set():
            job.log("warn", f"停止要求により「{label}」から先は取りません。ここまでを保存します")
            break
        job.current = label
        run()
        job.done = i + 1

    if not payload:
        job.rows = 0
        return {"エラー": pd.DataFrame([{"エラー": "すべての取得に失敗しました"}])}

    master, used = _merge_by_code(job, payload)
    out = {}
    if master is not None:
        from . import store
        names = store.stock_names(master["証券コード"].tolist())
        if names:
            master["銘柄名"] = master["証券コード"].map(names)
            head = ["証券コード", "銘柄名"]
            master = master[head + [c for c in master.columns if c not in head]]
        out["JPXマスター"] = master
        job.log("success",
                f"{len(used)} 表を証券コードで横結合 → {len(master)} 銘柄 / {len(master.columns)} 列")
        job.log("info", "結合元: " + " / ".join(used))
    # 結合できなかった表（コード列を持たない市況・ランキング等）は個別シートで残す
    for sheet, df in payload.items():
        if sheet not in used:
            out[sheet] = df
    job.rows = len(master) if master is not None else sum(
        len(d) for d in payload.values() if isinstance(d, pd.DataFrame))
    return out


# ── Japannext PTS ────────────────────────────────────────────────────────
# 配布物は JSON ではなく JavaScript の配列代入文。
#   mdata[ i ]     = [ code, state, type, unit, 始値, 高値, 安値, 現在値, 出来高 ]
#   all_stock[ i ] = [ code, 英語名, 種別, 売買単位 ]
# 基準値段（前日終値）は配布されていないため、騰落率は始値比で算出する。
JNX = "https://www.japannext.co.jp/pub_data/pts_info"
JNX_MASTER = f"{JNX}/pts_info_stock_ref_data.js"
JNX_EXEC = f"{JNX}/pts_info_execution_J.js"

JS_FIELD_RE = re.compile(r'"([^"]*)"')


def _parse_js_rows(text, varname):
    """varname[ n ] = [ "a", "b", ... ]; を全件取り出す。"""
    pat = re.compile(re.escape(varname) + r"\[\s*\d+\s*\]\s*=\s*\[(.*?)\]\s*;", re.S)
    rows = []
    for m in pat.finditer(text):
        fields = JS_FIELD_RE.findall(m.group(1))
        if fields:
            rows.append(fields)
    return rows


def _f(v):
    n = to_num(v)
    try:
        return float(n)
    except (TypeError, ValueError):
        return 0.0


def fetch_pts(job):
    from . import store
    job.log("info", "Japannext PTS の公開データを取得します")
    execs = _parse_js_rows(_get_text(JNX_EXEC, bust=True), "mdata")
    master = _parse_js_rows(_get_text(JNX_MASTER, bust=True), "all_stock")
    job.log("info", f"マスター {len(master)} 件 / 約定 {len(execs)} 件")

    if not execs:
        job.log("warn", "PTSの取引データが空でした（時間帯によっては正常です）")
        return {"全銘柄": pd.DataFrame([{"Message": "データなし"}])}

    units = {r[0]: r[3] for r in master if len(r) > 3}
    en_names = {r[0]: r[1] for r in master if len(r) > 1}
    jp_names = store.stock_names()          # 日本語の銘柄名は自前のマスターから

    rows = []
    for r in execs:
        if len(r) < 9:
            continue
        code = r[0].strip()
        op, hi, lo, last, vol = (_f(r[4]), _f(r[5]), _f(r[6]), _f(r[7]), _f(r[8]))
        if last == 0 and vol == 0:
            continue
        chg = last - op if op else 0.0
        pct = (chg / op * 100) if op else 0.0
        rows.append({
            "証券コード": code,
            "銘柄名": jp_names.get(code) or en_names.get(code) or "-",
            "始値": op, "高値": hi, "安値": lo, "現在値": last,
            "始値比": round(chg, 2), "始値比(%)": round(pct, 2),
            "出来高": int(vol), "売買単位": units.get(code, ""),
        })

    job.rows = len(rows)
    if not rows:
        job.log("warn", "取引のあった銘柄がありませんでした")
        return {"全銘柄": pd.DataFrame([{"Message": "データなし"}])}

    df = pd.DataFrame(rows)
    top = lambda key, asc: df.sort_values(key, ascending=asc).head(50).reset_index(drop=True)
    payload = {
        "全銘柄": df,
        "値上がり率TOP50": top("始値比(%)", False),
        "値下がり率TOP50": top("始値比(%)", True),
        "出来高TOP50": top("出来高", False),
    }
    raw = df.to_csv(index=False).encode("utf-8-sig")
    _save_raw("pts", "全銘柄", ".csv", raw, len(df), job=job)
    job.log("success", f"{len(df)} 銘柄を集計しました（騰落率は始値比。基準値段は非配布）")
    return payload


# ── JapanAlternativeX（PTS / ODX）────────────────────────────────────────
# 理念2：ページ(Next.js/RSC)ではなく、サイトが配布する CSV API を直接取る。
# 昼/夜の気配表は RSC 経由のため未対応。ここで取るのは公式配布の規制・公表リスト。
JAX_HOST = "https://www.japanalternativex.co.jp"
JAX_DOWNLOAD = JAX_HOST + "/api/download"     # ここに {url, filename} をPOSTしてCSVを受け取る
JAX_CSV_TARGETS = [
    # (シート名, APIの相対パス, filename)。filename は実サイトの値に一致させる（サーバーが使う場合に備え）。
    ("JAX_全銘柄_デイ", "/api/web/instruments/day/list/csv/", "instruments_day_list"),
    ("JAX_全銘柄_ナイト", "/api/web/instruments/night/list/csv/", "instruments_night_list"),
    ("JAX_売買停止銘柄_デイ", "/api/web/instruments/day/suspension/csv/", "suspended_instruments_day"),
    ("JAX_売買停止銘柄_ナイト", "/api/web/instruments/night/suspension/csv/", "suspended_instruments_night"),
    ("JAX_PTS信用取引禁止銘柄", "/api/web/instruments/margin_restriction/csv/", "margin-restricted_instruments"),
    ("JAX_PTS信用残高日々公表銘柄", "/api/web/instruments/daily_publication/csv/", "daily-publication_instruments"),
    ("JAX_空売り規制トリガー抵触_デイ", "/api/web/instruments/day/short_sale_restriction/csv/", "ssr_instruments_day"),
    ("JAX_空売り規制トリガー抵触_ナイト", "/api/web/instruments/night/short_sale_restriction/csv/", "ssr_instruments_night"),
]
# 信用残の配布Excel（静的ファイル・日付入り。直GET）。YYYY-MM-DD でさかのぼって最新を取る。
JAX_FILES = [
    ("JAX_銘柄別信用取引残高", "/files/margin_reports/jax-margin-daily.{d}.xlsx"),
    ("JAX_日々公表信用取引残高", "/files/margin_reports/jax-margin-daily-pub.{d}.xlsx"),
    ("JAX_信用取引現在高", "/files/margin_reports/jax-margin-summary.{d}.xlsx"),
]


# サイトの裏で使われているAPI（ページが表を描くときに叩いているJSON）。
# 利用者のPCで site_crawl.py --render を回して見つけ、実物の形を確かめた（2026-12-12）。
#   {"count":4199,"page":1,"pages":42,"page_size":100,
#    "results":[{"id":1,"symbol":"1301","symbol_info":{"name":"極洋","name_en":"KYOKUYO CO., LTD."},
#                "margin_class":"L","lot_size":100,"base_px":"4600.0000",
#                "max_px":"5300.0000","min_px":"3900.0000"}, …]}
# 中身は全銘柄の基準値段と制限値幅（CSVの JAX_全銘柄_* と同じ系統）。デイとナイトで値が違う。
# Referer はその表を出しているページ。ページの数は返ってくる "pages" に従う。
JAX_API_LISTS = [
    ("JAX_銘柄一覧API_デイ", "デイ", "/api/stock-info/day/list", "/ja/stock-info/day"),
    ("JAX_銘柄一覧API_ナイト", "ナイト", "/api/stock-info/night/list", "/ja/stock-info/night"),
]
JAX_API_PAGE_SIZE = 500      # 少ない回数で済むよう大きめに頼む。実際の件数は返ってくる値に従う
JAX_API_MAX_PAGES = 100      # 念のための上限（4,199件÷100件でも42ページ）
JAX_LIST_COLS = ("銘柄コード", "銘柄名", "銘柄名_英語", "信用区分", "売買単位",
                 "基準値段", "値幅上限", "値幅下限", "セッション")


def _jax_api_json(path, referer_path, params):
    """JAXのAPIを1回叩いてJSONを返す。_get を通すので1.5秒あけ・403/429で止まる。"""
    url = JAX_HOST + path + ("?" + urllib.parse.urlencode(params) if params else "")
    raw = _get(url, timeout=30, referer=JAX_HOST + referer_path)
    text = raw.decode("utf-8-sig", "replace").strip()
    if text[:1] not in "[{":
        raise RuntimeError("JSONではない応答が返りました（アクセス制限の可能性）")
    return json.loads(text), url


def _jax_num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def jax_list_frame(results, session):
    """銘柄一覧APIの results を表にする。数値は数に、コードは文字のまま（130A を崩さない）。"""
    rows = []
    for r in results or []:
        if not isinstance(r, dict):
            continue
        info = r.get("symbol_info") or {}
        rows.append({
            "銘柄コード": str(r.get("symbol") or "").strip(),
            "銘柄名": info.get("name") or "",
            "銘柄名_英語": info.get("name_en") or "",
            "信用区分": r.get("margin_class") or "",
            "売買単位": r.get("lot_size"),
            "基準値段": _jax_num(r.get("base_px")),
            "値幅上限": _jax_num(r.get("max_px")),
            "値幅下限": _jax_num(r.get("min_px")),
            "セッション": session,
        })
    return pd.DataFrame(rows, columns=list(JAX_LIST_COLS))


def fetch_jax_api_lists(job, payload):
    """銘柄一覧API（デイ・ナイト）を全ページ取って表にする。取れた件数を返す。"""
    total = 0
    for name, session, path, page in JAX_API_LISTS:
        if not _included(job, name) or job.stop_flag.is_set():
            continue
        results, n, pages, count, url = [], 1, 1, None, ""
        try:
            while n <= pages and n <= JAX_API_MAX_PAGES:
                data, url = _jax_api_json(path, page, {"page_size": JAX_API_PAGE_SIZE,
                                                       "page": n, "search": ""})
                if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                    raise RuntimeError("応答の形が変わりました（results がありません）")
                results += data["results"]
                pages = int(data.get("pages") or 1)
                count = data.get("count", count)
                n += 1
                if job.stop_flag.is_set():
                    break
            df = jax_list_frame(results, session)
            raw = json.dumps({"count": count, "results": results}, ensure_ascii=False).encode("utf-8")
            _save_raw("jax", name, ".json", raw, len(df), source_url=url, job=job)
            payload[name] = df
            total += len(df)
            note = "" if count in (None, len(df)) else f"（サイトの件数は {count}。合っていません）"
            job.log("success" if not note else "warn",
                    f"{name} — {len(df)} 銘柄・{n - 1} ページ{note}")
            if (note or not len(df)) and not job.stop_flag.is_set():
                _manifest.failed(name, reason=f"{len(df)} 銘柄だけ取れました{note}", url=url, source="jax")
        except Exception as e:
            why = str(e)
            job.log("error", f"{name}: {why}")
            _manifest.failed(name, reason=why[:200], url=url or JAX_HOST + path, source="jax")
            if "アクセス制限" in why:
                break                                    # 断られたら残りも叩かない
    return total


def _jax_recent_file(template, back=12):
    """JAXの日付入り静的ファイル（{d}=YYYY-MM-DD）を直近営業日からさかのぼって取得する。

    1本ずつ _get で取る（ホストごとの1.5秒あけ・403/429で止める＝理念1）。
    以前は urlopen を直に呼んでいて、無い日付を続けざまに叩き、403 でも次の日付を
    試していた（2026-12-12 に見つけて直した）。無い日付（404）だけ前の日へ進む。
    """
    from datetime import date, timedelta
    d = date.today()
    for _ in range(back + 1):
        if d.weekday() < 5:
            u = JAX_HOST + template.format(d=d.strftime("%Y-%m-%d"))
            try:
                return _get(u, timeout=60, referer=f"{JAX_HOST}/ja"), u
            except RuntimeError as e:
                if "アクセス制限" in str(e):
                    raise                                # 断られたらそこで止める
            except urllib.error.HTTPError:
                pass                                     # その日のファイルが無い
            except Exception:
                pass                                     # つながらない日は前の日を試す
        d -= timedelta(days=1)
    return None, None


def add_tidy_sheet(job, payload, sheet, raw, ext=".xlsx"):
    """2段見出しの配布Excelから、見出しをほどいた版を**別シートとして足す**。

    元のシートはそのまま残す。名前や列を変えると仲良し君が読めなくなるので、
    整えたものは `<元の名前>_整形` という別の行き先に入れる。

    ほどけなければ何もしない（無理に作らない）。返り値は足したかどうか。
    """
    try:
        if not raw or str(ext).lower() not in (".xlsx", ".xls", ".xlsm"):
            return False
        from . import twolevel
        from .utils import read_excel_bytes
        grid = read_excel_bytes(raw, ext if str(ext).startswith(".") else ".xlsx",
                                header=None)
        out = twolevel.unfold(grid)
        if out is not None and out.empty:
            out = None
        # 見出しが3〜4段・英訳の行・注記の行がある表は core/headers.py の組み直しのほうが良い
        out = twolevel.pick_better(out, twolevel.rebuilt(grid, grid=True))
        if out is None or out.empty:
            return False
        name = twolevel.tidy_name(sheet)
        if name in payload:
            return False
        payload[name] = out
        if job:
            job.log("info", f"{name} — 見出しを組み直した版を足しました"
                            f"（{len(out)}行 × {len(out.columns)}列）")
        return True
    except Exception as e:
        if job:
            job.log("warn", f"{sheet}: 見出しをほどけませんでした（{_short_err(e)}）")
        return False


def fetch_jax(job):
    """JapanAlternativeX（PTS）の規制・公表リストCSVを取得する。既定オフ。
    直GETは404。実際は /api/download に {url, filename} をPOSTしてCSVを受け取る方式。"""
    sleep = max(float(getattr(job, "opts", {}).get("sleep_min", 2.0) or 2.0), 1.5)
    headers = {**HEADERS, "Content-Type": "application/json",
               "Accept": "text/csv,application/octet-stream,application/json,*/*",
               "Origin": JAX_HOST, "Referer": f"{JAX_HOST}/ja"}
    payload = {}
    # 項目選択（一括「ストップ予想」は予想側が読む分だけ取る）。指定が無ければ全部
    targets = [t for t in JAX_CSV_TARGETS if _included(job, t[0])]
    files = [t for t in JAX_FILES if _included(job, t[0])]
    blocked = False
    if len(targets) + len(files) < len(JAX_CSV_TARGETS) + len(JAX_FILES):
        job.log("info", f"JapanAlternativeX: {len(targets) + len(files)} 項目に絞って取得します")
    for i, (name, path, fname) in enumerate(targets):
        if i:
            time.sleep(sleep)                         # 理念1：1本ごとに待つ
        try:
            body = json.dumps({"url": path, "filename": fname}).encode("utf-8")
            req = urllib.request.Request(JAX_DOWNLOAD, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
            text = _decode_csv(raw)
            if text.lstrip()[:1] == "<":              # HTML（制限ページ）が返ったら弾く
                raise RuntimeError("CSVではなくHTMLが返りました（アクセス制限の可能性）")
            df = _df_from_csv_text(text)
            if df.empty and name.startswith("JAX_全銘柄"):   # 全銘柄が0件の日は無い
                raise RuntimeError("0行でした（全銘柄の一覧が空）")
            if df.empty:                              # 0件（売買停止なしの日など）は正常
                job.log("info", f"{name}: 0件（本日該当なし）")
                _manifest.none_today(name, reason="0件（本日該当なし）", url=JAX_HOST + path, source="jax")
                continue
            _save_raw("jax", name, ".csv", raw, len(df), job=job)
            payload[name] = df
            job.log("success", f"{name} — {len(df)} 行")
        except Exception as e:
            job.log("error", f"{name}: {e}")
            limited = getattr(e, "code", None) in (403, 429)
            _manifest.failed(name, reason=f"アクセス制限（{e}）" if limited else str(e), url=JAX_HOST + path,
                             source="jax", status=getattr(e, "code", None))
            if limited:                               # 断られた。同じサイトの残りも叩かない（理念1）
                rest = [t[0] for t in targets[i + 1:]] + [f[0] for f in files]
                job.log("error", f"JapanAlternativeX: アクセス制限（{e.code}）のため、ここで止めます")
                for other in rest:
                    _manifest.failed(other, reason=f"アクセス制限（{e.code}）のため取りに行きませんでした", source="jax")
                files, blocked = [], True
                break

    # 信用残の配布Excel（銘柄別・日々公表・現在高）。日付でさかのぼって最新1本ずつ
    from .merge import _find_header
    from .utils import read_excel_bytes
    for name, template in files:
        if job.stop_flag.is_set():
            break
        time.sleep(sleep)
        try:
            raw, u = _jax_recent_file(template)
            if raw is None:
                job.log("warn", f"{name}: 直近の配布ファイルが見つかりません")
                _manifest.failed(name, reason="直近の配布ファイルが見つかりません", source="jax")
                continue
            df = read_excel_bytes(raw, "x.xlsx", header=None)
            tidy = _find_header(df)
            if tidy is not None and not tidy.empty:
                df = tidy
            _save_raw("jax", name, ".xlsx", raw, len(df), source_url=u, job=job)
            payload[name] = df.astype(str)
            add_tidy_sheet(job, payload, name, raw, ".xlsx")
            job.log("success", f"{name} — {len(df)} 行（{u.rsplit('/', 1)[-1]}）")
        except Exception as e:
            job.log("error", f"{name}: {e}")
            _manifest.failed(name, reason=str(e), source="jax")

    # サイトの裏のAPI（銘柄一覧 デイ・ナイト）
    if not job.stop_flag.is_set() and not blocked:
        fetch_jax_api_lists(job, payload)

    # 株式相場表（銘柄別の四本値。夜間の約定値はここにしかない）
    if not job.stop_flag.is_set() and not blocked:
        try:
            from . import jaxquote
            jaxquote.fetch(job, payload)
        except Exception as e:
            job.log("error", f"{jaxquote.SHEET if 'jaxquote' in dir() else 'JAX_株式相場表'}: {e}")

    if not payload:
        job.log("warn", "JapanAlternativeX のデータを取得できませんでした（アクセス制限の可能性）")
        return {"エラー": pd.DataFrame([{"メッセージ": "JapanAlternativeX：取得失敗"}])}
    job.rows = sum(len(v) for v in payload.values() if hasattr(v, "__len__"))
    return payload


# ── JPX 指数リアルタイム値 ────────────────────────────────────────────────
# 理念2：realvalues ページ(JS描画)ではなく、ページが裏で読む公式S3配信JSONを直接取る。
# 理念1：1実行につき1回だけ取得する。ページのような数秒ごとのポーリングはしない。
# 本文は先頭 --- の後にJSON。時刻フィールドは無いので HTTP Last-Modified を採用する。
# realvalues ページが裏で読む公式配信JSON。現行の本命は 3.1（13系統＝TOPIX/規模別/業種別/
# REIT/テーマ別等を網羅）。旧 3 を予備に残す（配信切替時のフォールバック）。
JPX_INDEX_URLS = ("https://www.jpx.co.jp/market/indices/indices_stock_price3.1.txt",
                  "https://www.jpx.co.jp/market/indices/indices_stock_price3.txt")
_IDX_FIELDS = [
    ("openingPrice", "始値"), ("highPrice", "高値"), ("lowPrice", "安値"),
    ("currentPrice", "現在値"), ("previousDayComparison", "前日比"),
    ("previousDayRatio", "前日比率"),
]

# realvalues / factsheets ページが JavaScript で裏から読む補助データ（静的HTMLには出ない）。
#   time.txt    … 配信の更新時刻（Last-Modified より確実なデータ時刻）
#   i15r6c…html … 指数一覧のHTML断片（AJAX差し込み）
#   tvdivq…xml  … 指数メタ情報のXML
# いずれも取得は1実行につき1回のみ（理念1：ページのようなポーリングはしない）。
JPX_INDEX_TIME_URL = "https://www.jpx.co.jp/market/indices/indices_stock_price3.time.txt"
# 関連指数の値ページ(related/value)が裏で叩く公式JSON。JPXには automation/<ページパス>/json/<名>.json
# という構造化JSONツリーがあり、JS描画ページの実データはここから配信される（静的HTMLには出ない）。
JPX_INDEX_AUX = (
    ("https://www.jpx.co.jp/automation/markets/indices/related/value/json/market_values.json",
     "json", "関連指数の値"),
    ("https://www.jpx.co.jp/i15r6c0000003p10.html", "html", "指数一覧HTML"),
    ("https://www.jpx.co.jp/tvdivq000000zpw5.xml",  "xml",  "指数メタXML"),
)


def _json_to_df(raw):
    """JSONをフラット表に。最大の辞書リストをレコード群とみなす。無ければトップを正規化。"""
    try:
        obj = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return None

    def _find_list(o):
        best = []
        if isinstance(o, list):
            if o and all(isinstance(x, dict) for x in o):
                return o
            for x in o:
                r = _find_list(x)
                if len(r) > len(best):
                    best = r
            return best
        if isinstance(o, dict):
            for v in o.values():
                r = _find_list(v)
                if len(r) > len(best):
                    best = r
        return best

    rows = _find_list(obj)
    try:
        if rows:
            return pd.json_normalize(rows)
        if isinstance(obj, dict):
            return pd.json_normalize(obj)
    except Exception:
        return None
    return None


def _xml_to_df(raw):
    """XMLをフラット表に。繰り返し出現する子要素を1レコードとみなして表化する。"""
    import xml.etree.ElementTree as ET
    from collections import Counter

    def _strip(t):
        return t.rsplit("}", 1)[-1]                    # 名前空間 {ns}tag を除去

    try:
        root = ET.fromstring(raw)
    except Exception:
        return None
    counts = Counter()
    for parent in root.iter():
        for ch in list(parent):
            counts[_strip(ch.tag)] += 1
    rows = []
    if counts:
        rec_tag = counts.most_common(1)[0][0]          # 最頻の子タグ＝レコード単位
        for el in root.iter():
            if _strip(el.tag) != rec_tag:
                continue
            rec = {}
            for ch in list(el):
                txt = (ch.text or "").strip()
                if txt:
                    rec[_strip(ch.tag)] = txt
            for k, v in el.attrib.items():
                rec[_strip(k)] = v
            if rec:
                rows.append(rec)
    if not rows:                                       # 構造不明：全リーフを タグ/値 で
        for el in root.iter():
            txt = (el.text or "").strip()
            if txt and len(list(el)) == 0:
                rows.append({"タグ": _strip(el.tag), "値": txt})
    return pd.DataFrame(rows) if rows else None


def _fetch_jindex_aux(job):
    """realvalues/factsheets が裏で読む補助データ(更新時刻/一覧HTML/メタXML)を1回ずつ取得する。
    本体(指数値)とは独立。失敗しても本体には影響させない。戻り値 (asof, {シート名: DataFrame})。"""
    from .settings import SLEEP_FLOOR
    out, asof = {}, ""
    try:                                               # 更新時刻（text1行）
        asof = _get_text(JPX_INDEX_TIME_URL, timeout=20).strip()
    except Exception:
        pass
    for url, kind, label in JPX_INDEX_AUX:
        time.sleep(SLEEP_FLOOR)                         # 理念：公式に負荷をかけない間隔を守る
        try:
            raw = _get(url, timeout=25)
        except Exception as e:
            job.log("warn", f"指数補助({label})取得不可: {str(e)[:50]}")
            continue
        df = None
        try:
            if kind == "html":
                from . import clean as _clean
                df = _clean.best_html_table(raw)
            elif kind == "json":
                df = _json_to_df(raw)
            else:
                df = _xml_to_df(raw)
        except Exception as e:
            job.log("warn", f"指数補助({label})解析不可: {e.__class__.__name__}")
        if df is not None and not df.empty:
            out[f"指数_{label}"] = df.astype(str)
            _save_raw("jindex", f"指数_{label}", ".csv",
                      df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
            job.log("success", f"指数補助({label}) {len(df)}行を取得")
            if label == "関連指数の値":
                _index_values_latest(job, df, out)
    return asof, out


def _index_values_latest(job, files, out):
    """「関連指数の値」は月ごとの配布CSVの目録（Date / file）。中身は最新月のCSVにある。
    いちばん新しい月の1本だけ取って「指数_関連指数の値_最新月」に入れる（月の列を足す）。"""
    if "Date" not in files.columns or "file" not in files.columns:
        return
    try:
        latest = files.sort_values("Date", ascending=False).iloc[0]
        url = urllib.parse.urljoin("https://www.jpx.co.jp/", str(latest["file"]))
        if not url.startswith("https://www.jpx.co.jp/"):
            return                                   # 公式の配布だけ
        from .settings import SLEEP_FLOOR
        time.sleep(SLEEP_FLOOR)                       # 理念1：公式に負荷をかけない間隔
        raw = _get(url, timeout=30)
        df = _df_from_csv_text(_decode_csv(raw))
        if df is None or df.empty:
            return
        df.insert(0, "月", str(latest["Date"]))
        out["指数_関連指数の値_最新月"] = df.astype(str)
        _save_raw("jindex", "指数_関連指数の値_最新月", ".csv", raw, len(df), source_url=url, job=job)
        job.log("success", f"関連指数の値 {latest['Date']} 月分 {len(df)}行を取得")
    except Exception as e:
        job.log("warn", f"関連指数の値（最新月のCSV）を取れませんでした: {_short_err(e)}")


def _collect_index_entries(node, section, out):
    """marketName を持つ辞書を指数エントリとみなし、入れ子を問わず再帰的に集める。"""
    if isinstance(node, dict):
        if "marketName" in node:
            rec = {"区分": section, "指数名": node.get("marketName")}
            for key, jp in _IDX_FIELDS:
                rec[jp] = to_num(node.get(key))        # "4,162.26"/"--"/"-5.41" を数値化
            out.append(rec)
        else:
            for v in node.values():
                _collect_index_entries(v, section, out)
    elif isinstance(node, list):
        for v in node:
            _collect_index_entries(v, section, out)


def fetch_jindex(job):
    """JPXの指数リアルタイム値（準リアルタイム・公式S3配信JSON）を1回だけ取得する。既定オフ。"""
    import email.utils
    from datetime import timedelta, timezone

    job.log("info", "JPX 指数リアルタイム値（公式配信JSON）を取得します（1回のみ）")
    rows, lastmod, used, last_err = [], None, None, ""
    for u in JPX_INDEX_URLS:                            # 3.1 を本命、ダメなら 3 にフォールバック
        try:
            req = urllib.request.Request(u, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                lm = r.headers.get("Last-Modified")
        except Exception as e:
            last_err = str(e)[:80]
            continue
        text = raw.decode("utf-8", errors="replace")
        try:
            obj = json.loads(text[text.index("{"): text.rindex("}") + 1])   # 先頭の --- を飛ばす
        except (ValueError, json.JSONDecodeError) as e:
            last_err = f"解析失敗: {str(e)[:60]}"
            continue
        got = []
        for sec, val in obj.items():
            _collect_index_entries(val, sec, got)
        if got:
            rows, lastmod, used = got, lm, u
            break
    if not rows:
        job.log("error", f"指数JSONを取得/解析できません（{last_err or '不明'}）")
        return {"エラー": pd.DataFrame([{"メッセージ": f"指数取得失敗: {last_err or '不明'}"}])}
    if used and used.endswith("3.txt"):
        job.log("warn", "3.1 配信が不可のため旧 3 にフォールバックしました（指数系統が少なめ）")

    asof = ""
    if lastmod:                                        # データ時刻は Last-Modified(JST)
        try:
            dt = email.utils.parsedate_to_datetime(lastmod)
            asof = dt.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S JST")
        except Exception:
            asof = lastmod

    # 補助データ（更新時刻/一覧HTML/メタXML）。time.txt の時刻があれば Last-Modified より優先。
    aux_time, aux_sheets = _fetch_jindex_aux(job)
    if aux_time:
        asof = aux_time

    df = pd.DataFrame(rows)
    if asof:
        df.insert(0, "データ時刻", asof)
    _save_raw("jindex", "市場指数", ".csv", df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
    job.rows = len(df)
    job.log("success", f"{len(df)} 指数を取得しました（{asof or '時刻不明'}）")
    out = {"市場指数": df}
    out.update(aux_sheets)
    return out


# ── ODX（大阪デジタルエクスチェンジ・PTS）───────────────────────────────────
# 理念2：公式PTSが配布するファイルを直接取る。日報は一覧API、信用残・品貸料は
# contents/file ポインタAPIが返す絶対URLを辿って取得する。
# どのAPIもブラウザ用ヘッダ（Referer/Origin）が無いと 403/500 を返すため付与する（Cookie不使用）。
ODX_API = "https://api.odx.co.jp/eq/search/daily-report?lang=JA"
ODX_BASES = ("https://www.odx.co.jp/equity/", "https://www.odx.co.jp/", "https://api.odx.co.jp/")
ODX_CONTENTS_API = "https://api.odx.co.jp/contents/file?contentsCode="
ODX_TABLE_API = "https://api.odx.co.jp/contents/table?contentsCode="
# contents/file（Fコード）：ポインタJSON {url, filename, updatetime} → 実ファイル(xlsx/csv)
ODX_CONTENTS = [
    ("F5020", "ODX信用残高"),        # ODX_MARGIN_OUTSTANDING（売残/買残）
    ("F5010", "ODX信用残_日々公表"),  # ODX_MARGIN_PUBLICATION
    ("F5030", "ODX信用現在高"),      # ODX_MARGIN_CURRENT
    ("F5050", "ODX品貸料率"),        # ShinagahiRate.csv
    ("F6010", "ODX市況概況"),        # MarketOverview.csv
    # 銘柄まわり。日本語の銘柄名と、信用・貸借の区分を持つ。
    ("F3010", "ODX取扱銘柄一覧"),    # StockList.csv（銘柄コード・銘柄名・売買単位 約4,200件）
    ("F3020", "ODX売買単位変更"),    # TradeUnitChange.csv
    ("F3030", "ODX信用銘柄一覧"),    # MarginStockList.csv（制度信用取引区分・貸借取引区分）
    # 空売りの可否に直結する。新規売り停止・貸株注意喚起・日々公表・委託保証金率の
    # 引上げ・現引き停止が1枚にまとまっている。
    ("F4000", "ODX信用規制"),        # MarginRestrict.csv
]
# contents/table（Tコード）：JSONの表を直接返す {updatetime, list:[{localCode, name, …}]}
# コードはページごとに異なるため既定は空。設定 odx_table_codes で追加する。
ODX_TABLES = []
ODX_HEADERS = {**HEADERS, "Accept": "application/json,*/*",
               "Origin": "https://www.odx.co.jp",
               "Referer": "https://www.odx.co.jp/equity/ja/market_info/daily_report/"}


def _odx_json(url):
    req = urllib.request.Request(url, headers=ODX_HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def _odx_list():
    """日報一覧APIを取得し (updateTime, [(日付, 相対パス)…] 新しい順) を返す。"""
    obj = _odx_json(ODX_API)
    items = []
    for row in obj.get("table", {}).get("body", []):
        d = p = None
        for cell in (row if isinstance(row, list) else []):
            for k, v in cell.items():
                if k.startswith("secrets") and isinstance(v, str):
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                        d = v
                    elif v.lower().endswith((".xlsx", ".xls", ".csv", ".pdf")):
                        p = v.lstrip("/")
        if d and p:
            items.append((d, p))
    items.sort(reverse=True)
    return obj.get("updateTime"), items


def _odx_parse(raw, filename):
    """ODX配布ファイル(xlsx/xls/csv)をDataFrameにする。見出し行を探して整形する。"""
    from .merge import _find_header
    from .utils import read_excel_bytes
    ext = os.path.splitext(filename or "")[1].lower()
    if ext == ".csv":
        return _df_from_csv_text(_decode_csv(raw)), ext
    df = read_excel_bytes(raw, "x" + (ext or ".xlsx"), header=None)
    tidy = _find_header(df)
    return (tidy if tidy is not None and not tidy.empty else df), (ext or ".xlsx")


def _odx_sheets(raw):
    """ODXの日報Excelを**全シート**読む。{シート名: DataFrame}。

    日報は5シート（概算表／株券／投資信託受益証券／投資証券／その他）あり、
    **四本値は2枚目以降にしか無い**。先頭シートだけ読むと概算表の8行で終わり、
    株券3,692件の四本値を丸ごと捨てることになる（理念3に反する）。
    """
    import io

    import pandas as pd
    from .merge import _find_header
    out = {}
    for name, df in pd.read_excel(io.BytesIO(raw), dtype=str, header=None,
                                  sheet_name=None, engine="openpyxl").items():
        tidy = _find_header(df)
        out[str(name).strip()] = tidy if tidy is not None and not tidy.empty else df
    return out


def _odx_get(urls, timeout=60):
    """候補URL（絶対URL1本、または相対パスを複数ベースで）を順に試して最初の成功を返す。"""
    for u in urls:
        try:
            return _get(u, timeout=timeout), u
        except Exception:
            continue
    return None, None


def _odx_table_df(code):
    """contents/table?contentsCode=... の {updatetime, list:[…]} を整形して返す。
    localCode があれば証券コード列にする。"""
    j = _odx_json(ODX_TABLE_API + code)
    lst = j.get("list") or j.get("data") or []
    if not isinstance(lst, list) or not lst:
        return pd.DataFrame(), j.get("updatetime")
    df = pd.json_normalize(lst)
    if "localCode" in df.columns:                     # 証券コード列として前に出す
        df = df.rename(columns={"localCode": "証券コード"})
        cols = ["証券コード"] + [c for c in df.columns if c != "証券コード"]
        df = df[cols]
    return df, j.get("updatetime")


def _odx_pairs(items, user):
    """組み込み既定 + 設定のユーザー追加を (code, label) に正規化して結合する。"""
    out = list(items)
    for it in (user or []):
        if isinstance(it, (list, tuple)) and len(it) >= 2:
            out.append((str(it[0]), str(it[1])))
        elif isinstance(it, str) and it.strip():
            out.append((it.strip(), it.strip()))
    seen, uniq = set(), []
    for code, label in out:
        if code not in seen:
            seen.add(code); uniq.append((code, label))
    return uniq


def fetch_odx(job):
    """ODX（大阪デジタルエクスチェンジ）の公式配布を取得する。既定オフ。
    日報（一覧API→最新Excel）＋信用残・品貸料（contents/fileポインタAPI→実ファイル）。"""
    from .merge import _code_column
    job.log("info", "ODX（公式PTS配布）：日報・信用残・品貸料を取得します")
    payload, total = {}, 0

    # 1) 日報（最新1本）
    try:
        upd, items = _odx_list()
        if items:
            date_s, path = items[0]
            job.log("info", f"日報一覧 {len(items)} 件（更新 {upd}）→ 最新 {date_s}")
            time.sleep(1.5)
            cand = [path] if path.startswith("http") else [urllib.parse.urljoin(b, path) for b in ODX_BASES]
            raw, url = _odx_get(cand)
            if raw is not None:
                # 日報は5シート。四本値は2枚目以降にしかないので全シート読む
                try:
                    sheets = _odx_sheets(raw)
                except Exception as e:
                    df, ext = _odx_parse(raw, path)      # 読めない形なら先頭だけ
                    sheets, ext = {"概算表": df}, ext
                    job.log("warn", f"日報の全シート読みに失敗したので先頭だけ使います: {e}")
                else:
                    ext = os.path.splitext(path)[1].lower() or ".xlsx"
                _save_raw("odx", f"ODX日報_{date_s}", ext, raw,
                          sum(len(d) for d in sheets.values()), source_url=url, job=job)
                for sname, df in sheets.items():
                    key = safe_sheet_name(f"ODX日報_{sname}_{date_s}")
                    payload[key] = df.astype(str)
                    total += len(df)
                    job.log("success", f"{key} — {len(df)} 行")
                job.log("info", f"日報 {len(sheets)} シート・計 "
                                f"{sum(len(d) for d in sheets.values())} 行"
                                f"（{url.rsplit('/', 1)[-1]}）")
            else:
                job.log("error", f"日報ファイルを取得できません（{path}）")
                _manifest.failed("ODX日報_株券", reason="日報ファイルを取得できません", url=path, source="odx")
        else:
            job.log("warn", "日報一覧が空でした")
            _manifest.failed("ODX日報_株券", reason="日報一覧が空でした", source="odx")
    except Exception as e:
        job.log("error", f"ODX日報の取得に失敗: {e}")
        _manifest.failed("ODX日報_株券", reason=str(e), source="odx")

    opts = getattr(job, "opts", {}) or {}

    # 2) 信用残・品貸料・市況（contents/file ポインタ → 実ファイル）。設定で追加可
    for code, sheet in _odx_pairs(ODX_CONTENTS, opts.get("odx_file_codes")):
        if job.stop_flag.is_set():
            break
        time.sleep(1.5)                               # 理念1：各リクエストを空ける
        try:
            j = _odx_json(ODX_CONTENTS_API + code)
            furl, fname, fupd = j.get("url"), j.get("filename"), j.get("updatetime")
            if not furl:
                job.log("warn", f"{sheet}({code}): ポインタにURLがありません")
                _manifest.failed(sheet, reason="ポインタにURLがありません", source="odx")
                continue
            time.sleep(1.5)
            raw, url = _odx_get([furl])
            if raw is None:
                job.log("error", f"{sheet}({code}): ファイルを取得できません（{furl}）")
                _manifest.failed(sheet, reason="ファイルを取得できません", url=furl, source="odx")
                continue
            df, ext = _odx_parse(raw, fname or furl)
            name = f"{sheet}_{fupd}" if fupd else sheet
            _save_raw("odx", name, ext, raw, len(df), job=job)
            payload[sheet] = df.astype(str)
            add_tidy_sheet(job, payload, sheet, raw, ext)
            total += len(df)
            cc = ""
            try:
                cc = "／コード列あり" if _code_column(df) is not None else ""
            except Exception:
                pass
            job.log("success", f"{sheet} — {len(df)} 行（{fname}）{cc}")
        except Exception as e:
            job.log("error", f"{sheet}({code}): {e}")
            _manifest.failed(sheet, reason=str(e), source="odx")

    # 3) contents/table（Tコード）：JSONの表を直接取得。既定は空、設定 odx_table_codes で追加
    for code, sheet in _odx_pairs(ODX_TABLES, opts.get("odx_table_codes")):
        if job.stop_flag.is_set():
            break
        time.sleep(1.5)
        try:
            df, tupd = _odx_table_df(code)
            if df.empty:
                job.log("warn", f"{sheet}({code}): 表が空でした")
                continue
            name = f"{sheet}_{tupd[:10]}" if tupd else sheet
            _save_raw("odx", name, ".csv", df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
            payload[sheet] = df.astype(str)
            total += len(df)
            job.log("success", f"{sheet} — {len(df)} 行（table {code}）")
        except Exception as e:
            job.log("error", f"{sheet}({code}): {e}")
            _manifest.failed(sheet, reason=str(e), source="odx")

    if not payload:
        job.log("warn", "ODX：取得できたファイルがありません（Referer制限・一時障害の可能性）")
        return {"エラー": pd.DataFrame([{"メッセージ": "ODX取得失敗"}])}
    job.rows = total
    return payload


# ── JPX 先物（port.jpx.co.jp・公式JSON）────────────────────────────────────
# 理念2：先物ポータルの公式JSON（F=ctl/future。名称はqjsonpだがJSONP包みなしの素JSON）を取得。
# 株式ではなくデリバティブ（証券コードなし）＝市場コンテキスト用。1セッション1回・既定オフ。
JFUT_API = "https://port.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx?F=ctl/future&DISPTYPE="
JFUT_SESSIONS = [("day_through", "日中"), ("night", "ナイト")]
# 確信のあるフィールドだけ和名化（DOP/DHP/DLP/DPP/DV は jquote と同じJPXコード）。残りは原コード保持。
JFUT_MAP = {"DELI": "限月", "DELIE": "限月(英)", "DOP": "始値", "DHP": "高値",
            "DLP": "安値", "DPP": "現在値", "DPPT": "時刻", "DV": "出来高",
            "DOI": "取組高", "ST": "清算値", "QAP": "売気配値", "QBP": "買気配値",
            "DSPH": "値幅上限", "DSPL": "値幅下限"}


def fetch_jfut(job):
    """JPXの先物（日中・ナイト）の公式JSONを取得する。既定オフ。
    23商品×限月を1行ずつに展開。確信のある列は和名化し、他は原コードのまま残す。"""
    job.log("info", "JPX 先物（日中/ナイト・公式JSON）を取得します")
    payload, total = {}, 0
    for i, (disp, label) in enumerate(JFUT_SESSIONS):
        if i:
            time.sleep(1.5)                               # 理念1：セッション間も待つ
        try:
            text = _get(JFUT_API + disp, timeout=30).decode("utf-8", errors="replace")
            obj = json.loads(text[text.index("{"): text.rindex("}") + 1])
            groups = (obj.get("section1") or {}).get("data") or []
            rows = []
            for g in groups:
                gname = g.get("name") or g.get("namee") or ""
                for fut in (g.get("future") or []):
                    rec = {"商品": gname, "セッション": label}
                    for k, v in fut.items():
                        rec[JFUT_MAP.get(k, k)] = v
                    rows.append(rec)
            if not rows:
                job.log("warn", f"先物({label})：データが空でした（時間帯により正常）")
                continue
            df = pd.DataFrame(rows)
            _save_raw("jfut", f"JPX先物_{label}", ".csv",
                      df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
            payload[f"JPX先物_{label}"] = df.astype(str)
            total += len(df)
            job.log("success", f"JPX先物_{label} — {len(df)} 行 / {len(groups)} 商品")
        except Exception as e:
            job.log("error", f"先物({label}): {e}")
    if not payload:
        job.log("warn", "JPX先物：取得できませんでした（時間帯・一時障害の可能性）")
        return {"エラー": pd.DataFrame([{"メッセージ": "JPX先物取得失敗"}])}
    job.rows = total
    return payload


# ── Japannext 詳細（jpts モード）────────────────────────────────────────────
# japannext.co.jp が公開する CSV / JSON / 信用残高xlsx を網羅取得する。既定オフ。
# すべて公式配布。取得物は必ず raw 保存（理念3）、表は best-effort で解析。
JPTS_HOST = "https://www.japannext.co.jp"
_CS = f"{JPTS_HOST}/csv_download"
_PB = f"{JPTS_HOST}/pub_data"

# 銘柄マスター（JSON。Orderbook行に各種フラグ）
JPTS_MASTER = [
    ("Japannext銘柄マスター_昼", f"{_PB}/daily_trade_data/JNX_MASTER_DAY.json"),
    ("Japannext銘柄マスター_夜", f"{_PB}/daily_trade_data/JNX_MASTER_NIGHT.json"),
]
# 当日CSV（日付なしエンドポイント。末尾はセッション/区分コード）
JPTS_CSV = [
    ("売買代金別", f"{_CS}/dnd_by_turnover"),
    ("市場シェア別", f"{_CS}/dnd_by_marketshare"),
    ("ヒストリカル売買代金", f"{_CS}/dnd_historical_turnover"),
    # DAYU=U-Market。制限値幅が東証の約2倍（同社の公表資料）。名前に出しておく
    ("銘柄ディレクトリ_Uマーケット昼", f"{_CS}/dnd_sec_directory/DAYU"),
    ("銘柄ディレクトリ_夜", f"{_CS}/dnd_sec_directory/NGHT"),
    ("歩み値_夜", f"{_CS}/dnd_ha/NGHT"),
    ("空売り規制CB_夜", f"{_CS}/dnd_ss_cb/NGHT"),
    ("売買単位調整_昼X", f"{_CS}/dnd_trd_unit_adj/DAYX"),
    ("トップランキング_昼X", f"{_CS}/dnd_top_ranking/DAYX"),
    ("マーケットムーバー_夜", f"{_CS}/dnd_market_movers/NGHT"),
    ("信用情報_除外", f"{_CS}/dnd_margin_info/disqualified/STD"),
    ("信用情報_選定", f"{_CS}/dnd_margin_info/selected/STD"),
    ("信用規制_日次", f"{_CS}/dnd_margin_restrictions/daily/SEL"),
    ("信用規制_委託保証金", f"{_CS}/dnd_margin_restrictions/collateral/SEL"),
    ("信用規制_貸株", f"{_CS}/dnd_margin_restrictions/loan/SEL"),
    ("信用規制_特別", f"{_CS}/dnd_margin_restrictions/special"),
    # URLの末尾は種別で、ツールは片方しか見ていなかった。
    #   信用情報   STD=制度信用 / LOAN=貸借      （貸借だけで1,685銘柄ある）
    #   信用規制   SEL=選定・適用 / RMV=解除
    # 既存の名前は変えない（この名前で読んでいる予想ツール側が動かなくなるため）。
    ("信用情報_選定_貸借", f"{_CS}/dnd_margin_info/selected/LOAN"),
    ("信用情報_除外_貸借", f"{_CS}/dnd_margin_info/disqualified/LOAN"),
    ("信用規制_日次_解除", f"{_CS}/dnd_margin_restrictions/daily/RMV"),
    ("信用規制_委託保証金_解除", f"{_CS}/dnd_margin_restrictions/collateral/RMV"),
    ("信用規制_貸株_解除", f"{_CS}/dnd_margin_restrictions/loan/RMV"),
    ("Web信用情報", f"{_PB}/margin/web_margin_info.csv"),
]
# セッション別の取りこぼしを埋める。
# 6つのエンドポイントに DAY / DAYX / DAYU / NGHT の4セッションがあるのに、
# 対応していたのは7通りだけで17通り落としていた。
# 中身は全部違う（同じ銘柄でも基準値と値幅がセッションごとに違う。
# DAYU は東証の約2倍、NGHT は翌営業日の基準値）。
JPTS_CSV += [
    ("銘柄ディレクトリ_昼", f"{_CS}/dnd_sec_directory/DAY"),
    ("銘柄ディレクトリ_昼X", f"{_CS}/dnd_sec_directory/DAYX"),
    ("歩み値_昼", f"{_CS}/dnd_ha/DAY"),
    ("歩み値_昼X", f"{_CS}/dnd_ha/DAYX"),
    ("歩み値_Uマーケット昼", f"{_CS}/dnd_ha/DAYU"),
    ("空売り規制CB_昼", f"{_CS}/dnd_ss_cb/DAY"),
    ("空売り規制CB_昼X", f"{_CS}/dnd_ss_cb/DAYX"),
    ("空売り規制CB_Uマーケット昼", f"{_CS}/dnd_ss_cb/DAYU"),
    ("マーケットムーバー_昼", f"{_CS}/dnd_market_movers/DAY"),
    ("マーケットムーバー_昼X", f"{_CS}/dnd_market_movers/DAYX"),
    ("マーケットムーバー_Uマーケット昼", f"{_CS}/dnd_market_movers/DAYU"),
    ("売買単位調整_昼", f"{_CS}/dnd_trd_unit_adj/DAY"),
    ("売買単位調整_Uマーケット昼", f"{_CS}/dnd_trd_unit_adj/DAYU"),
    ("売買単位調整_夜", f"{_CS}/dnd_trd_unit_adj/NGHT"),
    # トップランキングは売買代金上位50銘柄で、四本値が付いている
    ("トップランキング_昼", f"{_CS}/dnd_top_ranking/DAY"),
    ("トップランキング_Uマーケット昼", f"{_CS}/dnd_top_ranking/DAYU"),
    ("トップランキング_夜", f"{_CS}/dnd_top_ranking/NGHT"),
]
# 日付入りCSV（直近営業日から遡る。{date}=YYYY-MM-DD）
JPTS_DATED_CSV = [
    ("FSA日報_株式", f"{_PB}/fsa_daily_reports/jnx_daily_report_EQUITIES_{{date}}.csv"),
    ("FSA日報_JGB", f"{_PB}/fsa_daily_reports/jnx_daily_report_JGB_{{date}}.csv"),
    ("FSA四本値_Uマーケット昼", f"{_PB}/fsa_daily_reports/jnx_daily_stock_quotation_DAYU_{{date}}.csv"),
    ("FSA四本値_昼X", f"{_PB}/fsa_daily_reports/jnx_daily_stock_quotation_DAYX_{{date}}.csv"),
    ("FSA四本値_昼", f"{_PB}/fsa_daily_reports/jnx_daily_stock_quotation_DAY_{{date}}.csv"),
    ("FSA四本値_JGB", f"{_PB}/fsa_daily_reports/jnx_daily_stock_quotation_JGB_{{date}}.csv"),
    ("FSA四本値_夜", f"{_PB}/fsa_daily_reports/jnx_daily_stock_quotation_NGHT_{{date}}.csv"),
]
# 相場情報（pts_info）。全銘柄の四本値＋売買高が入っている。
# 掲載ページ pub_data/pts_info/pts_info_execution.html は中身をJSで描くので、
# 以前「JS描画で重複」と判断して見送っていたが、本体はこの .js で、
# **日次CSVが出る前（夜間セッション中）でも取れる**という利点がある。
# 市場コードは掲載ページの市場セレクタ（id="mkt-*"）から取った。
_PI = f"{_PB}/pts_info"
JPTS_INFO_REF = f"{_PI}/pts_info_stock_ref_data.js"      # コード→銘柄名・種類・売買単位
JPTS_INFO_JS = [
    ("相場情報_昼", f"{_PI}/pts_info_execution_J.js"),
    ("相場情報_昼X", f"{_PI}/pts_info_execution_X.js"),
    ("相場情報_Uマーケット昼", f"{_PI}/pts_info_execution_U.js"),
    ("相場情報_夜", f"{_PI}/pts_info_execution_N.js"),
]
# 掲載ページのJSが使っている列の順（field_name_list）。
_PI_COLS = ("銘柄コード", "状態", "有価証券の種類", "売買単位",
            "始値", "高値", "安値", "直近値", "売買高")
_PI_ROW_RE = re.compile(r"^\s*\w+\[\s*\d+\s*\]\s*=\s*\[(.*?)\]\s*;", re.M)


def _jpts_js_rows(raw):
    """`name[ 1 ] = [ "a", "b", … ];` の並びを取り出す。コメント行は入らない。

    素朴に "," で切ってはいけない。銘柄名に引用符の中のカンマが入る
    （"KYOKUYO CO., LTD."）ので、列がひとつずれて名前が2つに割れる。
    引用符を理解するcsvパーサに任せる。
    """
    import csv
    import io
    txt = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw
    out = []
    for m in _PI_ROW_RE.finditer(txt):
        try:
            vals = next(csv.reader(io.StringIO(m.group(1)), skipinitialspace=True))
        except StopIteration:
            continue
        vals = [v.strip() for v in vals]
        if vals and vals[0]:
            out.append(vals)
    return out


def _jpts_info_df(raw, ref_raw=None):
    """相場情報の .js を表にする。銘柄名は参照データ（別ファイル）から補う。

    掲載ページも同じことをしている（mdata は状態・種類・売買単位が空で、
    参照データ側の値を画面で埋めている）。
    """
    rows = _jpts_js_rows(raw)
    if not rows:
        return pd.DataFrame()
    width = len(_PI_COLS)
    rows = [(r + [""] * width)[:width] for r in rows]
    df = pd.DataFrame(rows, columns=list(_PI_COLS))
    ref = {}
    for r in _jpts_js_rows(ref_raw or b""):
        if len(r) >= 2:
            ref[r[0]] = (r[1], r[2] if len(r) > 2 else "", r[3] if len(r) > 3 else "")
    if ref:
        df.insert(1, "銘柄名", df["銘柄コード"].map(lambda c: ref.get(c, ("", "", ""))[0]))
        for col, i in (("有価証券の種類", 1), ("売買単位", 2)):
            filled = df["銘柄コード"].map(lambda c: ref.get(c, ("", "", ""))[i])
            df[col] = [b if str(a).strip() in ("", "nan") else a
                       for a, b in zip(df[col], filled)]
    return df


# 日付入りxlsx（信用残高。{ymd}=YYYYMMDD）
JPTS_DATED_XLSX = [
    ("信用残高_日次", f"{_PB}/margin_reports/JNX_BALANCE_REPORT_DAILY_{{ymd}}.xlsx"),
    ("信用残高_全体", f"{_PB}/margin_reports/JNX_BALANCE_REPORT_ALL_{{ymd}}.xlsx"),
    ("信用残高_合計", f"{_PB}/margin_reports/TOTAL_CREDIT_BALANCE_{{ymd}}.xlsx"),
]
# 遡る日数（既定10日）。信用残高_合計は週1回（金曜日付）で、出るのが翌週の後半なので
# 10日では前の週のファイルに届かない日がある（2026-12-15 は 12/04 分が最新で、11日前）。
JPTS_BACK_DAYS = {"信用残高_合計": 21}


_DATE_IN_DATA = re.compile(r"^(date|日付|取引日|basedate|trade.?date)$", re.I)
# 「Date」列に日付でない値が混ざることがある。Japannext のCSVは先頭2行が
#   Market,Date
#   NGHT,2026-12-09
# というメタで、本体の列数がこれと同じ2列だと（売買単位調整など）メタ行が
# 列見出しになり、Date列に銘柄名が入る。そのまま最大値を取ると
# 「TSE REIT L」を日付と読んでシート名が壊れる。日付の形のものだけ見る。
_DATE_VALUE_RE = re.compile(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}")


def _note_internal_date(job, sheet, df, expect=None):
    """表の中に入っている日付を見て、取得日と違えば知らせる。

    日付なしのURL（当日ぶんを返す口）は、相手の都合で古い日を返すことがある。
    実際に、同じ1回の取得の中で 12-07・12-04・11-20 の3つが混ざっていた。
    ファイル名からは分からないので、中の日付をログと戻り値で見えるようにする。
    """
    if job is None or df is None or getattr(df, "empty", True):
        return None
    cols = [c for c in df.columns if _DATE_IN_DATA.match(str(c).split(".")[-1].strip())]
    if not cols:
        return None
    vals = (df[cols[0]].dropna().astype(str).str.strip()
            .replace("", pd.NA).dropna().unique().tolist())
    vals = [v for v in vals if _DATE_VALUE_RE.match(v)]   # 日付でない値は捨てる
    if not vals:
        return None
    inside = sorted(vals)[-1][:10]
    expect = expect or date.today().isoformat()
    if inside and inside != expect:
        try:
            job.log("warn", f"{sheet}: 中の日付は {inside} です"
                            f"（取得日 {expect} と違います。相手が直近営業日ぶんを"
                            f"返しているか、更新が止まっている可能性）")
        except Exception:
            pass
    return inside


_META_DATE_RE = re.compile(r"^(20\d\d)[-/](\d{1,2})[-/](\d{1,2})")


def _jpts_split_meta(lines, look=6):
    """覚え書きの固まりと本体を、**空行**で切り分ける。

    Japannextの配布CSVはこの形をしている。

        Market,セッション,Date,Update Time (JST)      ← 覚え書き
        DAY,J-Market 昼,2026-12-11,2026-12-11 09:17:54
        ,,,                                          ← 空行
        SYMBOL,SYMBOL,Security Name,Value (JPY)      ← 本当の見出し
        6857,6857,ADVANTEST CORP.,13929828030

        Update Time(JST),2026-12-11 09:18:05         ← 覚え書き（1行だけの形）
        ,
        Symbol,Security Name

    空行までを落とさないと、覚え書きが見出しに採られて本当の列名が1行目の
    データに落ち、列もそこで打ち切られる。売買代金別4,201行が
    SYMBOL / Security Name / Value (JPY) を失っていたのがこれ。

    返り値 (覚え書きの行, 本体の行, 覚え書きにあった日付)。
    空行が無ければ (lines, [], "")＝そのまま使う。
    """
    for i, line in enumerate(lines[:look]):
        if line.strip(", \t"):                 # 空行＝カンマと空白だけの行
            continue
        body = [x for x in lines[i + 1:]]
        while body and not body[0].strip(", \t"):
            body.pop(0)
        if not body:
            return lines, [], ""
        head = lines[:i]
        # 空行があるだけで切らない。覚え書きらしい印がある場合だけ切る。
        # 印は実物に出ていた2つ: 先頭が Market, か、どこかに Update Time がある。
        joined = " ".join(head).lower()
        if not (joined.startswith("market,") or "update time" in joined):
            return lines, [], ""
        date = ""
        for h in head:
            for cell in h.split(","):
                m = _META_DATE_RE.match(cell.strip().strip('"'))
                if m:
                    date = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                    break
            if date:
                break
        return head, body, date
    return lines, [], ""


def _jpts_csv_df(raw):
    """Japannext CSV をDataFrameに。先頭のメタ行を落とす。

    メタ行は2種類ある。
      ・`TIME,...`              1行
      ・`Market,Date` ＋ 値の行  2行（例 `NGHT,2026-12-09`）

    後者は、本体の列数がメタと同じ2列だと（売買単位調整）見出しの判定で
    引き分けて先頭のメタ行が列名に採用され、列が `Market,Date`、
    中身が `Symbol / Security Name` という表になっていた。
    メタ行は落とし、そこに入っていた日付は `Date` 列として本体に足す
    （中の日付の検査にも使うため）。
    """
    text = _decode_csv(raw)
    lines = text.splitlines()
    if lines and lines[0].upper().startswith("TIME,"):
        return _jpts_fix_session(_df_from_csv_text("\n".join(lines[1:])))
    meta_date = ""
    if len(lines) >= 3 and lines[0].strip().upper().replace(" ", "") == "MARKET,DATE":
        parts = [c.strip() for c in lines[1].split(",")]
        if len(parts) >= 2:
            meta_date = parts[1]
        lines = lines[2:]
        text = "\n".join(lines)
    else:
        head, rest, got = _jpts_split_meta(lines)
        if rest:
            meta_date = got
            lines, text = rest, "\n".join(rest)
    df = _jpts_fix_session(_df_from_csv_text(text))
    if meta_date and not df.empty and not any(
            str(c).strip().lower() in ("date", "日付") for c in df.columns):
        df["Date"] = meta_date          # 中の日付の検査が使う
    return df


# セッションが入る列。CSVは Market、JSONは Group。
_SESSION_COLS = ("group", "market", "session", "セッション区分")


def _jpts_fix_session(df):
    """セッション列の表記をそろえ、説明列を足す。

    CSVの Market は 'DAY'、JSONの Group は 'DAY '（末尾に半角スペース）で来る。
    == 'DAY' で絞るとJSON側が0件になり、気づかないまま「データが無い」と読める。
    値を正規化し、先頭に「セッション」列（U-Marketなら値幅が東証の約2倍と明記）を足す。
    """
    from . import normalize

    hits = [c for c in df.columns
            if str(c).split(".")[-1].strip().lower() in _SESSION_COLS]
    if not hits:
        return df
    df = df.copy()
    for col in hits:
        df[col] = df[col].map(
            lambda v: normalize.canon_session(v) if isinstance(v, str) else v)
    if "セッション" not in df.columns:
        label = df[hits[0]].map(
            lambda v: normalize.session_label(v) if isinstance(v, str) and v else None)
        if label.notna().any():
            df.insert(min(len(df.columns), 1), "セッション", label)
    return df


def _jpts_master_df(raw):
    """JNX_MASTER_*.json（配列）から Orderbook 行を取り出して表にする。"""
    data = json.loads(_decode_csv(raw))
    rows = [r for r in data if isinstance(r, dict) and r.get("MessageType") == "Orderbook"]
    df = pd.json_normalize(rows) if rows else pd.json_normalize(data)
    return _jpts_fix_session(df)


# 福証/札証/名証は「存在しない日付ファイル」に対し 404 ではなく HTTP 200 でサイトの通常
# ページ（トップ等）を返すことがある（ソフト404）。これを配布ファイルと誤認するとトップHTMLを
# .pdf 等として保存してしまう。一方で福証の一部xlsは正規データでもHTML表なので、HTML全部を
# 弾くのではなく「サイトの枠（トップ/ヘッダ/GTM/検索窓）を持つページ」だけを無効扱いにする。
_SITE_PAGE_MARKERS = (b"p-top", b'nav class="header"', b"header__logo",
                      b"header-top__", b"googletagmanager", b"gtm-",
                      b"google tag manager", b"cse.google.com")


def _looks_like_site_page(raw):
    if not raw:
        return False
    head = raw[:16384].lower()
    if b"<html" not in head and b"<!doctype html" not in head and b"<body" not in head:
        return False                                    # そもそもHTMLでない＝ファイル本体
    return any(m in head for m in _SITE_PAGE_MARKERS)   # サイト枠あり＝ソフト404ページ


def _jpts_recent(tmpl, back=10):
    """日付入りURLを直近営業日から遡って最初に存在した日を取る。{date}/{ymd}/{ym}/{ymd2} 対応。
    {ymd2}=YYMMDD（2桁年。名証の karahibi 用）。ソフト404（サイト通常ページ）は無効扱いで遡る。"""
    from datetime import date, timedelta
    d = date.today()
    for _ in range(back + 1):
        if d.weekday() < 5:
            url = tmpl.format(date=d.isoformat(), ymd=d.strftime("%Y%m%d"),
                              ym=d.strftime("%Y%m"), ymd2=d.strftime("%y%m%d"))
            try:
                raw = _get(url, timeout=60)
                if raw and not _looks_like_site_page(raw):
                    return url, raw
            except Exception:
                pass
        d -= timedelta(days=1)
    return None, None


def _recent_month(tmpl, back=4):
    """月次URL（{ym}=YYYYMM, {ym2}=YYMM）を当月から遡って最初に存在した月を取る。
    {ym2} は2桁年（名証の gepo_* 用）。"""
    from datetime import date
    y, m = date.today().year, date.today().month
    for _ in range(back + 1):
        url = tmpl.format(ym=f"{y:04d}{m:02d}", ym2=f"{y % 100:02d}{m:02d}")
        try:
            raw = _get(url, timeout=60)
            if raw and not _looks_like_site_page(raw):   # ソフト404（通常ページ）は無効扱い
                return url, raw
        except Exception:
            pass
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return None, None


def _jpts_url_date(url):
    """日付入りURLの日付（YYYY-MM-DD）。無ければ None。"""
    m = re.search(r"\d{4}-\d{2}-\d{2}", url or "") or re.search(r"\d{8}", url or "")
    if not m:
        return None
    g = m.group(0)
    return g if "-" in g else f"{g[0:4]}-{g[4:6]}-{g[6:8]}"


def _jpts_sheet_name(datestr, sheet):
    """Japannextのシート名。Excelの31字に収まらないときは前置きを短くする。

    `Japannext_2026-12-09_` だけで21字あるため、長い項目名では末尾が切り落ちる。
    末尾は「_夜」「_昼X」「_Uマーケット昼」のように昼夜や立会を表すので、
    そこが消えると昼と夜の区別がつかなくなる（実際に
    マーケットムーバー_夜 が「_夜」を失っていた）。
    31字に収まる名前はこれまでどおりにして、収まらないものだけ
    `JN20261209_<項目>` の形にする（既存の名前を変えると、この名前で
    読んでいる予想ツール側が動かなくなるため）。
    """
    full = f"Japannext_{datestr}_{sheet}"
    if len(full) <= 31:
        return full
    short = f"JN{str(datestr).replace('-', '')}_{sheet}"
    if len(short) <= 31:
        return short
    # それでも長いときは、末尾（昼夜の別）を必ず残して中ほどを削る
    tail = sheet[-12:]
    head = short[:31 - len(tail) - 1]
    return f"{head}…{tail}"[:31]


_JPTS_DATED = {s for s, _t in JPTS_DATED_CSV} | {s for s, _t in JPTS_DATED_XLSX}


def _jpts_store(job, payload, sheet, ext, raw, df, datestr):
    """取った1本を原本保存し、表を payload に入れる。証券コード付きの表は
    pts_Japannext_<日付>_<項目>.csv としても保存する（予想側はこの名前の日付で相場日を確かめる）。"""
    dated = sheet in _JPTS_DATED                    # 日付入りのURLを指定して取ったもの
    _save_raw("pts", sheet, ext, raw, 0, job=job,
              market_date=(_marketdate.find(raw=raw, ext=ext)[0] or datestr) if dated else "")
    name = _jpts_sheet_name(datestr, sheet)         # シート名に日付とJapannext
    if df is None or df.empty:
        payload[name] = pd.DataFrame([{"結果": "データなし"}])
        job.log("warn", f"{sheet}: 空（時間帯・休配の可能性）")
        if sheet in ("FSA四本値_夜", "FSA四本値_昼", "FSA日報_株式"):   # 営業日なら必ず中身がある
            _manifest.failed(name, reason=f"{datestr} の分が0行でした", source="jpts")
        else:
            _manifest.none_today(name, reason="空のファイルでした（時間帯・休配の可能性）", source="jpts")
        return name
    df = df.astype(str)
    inside = _note_internal_date(job, sheet, df)
    if inside and inside != datestr:
        name = _jpts_sheet_name(inside, sheet)     # 名前は中の日付に合わせる
    payload[name] = df
    ccol = _html_code_col(df)                     # コード列があれば merge 連携（source=pts）
    if ccol is not None:
        codes = df[ccol].map(_extract_code)
        if codes.notna().sum() >= max(3, len(df) * 0.5):
            out = df.copy()
            out.insert(0, "証券コード", codes)
            out = out.loc[:, ~out.columns.duplicated()]
            out = out[out["証券コード"].notna()]
            try:
                _save_parsed_csv("pts", name, out, market_date=inside or (datestr if dated else ""))
            except Exception:
                pass
    job.log("success", f"{name} — {len(df)} 行")
    return name


def _wait_deadline(raw, now=None):
    """'06:40' → 今日のその時刻（datetime）。空・読めなければ None（待たない）。"""
    from datetime import datetime
    s = str(raw or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    now = now or datetime.now()
    return now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)


def _jpts_wait_prev(job, payload, require, got_dates, opts, now=None, sleep=None):
    """前営業日の日付のファイル（FSA四本値_夜・昼）が出るまで待って取り直す。

    Japannext の FSA四本値_夜 は、D日の夜の分が翌日の未明以降に出る（2:28 時点では未公開、
    12:20 には公開済みだった取得記録あり）。_jpts_recent は今日から遡って最初に見つかった日を
    取るので、出る前に取ると前々営業日の夜の分を黙って使ってしまう。予想側はファイル名の日付で
    止まる（E10）が、止まる前に待てば当日の予想に間に合う。
    締め切り（jpts_wait_until）を過ぎたら諦め、取得記録とログに残す。"""
    from datetime import datetime

    from .utils import prev_business_day, sleep_interruptible
    clock = now or datetime.now
    sleeper = sleep or sleep_interruptible
    expect = prev_business_day(clock().date()).isoformat()
    pending = [(s, k, t) for s, k, t in require if got_dates.get(s) != expect]
    if not pending:
        return []
    deadline = _wait_deadline(opts.get("jpts_wait_until"), clock())
    every = max(float(opts.get("jpts_wait_every_min", 5) or 5), 2.0) * 60
    tries = 0
    while pending and deadline and clock() < deadline and not job.stop_flag.is_set():
        left = (deadline - clock()).total_seconds()
        names = "・".join(s for s, _k, _t in pending)
        job.log("info", f"Japannext {names}: 前営業日 {expect} の分がまだ出ていません。"
                        f"{round(min(every, left) / 60)}分後に取り直します（締め切り {deadline:%H:%M}）")
        if not sleeper(min(every, max(left, 1)), job.stop_flag):
            break
        tries += 1
        for item in list(pending):
            sheet, kind, tmpl = item
            url = tmpl.format(date=expect, ymd=expect.replace("-", ""))
            try:
                raw = _get(url, timeout=60)
            except Exception:
                continue
            if not raw or _looks_like_site_page(raw):
                continue
            ext = ".xlsx" if kind == "dxlsx" else ".csv"
            df = _jpts_csv_df(raw) if kind == "dcsv" else _read_excel_bytes(raw, ".xlsx")
            got_dates[sheet] = expect
            _jpts_store(job, payload, sheet, ext, raw, df, expect)
            job.log("success", f"Japannext {sheet}: 前営業日 {expect} の分が出ました（{tries}回目の取り直し）")
            pending.remove(item)
    for sheet, _k, _t in pending:
        got = got_dates.get(sheet) or "なし"
        msg = (f"Japannext {sheet}: 前営業日 {expect} の分が締め切り"
               f"{f'（{deadline:%H:%M}）' if deadline else '（待たない設定）'}までに出ませんでした。"
               f"取れたのは {got} の分です。予想側はこの日の予想を止めます（日付照合 E10）")
        job.log("error", msg)
        _manifest.warn(msg)
        payload[f"Japannext_{expect}_{sheet}_未公開"] = pd.DataFrame([{"エラー": msg}])
    return [s for s, _k, _t in pending]


JPTS_MARGIN_INFO = "https://www.japannext.co.jp/ja/margin_info"
JPTS_NOTICE_SHEET = "Japannext_権利処理お知らせ"
JPTS_NOTICE_KEEP = 6          # 原本として残すPDFの本数（新しい順）
_NOTICE_ROW_RE = re.compile(
    r"<tr[^>]*class='data_row[^']*'[^>]*>\s*<td>([\d-]{10})</td>\s*<td>\s*"
    r"<a[^>]*href='([^']+\.pdf)'[^>]*>([^<]+)", re.I)


def _jpts_notices(html):
    """権利処理お知らせの一覧（日付・表題・URL）。

    掲載ページは表になっていて、1行＝1件。リンクは**シングルクォート**で
    書かれている。株式分割の権利落に伴うPTS制度信用取引の扱いが載るので、
    権利落_価格調整（JPX側）と対になる情報。
    """
    out = []
    for m in _NOTICE_ROW_RE.finditer(html or ""):
        out.append({"日付": m.group(1),
                    "表題": m.group(3).strip(),
                    "URL": m.group(2)})
    return out


def fetch_jpts_notices(job, payload):
    """権利処理お知らせを一覧にして、新しいものは原本も残す。"""
    if not _included(job, JPTS_NOTICE_SHEET):
        return 0
    try:
        raw = fetch_public_url(JPTS_MARGIN_INFO, timeout=60)
    except Exception as e:
        job.log("warn", f"{JPTS_NOTICE_SHEET}: {_short_err(e)}")
        _manifest.failed(JPTS_NOTICE_SHEET, reason=_short_err(e),
                         url=JPTS_MARGIN_INFO, source="jpts")
        payload[JPTS_NOTICE_SHEET] = pd.DataFrame(
            [{"結果": f"取得できませんでした（{_short_err(e)}）"}])
        return 0
    rows = _jpts_notices(raw.decode("utf-8", errors="replace"))
    if not rows:
        job.log("info", f"{JPTS_NOTICE_SHEET}: 該当なし（掲載が1件もありません）")
        _manifest.none_today(JPTS_NOTICE_SHEET, source="jpts",
                             url=JPTS_MARGIN_INFO, reason="掲載が0件")
        payload[JPTS_NOTICE_SHEET] = pd.DataFrame([{"結果": "該当なし（掲載0件）"}])
        return 0
    payload[JPTS_NOTICE_SHEET] = pd.DataFrame(rows)
    job.log("success", f"{JPTS_NOTICE_SHEET} — {len(rows)} 件")
    # 新しいものだけ原本を残す。全部落とすと毎回18本叩くことになる。
    kept = 0
    for r in rows[:JPTS_NOTICE_KEEP]:
        name = r["URL"].rsplit("/", 1)[-1].replace(".pdf", "")
        try:
            time.sleep(_HOST_MIN_INTERVAL)
            body = fetch_public_url(r["URL"], timeout=90)
            _save_raw("jpts", name, ".pdf", body, 0,
                      source_url=r["URL"], job=job)
            kept += 1
        except Exception as e:
            job.log("warn", f"{name}: {_short_err(e)}")
    if kept:
        job.log("info", f"{JPTS_NOTICE_SHEET} — 原本 {kept} 本を残しました")
    return len(rows)


def fetch_jpts(job):
    """Japannext 詳細データ（CSV/JSON/信用残高xlsx）を網羅取得する。既定オフ。

    opts["include"] で項目を絞れる。opts["jpts_require_prev"] に項目名を入れると、
    その項目は前営業日の日付のファイルが出るまで jpts_wait_until まで待つ（_jpts_wait_prev）。"""
    from .settings import RAW_DIR, SLEEP_FLOOR
    from .utils import sleep_interruptible
    job.log("info", "Japannext PTS の詳細データ（CSV/JSON/信用残高xlsx）を取得します")
    opts = getattr(job, "opts", {}) or {}
    wait = max(float(opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    skip_fetched = bool(opts.get("skip_fetched"))      # 本日取得済みは再取得しない
    on = date.today().isoformat()

    items = ([(s, "json", u) for s, u in JPTS_MASTER]
             + [(s, "csv", u) for s, u in JPTS_CSV]
             + [(s, "infojs", u) for s, u in JPTS_INFO_JS]
             + [(s, "dcsv", t) for s, t in JPTS_DATED_CSV]
             + [(s, "dxlsx", t) for s, t in JPTS_DATED_XLSX])
    n_all = len(items)
    items = [it for it in items if _included(job, it[0])]   # 項目選択（指定が無ければ全部）
    if len(items) < n_all:
        job.log("info", f"Japannext詳細: {len(items)} 項目に絞って取得します（{'・'.join(it[0] for it in items)}）")
    # 前営業日の日付のファイルが要る項目（一括「ストップ予想 予想直前」）。出るまで待つ
    require = [it for it in items if it[0] in set(opts.get("jpts_require_prev") or [])
               and it[1] in ("dcsv", "dxlsx")]
    got_dates = {}
    payload = {}
    skipped = []
    info_ref = {"raw": None}        # 相場情報の参照データ（1回の取得で1度だけ読む）
    job.total = len(items)
    job.done = 0
    for i, (sheet, kind, ref) in enumerate(items):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = sheet
        ext = ".json" if kind == "json" else (".xlsx" if kind == "dxlsx" else ".csv")
        rawpath = os.path.join(RAW_DIR, on, f"pts_{safe_sheet_name(sheet)}{ext}")
        if skip_fetched and os.path.exists(rawpath) and os.path.getsize(rawpath) > 0:
            job.log("info", f"{sheet}: 本日取得済みのためスキップ")
            skipped.append(sheet)
            job.done = i + 1
            continue
        try:
            datestr = on                               # 表示名に入れる日付（既定は本日）
            if kind == "json":
                raw = _get(ref, timeout=60)
                df = _jpts_master_df(raw)
            elif kind == "csv":
                raw = _get(ref, timeout=60)
                df = _jpts_csv_df(raw)
            elif kind == "infojs":
                raw = _get(ref, timeout=90)
                if info_ref["raw"] is None:   # 参照データは1回だけ
                    try:
                        info_ref["raw"] = _get(JPTS_INFO_REF, timeout=90)
                    except Exception as e:
                        job.log("warn", f"銘柄名の参照データを取れません（{e}）")
                        info_ref["raw"] = b""
                df = _jpts_info_df(raw, info_ref["raw"])
            else:                                      # dcsv / dxlsx（日付入り・遡って取得）
                back = JPTS_BACK_DAYS.get(sheet, 10)
                url, raw = _jpts_recent(ref, back=back)
                if not url:
                    raise RuntimeError(f"直近{back}日に該当日付のファイルが無い")
                datestr = _jpts_url_date(url) or datestr
                df = _jpts_csv_df(raw) if kind == "dcsv" else _read_excel_bytes(raw, ".xlsx")
            got_dates[sheet] = datestr
            _jpts_store(job, payload, sheet, ext, raw, df, datestr)
            if kind == "dxlsx":          # 信用残高などは2段見出し。整形版を別に足す
                add_tidy_sheet(job, payload, f"Japannext_{datestr}_{sheet}",
                               raw, ".xlsx")
        except Exception as e:
            payload[f"Japannext_{on}_{sheet}"] = pd.DataFrame([{"エラー": _short_err(e)}])
            job.log("error", f"{sheet}: {_short_err(e)}")
            _manifest.failed(f"Japannext_{on}_{sheet}", reason=_short_err(e),
                             source="jpts")
        job.done = i + 1
        job.rows = sum(len(v) for v in payload.values())
        if i < len(items) - 1 and not job.stop_flag.is_set():
            sleep_interruptible(wait, job.stop_flag)       # 理念1：必ず待つ
    if require and not job.stop_flag.is_set():
        _jpts_wait_prev(job, payload, require, got_dates, opts)
    if not job.stop_flag.is_set():
        fetch_jpts_notices(job, payload)       # 権利処理お知らせ（株式分割の権利落）
        job.rows = sum(len(v) for v in payload.values())
    if not payload:                                        # 全件スキップ等＝空のまま返さない
        note = "すべて本日取得済みのためスキップ" if skipped else "取得対象がありません"
        payload["スキップ一覧"] = pd.DataFrame(
            [{"スキップ": s} for s in skipped] or [{"結果": note}])
        job.log("info", f"Japannext詳細: {note}（{len(skipped)}件）")
    return payload


# ── 地方取引所（regional モード）────────────────────────────────────────────
# 福証(fse.or.jp)・札証(sse.or.jp) の公式配布を取得。既定オフ。すべて raw 保存。
# CSV/xls/xlsx は表に、PDF は pdfconvert で自動表化（罫線→座標→OCRの多段）。
_FSE = "https://www.fse.or.jp"
_SSE = "https://www.sse.or.jp"
# 福証：日付入り（{ymd}=YYYYMMDD、直近営業日から遡る）
REGIONAL_FSE_DATED = [
    ("福証_日報", "pdf", f"{_FSE}/files/mar_day/{{ymd}}daily.pdf"),
    ("福証_空売り規制翌日", "csv", f"{_FSE}/files/mar_dfl/{{ymd}}Stocks_Restricted_Nextday.csv"),
    ("福証_空売りトリガー", "xls", f"{_FSE}/files/mar_dfl/{{ymd}}karatrigger.xls"),
    ("福証_気配", "pdf", f"{_FSE}/files/cnt_inf/{{ymd}}kakui.pdf"),
    ("福証_空売り価格規制", "pdf", f"{_FSE}/files/mar_stp/{{ymd}}kakui.pdf"),
    ("福証_空売り価格規制2", "pdf", f"{_FSE}/files/mar_stp/{{ymd}}kakui1.pdf"),
    ("福証_信用取引残高週次", "xls", f"{_FSE}/files/tru_bas/{{ymd}}shintai_weekly.xls"),
    # サイト調査(2026-10-19)で発見した定期配布
    ("福証_空売り集計日次", "pdf", f"{_FSE}/files/mar_dfl/{{ymd}}karauri.pdf"),
    ("福証_空売り残高日次", "pdf", f"{_FSE}/files/mar_dfl/{{ymd}}karazan.pdf"),
]
# 福証：月次（{ym}=YYYYMM、当月から遡る）
REGIONAL_FSE_MONTHLY = [
    ("福証_月次相場表", "xlsx", f"{_FSE}/files/mar_quo/{{ym}}soubahyo.xlsx"),
    # サイト調査(2026-10-19)で発見した月次配布
    ("福証_月間相場表価格", "xls", f"{_FSE}/files/mar_pri/{{ym}}index.xls"),
    ("福証_月間売買高", "xls", f"{_FSE}/files/mar_buy/{{ym}}bdaily.xls"),
    ("福証_銘柄別売買", "xls", f"{_FSE}/files/mar_bra/{{ym}}mdaily.xls"),
    ("福証_空売り月次集計", "pdf", f"{_FSE}/files/sta_mon3/{{ym}}karauri.pdf"),
    ("福証_月末時価総額", "xlsx", f"{_FSE}/files/lir_bra/{{ym}}mjika.xlsx"),
    ("福証_業種別時価総額", "pdf", f"{_FSE}/files/lir_ind/{{ym}}gjika.pdf"),
    ("福証_上場会社一覧", "pdf", f"{_FSE}/files/lir_cmn/{{ym}}kaisya.pdf"),
    # サイトのクロール結果(2026-12-11)で見つけた月次。info/detail.php から配られている。
    # 月次の取引状況（総売買高・売買代金・一日平均・立会日数、上場会社数つき）。
    ("福証_月次取引状況", "pdf", f"{_FSE}/files/cnt_inf/{{ym}}torihiki.pdf"),
]
# 福証：静的URL（日付を含まない定点ファイル）
REGIONAL_FSE_STATIC = [
    ("福証_気配標準", "xls", f"{_FSE}/files/mar_std/kehai.xls"),
    ("福証_品貸料資料", "pdf", f"{_FSE}/files/tru_bas/sinagasiryou.pdf"),
]
# 福証 株式分布状況調査（全国証取 共同・年次）。ページ内の /files/sta_dis/ リンクを辿って
# 全ファイル（xlsx/pdf、任意でzip）を取得する。推測URLではなく一覧ページ読み取り方式。
REGIONAL_FSE_DIST_PAGE = f"{_FSE}/market-info/distribution/"
_SDIS_ROW = re.compile(r"<td[^>]*>([^<]*?)</td>\s*<td[^>]*>(.*?)</td>", re.S)
_SDIS_HREF = re.compile(r'href="(/files/sta_dis/([^"]+))"')
# 札証：静的PDF＋日報索引JSON
REGIONAL_SSE_STATIC = [
    ("札証_前場気配", "pdf", f"{_SSE}/files/web/morning_session_quotation.pdf"),
]
SSE_INDEX = f"{_SSE}/files/web/daily_report.json"


def _sse_latest(idx):
    """札証の日報の索引（年→月→日）から、いちばん新しい日のPDFのパスを返す。

    索引は新しい順に並んでいる（2026年が先頭、2005年が最後）。前は最後に見つけたものを
    採っていたため、2005-10-03 の日報を取り続けていた（2026-12-16 に見つけて直した）。
    並び順に頼らず、年・月・日の数で比べていちばん新しいものを選ぶ。"""
    best = None
    for yr in idx if isinstance(idx, list) else []:
        for mo in (yr or {}).get("monthly", []) or []:
            for day in (mo or {}).get("date", []) or []:
                fp = (day or {}).get("filepass")
                if not fp:
                    continue
                try:
                    key = (int(yr.get("year")), int(mo.get("month")), int(day.get("day")))
                except (TypeError, ValueError):
                    m = re.search(r"(\d{8})_daily_report", fp)
                    if not m:
                        continue
                    key = (int(m.group(1)[:4]), int(m.group(1)[4:6]), int(m.group(1)[6:]))
                if best is None or key > best[0]:
                    best = (key, fp)
    return best[1] if best else None

# 札証 週末信用残高（金曜日付のPDF。ファイル名は shinyou-m/z{YYMMDD}。
# 置き場所 /wp-content/uploads/{YYYY}/{MM}/ の月は「公開月」で約定週とズレることがあるため、
# その週の月＋翌月の両フォルダを試す）。
REGIONAL_SSE_WEEKLY = [
    ("札証_信用週末残高", "shinyou-m"),
    ("札証_信用週末現在高", "shinyou-z"),
]


def _sse_weekly_recent(stem, back=8):
    from datetime import date, timedelta
    d = date.today()
    while d.weekday() != 4:                              # 直近の金曜まで戻す
        d -= timedelta(days=1)
    for _ in range(back + 1):
        fname = f"{stem}{d.strftime('%y%m%d')}.pdf"
        nxt = d + timedelta(days=20)                     # 翌月フォルダ候補
        for fy, fm in [(d.year, d.month), (nxt.year, nxt.month)]:
            url = f"{_SSE}/wp-content/uploads/{fy:04d}/{fm:02d}/{fname}"
            try:
                return url, _get(url, timeout=60)
            except Exception:
                pass
        d -= timedelta(days=7)
    return None, None

# 名証(nse.or.jp)。すべて公式配布PDF・日付入り。{ymd}=YYYYMMDD（日報）、
# {ymd2}=YYMMDD（空売り karahibi）、{ym2}=YYMM（月報 gepo_*）。
_NSE = "https://www.nse.or.jp"
REGIONAL_NSE_DATED = [
    ("名証_日報", "pdf", f"{_NSE}/market/condition/report/files/{{ymd}}.pdf"),
    ("名証_空売り日次", "pdf", f"{_NSE}/market/statistics/files/karahibi{{ymd2}}.pdf"),
]
REGIONAL_NSE_MONTHLY = [
    ("名証_月報株式投信", "pdf", f"{_NSE}/market/statistics/monthly/files/gepo_kabu_{{ym2}}.pdf"),
    ("名証_月報債券", "pdf", f"{_NSE}/market/statistics/monthly/files/gepo_saiken_{{ym2}}.pdf"),
    ("名証_月報参考統計", "pdf", f"{_NSE}/market/statistics/monthly/files/gepo_sanko_{{ym2}}.pdf"),
    # クロール結果(2026-12-11)で見つけた配布。掲載ページは
    # /market/statistics/etf/ と /market/statistics/reit/。
    # ETFは受益者調査、REITは投資主調査（所有者別の投資主数・口数）。
    # 毎月ではなく出たときだけなので、無い月は「該当なし」になる。
    ("名証_ETF受益者調査", "xlsx", f"{_NSE}/market/statistics/table/files/ETF{{ym}}.xlsx"),
    ("名証_REIT投資主調査", "xlsx", f"{_NSE}/market/statistics/table/files/REIT{{ym}}.xlsx"),
]


def _regional_add_pdf(job, payload, label, raw):
    """PDFを表化してpayloadへ。ページ/表ごとの断片は同じ列構成で縦結合し、乱立を防ぐ。
    取れなければ改良版parse_tables→それも駄目なら生保存。"""
    sheets = {}
    if label == "名証_日報":                              # 2段組の座標ベース専用パーサ
        try:
            from .pdfparse import parse_nse_daily
            sheets = parse_nse_daily(raw) or {}
        except Exception as e:
            job.log("warn", f"{label}: 専用パーサ不発（{_short_err(e)}）")
    elif label.startswith("名証_月報"):                    # 罫線ベースの月報専用パーサ
        try:
            from .pdfparse import parse_nse_monthly
            sheets = parse_nse_monthly(raw) or {}
        except Exception as e:
            job.log("warn", f"{label}: 月報パーサ不発（{_short_err(e)}）")
    if not sheets:
        try:
            from . import pdfconvert
            sheets, _ = pdfconvert.convert_pdf_bytes(raw, label)
        except Exception as e:
            job.log("warn", f"{label}: PDF変換は不発（{_short_err(e)}）")
    if not sheets:                                        # フォールバック：文字位置＋ヘッダー結合
        try:
            from .pdfparse import parse_tables
            d = parse_tables(raw)
            if d is not None and not d.empty:
                sheets = {"p1": d}
        except Exception:
            pass
    _nse_row_tables(job, payload, label, raw)
    if label in ("福証_日報", "札証_日報"):
        _exdaily_tables(job, payload, label, raw)
    if sheets:
        groups = _consolidate_tables(sheets)              # 同一列構成を縦結合（出所列つき）
        for name, df in groups.items():
            key = f"{label}_{name}" if name else label
            payload[key] = df.astype(str)
            if any(key.startswith(p) for p in getattr(job, "no_tidy_prefix", ())):
                payload[key].attrs["no_tidy"] = True
        job.log("success", f"{label} — {sum(len(d) for d in groups.values())} 行"
                           f"（{len(groups)}表／{len(sheets)}断片を統合）")
        return
    # 表化が全滅でも、理念：データは捨てない。行テキストをそのままシートに残す（1列）。
    try:
        from .pdfparse import parse_raw
        d = parse_raw(raw)
        if d is not None and not d.empty:
            payload[label] = d.astype(str)
            job.log("success", f"{label} — 表化不可のため行テキストで保存（{len(d)} 行）")
            return
    except Exception:
        pass
    payload[label] = pd.DataFrame([{"結果": "PDF取得・生保存（表化なし）"}])
    job.log("success", f"{label} — PDF取得（生保存）")


def _exdaily_tables(job, payload, label, raw):
    """福証・札証の日報PDFを文字の位置から読んだ版を足す（core/exdaily.py）。元の <名前>_表N は残す。
    ・<名前>_売買高売買代金：概算・精算（JPXの概算精算表と同じ13列）
    ・<名前>_相場表：1銘柄1行（午前・午後の四本値、最終気配、前日比、VWAP、売買高、売買代金）"""
    from . import exdaily
    added = 0
    for key, fn in (("売買高売買代金", exdaily.read_volume), ("相場表", exdaily.read_quotes)):
        try:
            df = fn(raw)
        except Exception as e:
            job.log("warn", f"{label}: {key} を文字の位置から読めませんでした（{_short_err(e)}）")
            continue
        if df is None or df.empty:
            continue
        df.attrs["no_merge"] = True
        df.attrs["no_tidy"] = True                 # 列名は付けてある（整形版は要らない）
        payload[f"{label}_{key}"] = df
        added += 1
        job.log("info", f"{label}: {key} を {len(df)} 行で足しました（文字の位置から読んだ版）")
    if added:
        # 罫線から読んだ元の「<名前>_表N」は列名が崩れる。読み直した版があるので整形版は作らない
        job.no_tidy_prefix = getattr(job, "no_tidy_prefix", set())
        job.no_tidy_prefix.add(f"{label}_表")
    return added


# 名証の月報で、罫線から読むと見出しが細切れになる表（KI-17）を、文字の行から読んだ版。
# 元の「<名前>_表N」はそのまま残し、別のシートとして足す。
_NSE_ROW_SHEETS = {"名証_月報株式投信": ["株式投信_売買高売買代金"],
                   "名証_月報参考統計": ["参考統計_発行済株式数増減"]}


def text_sheet_name(key):
    """1行1文の版のシート名。31文字に詰めても末尾の番号（_3）と「_本文」は残す。"""
    key = safe_sheet_name(key)
    if len(key) + 3 <= 31:
        return key + "_本文"
    m = re.match(r"^(.*?)(_\d+)?$", key)
    base, suf = m.group(1), m.group(2) or ""
    return base[:31 - 3 - len(suf)] + suf + "_本文"


def _pdf_text_lines(raw):
    """PDFの文字を1行1文の表（ページ・本文）にする。文字の無いPDFは None。"""
    import io as _io
    import pdfplumber
    rows = []
    try:
        with pdfplumber.open(_io.BytesIO(raw)) as pdf:
            for i, page in enumerate(pdf.pages, 1):
                for line in (page.extract_text() or "").splitlines():
                    line = re.sub(r"\s+", " ", line).strip()
                    if line:
                        rows.append({"ページ": i, "本文": line})
    except Exception:
        return None
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df.attrs["no_merge"] = True
    df.attrs["no_tidy"] = True
    return df


def _nse_row_tables(job, payload, label, raw):
    if label.startswith("名証_月報"):
        from . import pdflayout as L
        try:
            added = 0
            for i, (title, df) in enumerate(L.read_pdf(raw)):
                name = safe_sheet_name(f"{label}_p{i + 1}")
                df = df.astype(str).replace({"nan": ""})
                df.attrs["no_merge"] = True
                payload[name] = df
                added += 1
            job.no_tidy_prefix = getattr(job, "no_tidy_prefix", set())
            if added:
                # 罫線から読んだ元の「<名前>_表N」は列名が細切れ。読み直した版があるので整形版は作らない
                job.no_tidy_prefix.add(f"{label}_表")
        except Exception as e:
            job.log("warn", f"{label}: 文字の位置から読み直せませんでした（{_short_err(e)}）")
    for key in _NSE_ROW_SHEETS.get(label, []):
        try:
            from .pdfparse import parse_nse_rows
            df = parse_nse_rows(raw, key)
        except Exception as e:
            job.log("warn", f"{label}: {key} を読めませんでした（{_short_err(e)}）")
            continue
        if df is not None and not df.empty:
            payload[f"{label}_{key.split('_', 1)[1]}"] = df.astype(str)
            job.log("info", f"{label}: {key.split('_', 1)[1]} を {len(df)} 行で足しました（文字の行から読んだ版）")


def _regional_add_table(job, payload, label, df):
    if df is None or df.empty:
        payload[label] = pd.DataFrame([{"結果": "データなし"}])
        job.log("warn", f"{label}: 空")
        return
    df = _promote_header(df.astype(str))                # タイトル・注記行の見出しずれを補正
    payload[label] = df
    ccol = _html_code_col(df)                           # コード列があれば整形CSV登録
    if ccol is not None:
        codes = df[ccol].map(_extract_code)
        if codes.notna().sum() >= max(3, len(df) * 0.5):
            out = df.copy()
            out.insert(0, "証券コード", codes)
            out = out.loc[:, ~out.columns.duplicated()]
            out = out[out["証券コード"].notna()]
            try:
                _save_parsed_csv("fse", label, out)
            except Exception:
                pass
    job.log("success", f"{label} — {len(df)} 行")


def _fse_dist_links(html):
    """株式分布状況ページのHTMLから (書類名, 絶対URL, ファイル名) を全件取り出す。"""
    base = "https://www.fse.or.jp"
    out, seen = [], set()
    for name, cell in _SDIS_ROW.findall(html):
        for url, fn in _SDIS_HREF.findall(cell):
            full = base + url
            if full not in seen:
                out.append((name.strip(), full, fn)); seen.add(full)
    for url, fn in _SDIS_HREF.findall(html):            # 表構造に乗らない残りも拾う
        full = base + url
        if full not in seen:
            out.append(("", full, fn)); seen.add(full)
    return out


def _xlsx_all_concat(raw):
    """複数シートxlsxを、全シートを縦結合した1表にする（_シート列つき・原文のまま文字列）。"""
    from .utils import read_excel_frames
    if raw[:2] == b"PK":
        _zip_bomb_guard(raw)                            # xlsx=zip：展開爆弾ガード
    sheets = read_excel_frames(raw, sheet_name=None, header=None)
    frames = []
    for sn, d in sheets.items():
        if d is None or d.empty:
            continue
        d = d.astype(str)
        d.insert(0, "_シート", sn)
        frames.append(d)
    return pd.concat(frames, ignore_index=True) if frames else None


def _fetch_fse_distribution(job, payload, wait):
    """福証 株式分布状況ページの全ファイルを一覧から辿って取得する。
    xlsx=全シート縦結合 / pdf=表化(不可なら行テキスト) / zip=既定スキップ(opts fse_dist_zip でDL保存)。"""
    from .utils import sleep_interruptible
    opts = getattr(job, "opts", {}) or {}
    want_zip = bool(opts.get("fse_dist_zip"))
    try:
        html = _get(REGIONAL_FSE_DIST_PAGE, timeout=40).decode("utf-8", errors="replace")
    except Exception as e:
        payload["福証_株式分布状況"] = pd.DataFrame([{"エラー": _short_err(e)}])
        job.log("error", f"福証_株式分布状況：ページ取得失敗（{_short_err(e)}）")
        return
    links = _fse_dist_links(html)
    if not links:
        payload["福証_株式分布状況"] = pd.DataFrame([{"結果": "リンクが見つかりません"}])
        return
    job.log("info", f"福証_株式分布状況：{len(links)} ファイルを取得します"
                    f"（zip {'含む' if want_zip else '除く'}）")
    used, n = set(), 0
    for i, (name, url, fn) in enumerate(links):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        ext = fn.rsplit(".", 1)[-1].lower()
        if ext == "zip" and not want_zip:
            continue
        stem = (name or fn).strip()[:24] or fn
        key = f"分布_{stem}"
        c = 2
        while key in used:
            key = f"分布_{stem}_{c}"; c += 1
        used.add(key)
        try:
            raw = _get(url, timeout=60)
            _save_raw("fse", f"分布_{fn}", "." + ext, raw, 0, job=job)
            if ext in ("xlsx", "xls"):
                df = _xlsx_all_concat(raw) if ext == "xlsx" else _read_excel_bytes(raw, "." + ext)
                if df is not None and not df.empty:
                    payload[key] = df.astype(str); n += 1
            elif ext == "pdf":
                from .pdfparse import parse_tables, parse_raw
                df = parse_tables(raw)
                if df is None or df.empty:
                    df = parse_raw(raw)
                if df is not None and not df.empty:
                    payload[key] = df.astype(str); n += 1
                # 調査の報告・要綱・凡例は文書。罫線から読んだ表は字が1つずつ列に散らばる（KI-21）。
                # 1行1文の「<名前>_本文」を足し、散らばった表からは整形版を作らない。元は残す（2026-12-16）
                text = _pdf_text_lines(raw)
                if text is not None and not text.empty:
                    payload[text_sheet_name(key)] = text
                    if key in payload:
                        payload[key].attrs["no_tidy"] = True
            elif ext == "zip":
                payload[key] = pd.DataFrame([{"ファイル": fn, "保存": "rawのみ（zip）", "URL": url}])
                n += 1
        except Exception as e:
            job.log("warn", f"福証_株式分布状況 {fn}: {_short_err(e)}")
        job.rows = sum(len(v) for v in payload.values())
        if i < len(links) - 1 and not job.stop_flag.is_set():
            sleep_interruptible(wait, job.stop_flag)
    job.log("success", f"福証_株式分布状況：{n} ファイルを取り込みました")


_NO_FILE_WORDS = ("404", "見つかりません", "not found", "No such", "直近に該当",
                  "配布ファイルが見つかりません")


def _looks_like_no_file(reason):
    """「その日は元から無い」エラーかどうか。失敗と区別するために使う。

    404、索引にその日が無い、ソフト404（通常ページが返る）はここに入る。
    403や405、通信断は**入れない**。あれは取れるはずのものが取れていない。
    """
    t = str(reason or "")
    return any(w in t for w in _NO_FILE_WORDS)


def fetch_regional(job):
    """地方取引所（福証・札証・名証）の公式配布データを取得する。既定オフ。"""
    from .settings import SLEEP_FLOOR
    from .utils import sleep_interruptible
    job.log("info", "地方取引所（福証・札証・名証）の公開データを取得します")
    opts = getattr(job, "opts", {}) or {}
    wait = max(float(opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    payload = {}

    jobs_list = []                                      # (label, kind, 'dated'|'monthly'|'static'|'sse')
    for lbl, kind, tmpl in REGIONAL_FSE_DATED:
        jobs_list.append((lbl, kind, "dated", tmpl))
    for lbl, kind, tmpl in REGIONAL_FSE_MONTHLY:
        jobs_list.append((lbl, kind, "monthly", tmpl))
    for lbl, kind, url in REGIONAL_FSE_STATIC:
        jobs_list.append((lbl, kind, "static", url))
    for lbl, kind, url in REGIONAL_SSE_STATIC:
        jobs_list.append((lbl, kind, "static", url))
    jobs_list.append(("札証_日報", "pdf", "sse", SSE_INDEX))
    for lbl, stem in REGIONAL_SSE_WEEKLY:
        jobs_list.append((lbl, "pdf", "sse_weekly", stem))
    for lbl, kind, tmpl in REGIONAL_NSE_DATED:
        jobs_list.append((lbl, kind, "dated", tmpl))
    for lbl, kind, tmpl in REGIONAL_NSE_MONTHLY:
        jobs_list.append((lbl, kind, "monthly", tmpl))
    jobs_list.append(("福証_株式分布状況", "", "fse_dist", REGIONAL_FSE_DIST_PAGE))

    jobs_list = [j for j in jobs_list if _included(job, j[0])]   # 項目選択フィルタ
    if not jobs_list:
        return {"結果": pd.DataFrame([{"結果": "選択された項目がありません"}])}
    job.total = len(jobs_list)
    job.done = 0
    for i, (label, kind, how, ref) in enumerate(jobs_list):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = label
        if how == "fse_dist":                            # 一覧ページ読み取り（複数ファイル）
            _fetch_fse_distribution(job, payload, wait)
            job.done = i + 1
            if i < len(jobs_list) - 1 and not job.stop_flag.is_set():
                sleep_interruptible(wait, job.stop_flag)
            continue
        try:
            if how == "dated":
                url, raw = _jpts_recent(ref)
            elif how == "monthly":
                url, raw = _recent_month(ref)
            elif how == "sse_weekly":
                url, raw = _sse_weekly_recent(ref)
            elif how == "static":
                url, raw = ref, _get(ref, timeout=60)
                if _looks_like_site_page(raw):           # ソフト404：配布ファイルが無い
                    raise RuntimeError("配布ファイルが見つかりません（サイトの通常ページが返却）")
            else:                                       # sse: 索引JSON→最新PDF
                idx = json.loads(_decode_csv(_get(ref, timeout=60)))
                fp = _sse_latest(idx)
                if not fp:
                    raise RuntimeError("日報索引に有効なPDFリンクがありません")
                url = _SSE + fp
                raw = _get(url, timeout=60)
            if not url or not raw:
                raise RuntimeError("直近に該当ファイルが見つかりません")
            ext = "." + kind
            src = ("fse" if label.startswith("福証")
                   else "nse" if label.startswith("名証") else "sse")
            _save_raw(src, label, ext, raw, 0, job=job)
            if kind == "pdf":
                _regional_add_pdf(job, payload, label, raw)
            elif kind == "csv":
                _regional_add_table(job, payload, label, _jpts_csv_df(raw))
            else:                                       # xls / xlsx
                _regional_add_table(job, payload, label, _read_excel_bytes(raw, ext))
        except Exception as e:
            why = _short_err(e)
            # 日付入りURLのものは、その日に該当が無いとファイル自体が置かれない。
            # 404や「見つかりません」を失敗に数えると、何も起きていない日まで
            # 赤くなって本当の失敗が埋もれる。異常ではないので分けて記録する。
            if how in ("dated", "monthly") and _looks_like_no_file(why):
                payload[label] = pd.DataFrame(
                    [{"結果": "該当なし（その日は配布ファイルが置かれていません）"}])
                job.log("info", f"{label}: 該当なし（{why}）")
                _manifest.none_today(label, reason=why, source="regional")
            else:
                payload[label] = pd.DataFrame([{"エラー": why}])
                job.log("error", f"{label}: {why}")
                _manifest.failed(label, reason=why, source="regional")
        job.done = i + 1
        job.rows = sum(len(v) for v in payload.values())
        if i < len(jobs_list) - 1 and not job.stop_flag.is_set():
            sleep_interruptible(wait, job.stop_flag)
    return payload or {"結果": pd.DataFrame([{"結果": "取得なし"}])}


# ── サイト調査（データファイルの自動発見）──────────────────────────────────
# 理念1：公式サイトを控えめに巡回（1.5秒待ち・並列なし・WAFで停止・巡回上限）。
# 手でURLを登録する代わりに、サイト内のリンクをたどって配布ファイル(.pdf/.xls/.csv等)を
# 一括で洗い出す。基点URL(scan_base)を変えれば札証・名証にも使える。既定は福証。
_SCAN_DATA_EXT = (".pdf", ".xls", ".xlsx", ".xlsm", ".csv", ".tsv", ".zip", ".json")
_SCAN_SKIP_EXT = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".css", ".js", ".ico",
                  ".woff", ".woff2", ".ttf", ".mp4", ".webp")


def _scan_links(html, page_url, host):
    """ページHTMLから (同一ホストのページ候補, データファイルURL, POSTダウンロード) を返す。
    POSTダウンロードは onclick="doSubmit('action', bool, 'k=v&...')" を解釈した実体DL先。"""
    pages, files, downloads = [], [], []
    anchors = []
    try:
        from bs4 import BeautifulSoup
        anchors = BeautifulSoup(html, "html.parser").find_all("a")
        hrefs = [a.get("href") for a in anchors]
    except Exception:
        hrefs = re.findall(r'href=["\']([^"\']+)["\']', html or "")
    for h in hrefs:
        if not h:
            continue
        h = h.strip()
        if h.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        u = urllib.parse.urljoin(page_url, h).split("#")[0]
        p = urllib.parse.urlparse(u)
        if p.scheme not in ("http", "https") or p.netloc != host:
            continue
        low = p.path.lower()
        if low.endswith(_SCAN_DATA_EXT):
            files.append(u)
        elif not low.endswith(_SCAN_SKIP_EXT):
            pages.append(u)
    for a in anchors:                                    # doSubmit型のCSV/PDFダウンロード（off-exchange等）
        m = _DOSUBMIT_RE.search(a.get("onclick") or "")
        if not m:
            continue
        action, params = m.group(1), (m.group(2) or "")
        if not params:                                   # パラメータ無し＝検索ボタン等
            continue
        key = (a.get_text() or "").strip().upper()
        kind = "csv" if "CSV" in key else ("pdf" if "PDF" in key else "")
        if not kind:
            continue
        post = urllib.parse.urljoin(page_url, action)
        if urllib.parse.urlparse(post).netloc != host:
            continue
        label = ""
        tr = a.find_parent("tr")
        if tr:
            td = tr.find("td")
            if td:
                label = " ".join(td.get_text().split())
        downloads.append({"URL": post, "種類": kind, "ファイル名": action,
                          "取得方法": "POST(doSubmit)", "パラメータ": params,
                          "ラベル": label, "発見元ページ": page_url})
    return pages, files, downloads


def _scan_known_fse():
    """既存の福証ターゲットURL（日付・月は伏せ字化）を集合で返す。発見結果の既知/新規判定用。"""
    out = set()
    for lst in (REGIONAL_FSE_DATED, REGIONAL_FSE_MONTHLY):
        for _, _, tmpl in lst:
            out.add(re.sub(r"\{ym\}|\{ymd\}|\{ymd2\}|\{ym2\}", "*", tmpl))
    for _, _, url in REGIONAL_FSE_STATIC:
        out.add(url)
    return out


def _scan_norm(u):
    """URL中の日付（8桁/6桁）や年月を * に伏せて、既知パターンと突き合わせる。"""
    return re.sub(r"\d{8}|\d{6}", "*", u)


def _scan_pattern(u):
    """発見URLの“更新で変わる日付部分”をトークン化した安定パターンを返す。
    例 …/20261015daily.pdf → …/{ymd}daily.pdf。ローテーション名をそのまま取得対象にできる。"""
    p = re.sub(r"(?<!\d)\d{8}(?!\d)", "{ymd}", u)         # YYYYMMDD
    p = re.sub(r"(?<!\d)\d{6}(?!\d)", "{ym}", p)          # YYYYMM（or YYMMDD）
    return p


def _scan_render_page(page, url, waf_markers):
    """Playwrightで1ページ描画し、(描画後HTML, 収集したAPI/JSON応答, WAF検知) を返す。
    応答は page.on('response') で集める（JSON/XHRのエンドポイント発見用）。"""
    apis = []

    def _on_resp(resp):
        try:
            ct = (resp.headers or {}).get("content-type", "")
            u = resp.url
            if ("json" in ct or "/api" in u or "/ajax/" in u or u.endswith(".json")):
                apis.append({"API_URL": u, "ステータス": resp.status,
                             "content-type": ct.split(";")[0], "種別": "JSON/API"})
        except Exception:
            pass

    page.on("response", _on_resp)
    try:
        from .settings import PAGE_TIMEOUT
        page.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            pass
        html = page.content()
    finally:
        try:
            page.remove_listener("response", _on_resp)
        except Exception:
            pass
    return html, apis, any(m in (html or "") for m in waf_markers)


def fetch_sitescan(job):
    """取引所サイトを巡回してデータファイル・API/JSONを自動発見する。既定オフ。
    opts: scan_base（基点URL・既定 福証）、scan_seeds（開始ページ）、scan_max_pages（既定80）、
    scan_depth（既定2）、scan_js（JS描画してJS生成リンク＆API/JSONも収集・既定False）。
    理念1：1.5秒待ち・WAFで停止・同一ホストのみ・上限で打ち切り。"""
    from collections import deque

    from .settings import SLEEP_FLOOR, WAF_MARKERS
    from .utils import sleep_interruptible
    opts = getattr(job, "opts", {}) or {}
    base = (opts.get("scan_base") or "https://www.fse.or.jp").rstrip("/")
    host = urllib.parse.urlparse(base).netloc
    wait = max(float(opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    max_pages = int(opts.get("scan_max_pages", 80) or 80)
    max_depth = int(opts.get("scan_depth", 2) or 2)
    use_js = bool(opts.get("scan_js", False))
    seeds = opts.get("scan_seeds")
    if not seeds:                                        # 既定シード：基点のみ（福証だけ既知の統計ページも足す）
        seeds = [base]
        if host.endswith("fse.or.jp"):
            seeds += [base + "/market-info/", base + "/market/"]

    # JS描画モード：Playwrightのブラウザを1つ用意（描画後HTML＋ネットワーク応答でAPI/JSONを収集）
    pw = browser = page = None
    if use_js:
        try:
            from playwright.sync_api import sync_playwright
            pw = sync_playwright().start()
            browser = pw.chromium.launch(headless=bool(opts.get("headless", True)),
                                         args=["--disable-blink-features=AutomationControlled"])
            page = browser.new_context(locale="ja-JP", user_agent=UA).new_page()
            job.log("info", "JS描画モード：ブラウザでレスポンスも調べ、API/JSONも収集します")
        except Exception as e:
            use_js = False
            job.log("warn", f"Playwright未導入のため静的HTMLで巡回します（{_short_err(e)}）")

    job.log("info", f"{host} を巡回してデータ・API を探します（最大{max_pages}ページ・{wait}秒間隔）")
    seen_pages, queue = set(), deque()
    for s in seeds:
        if s not in seen_pages:
            seen_pages.add(s); queue.append((s, 0))
    found, apis, dls, pages_log = {}, {}, {}, []
    n = 0
    try:
        while queue and n < max_pages:
            if job.stop_flag.is_set():
                job.log("warn", "停止要求を受けました。ここまでを保存します")
                break
            url, depth = queue.popleft()
            n += 1
            job.current = url
            job.done = n
            try:
                if use_js:
                    html, page_apis, waf = _scan_render_page(page, url, WAF_MARKERS)
                    for a in page_apis:
                        apis.setdefault(a["API_URL"], a)
                else:
                    html = _get_text(url, timeout=30)
                    waf = any(m in html for m in WAF_MARKERS)
                if waf:
                    job.log("error", "アクセス制限を検知。巡回を停止します")
                    break
                pages, files, downloads = _scan_links(html, url, host)
                for d in downloads:                       # doSubmit型DL（POST）を収集
                    dls.setdefault((d["URL"], d["パラメータ"]), d)
                pages_log.append({"ページ": url, "深さ": depth, "状態": "OK",
                                  "発見ファイル数": len(files), "DLボタン数": len(downloads)})
                for f in files:
                    if f not in found:
                        path = urllib.parse.urlparse(f).path
                        found[f] = {"URL": f, "種類": path.rsplit(".", 1)[-1].lower(),
                                    "フォルダ": path.rsplit("/", 1)[0],
                                    "ファイル名": path.rsplit("/", 1)[-1],
                                    "日付入り": "はい" if re.search(r"\d{6,8}", path) else "",
                                    "取得パターン": _scan_pattern(f)}
                if depth < max_depth:
                    for p in pages:
                        if p not in seen_pages and len(seen_pages) < max_pages * 4:
                            seen_pages.add(p); queue.append((p, depth + 1))
            except Exception as e:
                pages_log.append({"ページ": url, "深さ": depth, "状態": _short_err(e),
                                  "発見ファイル数": 0})
                job.log("warn", f"{url}: {_short_err(e)}")
            job.rows = len(found)
            if queue and n < max_pages and not job.stop_flag.is_set():
                sleep_interruptible(wait, job.stop_flag)   # 理念1：必ず待つ
    finally:
        if browser is not None:
            try:
                browser.close(); pw.stop()
            except Exception:
                pass

    # 既知/新規の判定（福証のときのみ既存ターゲットと突き合わせ）。
    known = _scan_known_fse() if host.endswith("fse.or.jp") else set()
    for f, rec in found.items():
        rec["既存登録"] = "既知" if _scan_norm(f) in known else ("新規" if known else "")

    files_df = (pd.DataFrame(sorted(found.values(), key=lambda r: (r["フォルダ"], r["ファイル名"])))
                if found else pd.DataFrame([{"結果": "データファイルが見つかりませんでした"}]))
    apis_df = (pd.DataFrame(sorted(apis.values(), key=lambda r: r["API_URL"]))
               if apis else pd.DataFrame([{"結果": "API/JSONは見つかりませんでした"
                                           + ("" if use_js else "（JS描画オフ）")}]))
    dl_df = (pd.DataFrame(sorted(dls.values(), key=lambda r: (r["種類"], r["ラベル"])))
             if dls else pd.DataFrame([{"結果": "POSTダウンロード(doSubmit)は見つかりませんでした"}]))
    job.log("success", f"巡回 {n} ページ / ファイル {len(found)} 件 / DLボタン {len(dls)} 件 / "
                       f"API・JSON {len(apis)} 件を発見")
    return {"発見データファイル": files_df,
            "発見ダウンロード_POST": dl_df,
            "発見API_JSON": apis_df,
            "巡回ページ": pd.DataFrame(pages_log) if pages_log else pd.DataFrame([{"結果": "なし"}])}


# ── 取引所HTMLページ統計（5取引所）────────────────────────────────────────
# 理念2：直配布ファイルで取れないものに限り、公式サイトのHTMLページから表を総取りする。
# 各ページ固有の作り込みはしない（壊れやすいため）。静的HTMLで表が取れなければ
# Playwrightで描画してから抽出する。集約サイト・再配布は一切経由しない（すべて取引所公式）。
# ex=取引所名、src=整形CSVの保存先、url=公式ページ。
EXSTATS_TARGETS = [
    # 東京（JPX）：jpxモードで未取得の統計HTMLのみ補完
    {"ex": "東京", "src": "jpx", "sheet": "東証_投資部門別売買状況",
     "url": "https://www.jpx.co.jp/markets/statistics-equities/investor-type/index.html"},
    {"ex": "東京", "src": "jpx", "sheet": "東証_規模別・業種別",
     "url": "https://www.jpx.co.jp/markets/statistics-equities/misc/index.html"},
    # 名古屋（名証）
    {"ex": "名古屋", "src": "nse", "sheet": "名証_本日の市況",
     "url": "https://www.nse.or.jp/market/condition/daily/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_前場相場表",
     "url": "https://www.nse.or.jp/market/condition/table/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_相場表速報",
     "url": "https://www.nse.or.jp/market/condition/quick/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_信用取引残高",
     "url": "https://www.nse.or.jp/market/statistics/balances/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_投資部門別売買状況",
     "url": "https://www.nse.or.jp/market/statistics/sector/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_月末時価総額",
     "url": "https://www.nse.or.jp/market/statistics/jika/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_売買高上位20",
     "url": "https://www.nse.or.jp/market/statistics/brands/"},
    {"ex": "名古屋", "src": "nse", "sheet": "名証_月間相場表",
     "url": "https://www.nse.or.jp/market/statistics/table/"},
    # 札幌（札証）
    {"ex": "札幌", "src": "sse", "sheet": "札証_空売り集計日次",
     "url": "https://www.sse.or.jp/market/karauri/daily"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_空売り集計月次",
     "url": "https://www.sse.or.jp/market/karauri/monthly"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_空売り残高情報",
     "url": "https://www.sse.or.jp/market/karauri/zandakajyouhou"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_月間出来高",
     "url": "https://www.sse.or.jp/market/dekidaka"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_時価総額",
     "url": "https://www.sse.or.jp/market/brand"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_売買高推移",
     "url": "https://www.sse.or.jp/market/totalization"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_上場会社数",
     "url": "https://www.sse.or.jp/market/corpnum"},
    # クロール結果(2026-12-11)で見つけた札証のページ。どちらも静的HTMLの表。
    #  売買停止情報 … 停止中の銘柄と過去の停止（日付・コード／銘柄名・理由・再開時間）
    #  信用規制     … 信用取引に関する規制銘柄と解除銘柄（委託保証金率の引上げなど）
    #  どちらも汎用の表読みだと崩れる（停止1件が縦長の4行×2列の表／1行だけの表は捨てられる）
    #  ので parser で専用の読み方を使う。
    {"ex": "札幌", "src": "sse", "sheet": "札証_売買停止情報",
     "url": "https://www.sse.or.jp/market/noselling", "parser": "sse_halts"},
    {"ex": "札幌", "src": "sse", "sheet": "札証_信用規制",
     "url": "https://www.sse.or.jp/market/trust/kisei", "parser": "sse_margin_reg"},
    # 福岡（福証）
    {"ex": "福岡", "src": "fse", "sheet": "福証_過去の株価",
     "url": "https://www.fse.or.jp/market-info/daily/"},
    {"ex": "福岡", "src": "fse", "sheet": "福証_売買停止情報",
     "url": "https://www.fse.or.jp/market-info/trading-halts/"},
    {"ex": "福岡", "src": "fse", "sheet": "福証_注意喚起情報",
     "url": "https://www.fse.or.jp/market-info/alert/"},
    {"ex": "福岡", "src": "fse", "sheet": "福証_新規上場",
     "url": "https://www.fse.or.jp/market-info/new-listings/"},
    # 大阪（OSE＝JPXデリバティブ。多くはJS描画。描画後に表が出れば取得）
    # URL変更（2026-11月確認）：旧 monthly/ → monthly-statistics/、旧 open-interest/ は廃止で
    # 建玉情報は trading-volume/ に統合されたため置換（旧URLは404恒常化のため削除）。
    {"ex": "大阪", "src": "jpx", "sheet": "大阪_デリバティブ日次統計",
     "url": "https://www.jpx.co.jp/markets/statistics-derivatives/daily/index.html"},
    {"ex": "大阪", "src": "jpx", "sheet": "大阪_取引高・建玉",
     "url": "https://www.jpx.co.jp/markets/statistics-derivatives/trading-volume/index.html"},
    {"ex": "大阪", "src": "jpx", "sheet": "大阪_月間統計",
     "url": "https://www.jpx.co.jp/markets/statistics-derivatives/monthly-statistics/index.html"},
    {"ex": "大阪", "src": "jpx", "sheet": "大阪_取引参加者別取引高",
     "url": "https://www.jpx.co.jp/markets/derivatives/participant-volume/index.html"},
]


def _tables_from_html(html):
    try:
        tables = pd.read_html(io.StringIO(html), flavor="lxml")
    except Exception:
        tables = []
    return _usable_tables(tables)


# ── 表が無いページ：中身はPDFで配っている ──────────────────────────
# 名証と札証の一部は、ページに <table> が無く、本体はPDF。HTML対象のままだと
# 「表が見つかりません」で毎回失敗する（台帳の7件がこれだった）。
# リンクは <a href> だけでなく **<select><option value>** に入っていることがある
# （札証の空売り集計日次は4,419個のoptionが日付ごとのPDF）。両方見る。
# どのPDFを取るかは推測せず、実際にページを見て決めた形だけを書いてある。
# 引用符はダブルだけではない。Japannextの権利処理お知らせは href='...' で
# 書かれていて、ダブルだけ見ていたら18本とも見つからなかった（2026-12-11）。
_PAGE_FILE_RE = re.compile(
    r"""(?:href|value)\s*=\s*(["'])([^"']+?\.(?:pdf|xlsx?|csv))\1""", re.I)

# シート名 → (ファイル名の形, 新しい順に並べたとき最後を取るか)
# 日付や年月が入るものは名前順＝日付順になるので、最後が最新。
# ページが「その日は無い」と書いているときの言い回し。
# 札証の空売り残高情報は12月の全日が「ございません」で、本当に無い。
# 表が無いのを失敗に数えると、本当の失敗が埋もれる。
_PAGE_NOTHING = re.compile(
    r"(はございません|ありません|該当(は)?あり(ま)?せん|掲載はありません)")

EXSTATS_FILES = {
    "名証_前場相場表":     (re.compile(r"zenba\.pdf$", re.I), False),
    "名証_相場表速報":     (re.compile(r"sokuhou\.pdf$", re.I), False),
    "札証_空売り集計日次":  (re.compile(r"/\d{8}_short_selling\.pdf$", re.I), True),
    "札証_空売り集計月次":  (re.compile(r"/\d{6}_monthly_short_selling\.pdf$", re.I), True),
    "札証_月間出来高":     (re.compile(r"/\d{6}_simple_listed_stocks\.pdf$", re.I), True),
    "札証_時価総額":       (re.compile(r"/\d{6}_all_listed_stocks\.pdf$", re.I), True),
}


def _page_text(html):
    """HTMLから本文の文字だけ。「ございません」判定に使う。"""
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
    except Exception:
        return re.sub(r"<[^>]+>", " ", html or "")


def _files_on_page(html, base):
    """ページに載っているファイルのURL。<a href> と <option value> の両方を見る。"""
    out, seen = [], set()
    for m in _PAGE_FILE_RE.finditer(html or ""):
        u = urllib.parse.urljoin(base, m.group(2))
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _exstats_pdf(job, payload, sheet, url, html, src, rendered=None):
    """表が無いページから、そのページが配っているPDFを取って読む。

    返り値 True=取れた。EXSTATS_FILES に形を書いていないシートは何もしない
    （どのPDFが本体か分からないまま適当に拾うと、別物を掴む）。
    """
    pat = EXSTATS_FILES.get(sheet)
    if not pat:
        return False
    rx, take_last = pat
    found = [u for u in _files_on_page(html, url) if rx.search(u)]
    if not found and rendered:
        found = [u for u in _files_on_page(rendered, url) if rx.search(u)]
    if not found:
        return False
    target = sorted(found)[-1] if take_last else found[0]
    raw = _get(target, timeout=90)
    _save_raw(src, sheet, ".pdf", raw, 0, source_url=target, job=job)
    from .pdfparse import PARSERS
    df, used = _parse_pdf_best(raw, "tables", job=job, sheet=sheet)
    if df is None or df.empty:
        job.log("warn", f"{sheet}: PDFは取れたが表を読めませんでした（{target}）")
        payload[sheet] = pd.DataFrame(
            [{"結果": f"PDFは取れましたが表を読めませんでした: {target}"}])
        _manifest.failed(sheet, reason="PDFから表を読めない", url=target, source=src)
        return True
    payload[sheet] = df.astype(str)
    job.log("success", f"{sheet} — {len(df)}行（ページの表ではなくPDF: "
                       f"{target.rsplit('/', 1)[-1]}）")
    if sheet == "札証_月間出来高":
        # 罫線から読むと列名が英語の切れ端になる（KI-21）。文字の位置から読んだ版を足す。元は残す
        from . import exdaily
        try:
            q = exdaily.read_monthly_quotes(raw)
        except Exception as e:
            q = None
            job.log("warn", f"{sheet}: 相場表を文字の位置から読めませんでした（{_short_err(e)}）")
        if q is not None and not q.empty:
            q.attrs["no_merge"] = True
            q.attrs["no_tidy"] = True
            payload[f"{sheet}_相場表"] = q
            payload[sheet].attrs["no_tidy"] = True
            job.log("info", f"{sheet}: 相場表を {len(q)} 行で足しました（文字の位置から読んだ版）")
    return True
    assert PARSERS


def _sse_code_name(td):
    """札証の「コード / 銘柄名」セル → (コード, 銘柄名)。<span>4834</span>キャリアバンク㈱ や
    3042/㈱セキュアヴェイル の両方に対応する。"""
    span = td.find("span") if td is not None else None
    text = td.get_text("", strip=True) if td is not None else ""
    if span is not None and span.get_text(strip=True):
        code = span.get_text(strip=True)
        return code, text[len(code):].strip() if text.startswith(code) else text
    m = re.match(r"^\s*(\d{3}[0-9A-Z])\s*[/／]?\s*(.*)$", text)
    return (m.group(1), m.group(2).strip()) if m else ("", text)


def _parse_sse_halts(html):
    """札証の売買停止情報。停止1件が「日付・コード／銘柄名・理由・再開時間」の縦長の表なので、
    1件1行に並べ直す。見出し（売買停止中の銘柄／過去の売買停止情報）を 区分 に入れる。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    root = soup.find(id="market_noselling") or soup
    rows, kind = [], ""
    for el in root.find_all(["h3", "table"]):
        if el.name == "h3":
            kind = el.get_text(" ", strip=True)
            continue
        rec = {"区分": kind}
        for tr in el.find_all("tr"):
            th, td = tr.find("th"), tr.find("td")
            if th is None:
                continue
            key = th.get_text("", strip=True).replace(" ", "")
            if td is None:
                continue
            if "ございません" in td.get_text():
                rec = None
                break
            if key.startswith("コード"):
                rec["コード"], rec["銘柄名"] = _sse_code_name(td)
            else:
                rec[key] = td.get_text(" ", strip=True)
        if rec and rec.get("コード"):
            rows.append(rec)
    if not rows:
        return None
    cols = ["区分", "日付", "コード", "銘柄名", "理由", "再開時間"]
    df = pd.DataFrame(rows)
    return df[[c for c in cols if c in df.columns] + [c for c in df.columns if c not in cols]]


def _parse_sse_margin_reg(html):
    """札証の信用取引に関する規制銘柄等一覧。規制中（class=kisei）と解除（class=kaijyo）の
    2表を1枚にし、区分 を付ける。「―」だけの行は「該当なし」の意味なので入れない。
    1行だけの表も捨てない（汎用の表読みは2行未満の表を捨てるため使わない）。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for tb in soup.find_all("table"):
        cls = " ".join(tb.get("class") or [])
        kind = "規制中" if "kisei" in cls else "解除" if "kaijyo" in cls else ""
        if not kind:
            continue
        head = [th.get_text("", strip=True) for th in tb.select("thead th")]
        for tr in tb.select("tbody tr"):
            tds = tr.find_all("td")
            vals = [td.get_text(" ", strip=True) for td in tds]
            if not vals or all(v in ("―", "－", "-", "") for v in vals):
                continue
            rec = {"区分": kind}
            for h, td, v in zip(head, tds, vals):
                if h.startswith("コード"):
                    rec["コード"], rec["銘柄名"] = _sse_code_name(td)
                elif h in ("実施日", "解除日"):
                    rec["日付"] = v
                else:
                    rec[h] = v
            rows.append(rec)
    if not rows:
        return None
    cols = ["区分", "日付", "コード", "銘柄名", "規制の内容", "該当基準"]
    df = pd.DataFrame(rows)
    return df[[c for c in cols if c in df.columns] + [c for c in df.columns if c not in cols]]


_EXSTATS_PARSERS = {"sse_halts": _parse_sse_halts, "sse_margin_reg": _parse_sse_margin_reg}


def fetch_exstats(job):
    """5取引所（東京・名古屋・大阪・札幌・福岡）の公式HTMLページから統計表を総取りする。既定オフ。
    まず静的HTML、表が出なければPlaywrightで描画してから抽出。各ページは独立に処理し、
    1ページ失敗しても止まらない。理念1：1ページごとに必ず待つ・WAF検知で停止。"""
    from .settings import SLEEP_FLOOR, WAF_MARKERS
    from .utils import sleep_interruptible
    opts = getattr(job, "opts", {}) or {}
    wait = max(float(opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    tgts = [t for t in EXSTATS_TARGETS if _included(job, t["sheet"])]   # 項目選択フィルタ
    if not tgts:
        return {"結果": pd.DataFrame([{"結果": "選択された項目がありません"}])}
    job.log("info", f"取引所HTML統計（東京・名古屋・大阪・札幌・福岡）を {len(tgts)} ページ取得します")
    payload = {}
    page = None
    pw = None
    job.total = len(tgts)
    job.done = 0
    try:
        for i, t in enumerate(tgts):
            if job.stop_flag.is_set():
                job.log("warn", "停止要求を受けました。ここまでを保存します")
                break
            sheet, url, src = t["sheet"], t["url"], t["src"]
            job.current = sheet
            try:
                # 1) 静的HTML
                html = None
                try:
                    html = _get_text(url, timeout=30)
                except Exception as e:
                    raise RuntimeError(f"ページを取得できません（{_short_err(e)}）")
                if any(m in html for m in WAF_MARKERS):
                    job.log("error", f"{sheet}: アクセス制限を検知。取得を停止します")
                    break
                _save_raw(src, sheet, ".html", html.encode("utf-8", "ignore"), 0, job=job)
                parser = _EXSTATS_PARSERS.get(t.get("parser") or "")
                if parser is not None:
                    # 専用の読み方があるページ。読めなければ「該当なし」（ページが空のとき）
                    df = parser(html)
                    if df is not None and not df.empty:
                        payload[sheet] = df
                        job.log("success", f"{sheet} — {len(df)} 行")
                    else:
                        payload[sheet] = pd.DataFrame([{"結果": "該当なし（ページに載っている銘柄がありません）"}])
                        job.log("info", f"{sheet}: 該当なし")
                        _manifest.none_today(sheet, url=url, source=src, reason="ページに銘柄が無い")
                    job.done = i + 1
                    job.rows = sum(len(v) for v in payload.values())
                    if i < len(tgts) - 1 and not job.stop_flag.is_set():
                        sleep_interruptible(wait, job.stop_flag)
                    continue
                tables = _tables_from_html(html)
                via = ""
                # 2) 静的で表が無ければブラウザ描画にフォールバック
                if not tables:
                    r = _exstats_render(job, url)
                    if r is not None:
                        rendered, waf = r
                        if waf:
                            job.log("error", f"{sheet}: アクセス制限を検知。取得を停止します")
                            break
                        tables = _tables_from_html(rendered)
                        via = "（ブラウザ描画）"
                if not tables:
                    # 表が無いページは、中身をPDFで配っていることがある
                    rendered = locals().get("rendered")
                    body = _page_text(rendered or html)
                    if _PAGE_NOTHING.search(body) and "ございます" not in body[:200]:
                        payload[sheet] = pd.DataFrame(
                            [{"結果": "該当なし（ページに「ございません」と書かれています）"}])
                        job.log("info", f"{sheet}: 該当なし（ページがそう書いています）")
                        _manifest.none_today(sheet, url=url, source=src,
                                             reason="ページに「ございません」とある")
                        job.done = i + 1
                        if i < len(tgts) - 1 and not job.stop_flag.is_set():
                            sleep_interruptible(wait, job.stop_flag)
                        continue
                    if _exstats_pdf(job, payload, sheet, url, html, src, rendered):
                        job.done = i + 1
                        job.rows = sum(len(v) for v in payload.values())
                        if i < len(tgts) - 1 and not job.stop_flag.is_set():
                            sleep_interruptible(wait, job.stop_flag)
                        continue
                    raise RuntimeError("表が見つかりません（ファイル配布型ページか、JS描画に表が無い）")
                _store_html_tables(job, payload, sheet, tables, via=via, source=src)
            except Exception as e:
                payload[sheet] = pd.DataFrame([{"状態": _short_err(e)}])
                job.log("error", f"{sheet}: {_short_err(e)}")
                _manifest.failed(sheet, reason=_short_err(e), url=url, source=src)
            job.done = i + 1
            job.rows = sum(len(v) for v in payload.values())
            if i < len(tgts) - 1 and not job.stop_flag.is_set():
                sleep_interruptible(wait, job.stop_flag)        # 理念1：必ず待つ
    finally:
        pass
    return payload or {"結果": pd.DataFrame([{"結果": "取得なし"}])}


def _exstats_render(job, url):
    """1ページをPlaywrightで描画してHTMLを返す。(html, waf検知) を返す。未導入/失敗は None。"""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        job.log("warn", f"Playwright未導入のためJS描画はスキップ（{_short_err(e)}）")
        return None
    from .settings import PAGE_TIMEOUT, WAF_MARKERS
    tmo = int((getattr(job, "opts", {}) or {}).get("wait_timeout_ms", 8000) or 8000)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=bool((getattr(job, "opts", {}) or {}).get("headless", True)),
                args=["--disable-blink-features=AutomationControlled"])
            ctx = browser.new_context(locale="ja-JP", user_agent=UA)
            pg = ctx.new_page()
            try:
                pg.goto(url, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                try:
                    pg.wait_for_selector("table", timeout=tmo)
                except Exception:
                    pass
                html = pg.content()
                return html, any(m in html for m in WAF_MARKERS)
            finally:
                try:
                    ctx.close(); browser.close()
                except Exception:
                    pass
    except Exception as e:
        job.log("warn", f"描画に失敗（{_short_err(e)}）")
        return None


# ── 立会外取引 月間報告（日本証券業協会 JSDA・off-exchange.jp）────────────────
# 理念2：JSDA公式の検索フォームを、画面のフォーム項目をそのまま読み取って再送する
# （年月・_OSIAToken等は推測せずフォームから継承。inDto.transactionTime だけ時間帯で差し替え）。
# 全19時間帯を順にPOST→各結果表を解析→改ページ(POST)も追って1枚に連結。1.5秒間隔・公式のみ。
_OFFEX = "https://off-exchange.jp/offexchange/"
# 時間帯セレクトの既定値（フォームから取れなければこれを使う）
_OFFEX_TIMES = ["000000-082959", "083000-090059", "090100-093059", "093100-100059",
                "100100-103059", "103100-110059", "110100-113059", "113100-120059",
                "120100-123059", "123100-130059", "130100-133059", "133100-140059",
                "140100-143059", "143100-150059", "150100-153059", "153100-160059",
                "160100-163059", "163100-235959", "HUGE"]


def _offex_opener():
    import http.cookiejar
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def _offex_get(op, url):
    with op.open(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
        return r.read().decode("utf-8", "ignore")


def _offex_post(op, url, fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, headers={
        **HEADERS, "Content-Type": "application/x-www-form-urlencoded", "Referer": _OFFEX})
    with op.open(req, timeout=60) as r:
        return r.read().decode("utf-8", "ignore")


def _offex_form(html):
    """最初の<form>から (全フィールド名→既定値, 時間帯の選択肢) を取り出す。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form")
    fields, times = {}, []
    if not form:
        return fields, times
    for inp in form.find_all("input"):
        n = inp.get("name")
        t = (inp.get("type") or "text").lower()
        if not n or t in ("submit", "button", "image", "reset"):
            continue
        if t in ("checkbox", "radio") and not inp.has_attr("checked"):
            continue
        fields[n] = inp.get("value", "")
    for sel in form.find_all("select"):
        n = sel.get("name")
        optL = sel.find_all("option")
        val = next((o.get("value", "") for o in optL if o.has_attr("selected")),
                   (optL[0].get("value", "") if optL else ""))
        if n:
            fields[n] = val
        if n == "inDto.transactionTime":
            times = [o.get("value", "") for o in optL if o.get("value")]
    return fields, times


def _offex_best_table(html):
    """結果ページから“最も行数の多い3列以上の表”を結果表として返す（年ナビ等の小表を除外）。"""
    try:
        tabs = pd.read_html(io.StringIO(html), flavor="lxml")
    except Exception:
        return None
    cand = [t for t in tabs if t.shape[1] >= 3 and len(t) >= 1]
    return max(cand, key=len) if cand else None


def _offex_pages(op, action, fields, first_html, maxp):
    """1時間帯分：先頭ページ＋改ページ(POST)を追って結果表のリストを返す。"""
    from bs4 import BeautifulSoup
    out = []
    t0 = _offex_best_table(first_html)
    if t0 is not None:
        out.append(t0)
    soup = BeautifulSoup(first_html, "html.parser")
    seen, cnt = set(), 0
    for box in soup.select(".common-js-changePage"):
        for a in box.find_all("a"):
            pn, no, href = a.get("data-page-name"), a.get("data-page-no"), a.get("href")
            if not (pn and no and href) or (pn, no) in seen:
                continue
            seen.add((pn, no)); cnt += 1
            if cnt > maxp:
                return out
            url = href if href.startswith("http") else urllib.parse.urljoin(action, href)
            f = dict(fields); f[pn] = no; f["inDto.pageFlag"] = "true"
            try:
                t = _offex_best_table(_offex_post(op, url, f))
                if t is not None:
                    out.append(t)
            except Exception:
                pass
    return out


def _offex_get_bytes(op, url):
    with op.open(urllib.request.Request(url, headers=HEADERS), timeout=90) as r:
        return r.read()


def _offex_host_ok(url):
    try:
        return urllib.parse.urlparse(url).netloc.lower().endswith("off-exchange.jp")
    except Exception:
        return False


def _offex_links(html, action):
    """結果ページから実体ファイル（.pdf / .csv）へのリンクを (ラベル, 種別, URL) で返す。
    read_html はリンク先を落としてセルに『PDF』『CSV』という文字だけ残すため、ここで補う。
    拡張子リンクに加え、リンク文言が「CSV/PDF」のもの、action に csv/pdf を含むフォームも拾う。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()

    def add(label, kind, href):
        href = (href or "").strip()
        low = href.lower()
        if not href or low.startswith("javascript") or low.startswith("#"):
            return
        url = href if href.startswith("http") else urllib.parse.urljoin(action, href)
        if url in seen:
            return
        seen.add(url)
        out.append((label or kind.upper(), kind, url))

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        low = href.lower()
        txt = (a.get_text() or "").strip()
        key = txt.upper().replace(" ", "").replace("　", "")
        ext = "pdf" if ".pdf" in low else ("csv" if ".csv" in low else "")
        bytxt = "csv" if key in ("CSV", "CSVダウンロード", "CSV形式") else \
                ("pdf" if key in ("PDF", "PDFダウンロード", "PDF形式") else "")
        kind = ext or bytxt
        if kind:
            add(txt, kind, href)
    for fm in soup.find_all("form"):                 # CSV/PDF をPOST/GETで吐くフォーム
        al = (fm.get("action") or "").strip().lower()
        kind = "csv" if "csv" in al else ("pdf" if "pdf" in al else "")
        if kind:
            add(kind.upper(), kind, fm.get("action"))
    return out


def _offex_parse_file(raw, kind):
    """ダウンロードした実体を DataFrame にする。CSVは直読み、PDFは表抽出→本文の順。"""
    if kind == "csv":
        return _df_from_csv_text(_decode_csv(raw))
    try:
        from .pdfparse import parse_tables, parse_raw
        df = parse_tables(raw)
        if df is None or df.empty:
            df = parse_raw(raw)
        return df
    except Exception:
        return pd.DataFrame()


# 引数の文字列は1つ（'a=1&b=2'）のことも、複数（'a=1','b=2'）のこともある。
# 月次相場表は後者で、1つ目しか拾わないと年が落ちて取れなかった。
_DOSUBMIT_RE = re.compile(r"doSubmit\(\s*'([^']+)'\s*,\s*(?:true|false)\s*((?:,\s*'[^']*'\s*)*)\)")
_DOSUBMIT_ARG = re.compile(r"'([^']*)'")


def _offex_post_bytes(op, url, fields, referer=None):
    """実体ダウンロード用POST。サーバがCSVを返すには Origin と 正しい Referer が要る。"""
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(url, data=data, headers={
        **HEADERS, "Content-Type": "application/x-www-form-urlencoded",
        "Origin": "https://off-exchange.jp", "Referer": referer or _OFFEX})
    with op.open(req, timeout=90) as r:
        return r.read()


def _offex_is_file(raw, kind):
    """ダウンロード結果が実ファイルか（HTMLエラーページを弾く）。CSV=カンマ+改行、PDF=%PDF。"""
    if not raw:
        return False
    if kind == "pdf":
        return raw[:5] == b"%PDF-"
    if raw.lstrip()[:1] == b"<":                         # HTMLエラーページ
        return False
    try:
        txt = _decode_csv(raw)
    except Exception:
        return False
    return ("," in txt or "\t" in txt) and "\n" in txt


def _offex_browser_downloads(job, targets, wait):
    """Playwrightで発見元ページ（GETで表示される相場表日次・気配状況表）を開き、
    CSV/PDFリンクを“実クリック”してダウンロードを捕捉する。座標ではなく onclick内のinDto.idで
    リンク要素を特定するので確実。返り値 {(ラベル,種別): bytes}。HTTP直POSTが弾かれる場合の保険。"""
    out = {}
    # GETで表示されるページ（findMonthReportは年POST後なので対象外）だけブラウザで開く
    usable = [t for t in targets if t[4].endswith(("findDayReport", "quoteReport")) and t[3].get("inDto.id")]
    if not usable:
        return out
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        job.log("warn", f"Playwright未導入のためブラウザDLは不可（{_short_err(e)}）")
        return out
    from .settings import PAGE_TIMEOUT
    from .utils import sleep_interruptible
    opts = getattr(job, "opts", {}) or {}
    groups = {}
    for t in usable:
        groups.setdefault(t[4], []).append(t)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=bool(opts.get("headless", True)),
                                    args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(locale="ja-JP", user_agent=UA, accept_downloads=True)
        try:
            for src, items in groups.items():
                page = ctx.new_page()
                try:
                    page.goto(src, timeout=PAGE_TIMEOUT, wait_until="domcontentloaded")
                except Exception as e:
                    job.log("warn", f"{src} を開けません（{_short_err(e)}）")
                    page.close()
                    continue
                for i, (label, kind, action, fields, _src) in enumerate(items):
                    if job.stop_flag.is_set():
                        break
                    vid = fields.get("inDto.id", "")
                    try:
                        loc = page.locator(f'a[onclick*="{vid}"]')
                        with page.expect_download(timeout=PAGE_TIMEOUT) as dli:
                            loc.first.click()
                        out[(label, kind)] = open(dli.value.path(), "rb").read()
                        job.log("success", f"{label} — ブラウザでDL（{kind}）")
                    except Exception as e:
                        job.log("warn", f"{label}: ブラウザDL失敗（{_short_err(e)}）")
                    if i < len(items) - 1 and not job.stop_flag.is_set():
                        sleep_interruptible(wait, job.stop_flag)
                page.close()
        finally:
            try:
                browser.close()
            except Exception:
                pass
    return out


def _offex_year(html):
    from bs4 import BeautifulSoup
    sel = BeautifulSoup(html, "html.parser").find("select", {"name": "inDto.year"})
    if not sel:
        return None
    o = sel.find("option", selected=True) or sel.find("option")
    return o.get("value") if o else None


def _offex_download_links(html, ctx="", src=""):
    """onclick="doSubmit('action', bool, 'k=v&...')" を持つCSV/PDFダウンロードリンクを抽出する。
    返り値 [(ラベル, 'csv'|'pdf', action, {フィールド}, 発見元URL)]。ラベルは行(tr)の先頭セルから補う。"""
    from bs4 import BeautifulSoup
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a"):
        m = _DOSUBMIT_RE.search(a.get("onclick") or "")
        if not m:
            continue
        action = m.group(1)
        params = "&".join(_DOSUBMIT_ARG.findall(m.group(2) or ""))
        if not params:                               # パラメータ無し＝検索ボタン等。DL対象外
            continue
        key = (a.get_text() or "").strip().upper()
        kind = "csv" if "CSV" in key else ("pdf" if "PDF" in key else "")
        if not kind:
            continue
        label = ""
        tr = a.find_parent("tr")
        if tr:
            td = tr.find("td")
            if td:
                label = " ".join(td.get_text().split())
        label = f"{ctx} {label}".strip() or action
        fields = {}
        for kv in params.split("&"):
            if "=" in kv:
                k, v = kv.split("=", 1)
                fields[k.strip()] = v.strip()
        out.append((label, kind, action, fields, src))
    return out


def fetch_offexch(job):
    """立会外取引（JSDA・off-exchange.jp）を取得する。既定オフ。
    (A) 相場表（日次・月次）のCSV/PDFを doSubmit('dayReportDownLoad', …) のPOSTで実体DL。
    (B) 約定情報を時間帯別に取得（findLatestExecutionSearch へ inDto.transactionTime をPOST→HTML表）。
    opts: offexch_pdf(PDFも=既定False) / offexch_exec(約定情報も=既定True) /
          offexch_times(時間帯の絞り込み) / offexch_symbol(銘柄コード) / offexch_max_files(既定60)。"""
    from .settings import SLEEP_FLOOR
    from .utils import sleep_interruptible, safe_sheet_name
    opts = getattr(job, "opts", {}) or {}
    wait = max(float(opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    cap = int(opts.get("offexch_max_files", 60) or 60)
    want_pdf = bool(opts.get("offexch_pdf", False))
    maxp = int(opts.get("offexch_max_pages", 20) or 20)
    op = _offex_opener()
    payload = {}

    # ── (A) 相場表（日次・月次）＋気配状況表の CSV/PDF を全部DL ──────────
    job.log("info", "立会外取引(JSDA)：相場表・気配状況表のCSV/PDFを収集して実体を一括ダウンロードします")
    links = []
    for page, ctx in (("findDayReport", "日次"), ("quoteReport", "気配")):
        try:
            url = _OFFEX + page
            links += _offex_download_links(_offex_get(op, url), ctx, url)
        except Exception as e:
            job.log("warn", f"{ctx}相場表/気配の取得に失敗: {_short_err(e)}")
    try:
        enter = _offex_get(op, _OFFEX + "findMonthReportEnter")
        yr = _offex_year(enter)
        if yr:
            # 検索ボタンは doSubmit('monthReportSearch')。フォームの action
            # （findMonthReport）に送ると 404 になる（2026-12-12 の実行）
            src = _OFFEX + "monthReportSearch"
            mr = _offex_post(op, src, {"inDto.year": yr})
            links += _offex_download_links(mr, f"月次{yr}", src)
    except Exception as e:
        job.log("warn", f"月次相場表の取得に失敗: {_short_err(e)}")

    def _add_sheet(label, kind, raw):
        _save_raw("jsda", f"{label}_{kind}", "." + kind, raw, 0, job=job)
        if kind == "csv" and _header_only(raw, "csv"):
            # 債券関係は取引が無い日も見出しだけのCSVが配られる。失敗ではない
            job.log("info", f"{label} — 該当なし（見出しだけのファイル＝その日は取引なし）")
            _manifest.none_today(safe_sheet_name(f"立会外_{label}"), source="jsda",
                                 reason="見出しだけのCSV（その日は取引なし）")
            return
        df = _offex_parse_file(raw, kind)
        if df is None or df.empty:
            job.log("info", f"{label} — 中身を表にできませんでした（{kind}）")
            return
        name = safe_sheet_name(f"立会外_{label}")
        base, k = name, 2
        while name in payload:
            name = f"{base}_{k}"; k += 1
        payload[name] = df.astype(str)
        job.rows += len(df)
        job.log("success", f"{label} — {len(df)} 行（{kind}）")

    want = [l for l in links if l[1] == "csv" or (want_pdf and l[1] == "pdf")]
    if want:
        payload["立会外_ダウンロード"] = pd.DataFrame(
            [{"区分": lb, "種別": kd, "action": ac, "発見元": sr} for (lb, kd, ac, _f, sr) in want])
        seen, failed = set(), []
        for n, (label, kind, action, fields, src) in enumerate(want[:cap]):
            if job.stop_flag.is_set():
                job.log("warn", "停止要求を受けました。ここまでを保存します")
                break
            job.current = label
            sig = (action, tuple(sorted(fields.items())))
            if sig not in seen:
                seen.add(sig)
                ref = src or _OFFEX                          # 正しいRefererを送る（サーバの必須条件）
                try:
                    raw = _offex_post_bytes(op, _OFFEX + action, fields, referer=ref)
                    if _offex_is_file(raw, kind):            # 実ファイルか検証（HTMLエラーを弾く）
                        _add_sheet(label, kind, raw)
                    else:
                        job.log("warn", f"{label}: 実体が返りませんでした。ブラウザDLで再試行します")
                        failed.append((label, kind, action, fields, src))
                except Exception as e:
                    job.log("warn", f"{label}: 取得失敗（{_short_err(e)}）。ブラウザDLで再試行します")
                    failed.append((label, kind, action, fields, src))
            if n < min(len(want), cap) - 1 and not job.stop_flag.is_set():
                sleep_interruptible(wait, job.stop_flag)

        # HTTPで取れなかった分は、ブラウザでリンクを実クリックしてDL捕捉（既定で有効）
        if failed and opts.get("offexch_browser", True) and not job.stop_flag.is_set():
            for (label, kind), raw in _offex_browser_downloads(job, failed, wait).items():
                if _offex_is_file(raw, kind):
                    _add_sheet(label, kind, raw)

    # ── (B) 約定情報（時間帯別・findLatestExecutionSearch） ─────────
    if opts.get("offexch_exec", True) and not job.stop_flag.is_set():
        action = _OFFEX + "findLatestExecutionSearch"
        slots = opts.get("offexch_times") or [t for t in _OFFEX_TIMES if t != "HUGE"]
        sym = str(opts.get("offexch_symbol", "") or "")
        job.log("info", f"約定情報を時間帯別に取得します（{len(slots)}区分・{wait}秒間隔）")
        exec_frames = []
        for i, slot in enumerate(slots):
            if job.stop_flag.is_set():
                job.log("warn", "停止要求を受けました。ここまでを保存します")
                break
            job.current = f"約定 {slot}"
            try:
                f = {"inDto.symbol": sym, "inDto.transactionTime": slot}
                html = _offex_post(op, action, f)
                got = 0
                for df in _offex_pages(op, action, f, html, maxp):
                    df = df.astype(str)
                    df.insert(0, "報告受付時間", slot)
                    exec_frames.append(df)
                    got += len(df)
                job.log("success" if got else "info", f"約定 {slot} — {got} 行")
            except Exception as e:
                job.log("warn", f"約定 {slot}: {_short_err(e)}")
            if i < len(slots) - 1 and not job.stop_flag.is_set():
                sleep_interruptible(wait, job.stop_flag)       # 理念1：必ず待つ
        if exec_frames:
            payload["約定情報"] = pd.concat(exec_frames, ignore_index=True)
            job.rows += len(payload["約定情報"])

    if not payload:
        return {"結果": pd.DataFrame([{"結果": "取得できませんでした（相場表・約定情報とも該当なし）"}])}
    return payload


# ── JPXニュース（お知らせJSON）──────────────────────────────────────────────
# 理念2：JPX公式が配信する静的JSON（お知らせ一覧）を直接取る。サイト調査で発見。
#   news_ym_00.json=当月、_01=前月…（過去にさかのぼる）、news_search_info(_static).json=索引。
# フィールド名に依存しないよう、JSON内の「辞書のリスト」を探して表に平坦化する。
JPXNEWS_BASE = "https://www.jpx.co.jp/news/"


def _news_frame(obj):
    """JSON（リスト or 辞書）から辞書のリストを見つけて DataFrame に平坦化する。"""
    rows = None
    if isinstance(obj, list):
        rows = obj
    elif isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                rows = v
                break
        if rows is None:
            rows = [obj]
    if not rows:
        return pd.DataFrame()
    try:
        return pd.json_normalize(rows).astype(str)
    except Exception:
        return pd.DataFrame(rows).astype(str)


def _news_index_rows(obj):
    """JPXお知らせの検索索引（{区分: {分類: {名前: {日付: 件数}}}}）を1件1行の表にする。
    形が違えば None（元の表だけ残る）。"""
    rows = []
    if not isinstance(obj, dict):
        return None
    for area, axes in obj.items():
        if not isinstance(axes, dict):
            return None
        for axis, names in axes.items():
            if not isinstance(names, dict):
                return None
            for label, days in names.items():
                if not isinstance(days, dict):
                    return None
                for day, n in days.items():
                    rows.append({"区分": area, "分類": axis, "名前": label, "日付": str(day).replace("/", "-"),
                                 "件数": n if isinstance(n, int) else to_num(n)})
    return pd.DataFrame(rows) if rows else None


def fetch_jpxnews(job):
    """JPX公式のお知らせ(JSON)を月別に取得して1枚にまとめる。既定オフ。"""
    from .settings import SLEEP_FLOOR
    from .utils import sleep_interruptible
    opts = getattr(job, "opts", {}) or {}
    wait = max(float(opts.get("sleep_min", 2.0) or 2.0), SLEEP_FLOOR)
    back = int(opts.get("jpxnews_months", 13) or 13)
    job.log("info", "JPX公式のお知らせ(JSON)を取得します")
    payload, frames = {}, []
    miss = 0
    for i in range(back + 1):
        if job.stop_flag.is_set():
            break
        url = f"{JPXNEWS_BASE}news_ym_{i:02d}.json"
        job.current = f"news_ym_{i:02d}"
        job.done = i
        try:
            df = _news_frame(json.loads(_decode_csv(_get(url, timeout=30))))
            miss = 0
            if len(df):
                df.insert(0, "取得元", f"news_ym_{i:02d}")
                frames.append(df)
                job.log("success", f"news_ym_{i:02d} — {len(df)} 件")
        except Exception:
            miss += 1
            if miss >= 2:
                break                                    # 連続で無ければ過去月は尽きたとみなす
        sleep_interruptible(wait, job.stop_flag)
    if frames:
        payload["JPXお知らせ"] = pd.concat(frames, ignore_index=True)
    for name, fn in (("検索索引", "news_search_info.json"),
                     ("検索索引static", "news_search_info_static.json")):
        try:
            obj = json.loads(_decode_csv(_get(JPXNEWS_BASE + fn, timeout=30)))
            payload[name] = _news_frame(obj)
            # 索引は「区分→分類→名前→日付→件数」の入れ子で、上の表は1行に数千列が並ぶ
            # （台帳で「縦横が逆」と出ていた）。1件1行にした版を別に足す。上の表はそのまま
            idx = _news_index_rows(obj)
            if idx is not None and len(idx):
                payload[f"{name}_一覧"] = idx
        except Exception as e:
            job.log("warn", f"{name}: {_short_err(e)}")
    job.rows = sum(len(v) for v in payload.values())
    return payload or {"結果": pd.DataFrame([{"結果": "取得できませんでした"}])}


# ── 値幅制限（制限値幅）──────────────────────────────────────────────────
# 理念1：東証の公式ルール表を自前で持つ純計算（外部サイト非依存・ネット不要・即時）。
# 第三者ライブラリ JPX.data.tse.price_range 相当だが、集約サイトを一切経由しない。
def _pricerange_official(job, payload):
    """公式告示（JPXニュース）の値幅を取り込み、計算値と突き合わせる。

    設定（値幅制限グループ）で使う項目：
      price_limit_auto_news        公式告示を読みに行くかどうか。既定オフ。
      price_limit_notices_path     読んだ結果を保存するJSONのパス。同じ日なら
                                   そこから読み、ネットに出ない（理念4）。
      price_limit_eligibility_path 拡大要件の該当銘柄CSVを手元に持っている場合のパス。
    どれも空なら何もしない。失敗しても値幅制限表そのものは残す（理念3）。
    """
    opts = getattr(job, "opts", {}) or {}

    # 1) 手元の該当銘柄CSV（ネット不要）
    eligibility = str(opts.get("price_limit_eligibility_path") or "").strip()
    if eligibility:
        try:
            frame = pd.read_csv(eligibility, encoding="utf-8-sig")
            payload["拡大要件該当銘柄"] = frame
            job.log("success", f"拡大要件の該当銘柄を読み込みました（{len(frame)} 行）")
        except Exception as e:
            job.log("warn", f"拡大要件の該当銘柄CSVを読めませんでした（{_short_err(e)}）")

    if not opts.get("price_limit_auto_news"):
        return

    from datetime import date as _date
    cache_path = str(opts.get("price_limit_notices_path") or "").strip()
    today = _date.today().isoformat()
    limits = None

    # 2) 同じ日に読んだ結果が残っていれば使う（同じものを取り直さない）
    if cache_path and os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                saved = json.load(f)
            if saved.get("date") == today:
                limits = {tuple(k.split("\t")): v for k, v in (saved.get("limits") or {}).items()}
                job.log("info", "公式告示は本日分を保存済みのため、読み直しません")
        except Exception as e:
            job.log("warn", f"保存済みの公式告示を読めませんでした（{_short_err(e)}）")

    # 3) 無ければ読みに行く
    if limits is None:
        try:
            from . import jpx_limit_news
            limits = jpx_limit_news.fetch_limits(
                _get, _date.today(),
                holidays=opts.get("holidays") or None,
                stop_flag=getattr(job, "stop_flag", None))
            if cache_path:
                try:
                    with open(cache_path, "w", encoding="utf-8") as f:
                        json.dump({"date": today,
                                   "limits": {"\t".join(map(str, k)): v for k, v in limits.items()}},
                                  f, ensure_ascii=False)
                except Exception as e:
                    job.log("warn", f"公式告示を保存できませんでした（{_short_err(e)}）")
        except Exception as e:
            job.log("warn", f"公式告示は取り込めませんでした（{_short_err(e)}）")
            return

    if not limits:
        job.log("info", "直近に値幅の告示はありませんでした")
        return

    rows = [{"適用日": key[0], "コード": key[1], **value} for key, value in sorted(limits.items())]
    payload["公式告示の値幅"] = pd.DataFrame(rows)
    job.log("success", f"公式告示から {len(rows)} 件の値幅を取り込みました")

    # 4) 計算値と食い違う銘柄を名指しする（黙って上書きしない）
    computed = payload.get("銘柄別ストップ高安")
    if computed is not None and not computed.empty:
        by_code = {str(r["コード"]): r for r in computed.to_dict("records")}
        diff = []
        for row in rows:
            mine = by_code.get(str(row["コード"]))
            if not mine:
                continue
            for field in ("ストップ高", "ストップ安"):
                if row.get(field) is not None and mine.get(field) != row[field]:
                    diff.append({"コード": row["コード"], "項目": field,
                                 "計算値": mine.get(field), "公式": row[field]})
        if diff:
            payload["告示と計算の差"] = pd.DataFrame(diff)
            job.log("warn", f"公式告示と計算値が違う銘柄が {len(diff)} 件あります。公式を優先してください")


def fetch_pricerange(job):
    from . import pricerange as pr
    job.log("info", "値幅制限（制限値幅）を計算します（公式ルール表・ネット不要）")
    payload = {"値幅制限表": pd.DataFrame(pr.table_rows())}

    # 任意：opts["prices"] に基準値段のリスト/カンマ文字列を渡すと個別計算する
    raw_prices = job.opts.get("prices") if hasattr(job, "opts") else None
    prices = []
    if isinstance(raw_prices, str):
        raw_prices = raw_prices.replace("，", ",").replace("、", ",").split(",")
    for v in (raw_prices or []):
        try:
            prices.append(float(str(v).strip().replace(",", "")))
        except (TypeError, ValueError):
            continue
    if prices:
        payload["値幅計算"] = pd.DataFrame([pr.price_range(p) for p in prices])
        job.log("success", f"指定 {len(prices)} 件の値幅を計算しました")

    # 銘柄別ストップ高/安：DBに最新終値があれば自動で付ける（無ければスキップ・非致命）
    try:
        from . import store
        latest = store.latest_close_all() if hasattr(store, "latest_close_all") else None
        if latest:
            rows = []
            for code, (date, close) in latest.items():
                if close is None:
                    continue
                r = pr.price_range(close)
                rows.append({"コード": code, "基準日": date, "終値": close,
                             "制限値幅": r["制限値幅"], "ストップ高": r["ストップ高"],
                             "ストップ安": r["ストップ安"]})
            if rows:
                payload["銘柄別ストップ高安"] = pd.DataFrame(rows)
                job.log("success", f"DBの最新終値から {len(rows)} 銘柄のストップ高安を算出")
    except Exception as e:
        job.log("warn", f"銘柄別ストップ高安はスキップ（{_short_err(e)}）")

    # 2営業日連続で該当した銘柄 → 翌営業日は値幅が拡大する。
    # 保存済みの「制限値幅_該当銘柄」を読むだけなので通信しない。
    try:
        from . import limitexpand
        from .utils import is_business_day
        closes = {}
        try:
            from . import store
            for code, (_d, close) in (store.latest_close_all() or {}).items():
                if close is not None:
                    closes[str(code)] = close
        except Exception:
            pass
        # 呼値の単位は銘柄の区分（TOPIX500 / 1口ETF等 / その他）で変わる。
        # 区分表は1ファイル・約100KBで、1回の取得で足りる。
        # 取れなければ丸めずに出す（誤った丸めより害が小さい）。
        segments = {}
        try:
            from . import cache, ticksize
            opts = getattr(job, "opts", {}) or {}
            body = cache.load("jpx", "TOPIX区分", ".csv", opts=opts)
            if not body:
                body = fetch_public_url(ticksize.TOPIX_WEIGHT_URL, timeout=60)
                _save_raw("jpx", "TOPIX区分", ".csv", body, 0,
                          source_url=ticksize.TOPIX_WEIGHT_URL, job=job)
            segments = ticksize.parse_topix_weight(body)
        except Exception as e:
            job.log("warn", f"TOPIXの区分表を取れません。呼値の丸めをしません（{e}）")
        # 通常に戻る日の判定に、効力発生日以降の四本値と売買高が要る。
        # 解除の告示は出ないので、ここから推定するしかない。
        bars = {}
        try:
            from . import store
            for r in store.fetch_prices() or []:
                bars.setdefault(str(r.get("code")), []).append(r)
        except Exception as e:
            job.log("warn", f"四本値を読めません。戻りの判定をしません（{e}）")
        stock_rows, etf_rows, notes = limitexpand.judge(
            is_business=is_business_day, closes=closes or None,
            segments=segments or None, bars=bars or None)
        if stock_rows:
            payload["値幅拡大_内国株"] = pd.DataFrame(stock_rows)
            job.log("success", f"2営業日連続で該当した内国株 {len(stock_rows)} 件。"
                               "翌営業日は値幅が拡大します")
        if etf_rows:
            payload["値幅拡大_ETF等"] = pd.DataFrame(etf_rows)
            job.log("success", f"ETF・ETN等 {len(etf_rows)} 件が翌営業日に値幅拡大します")
        if not stock_rows and not etf_rows:
            job.log("info", "値幅が拡大する銘柄はありませんでした")
        for note in notes:
            job.log("info", f"[値幅拡大] {note}")
    except Exception as e:
        job.log("warn", f"値幅拡大の判定はスキップ（{_short_err(e)}）")

    _pricerange_official(job, payload)

    job.rows = sum(len(v) for v in payload.values())
    return payload


# ── 特徴量生成（AutoML向け）────────────────────────────────────────────────
# 理念5：DBの株価（prices）だけから自前計算。外部データ源・外部送信なし。
# 出力ファイルはそのままAutoMLの説明変数に使える（/api/outputs に並ぶ）。
def fetch_features(job):
    from . import features as F
    from . import store
    opts = getattr(job, "opts", {}) or {}
    job.log("info", "DBの株価から特徴量を生成します（調整後終値・多期間リターン・ボラ等）")

    codes = opts.get("tickers") or opts.get("codes") or None
    try:
        rows = store.fetch_prices(codes=codes)
    except Exception as e:
        job.log("error", f"株価の読み込みに失敗: {_short_err(e)}")
        return {"結果": pd.DataFrame([{"結果": f"株価読み込み失敗: {_short_err(e)}"}])}
    if not rows:
        job.log("warn", "DBに株価がありません。先に株価時系列を取得してください")
        return {"結果": pd.DataFrame([{"結果": "DBに株価データがありません"}])}

    df = pd.DataFrame(rows)
    job.log("info", f"対象 {df['code'].nunique()} 銘柄 / {len(df)} 行から特徴量を計算中")
    feats = F.build_features(df)
    if feats is None or feats.empty:
        return {"結果": pd.DataFrame([{"結果": "特徴量を生成できませんでした"}])}

    feats = feats.sort_values(["code", "date"])
    feats, dropped = F.prune_sparse(feats, min_rate=0.0)   # 全欠損の長期指標列は出力しない
    cov = F.coverage(feats)
    hist = F.code_history(df)
    med = int(hist["日数"].median()) if len(hist) else 0
    feats["date"] = feats["date"].astype(str)
    payload = {"特徴量": feats, "特徴量の説明": F.feature_legend(),
               "充足率": cov, "履歴日数": hist}
    job.log("success", f"特徴量 {feats.shape[1]} 列 × {len(feats)} 行を生成")
    if dropped:
        job.log("warn", f"履歴不足で全欠損の {len(dropped)} 列を出力から除外: {', '.join(dropped)}")
    if med and med < 75:
        job.log("warn", f"保有履歴の中央値が {med} 営業日。長期指標(ma_75/vol_60/ret_60等)はほぼ埋まりません。"
                        f"75営業日以上(推奨250日)で大きく改善します。日次実行の蓄積か『データを注入』でバックフィルを")

    # 参考：将来リターンそのものを“予測代わり”に使った理論上限のSharpe（健全性チェック用）
    try:
        ev = F.sharpe_eval(feats, pred_col="target_fwd1")
        if "error" not in ev:
            payload["Sharpe参考"] = pd.DataFrame([ev])
            job.log("info", f"参考Sharpe（将来リターンを完全予測した理論上限）= {ev['Sharpe(年率)']:.2f}")
    except Exception as e:
        job.log("warn", f"Sharpe参考はスキップ（{_short_err(e)}）")

    job.rows = len(feats)
    return payload


# 項目選択（opts["include"]）に出す、モード別の取得項目一覧。静的に名前が決まるモードのみ。
# UIはこれをチェックボックスで並べ、選ばれた名前だけ include として送る。
MODE_ITEMS = {
    # JSON対象（オプション理論価格）も入れる。入れ忘れると項目選択の画面に
    # 出てこないのに _included で判定されるので、一部だけ選んだときに
    # 「見たことのない項目」が黙って落ちる。
    "jpx": _dedup_keep([t["sheet"] for t in
                        (list(JPX_FILE_TARGETS) + list(JPX_HTML_TARGETS) + list(JPX_JS_TARGETS)
                         + list(JPX_PDF_TARGETS) + list(JPX_JSON_FILE_TARGETS)
                         + list(JSDA_FILE_TARGETS))]),
    "exstats": _dedup_keep([t["sheet"] for t in EXSTATS_TARGETS]),
    "jax": _dedup_keep([t[0] for t in JAX_CSV_TARGETS] + [t[0] for t in JAX_FILES]
                       + ["JAX_株式相場表"]     # 銘柄別の四本値（PDF）
                       + [t[0] for t in JAX_API_LISTS]   # サイトの裏のAPI（JSON）
                       + ["JAX_相場表一覧"]),   # 相場表PDFが出ている日の一覧（API）
    "jpts": _dedup_keep([t[0] for t in (list(JPTS_MASTER) + list(JPTS_CSV)
                                        + list(JPTS_INFO_JS)
                                        + list(JPTS_DATED_CSV) + list(JPTS_DATED_XLSX))]
                        # クロール結果(2026-12-11)で見つけた配布。
                        # 株式分割の権利落に伴うPTS制度信用取引の扱い。
                        + [JPTS_NOTICE_SHEET]),
    "regional": _dedup_keep(
        [t[0] for t in (list(REGIONAL_FSE_DATED) + list(REGIONAL_FSE_MONTHLY) + list(REGIONAL_FSE_STATIC))]
        + [t[0] for t in list(REGIONAL_SSE_STATIC)] + ["札証_日報"]
        + [t[0] for t in list(REGIONAL_SSE_WEEKLY)]
        + [t[0] for t in (list(REGIONAL_NSE_DATED) + list(REGIONAL_NSE_MONTHLY))]
        + ["福証_株式分布状況"]),
}


# ── JPX/TSE 上場銘柄一覧（銘柄マスター）: 公式検索 JJK010010 → 一覧 JJK010030 ────
# 理念: 公式(www2.jpx.co.jp)のみ・標準UA(settings.UA)・ホスト別1.5秒ゲート(_throttle)・
#       429/403で停止・生HTMLを全ページ保存・ログイン/認証は一切なし。
# ページ送りに必要な「匿名セッション(JSESSIONID)」とフォームhiddenのみ使用（認証情報は送らない）。
# 理念2の補足：JPX公式配布の銘柄一覧Excel(data_j.xls)が最良だが -att ハッシュ階層が回り
#   URLが壊れやすい。本モードはアクションURLが安定した公式検索を使い、生HTMLは必ず残す。
# 実機の画面構成（保存HTMLで確認）:
#   JJK010010Action.do … 検索条件入力「簡易検索」。条件を入れずに ListShow で全件検索。
#   JJK010030Action.do … 検索結果一覧。総件数(souKnsu)を持ち、ページ送りは
#                        setPage(n) で lstDspPg を書き換え Transition で送る。
JLIST_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010010Action.do"
JLIST_RESULT_URL = "https://www2.jpx.co.jp/tseHpFront/JJK010030Action.do"
_JLIST_HEADERS = {"User-Agent": UA, "Referer": JLIST_URL,
                  "Content-Type": "application/x-www-form-urlencoded"}
_JLIST_PER_PAGE_CHOICES = (10, 50, 100, 200)   # 表示社数の選択肢（実機のselect）

# 検索条件を1つも入れずに送ると、東証はこのメッセージを付けて検索条件入力画面を返す。
# 「条件なし＝全件」ではない。実機2026/12/08の生HTMLで確認した。
_JLIST_ERROR_RE = re.compile(
    r'<span[^>]*id="cgTabError"[^>]*>(.*?)</span>', re.S | re.I)
# 市場区分のチェックボックス名。全部入れれば「条件1つ以上」を満たしつつ全銘柄になる
_JLIST_MARKET_FIELD = "szkbuChkbx"


def _jlist_error_message(html_text):
    """検索条件入力画面に出ている東証のエラーメッセージを取り出す。無ければ空。"""
    m = _JLIST_ERROR_RE.search(html_text or "")
    if not m:
        return ""
    return re.sub(r"<[^>]+>", "", m.group(1)).strip()


def _jlist_market_values(html_text):
    """市場区分の選択肢をフォームから読む（011/012/013/008/111/112/113/ETF/…）。

    値を決め打ちにしない。区分が増えたときに取りこぼさないため。
    """
    p = _FormFieldsParser()
    p.feed(html_text or "")
    return list(p.choices.get(_JLIST_MARKET_FIELD, []))
_JLIST_CODE_RE = re.compile(r"gotoBaseJh\(\s*'([0-9A-Za-z]{4,5})'")
_JLIST_CODE_CELL = re.compile(r"^[0-9][0-9A-Za-z]{3,4}$")      # 4桁(1301/130A)・5桁(13010)の両対応


class _FormFieldsParser(HTMLParser):
    """各 <form> 内の input/select/textarea の name→既定値を集める（stdlibのみ・bs4不要）。
    検索フォームは hidden 以外の input も POST に必要なため、全フィールドを拾う
    （元の動作スクリプトと同様に form.find_all(['input','select']) 相当）。"""
    def __init__(self):
        super().__init__()
        self.forms = []          # [(form_name, {field: value}), ...]
        self.disabled = set()    # disabled 属性付き（ブラウザは送らない）項目名
        self.unchecked = set()   # 未チェックの checkbox/radio（ブラウザは送らない）項目名
        self.buttons = set()     # type=button/submit/reset/image（押したものだけ送られる）
        self.choices = {}        # checkbox/radio の name → 選べる値の一覧（出現順）
        self._cur = None         # 現在のフォーム (name, dict)
        self._sel = None         # 現在の <select> 名

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._cur = ((a.get("name") or ""), {})
            self.forms.append(self._cur)
            self._sel = None
        elif self._cur is not None and tag == "input":
            nm = a.get("name")
            if nm:
                t = (a.get("type") or "text").lower()
                if "disabled" in a:
                    self.disabled.add(nm)
                if t in ("button", "submit", "reset", "image"):
                    self.buttons.add(nm)
                if t in ("checkbox", "radio"):
                    v = a.get("value", "") or ""
                    lst = self.choices.setdefault(nm, [])
                    if v and v not in lst:
                        lst.append(v)
                if t in ("checkbox", "radio") and "checked" not in a:
                    self.unchecked.add(nm)
                    self._cur[1].setdefault(nm, a.get("value", "") or "")   # 未選択は空で確保のみ
                else:
                    self.unchecked.discard(nm)                              # 1つでも選択済みなら送る
                    self._cur[1][nm] = a.get("value", "") or ""
        elif self._cur is not None and tag == "select" and a.get("name"):
            self._sel = a["name"]
            self._cur[1].setdefault(self._sel, "")
        elif tag == "option" and self._cur is not None and self._sel and "selected" in a:
            self._cur[1][self._sel] = a.get("value", "") or ""
        elif self._cur is not None and tag == "textarea" and a.get("name"):
            self._cur[1].setdefault(a["name"], "")

    def handle_endtag(self, tag):
        if tag == "form":
            self._cur = None
            self._sel = None
        elif tag == "select":
            self._sel = None


def _jlist_form_fields(html_text, strict=False):
    """検索フォーム(JJK…)を優先し、無ければ最多フィールドのフォームの name→値を返す。

    strict=True でブラウザが実際に送らない項目を落とす（既定は従来どおり全項目）。
      ・disabled 項目（東証の Show/ListShow/Switch は disabled で置かれ、
        submitPage() が押された1つだけを有効化して送る）
      ・未チェックの checkbox/radio（そのまま送ると
        「上場廃止会社はこちら(jjHisiKbnChkbx)」や市場区分の絞り込みが勝手に効き、
        現役銘柄が1件も出なくなる）
      ・押していないボタン（searchButton=検索 など）
    """
    p = _FormFieldsParser()
    p.feed(html_text)
    if not p.forms:
        return {}
    name, fields = max(p.forms, key=lambda f: len(f[1]) + (10000 if "JJK0100" in f[0] else 0))
    fields = dict(fields)
    if strict:
        for key in (p.disabled | p.unchecked | p.buttons):
            fields.pop(key, None)
    return fields


def _jlist_open(opener, url, data=None, timeout=25):
    """匿名セッション付き opener で GET/POST。_throttle でホスト別1.5秒を厳守。429/403は停止。"""
    _throttle(url)                                   # 理念1：ホスト別1.5秒ゲート
    req = urllib.request.Request(url, data=data, headers=_JLIST_HEADERS)
    try:
        with opener.open(req, timeout=timeout) as res:
            raw = res.read(_GET_MAX_BYTES + 1)
    except urllib.error.HTTPError as e:              # 429/403＝アクセス制限→停止（理念1）
        if e.code in (429, 403):
            ra = e.headers.get("Retry-After") if e.headers else None
            raise RuntimeError(f"アクセス制限({e.code})を検知。Retry-After={ra or '不明'}。取得を停止します")
        raise
    if len(raw) > _GET_MAX_BYTES:
        raise RuntimeError(f"受信サイズ上限({_GET_MAX_BYTES // 1024 // 1024}MB)超過のため中止")
    return raw


def _jlist_table(html_text):
    """ページHTMLから銘柄表を取り出す。コードらしい値が最も多い表を採用する。"""
    try:
        tables = pd.read_html(io.StringIO(html_text))
    except Exception:
        return None
    best, best_score = None, 0
    for t in tables:
        try:
            vals = [str(x).strip() for x in t.astype(str).values.ravel()]
        except Exception:
            continue
        score = sum(1 for v in vals if _JLIST_CODE_CELL.match(v))
        if score > best_score:
            best, best_score = t, score
    return best if best_score > 0 else None


def _jlist_to_stocks(df, codes_seen):
    """解析表から銘柄マスター用レコードを作る。コード列・銘柄名・市場・業種を推定。
    コードは4桁へ正規化（13010→1301 / 130A0→130A）し、既存マスター(4桁)と揃える。
    JJKは常に「4桁コード＋チェック桁1＝5桁」なので5文字は末尾1桁を落とす。
    表に載らなかったコード（gotoBaseJh由来）もコードだけで追加する（データを捨てない）。"""
    def _canon_code(raw):
        raw = str(raw).strip()
        return raw[:4] if re.fullmatch(r"[0-9A-Za-z]{5}", raw) else raw
    recs, mapped = [], set()
    if df is not None and not df.empty:
        cols = list(df.columns)

        def pick(*keys):
            for k in keys:
                for c in cols:
                    if k in str(c):
                        return c
            return None

        code_col = None
        for c in cols:
            s = df[c].astype(str).str.strip()
            if len(s) and s.str.match(_JLIST_CODE_CELL).mean() > 0.6:
                code_col = c
                break
        name_col = pick("銘柄名", "名称", "銘柄")
        market_col = pick("市場", "区分")
        sec_col = pick("業種")
        if code_col is not None:
            for _, r in df.iterrows():
                raw = str(r[code_col]).strip()
                if not _JLIST_CODE_CELL.match(raw):
                    continue
                code = _canon_code(raw) or raw
                recs.append({
                    "code": code,
                    "name": (str(r[name_col]).strip() if name_col is not None else None) or None,
                    "market": (str(r[market_col]).strip() if market_col is not None else None) or None,
                    "sector33": (str(r[sec_col]).strip() if sec_col is not None else None) or None,
                })
                mapped.add(code)
    for raw in sorted(codes_seen):
        code = _canon_code(raw) or raw
        if code not in mapped:
            recs.append({"code": code})
            mapped.add(code)
    return recs


def fetch_jpx_listed(job):
    """JPX/TSE 公式検索から全上場銘柄一覧を取得し、銘柄マスターを更新する。

    実機の手順（保存HTMLで確認）:
      1. GET  JJK010010Action.do?Show=Show … 簡易検索フォーム＋匿名セッション
      2. POST JJK010010Action.do           … 条件なし＋ListShow＝全件検索
         → 検索結果一覧(JJK010030Form)が返る。総件数は souKnsu。
      3. POST JJK010030Action.do           … 2ページ目以降。
         一覧のhiddenを引き継ぎ lstDspPg を書き換えて Transition で送る。

    理念: 公式のみ・標準UA・1.5秒以上の間隔・429/403停止・生HTML全保存・認証なし。
    opts: jlist_per_page(既定100 / 10・50・100・200のみ) / jlist_max_pages(既定200)
          / sleep_min。
    """
    opts = getattr(job, "opts", {}) or {}
    sleep = max(float(opts.get("sleep_min", 2.0) or 2.0), _HOST_MIN_INTERVAL)
    want = max(1, int(opts.get("jlist_per_page", 100) or 100))
    # 表示社数は実機の select にある値しか効かない。近いものに丸める。
    per_page = min(_JLIST_PER_PAGE_CHOICES, key=lambda v: (abs(v - want), -v))
    max_pages = max(1, int(opts.get("jlist_max_pages", 200) or 200))

    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))  # 匿名セッションのみ

    try:
        first_raw = _jlist_open(opener, f"{JLIST_URL}?Show=Show")   # 初期GET（hidden＋匿名セッション）
    except Exception as e:
        job.log("error", f"銘柄一覧：初期ページ取得に失敗（{e}）")
        return {"エラー": pd.DataFrame([{"エラー": f"取得失敗: {e}"}])}

    first_html = first_raw.decode("utf-8", errors="ignore")
    # strict=True：ブラウザが送らない項目を落とす。未チェックの
    # 「上場廃止会社はこちら(jjHisiKbnChkbx)」や市場区分を送ると現役銘柄が出ない。
    payload = _jlist_form_fields(first_html, strict=True)
    # Show は「検索条件入力画面を表示」。これを送ると検索は実行されず、
    # 結果ではなく検索フォームが返る。
    # 実機の検索ボタンは submitPage(form, form.ListShow) で ListShow を送る。
    payload["ListShow"] = "ListShow"
    payload["dspSsuPd"] = str(per_page)               # 表示社数（検索フォーム上の名前）
    # 条件なしで送ると「検索条件の入力が最低でも1つ必要です。」で突き返される
    # （実機2026/12/08の生HTMLで確認）。市場区分を全部チェックした状態にすれば
    # 条件1つ以上を満たしつつ全銘柄になる。上場廃止は外したまま＝現役のみ。
    markets = _jlist_market_values(first_html)
    if markets:
        payload[_JLIST_MARKET_FIELD] = markets
        job.log("info", f"銘柄一覧：市場区分 {len(markets)} 区分をすべて指定します"
                        f"（{'・'.join(markets[:4])}…）")
    else:
        job.log("warn", "銘柄一覧：市場区分の選択肢が読めませんでした。"
                        "条件なしでは東証が検索を受け付けません")

    job.total = max_pages
    job.done = 0
    job.log("info", f"銘柄一覧：公式検索から取得（1ページ{per_page}件・"
                    f"{sleep:.1f}秒間隔・公式/標準UA/認証なし）")

    frames, codes_seen = [], set()
    total = 0
    total_pages = max_pages
    page_html = ""
    for page in range(1, max_pages + 1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break

        if page == 1:
            url, body = JLIST_URL, dict(payload)
        else:
            # 2ページ目以降は一覧ページのフォームを引き継いでページ送りする
            body = _jlist_form_fields(page_html, strict=True)
            body["Transition"] = "Transition"
            body["lstDspPg"] = str(page)
            body.setdefault("dspGs", str(per_page))
            url = JLIST_RESULT_URL

        # doseq=True：市場区分は同じ名前で12個送る（チェックボックス複数選択）
        data = urllib.parse.urlencode(body, doseq=True).encode("utf-8")
        try:
            raw = _jlist_open(opener, url, data=data)              # 1.5秒ゲートは内部で厳守
        except RuntimeError as e:                                  # 429/403等＝停止
            job.log("error", f"銘柄一覧：{page}ページ目で停止（{e}）")
            _manifest.failed("JPX上場銘柄一覧", reason=f"{page}ページ目で停止（{e}）", url=url, source="jlist")
            break
        except Exception as e:
            job.log("warn", f"銘柄一覧：{page}ページ目を飛ばします（{e}）")
            _manifest.failed("JPX上場銘柄一覧", reason=f"{page}ページ目が取れませんでした（{e}）", url=url, source="jlist")
            continue
        _save_raw("銘柄一覧", f"p{page:03d}", ".html", raw, 0, job=job)     # 理念：生HTMLを必ず残す
        page_html = raw.decode("utf-8", errors="ignore")
        page_codes = _JLIST_CODE_RE.findall(page_html)             # 権威あるコード

        if page == 1:
            # 総件数は検索結果一覧が持っている（検索フォームには無い）
            m = re.search(r'name="souKnsu"\s+value="([0-9,]+)"', page_html)
            total = int(re.sub(r"[^0-9]", "", m.group(1))) if m else 0
            total_pages = ((total + per_page - 1) // per_page) if total else max_pages
            total_pages = max(1, min(total_pages, max_pages))
            job.total = total_pages
            job.log("info", f"銘柄一覧：総{total or '?'}件 / 全{total_pages}ページ")
            if not page_codes and "JJK010030Form" not in page_html:
                # 東証は理由を画面に書いて返す。それをそのままログに出す。
                # 推測しないで済むようにするため（生HTMLを開かなくても分かる）
                msg = _jlist_error_message(page_html)
                job.log("error", "銘柄一覧：検索結果一覧が返ってきませんでした"
                                 "（検索条件入力画面のまま）"
                                 + (f"／東証の表示：{msg}" if msg else "。生HTML p001 を確認"))
                break

        tbl = _jlist_table(page_html)
        if tbl is not None and not tbl.empty:
            frames.append(tbl.astype(str))
        codes_seen.update(page_codes)
        job.done = page
        job.rows = len(codes_seen)
        job.current = f"{page}/{total_pages}ページ（累計 {len(codes_seen):,}銘柄）"
        if page % 10 == 0 or page == total_pages:
            job.log("info", f"  {page}/{total_pages}ページ（累計 {len(codes_seen):,}銘柄）")
        if not page_codes and (tbl is None or tbl.empty):          # データが尽きた
            break
        if page >= total_pages:
            break
        if not job.stop_flag.is_set():
            time.sleep(sleep)                                      # 理念1：必ず待つ

    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(
        {"証券コード": sorted(codes_seen)})

    try:
        n = store.upsert_stocks(_jlist_to_stocks(df if frames else None, codes_seen))
        job.log("info", f"銘柄一覧：銘柄マスターへ {n:,} 件を反映（既存属性はCOALESCEで保持）")
    except Exception as e:
        job.log("warn", f"銘柄マスター更新で警告（{e}）")

    if total and codes_seen and len(codes_seen) < total and not job.stop_flag.is_set():
        why = f"総{total:,}件のうち {len(codes_seen):,}銘柄だけ取れました"
        job.log("warn", f"銘柄一覧：{why}")
        _manifest.failed("JPX上場銘柄一覧", reason=why, url=JLIST_URL, source="jlist")
    if not codes_seen and not frames:
        return {"銘柄一覧": pd.DataFrame([{"結果": "取得なし（HTML構造の変化の可能性。生HTMLを確認）"}])}
    job.log("success", f"銘柄一覧：{len(codes_seen):,}銘柄 / 生HTML {job.done}ページを保存しました")
    return {safe_sheet_name("JPX上場銘柄一覧"): df}


def fetch_dow(job):
    """ダウ平均ほか S&P Global 指数（core/dow.py）。遅延importで循環を避ける。"""
    from . import dow
    return dow.fetch_dow(job)


def fetch_fibo(job):
    """フィボナッチ・リトレースメント抽出（core/fibo.py）。遅延importで循環を避ける。"""
    from . import fibo
    return fibo.fetch_fibo(job)


def fetch_alphav(job):
    """Alpha Vantage API（core/alphav.py）。遅延importで循環を避ける。"""
    from . import alphav
    return alphav.fetch_alphav(job)


def fetch_massive(job):
    """Massive API（core/massive.py）。遅延importで循環を避ける。"""
    from . import massive
    return massive.fetch_massive(job)


def fetch_edinet(job):
    """EDINET の書類一覧（core/edinet.py）。遅延importで循環を避ける。"""
    from . import edinet
    return edinet.fetch_edinet(job)


def fetch_estat(job):
    """e-Stat の統計（core/estat.py）。遅延importで循環を避ける。"""
    from . import estat
    return estat.fetch_estat(job)


def fetch_hyperliquid(job):
    """Hyperliquid の値（core/hyperliquid.py）。遅延importで循環を避ける。"""
    from . import hyperliquid
    return hyperliquid.fetch_hyperliquid(job)


def fetch_tvfx(job):
    """TradingView の為替（core/tvfx.py）。遅延importで循環を避ける。"""
    from . import tvfx
    return tvfx.fetch_tvfx(job)


def fetch_tvall(job):
    """TradingView 全ジャンル（core/tvall.py）。遅延importで循環を避ける。"""
    from . import tvall
    return tvall.fetch_tvall(job)


def fetch_tvscan(job):
    """TradingView スクリーナー（core/tvscan.py）。遅延importで循環を避ける。"""
    from . import tvscan
    return tvscan.fetch_tvscan(job)


# ── 株探 PTSナイトタイムセッション 騰落率ランキング（第三者サイト・遅延版の公開ページ）──
# 理念1：fetch_public_url（ホスト別1.5秒ゲート・429/403停止・受信上限）で直列取得。
# 理念2：公式配布は無いので公開HTMLのみ。ログイン/リアルタイムには一切触れない（遅延の公開ランキングだけ）。
# 既存の株価DB等には書かず、出力ファイルのみ。
# 確認済みの /warning/ ランキング12種（添付サイトマップのアンカーで実在を確認したスラッグのみ）。
# ストップ高安・信用残・年初来高安等はスラッグ未確認のため推測追加しない（理念2：公式/確認済みのみ）。
# PTS表は「前日比」が絶対値＋%の2セルに分かれ、かつヘッダーが2段で colspan を持つため
# <th>の線形並びと<td>が1個ずれる。実データで確認済みのPTS 8表は固定スキーマで位置対応付けする。
# （スキーマ None の非PTS/52週表は _kabutan_parse_page が動的ヘッダーで自動処理する。）
_PTS_PRICE = ["証券コード", "銘柄名", "市場", "通常取引終値", "PTS株価",
              "前日比", "前日比(%)", "出来高", "PER", "PBR", "利回り"]
_PTS_VALUE = ["証券コード", "銘柄名", "市場", "通常取引終値", "PTS株価",
              "前日比", "前日比(%)", "売買代金", "PER", "PBR", "利回り"]
# 各ランキング: (URL, 固定スキーマ or None)
KABUTAN_RANKINGS = {
    "売買代金ランキング":  ("https://kabutan.jp/warning/trading_value_ranking", None),
    "出来高ランキング":    ("https://kabutan.jp/warning/volume_ranking", None),
    "52週高値更新":        ("https://kabutan.jp/warning/record_w52_high_price", None),
    "52週安値更新":        ("https://kabutan.jp/warning/record_w52_low_price", None),
    "PTS昼_値上がり率":    ("https://kabutan.jp/warning/pts_day_price_increase", _PTS_PRICE),
    "PTS昼_値下がり率":    ("https://kabutan.jp/warning/pts_day_price_decrease", _PTS_PRICE),
    "PTS昼_売買代金":      ("https://kabutan.jp/warning/pts_day_trading_value_ranking", _PTS_VALUE),
    "PTS昼_出来高":        ("https://kabutan.jp/warning/pts_day_volume_ranking", _PTS_PRICE),
    "PTS夜_値上がり率":    ("https://kabutan.jp/warning/pts_night_price_increase", _PTS_PRICE),
    "PTS夜_値下がり率":    ("https://kabutan.jp/warning/pts_night_price_decrease", _PTS_PRICE),
    "PTS夜_売買代金":      ("https://kabutan.jp/warning/pts_night_trading_value_ranking", _PTS_VALUE),
    "PTS夜_出来高":        ("https://kabutan.jp/warning/pts_night_volume_ranking", _PTS_PRICE),
}
_KABUTAN_CODE = re.compile(r"^[0-9]{4}$|^[0-9]{3}[A-Z]$")
_KABUTAN_NUM = re.compile(r"^[-+]?[0-9]+(\.[0-9]+)?$")
KABUTAN_MAX_PAGES = 30


def _kabutan_headers(table):
    """表のヘッダー行ラベルを拾う（th最多の行を採用。チャート等の装飾ラベルは除外）。

    colspan は数だけ並べる（「前日比」colspan=2 → 前日比・前日比(%)）。
    数えずに1つにすると、その先の列が1つずつずれる。
    """
    best = []
    for tr in table.find_all("tr"):
        labels = []
        for th in tr.find_all("th"):
            h = th.get_text(strip=True)
            if not h or "チャート" in h:
                continue
            try:
                span = max(1, min(int(th.get("colspan") or 1), 4))
            except ValueError:
                span = 1
            labels.append(h)
            for k in range(2, span + 1):
                labels.append(f"{h}(%)" if (k == 2 and "比" in h) else f"{h}_{k}")
        if len(labels) > len(best):
            best = labels
    return best


def _kabutan_cell(v):
    """数値セルは数値化、日付・市場名等の文字列はそのまま残す（情報を落とさない）。"""
    c = v.replace(",", "").replace("%", "").replace("+", "")
    if _KABUTAN_NUM.match(c):
        return _f(v)
    return v


# 株探の市場の表記（東Ｐ・東Ｓ・東Ｇ・東Ｅ・名Ｍ・福Ｑ・札証 など）。
# これが「銘柄名」の位置に来ていたら列がずれている。
_KABUTAN_MARKET = re.compile(r"^[東名福札](?:[Ａ-Ｚ]|[A-Z]|証)$")


def _kabutan_row_cells(tr):
    """1行のセルを左から順に。**銘柄名は <th> に入っている**ので td だけでは落ちる。

    2026-12-12 の実物：コードは td、銘柄名は th（行見出し）、市場から先は td。
    td だけ拾うと銘柄名が抜けて、市場が「銘柄名」の列に入り、残りが1つずつずれた。
    """
    cells = [c.get_text(strip=True) for c in tr.find_all(["td", "th"])]
    return [c for c in cells if c != ""]           # チャートアイコン等の空セルを捨てる


def _kabutan_parse_page(html, schema=None, stats=None):
    """ランキング表の1ページ分を行dictの配列にする。
    schema（列名リスト）が与えられ、行の非空セル数と一致すればその固定スキーマで位置対応付け
    （PTS表の前日比2セル・2段ヘッダーのズレを正確に処理）。合わなければ<th>からの動的対応付け。
    先頭2列は常に証券コード・銘柄名として固定する。

    それでも銘柄名の位置に市場（東Ｐ等）が来た行は、銘柄名を空にして列を揃える
    （ずれたまま並べない）。数は stats["銘柄名なし"] に足す。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    target = None
    for t in soup.find_all("table"):
        heads = [th.get_text(strip=True) for th in t.find_all("th")]
        if any("コード" in h for h in heads):
            target = t
            break
    if target is None:
        return []
    headers = _kabutan_headers(target)
    first = next((i for i, h in enumerate(headers) if "コード" in h), 0)
    hrest = [h for h in headers[first:] if h not in ("コード", "銘柄名")]   # 順位などコードより前は落とす
    rows = []
    for tr in target.find_all("tr"):
        cells = _kabutan_row_cells(tr)
        lead = next((i for i, c in enumerate(cells[:3]) if _KABUTAN_CODE.match(c)), None)
        if lead is None:
            continue
        cells = cells[lead:]                           # 順位などがコードの前にあれば落とす
        if len(cells) < 2:
            continue
        if _KABUTAN_MARKET.match(cells[1]):            # 銘柄名が無い → 空を入れて揃える
            cells.insert(1, "")
            if stats is not None:
                stats["銘柄名なし"] = stats.get("銘柄名なし", 0) + 1
        if schema and len(cells) == len(schema):       # 確認済みレイアウト：固定スキーマで正確に
            rec = {}
            for label, v in zip(schema, cells):
                rec[label] = v if label in ("証券コード", "銘柄名", "市場") else _kabutan_cell(v)
            rows.append(rec)
            continue
        rest = list(hrest)
        if len(cells) > 2 and _KABUTAN_MARKET.match(cells[2]) and "市場" not in rest:
            rest.insert(0, "市場")                     # 市場の見出しが無い表でも市場の列にする
        rec = {"証券コード": cells[0], "銘柄名": cells[1]}
        for i, v in enumerate(cells[2:]):              # 動的フォールバック
            label = rest[i] if i < len(rest) else ("列%02d" % (i + 3))
            key, n = label, 2
            while key in rec:                          # 同名ヘッダーの衝突回避
                key = "%s_%d" % (label, n)
                n += 1
            rec[key] = v if label == "市場" else _kabutan_cell(v)
        rows.append(rec)
    return rows


_STATUS_RE = re.compile(r"\b([45]\d\d)\b")


# 相手が「取りに来ないで」と返した番号。待っても、ヘッダーを変えても、取りに行かない（SECURITY）
_REFUSED = ("403", "405", "429")


def _refused(why):
    """取れなかった理由が、相手に断られたもの（403・405・429）か。"""
    return any(c in _REFUSED for c in _STATUS_RE.findall(why or ""))


def _kabutan_not_tried(payload, sheets, why, job):
    """株探に断られたあとの残りの表。取りに行かず、その理由を表と取得記録に残す。"""
    if sheets:
        job.log("warn", f"株探に断られたので、残り {len(sheets)} 件は取りに行きません（{why}）")
    for sheet in sheets:
        text = f"先に断られたので、取りに行っていません：{why}"
        payload[sheet] = pd.DataFrame([{"Message": f"取得できませんでした（{text}）"}])
        _manifest.skipped(sheet, reason=text, source="kabutan")


def fetch_page_recorded(url, job=None, sheet="", timeout=30, retry_wait=6.0):
    """公開ページ（いまは株探だけが使う）を取る。取れなければ理由と状態コードを記録して None を返す。
    断られた（`_refused`）ときに残りのページへ行かないのは、呼ぶ側の役目。

    **サーバーが断っているものを押し通さない。** 405/403 が返るのは先方の判断なので、
    ヘッダを取り替えて通そうとはしない（それは迂回で、理念1に反する）。
    やるのは「混んでいただけかもしれない」（500番台・つながらない）ぶんの素直な待ち直し1回だけで、
    送るものは普段と同じ。429 は断りなので待ち直さない。それでも駄目なら状態コードを添えて記録する。

    株探の405はこの開発環境の出口IPに対するもので、プロキシ経由だと200だった。
    つまりヘッダではなく接続元の問題なので、ヘッダを変えても直らない。

    返り値 (bytes または None, 失敗の理由)。
    """
    try:
        return fetch_public_url(url, timeout=timeout), ""
    except Exception as e:
        first = str(e)
    m = _STATUS_RE.search(first)
    status = int(m.group(1)) if m else None
    if status in (500, 502, 503, 504) or status is None:
        # 混雑・一時的な不調らしいときだけ、間隔を空けて1回だけ待ち直す
        if job:
            job.log("info", f"{sheet or url}: {first}。{retry_wait:.0f}秒待ってもう一度だけ試します")
        time.sleep(retry_wait)
        try:
            return fetch_public_url(url, timeout=timeout), ""
        except Exception as e2:
            first = f"{first}（待ち直しても {e2}）"
            m2 = _STATUS_RE.search(str(e2))
            status = int(m2.group(1)) if m2 else status
    if job:
        job.log("warn", f"{sheet or url}: {first}")
    _manifest.failed(sheet or url, reason=first, url=url, source="web", status=status)
    return None, first


def _kabutan_warn_layout(job, sheet, stats, n):
    """銘柄名が見つからなかった行があればログに出す（黙って空にしない）。"""
    k = (stats or {}).get("銘柄名なし", 0)
    if k and job:
        job.log("warn", f"{sheet}: {k}/{n} 行で銘柄名が見つかりませんでした"
                        "（株探の表の形が変わった可能性。列は揃えて、銘柄名は空にしています）")


def fetch_kabutan_night(job):
    """株探の /warning/ ランキング12種（全銘柄・遅延版の公開ページ）を取得する。
    モードキーは互換のため kabutan_night のまま（PTS夜間に加えPTS昼・売買代金・出来高・52週高安も収集）。"""
    payload = {}
    total = 0
    want = set((getattr(job, "opts", {}) or {}).get("kabutan_items") or KABUTAN_RANKINGS)
    todo = [k for k in KABUTAN_RANKINGS if k in want]   # 一括（一覧）は要る表だけ取る
    for i, sheet in enumerate(todo):
        base, schema = KABUTAN_RANKINGS[sheet]
        all_rows, seen, stats = [], set(), {}
        last_why = ""
        for page in range(1, KABUTAN_MAX_PAGES + 1):
            url = base + ("?page=%d" % page if page > 1 else "")
            raw, why = fetch_page_recorded(url, job, f"{sheet} {page}ページ目")
            if raw is None:
                last_why = why                 # 失敗の理由は表にも書く。
                break                          # 「データなし」とだけ出すと嘘になる
            html = raw.decode("utf-8", errors="ignore")
            rows = _kabutan_parse_page(html, schema, stats)
            if not rows:
                break
            new = [r for r in rows if r["証券コード"] not in seen]
            if not new:                                # 同じ内容が返る＝最終ページ
                break
            for r in new:
                seen.add(r["証券コード"])
            all_rows.extend(new)
        if all_rows:
            df = pd.DataFrame(all_rows)
            payload[sheet] = df
            total += len(df)
            raw = df.to_csv(index=False).encode("utf-8-sig")
            _save_raw("kabutan", sheet, ".csv", raw, len(df), job=job)
            job.log("info", "%s: %d 銘柄" % (sheet, len(df)))
            _kabutan_warn_layout(job, sheet, stats, len(df))
        elif last_why:
            payload[sheet] = pd.DataFrame(
                [{"Message": f"取得できませんでした（{last_why}）"}])
        else:
            payload[sheet] = pd.DataFrame(
                [{"Message": "データなし（取引時間外か休場の可能性）"}])
            _manifest.none_today(sheet, reason="1行も取れなかった（中身が無い）",
                                 source="kabutan", url=base)
        if _refused(last_why):                         # 断られたら、残りのランキングも叩かない
            _kabutan_not_tried(payload, todo[i + 1:], last_why, job)
            break
    job.rows = total
    if total:
        job.log("success", "株探ランキング（%d種）を %d 行取得（遅延の公開値のみ）" % (len(payload), total))
    else:
        job.log("warn", "株探ランキングにデータがありませんでした")
    return payload


# ── 株探 株価注意報（/warning/?mode=X）──────────────────────────────
# 株探の「株価注意報」は /warning/?mode=X の形で40種ほどある（決算発表予定・信用残の増減
# ランキング・日経平均の寄与度など）。利用者のPCで巡回したクロール結果(2026-12-11)で、
# 38種の mode が 200 で開くことを確かめた。題まで分かったのは下の6種だけなので、
# **名前は推測しない**：実行のたびに /warning/ のトップを読み、リンクの文字から名前を取る。
# 表は株探ランキングと同じ読み方（コード列のある最初の表・見出しから列名）。
# こちら（開発環境）からは株探が405で読めないため、実物の表で確かめられていない。
# 既定オフ（株探ランキングと同じ「株探を有効化」で使えるようになる）。
KABUTAN_WARN_TOP = "https://kabutan.jp/warning/"
KABUTAN_WARN_KNOWN = {
    "5_1": "決算発表予定",
    "7_1": "信用売り残の増加ランキング",
    "7_2": "信用買い残の増加ランキング",
    "7_3": "信用売り残の減少ランキング",
    "7_4": "信用買い残の減少ランキング",
    "8_1": "日経平均の寄与度ランキング",
}
KABUTAN_WARN_LIST_SHEET = "株価注意報_一覧"
_KW_MODE = re.compile(r"[?&]mode=(\d+_\d+)\b")
_KW_TITLE = re.compile(r"株価注意報\s*[-－]\s*(.+?)\s*(?:\||$)")


def kabutan_warn_menu(html):
    """/warning/ トップのリンクから {mode: 名前}。"""
    from bs4 import BeautifulSoup
    out = {}
    for a in BeautifulSoup(html or "", "html.parser").find_all("a", href=True):
        m = _KW_MODE.search(a["href"])
        name = a.get_text(" ", strip=True)
        if m and name and m.group(1) not in out:
            out[m.group(1)] = name
    return out


def kabutan_warn_title(html):
    """ページの題「株探 | 株価注意報 - 信用売り残の増加ランキング」から名前を取る。"""
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.S | re.I)
    if not m:
        return ""
    t = re.sub(r"\s+", " ", m.group(1)).strip()
    m2 = _KW_TITLE.search(t)
    return m2.group(1).strip() if m2 else ""


def kabutan_warn_sheet(mode, title=""):
    """シート名。日付入りの題（12月14日の決算発表予定銘柄）は日付を抜いて毎日同じ名前にする。"""
    name = KABUTAN_WARN_KNOWN.get(mode) or re.sub(r"\d{1,2}月\d{1,2}日の?", "", title or "").strip()
    name = re.sub(r"[\\/*?:\[\]]", "", name)
    return ("注意報_" + (name or f"mode{mode}"))[:31]


def fetch_kabutan_warn(job):
    """株探の株価注意報（/warning/?mode=X）を取る。どの mode を取るかは設定
    kabutan_warn_modes（空ならトップにあるもの全部）。各 mode のページ数は kabutan_warn_pages（既定1）。"""
    opts = getattr(job, "opts", {}) or {}
    want = [str(m).strip() for m in (opts.get("kabutan_warn_modes") or []) if str(m).strip()]
    pages = max(1, min(int(opts.get("kabutan_warn_pages", 1) or 1), KABUTAN_MAX_PAGES))
    payload, total = {}, 0
    raw, why = fetch_page_recorded(KABUTAN_WARN_TOP, job, KABUTAN_WARN_LIST_SHEET)
    if raw is None and _refused(why):
        payload[KABUTAN_WARN_LIST_SHEET] = pd.DataFrame([{"Message": f"取得できませんでした（{why}）"}])
        return payload                                # 断られたら mode のページも叩かない
    menu = kabutan_warn_menu(raw.decode("utf-8", "ignore")) if raw else {}
    modes = want or list(menu) or list(KABUTAN_WARN_KNOWN)
    payload[KABUTAN_WARN_LIST_SHEET] = pd.DataFrame(
        [{"mode": m, "名前": menu.get(m) or KABUTAN_WARN_KNOWN.get(m, ""),
          "URL": f"{KABUTAN_WARN_TOP}?mode={m}"} for m in modes])
    job.log("info", f"株価注意報: {len(modes)} 種を取ります（1種あたり {pages} ページまで）")
    for i, mode in enumerate(modes):
        if job.stop_flag.is_set():
            break
        base = f"{KABUTAN_WARN_TOP}?mode={mode}"
        rows, seen, title, last_why, stats = [], set(), menu.get(mode, ""), "", {}
        for page in range(1, pages + 1):
            url = base + (f"&page={page}" if page > 1 else "")
            raw, why = fetch_page_recorded(url, job, kabutan_warn_sheet(mode, title))
            if raw is None:
                last_why = why
                break
            html = raw.decode("utf-8", "ignore")
            if page == 1:
                title = kabutan_warn_title(html) or title
            got = [r for r in _kabutan_parse_page(html, None, stats) if r["証券コード"] not in seen]
            if not got:
                break
            seen.update(r["証券コード"] for r in got)
            rows += got
        sheet = kabutan_warn_sheet(mode, title)
        if rows:
            df = pd.DataFrame(rows)
            df.insert(2, "注意報", title or KABUTAN_WARN_KNOWN.get(mode, ""))
            df.insert(3, "mode", mode)
            payload[sheet] = df
            total += len(df)
            _save_raw("kabutan", sheet, ".csv", df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
            job.log("info", f"{sheet}: {len(df)} 銘柄")
            _kabutan_warn_layout(job, sheet, stats, len(df))
        elif last_why:
            payload[sheet] = pd.DataFrame([{"Message": f"取得できませんでした（{last_why}）"}])
        else:
            payload[sheet] = pd.DataFrame([{"Message": "該当なし（表に銘柄がありません）"}])
            _manifest.none_today(sheet, reason="表に銘柄が無い", source="kabutan", url=base)
        if _refused(last_why):                         # 2ページ目から断られたときも、ここで止める
            _kabutan_not_tried(payload, [kabutan_warn_sheet(m, menu.get(m, "")) for m in modes[i + 1:]],
                               last_why, job)
            break
    job.rows = total
    return payload


# ── 株探 情報系（適時開示・決算速報・日本の大株主）──────────────
# 理念は株探ランキングと同じ：公開HTMLのみ・遅延/公開値のみ・ホスト別1.5秒・既存DB非書込・既定オフ。
KABUTAN_DISCLOSURES_URL = "https://kabutan.jp/disclosures/"
KABUTAN_NEWS_URL = "https://kabutan.jp/news/"
KABUTAN_HOLDER_URL = "https://kabutan.jp/holder/"
_DATE_RE = re.compile(r"\d{1,2}/\d{1,2}\s+\d{1,2}:\d{2}")


def _kabutan_find_table(soup, head_keyword):
    """ヘッダーに head_keyword を含むテーブルを返す。"""
    for t in soup.find_all("table"):
        heads = [th.get_text(strip=True) for th in t.find_all("th")]
        if any(head_keyword in h for h in heads):
            return t
    return None


def _kabutan_parse_disclosures(html):
    """適時開示一覧：コード/会社名/市場/情報種別/タイトル/開示日時(+PDF)。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    target = _kabutan_find_table(soup, "開示日時") or _kabutan_find_table(soup, "情報種別")
    if target is None:
        return []
    rows = []
    for tr in target.find_all("tr"):
        # 適時開示は固定6列（コード/会社名/市場/情報種別/タイトル/開示日時）でチャート列なし。
        # 会社名・市場が空の行があるため、空セルは捨てず raw の位置で対応付ける。
        cells = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(cells) < 6 or not _KABUTAN_CODE.match(cells[0]):
            continue
        pdf = ""
        for a in tr.find_all("a", href=True):
            if "/disclosures/pdf/" in a["href"]:
                pdf = a["href"]
                break
        rows.append({"証券コード": cells[0], "会社名": cells[1], "市場": cells[2],
                     "情報種別": cells[3], "タイトル": cells[4], "開示日時": cells[5],
                     "PDF": pdf})
    return rows


def _kabutan_parse_news(html):
    """決算速報/ニュース一覧：日時/種別/見出し(+記事リンク)。証券コードは無い。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for t in soup.find_all("table"):
        body_rows = t.find_all("tr")
        hit = False
        for tr in body_rows:
            cells = [td.get_text(strip=True) for td in tr.find_all("td")]
            cells = [c for c in cells if c != ""]
            if len(cells) < 2 or not _DATE_RE.search(cells[0]):
                continue
            link = ""
            for a in tr.find_all("a", href=True):
                if "/news/" in a["href"]:
                    link = a["href"]
                    break
            rows.append({"日時": cells[0], "種別": cells[1] if len(cells) >= 3 else "",
                         "見出し": cells[-1], "リンク": link})
            hit = True
        if hit:
            break
    return rows


def _kabutan_parse_holder(html):
    """日本の大株主：見出し(カテゴリ)配下の投資家名ディレクトリを拾う。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    rows, cat = [], ""
    for el in soup.find_all(["h2", "h3", "h4", "a"]):
        if el.name in ("h2", "h3", "h4"):
            cat = el.get_text(strip=True)
        elif el.name == "a" and el.get("href", "").rstrip("/").endswith("/holder/lists"):
            name = el.get_text(strip=True)
            if name:
                rows.append({"カテゴリ": cat, "投資家・大株主名": name})
    return rows


def fetch_kabutan_info(job):
    """株探の情報系3種（適時開示・決算速報・日本の大株主ディレクトリ）を取得する。"""
    payload = {}
    total = 0
    jobs = [("適時開示", KABUTAN_DISCLOSURES_URL, _kabutan_parse_disclosures),
            ("決算速報", KABUTAN_NEWS_URL, _kabutan_parse_news),
            ("大株主ディレクトリ", KABUTAN_HOLDER_URL, _kabutan_parse_holder)]
    for i, (sheet, url, parser) in enumerate(jobs):
        raw, why = fetch_page_recorded(url, job, sheet)
        if raw is None and _refused(why):              # 断られたら、残りのページも叩かない
            payload[sheet] = pd.DataFrame([{"Message": f"取得できませんでした（{why}）"}])
            _kabutan_not_tried(payload, [j[0] for j in jobs[i + 1:]], why, job)
            break
        rows = []
        if raw is not None:
            try:
                rows = parser(raw.decode("utf-8", errors="ignore"))
            except Exception as e:
                why = _short_err(e)
                job.log("warn", "%s の読み取りで停止: %s" % (sheet, why))
                _manifest.failed(sheet, reason=why, url=url, source="kabutan")
        if rows:
            df = pd.DataFrame(rows)
            payload[sheet] = df
            total += len(df)
            _save_raw("kabutan", sheet, ".csv", df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
            job.log("info", "%s: %d 件" % (sheet, len(df)))
        elif why:
            payload[sheet] = pd.DataFrame(
                [{"Message": f"取得できませんでした（{why}）"}])
        else:
            payload[sheet] = pd.DataFrame(
                [{"Message": "データなし（時間外か構成変更の可能性）"}])
            _manifest.none_today(sheet, reason="中身が無い", url=url, source="kabutan")
            if raw:
                _save_unparsed_page("kabutan", sheet, raw, job)
    job.rows = total
    if total:
        job.log("success", "株探 情報系（適時開示/決算速報/大株主）を %d 件取得（公開値のみ）" % total)
    else:
        job.log("warn", "株探 情報系にデータがありませんでした")
    return payload


# ── JPX 株価検索（quote.jpx.co.jp・公式の全銘柄一覧表）────────────
# 公式サイトの公開一覧ページ。現在値/前日比/売買高/ROE/PER/PBR を全銘柄で取得できる。
# fetch_public_url（ホスト別1.5秒・429/403停止・受信上限）で取得、既存DBには書かず出力のみ。
JPXQUOTE_URL = "https://quote.jpx.co.jp/jpxhp/main/index.aspx"
_JPX_PAGE_MARK = re.compile(r"^[◇□☆★◆]+")


def _jpxq_num(v):
    """数値化（カンマ・%・符号前の◇□等の気配マーク・括弧を除去）。'-'等はそのまま。"""
    s = _JPX_PAGE_MARK.sub("", v).replace(",", "").replace("%", "").strip()
    if _KABUTAN_NUM.match(s):
        return _f(s)
    return s or v.strip()


def _jpxquote_parse(html):
    """JPX株価検索の一覧表を行dictにする。
    列: コード/銘柄名/所属部/業種/現在値/時刻/前日比/前日比(%)/売買高(千株)/ROE(%)/PER(倍)/PBR(倍)。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    target = None
    for t in soup.find_all("table"):
        heads = "".join(th.get_text(strip=True) for th in t.find_all("th"))
        if "コード" in heads and ("現在値" in heads or "前日比" in heads):
            target = t
            break
    if target is None:
        return []
    rows = []
    for tr in target.find_all("tr"):
        tds = [td.get_text("\n", strip=True) for td in tr.find_all("td")]
        if len(tds) < 9:
            continue
        cn = [x for x in tds[0].split("\n") if x != ""]
        if not cn or not _KABUTAN_CODE.match(cn[0]):
            continue
        price = [x for x in tds[3].split("\n") if x != ""]
        chg = [x for x in tds[4].split("\n") if x != ""]
        rows.append({
            "証券コード": cn[0],
            "銘柄名": cn[1] if len(cn) > 1 else "",
            "所属部": tds[1].replace("\n", " ").strip(),      # 整理/監理フラグが付く場合あり
            "業種": tds[2].strip(),
            "現在値": _jpxq_num(price[0]) if price else "",
            "時刻": price[1].strip("()") if len(price) > 1 else "",
            "前日比": _jpxq_num(chg[0]) if chg else "",
            "前日比(%)": _jpxq_num(chg[1].strip("()")) if len(chg) > 1 else "",
            "売買高(千株)": _jpxq_num(tds[5]),
            "ROE(%)": _jpxq_num(tds[6]),
            "PER(倍)": _jpxq_num(tds[7]),
            "PBR(倍)": _jpxq_num(tds[8]),
        })
    return rows


def fetch_jpxquote(job):
    """JPX株価情報（quote.jpx.co.jp の公式JSON）。実装は core/jpxquote.py。

    旧実装は index.aspx のHTMLから表を探していたが、あのページは見出しだけの
    空の器で、値は JavaScript が別のJSONから差し込んでいる。HTMLを解析しても
    「-」しか取れないため、JSONを直接取る方式に差し替えた。
    """
    from . import jpxquote
    return jpxquote.fetch_jpxquote(job)


# ── 株探チャートAPI（機能枠・未検証）────────────────────────────
# funit.api.kabutan.jp/jp/chart のパラメータ/レスポンス仕様が未確認のため、
# 「機能の枠」だけ用意する。既定オフ。job.opts['chart_codes']（カンマ区切り）の各コードで
# GET し、返ってきた本文(JSON想定)を生保存するのみ（整形はスキーマ確認後に対応）。
KABUTAN_CHART_API = "https://funit.api.kabutan.jp/jp/chart"


def fetch_kabutan_chart(job):
    """[実験的・未検証] 株探チャートAPIの機能枠。コードごとに生レスポンスを保存するだけ。
    パラメータ仕様が未確認のため、実URL/スキーマ確認後に整形を実装する。"""
    codes = [c.strip() for c in str(job.opts.get("chart_codes", "")).replace("、", ",").split(",") if c.strip()]
    if not codes:
        job.log("warn", "chart_codes が空です（例: 7203,6758）。未検証機能のため既定オフ")
        return {"株探チャートAPI": pd.DataFrame([{"Message": "chart_codes を指定してください（未検証機能）"}])}
    recs, total = [], 0
    for code in codes[:50]:
        url = "%s?code=%s" % (KABUTAN_CHART_API, code)       # パラメータ名は仮（要確認）
        try:
            raw = fetch_public_url(url)
            body = raw.decode("utf-8", errors="ignore")
            _save_raw("kabutan_chart", code, ".json", raw, 1, job=job)
            recs.append({"証券コード": code, "ステータス": "取得", "バイト数": len(raw),
                         "先頭": body[:120]})
            total += 1
        except Exception as e:
            recs.append({"証券コード": code, "ステータス": "失敗", "バイト数": 0, "先頭": str(e)[:120]})
    job.rows = total
    job.log("warn", "株探チャートAPI（未検証）: %d/%d 件の生レスポンスを保存。スキーマ確認後に整形予定"
            % (total, len(codes)))
    return {"株探チャートAPI": pd.DataFrame(recs)}


# ── 空売り機関 karauri.net（新規/増加/返済/解消）──────────────
# 公開HTML(PC版 <table id="sort">)のみ・遅延/公開値のみ・ホスト別待機・既存DB非書込・既定オフ。
# 金融庁の空売り残高報告を銘柄×機関で再集計した日次データ。SP版は<dl>で表が崩れるためPC版UAで取得する。
KARAURI_PAGES = [
    ("新規", "https://karauri.net/new/"),
    ("増加", "https://karauri.net/up/"),
    ("返済", "https://karauri.net/down/"),
    ("解消", "https://karauri.net/lost/"),
]


def _karauri_parse(html):
    """karauri.net のPC版一覧表(<table id="sort">)をヘッダ基準で行dict化する。
    列はページで異なる（例 増加/返済=コード/業種/銘柄名/残高割合/増減率/残高数量/増減量/機関、
    新規/解消=コード/業種/銘柄名/残高割合/残高数量/機関[/備考]）ため、thヘッダで動的に対応付ける。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    target = soup.find("table", id="sort")
    if target is None:
        for t in soup.find_all("table"):
            heads = "".join(th.get_text(strip=True) for th in t.find_all("th"))
            if "残高割合" in heads and ("空売り機関" in heads or "残高数量" in heads):
                target = t
                break
    if target is None:
        return []
    header = [th.get_text(strip=True) for th in target.find_all("th")]
    if not header:
        return []
    rows = []
    for tr in target.find_all("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue
        cells = [td.get_text(" ", strip=True) for td in tds]
        if not _KABUTAN_CODE.match(cells[0]):   # 証券コード(4桁 or 3桁+英字)で始まる行だけ
            continue
        rec = {}
        for i, key in enumerate(header):
            rec[key or ("col%d" % i)] = cells[i] if i < len(cells) else ""
        rows.append(rec)
    return rows


def fetch_karauri(job):
    """karauri.net 機関別空売り（新規/増加/返済/解消）を取得する。"""
    payload = {}
    total = 0
    for sheet, url in KARAURI_PAGES:
        try:
            html = fetch_public_url(url).decode("utf-8", errors="ignore")
            rows = _karauri_parse(html)
        except Exception as e:
            job.log("warn", "%s 取得で停止: %s" % (sheet, e))
            rows = []
        if rows:
            df = pd.DataFrame(rows)
            payload["空売り_" + sheet] = df
            total += len(df)
            _save_raw("karauri", sheet, ".csv", df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
            job.log("info", "%s: %d 件" % (sheet, len(df)))
        else:
            payload["空売り_" + sheet] = pd.DataFrame([{"Message": "データなし（時間外か構成変更の可能性）"}])
    job.rows = total
    if total:
        job.log("success", "karauri.net 機関別空売りを %d 件取得（公開値のみ）" % total)
    else:
        job.log("warn", "karauri.net にデータがありませんでした")
    return payload


# ── 外国人保有制限銘柄 期中公表 JASDEC（証券保管振替機構）──────────────
# 公開HTMLからCSVリンクを自己発見→CSV本体を取得・解析。固定URL決め打ちを避ける。
# 放送/航空/通信など法定で外国人保有上限がある銘柄の確定情報。公開値のみ・既定オフ。
JASDEC_FOL_PAGE = "https://www.jasdec.com/description/less/publication_fol/publication_fol.html"


def _jasdec_find_csv_url(html, base):
    """ページHTMLから外国人保有制限銘柄CSVのURLを探す（a[href]優先、無ければ本文中の.csv）。"""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    cands = []
    for a in soup.find_all("a", href=True):
        h = a["href"]
        if re.search(r"\.csv(\?|#|$)", h, re.I):
            cands.append(h)
    if not cands:
        cands = re.findall(r'["\']([^"\']+?\.csv(?:\?[^"\']*)?)["\']', html, re.I)
    for h in cands:
        try:
            return urllib.parse.urljoin(base, h)
        except Exception:
            continue
    return ""


def _jasdec_parse_csv(raw):
    """JASDEC CSV（通常Shift_JIS）をヘッダ基準で行dict化する。列名は原本に従う（動的）。"""
    import csv
    import io
    text = None
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="ignore")
    reader = list(csv.reader(io.StringIO(text)))
    reader = [r for r in reader if any(c.strip() for c in r)]   # 空行除去
    if len(reader) < 2:
        return []
    # ヘッダは「コード/銘柄/会社/ISIN/比率」を含む最初の行を採用（前段に注記行がある場合に対応）
    hi = 0
    for i, row in enumerate(reader[:5]):
        joined = "".join(row)
        if re.search(r"コード|銘柄|会社|ISIN|比率", joined):
            hi = i
            break
    header = [c.strip() for c in reader[hi]]
    rows = []
    for row in reader[hi + 1:]:
        if not any(c.strip() for c in row):
            continue
        rec = {}
        for i, key in enumerate(header):
            rec[key or ("col%d" % i)] = (row[i].strip() if i < len(row) else "")
        rows.append(rec)
    return rows


JASDEC_FOL_POST = "https://www.jasdec.com/site/folMeigaraCsvDownload/download.do"
JASDEC_FOL_DAYS = 90          # 取る期間（日）。ページの注意書きでは一度に最大3年


def _jasdec_form(html):
    """ページのフォームから、送る項目を読み取る。

    2026-12-11 時点の形：
      POST /site/folMeigaraCsvDownload/download.do
      _csrf（ページごとに変わる）/ corpList（空＝全て）/ startDay / endDay /
      isDownload=true
    静的な .csv リンクは1本も無い。以前の実装は .csv しか探していなかったので
    「CSVリンク未検出」で毎回失敗していた。
    """
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    for f in soup.find_all("form"):
        act = str(f.get("action") or "")
        if "folMeigaraCsvDownload" not in act:
            continue
        data = {}
        for inp in f.find_all("input"):
            nm = inp.get("name")
            if nm and inp.get("type") in ("hidden", "text", "date"):
                data[nm] = str(inp.get("value") or "")
        for sel in f.find_all("select"):
            if sel.get("name"):
                data[sel["name"]] = ""          # 空＝全て
        return urllib.parse.urljoin(JASDEC_FOL_PAGE, act), data
    return "", {}


def _jasdec_download(job, days=JASDEC_FOL_DAYS):
    """フォームを送ってCSVを取る。(bytes, 送ったURL)。

    CSRFトークンはページごとに変わるので、同じ接続でページを開いてから送る。
    普通にブラウザでボタンを押すのと同じことをしている。
    """
    import http.cookiejar
    import urllib.request
    from datetime import date, timedelta
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    req = urllib.request.Request(JASDEC_FOL_PAGE, headers=HEADERS)
    with op.open(req, timeout=60) as r:
        html = r.read().decode("utf-8", "replace")
    action, data = _jasdec_form(html)
    if not action:
        return None, "", "ページにダウンロードのフォームがありません"
    today = date.today()
    data["startDay"] = (today - timedelta(days=days)).isoformat()
    data["endDay"] = today.isoformat()
    data.setdefault("isDownload", "true")
    body = urllib.parse.urlencode(data).encode("utf-8")
    hdr = {**HEADERS, "Content-Type": "application/x-www-form-urlencoded",
           "Referer": JASDEC_FOL_PAGE}
    time.sleep(_HOST_MIN_INTERVAL)                 # 理念1：続けて叩かない
    req2 = urllib.request.Request(action, data=body, headers=hdr, method="POST")
    with op.open(req2, timeout=90) as r2:
        raw = r2.read()
    if job:
        job.log("info", f"JASDEC: フォームを送りました（{data['startDay']}〜"
                        f"{data['endDay']}・対象会社=全て）")
    return raw, action, ""


def fetch_jasdec_fol(job):
    """JASDEC 外国人保有制限銘柄 期中公表CSVを取得する。"""
    payload = {}
    days = int((getattr(job, "opts", {}) or {}).get("jasdec_fol_days", JASDEC_FOL_DAYS))
    try:
        raw, csv_url, why = _jasdec_download(job, days=days)
    except Exception as e:
        why, raw, csv_url = _short_err(e), None, ""
    if raw is None:
        job.log("warn", f"JASDEC: {why}")
        _manifest.failed("外国人保有制限銘柄", reason=why, source="jasdec",
                         url=JASDEC_FOL_PAGE)
        job.rows = 0
        return {"外国人保有制限銘柄": pd.DataFrame([{"Message": why}])}
    try:
        rows = _jasdec_parse_csv(raw)
    except Exception as e:
        job.log("warn", "JASDEC CSVを読めません: %s" % e)
        _manifest.failed("外国人保有制限銘柄", reason=_short_err(e), source="jasdec")
        job.rows = 0
        return {"外国人保有制限銘柄": pd.DataFrame([{"Message": "CSV取得失敗: %s" % e}])}
    if rows:
        df = pd.DataFrame(rows)
        payload["外国人保有制限銘柄"] = df
        job.rows = len(df)
        _save_raw("jasdec", "外国人保有制限銘柄", ".csv", df.to_csv(index=False).encode("utf-8-sig"), len(df), job=job)
        job.log("success", "JASDEC 外国人保有制限銘柄を %d 件取得（%s）" % (len(df), csv_url))
    else:
        payload["外国人保有制限銘柄"] = pd.DataFrame(
            [{"結果": "該当なし（この期間に公表された銘柄がありません）"}])
        job.rows = 0
        job.log("info", "JASDEC: この期間に該当なし（%s）" % csv_url)
        _manifest.none_today("外国人保有制限銘柄", source="jasdec", url=csv_url,
                             reason="この期間に公表された銘柄が無い")
    return payload


from .jpxsources import JPX_REFERENCE_SOURCES


def _fetch_jpx_reference(job):
    """制度・開示資料の参照ページ（JSCC 定量開示など）。既定オフのモード。"""
    from . import jpxreference
    return jpxreference.fetch(job)


def fetch_tdnet(job):
    from . import tdnet
    return tdnet.fetch_tdnet(job)


def fetch_jpx_rules(job):
    from . import jpxrules
    return jpxrules.fetch_jpx_rules(job)


def fetch_jpx_regs(job):
    from . import jpxregs
    return jpxregs.fetch_jpx_regs(job)


def fetch_jscc(job):
    from . import jscc
    return jscc.fetch_jscc(job)


def fetch_jpxdetail(job):
    from . import jpxdetail
    return jpxdetail.fetch_jpxdetail(job)


def _kabutaiw(job):
    """モード「株券等貸借 週間（日証協）」。実体は core/kabutaiw.py。"""
    from . import kabutaiw
    return kabutaiw.fetch_kabutaiw(job)


def _feedfind(job):
    """モード「RSSを探す」。実体は core/feedfinder.py。"""
    from . import feedfinder
    return feedfinder.fetch_feedfind(job)


BULK = {"taisyaku": fetch_taisyaku, "jpx": fetch_jpx, "pts": fetch_pts,
        "jquote": fetch_jquote, "jquote_detail": fetch_jquote_detail,
        "jax": fetch_jax, "jindex": fetch_jindex,
        "odx": fetch_odx, "jfut": fetch_jfut, "jpts": fetch_jpts,
        "regional": fetch_regional, "pricerange": fetch_pricerange,
        "exstats": fetch_exstats, "features": fetch_features,
        "sitescan": fetch_sitescan, "jpxnews": fetch_jpxnews,
        "offexch": fetch_offexch, "jlist": fetch_jpx_listed,
        "ychart": fetch_ychart, "yminute": fetch_yminute, "jquants": fetch_jquants,
        "dow": fetch_dow, "fibo": fetch_fibo,
        "kabutan_night": fetch_kabutan_night,
        "kabutan_info": fetch_kabutan_info,
        "kabutan_warn": fetch_kabutan_warn,
        "jpxquote": fetch_jpxquote,
        "kabutan_chart": fetch_kabutan_chart,
        "alphav": fetch_alphav, "massive": fetch_massive, "tvscan": fetch_tvscan, "tvfx": fetch_tvfx, "tvall": fetch_tvall,
        "edinet": fetch_edinet, "estat": fetch_estat, "hyperliquid": fetch_hyperliquid,
        "karauri": fetch_karauri, "jasdec_fol": fetch_jasdec_fol,
        **{mode: _fetch_jpx_reference for mode in JPX_REFERENCE_SOURCES},
        "tdnet": fetch_tdnet, "jpx_rules": fetch_jpx_rules,
        "jpx_regs": fetch_jpx_regs, "jscc": fetch_jscc,
        "jpxdetail": fetch_jpxdetail,
        "feedfind": _feedfind,
        "kabutaiw": _kabutaiw}
