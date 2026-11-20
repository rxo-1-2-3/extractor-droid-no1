"""日次の取得状況と取り込み前の確認。"""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import sqlite3
from pathlib import Path

from . import importer, jobs, market225, store
from .settings import MODES, load_settings
from .utils import JST, is_business_day, jst_now, normalize_list

DETAIL_LIMIT = 200
TABLE_FIELDS = {
    "prices": tuple(importer.PRICE_MAP),
    "margins": tuple(importer.MARGIN_MAP),
    "margin_detail": ("payload",),
}


def read_connection():
    uri = Path(store.DB_PATH).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def retry_codes(job, *, failed_only=False):
    if job is None or job.state not in ("done", "blocked", "error"):
        return []
    if not MODES.get(job.mode, {}).get("tickers"):
        return []
    codes = [failure["code"] for failure in job.failures]
    if not failed_only:
        codes.extend(job.remaining)
    return normalize_list(codes)


def _time_in_jst(value):
    return datetime.fromisoformat(value).astimezone(JST).isoformat() if value else None


def dashboard(day, *, report=False):
    """日時はJSTで返す。日付が記録されていない項目は null のまま。"""
    end = datetime.combine(day, datetime.max.time(), JST).astimezone().replace(tzinfo=None)
    start = datetime.combine(day, datetime.min.time(), JST).astimezone().replace(tzinfo=None)
    today = jst_now().date()
    job_limit = 1000 if report else 50
    with closing(read_connection()) as conn:
        fetches = {r["source_id"]: dict(r) for r in conn.execute("""
            SELECT f.*,
                EXISTS (SELECT 1 FROM market_saved_fetches WHERE fetch_id=f.fetch_id) AS saved,
                (SELECT MAX(trade_date) FROM market_record WHERE fetch_id=(
                    SELECT MAX(p.fetch_id) FROM market_saved_fetches AS p
                    WHERE p.source_id=f.source_id AND p.fetch_id<=f.fetch_id
                      AND p.rows>0
                )) AS data_date
            FROM market_fetch AS f JOIN (
                SELECT MAX(fetch_id) AS id FROM market_fetch WHERE fetched_at<=? GROUP BY source_id
            ) AS latest ON latest.id=f.fetch_id
        """, (end.isoformat(),))}
        history = [dict(r) for r in conn.execute("""
            SELECT j.id, j.mode, j.state, j.rows, j.started_at, j.finished_at, j.note,
                   (SELECT count(DISTINCT code) FROM failures WHERE job_id=j.id) AS failed
            FROM jobs AS j WHERE j.started_at<=?
                 AND (?=0 OR j.started_at>=? OR (j.finished_at>=? AND j.finished_at<=?))
            ORDER BY j.started_at DESC, j.rowid DESC LIMIT ?
        """, (end.isoformat(), report, start.isoformat(), start.isoformat(), end.isoformat(), job_limit + 1))]
    jobs_truncated = len(history) > job_limit
    history = history[:job_limit]
    market = []
    for name, config in market225.SOURCES.items():
        entry = fetches.get(name, {})
        fetched_at = _time_in_jst(entry.get("fetched_at"))
        state = entry.get("parse_status")
        rows = entry.get("rows")
        error = entry.get("error")
        if state == "ok" and entry.get("http_status") in (None, 200) and not entry["saved"]:
            state, rows, error = "incomplete", None, "原本または整形結果の保存が不完全です"
        status = "unavailable" if not config.get("enabled") else "pending"
        if fetched_at and fetched_at[:10] != day.isoformat():
            status = "earlier"
        elif state == "ok" and entry.get("http_status") in (None, 200):
            status = "ok" if rows else "empty"
        elif state == "duplicate":
            status = "duplicate"
        elif state:
            status = "failed"
        market.append({"name": name, "region": config["region"], "at": fetched_at,
                       "status": status, "data_date": entry.get("data_date"), "rows": rows,
                       "retry": (day == today and status == "failed" and config.get("enabled")
                                 and config.get("url_status") == "ok"
                                 and entry.get("http_status") not in (401, 403, 429)
                                 and not any(v in (entry.get("error") or "") for v in ("403", "401", "429"))),
                       "note": (error or config.get("note") or "")[:300]})
    for entry in history:
        for field in ("started_at", "finished_at"):
            entry[field] = _time_in_jst(entry[field])
        live = jobs.get(entry["id"]) if day == today else None
        if entry["finished_at"] and entry["finished_at"][:10] > day.isoformat():
            entry.update(state="unknown", rows=None, failed=None, finished_at=None, note="")
        if live:
            entry.update(state=live.state, rows=live.rows, failed=len(live.failures))
        entry["label"] = MODES.get(entry["mode"], {}).get("label", entry["mode"])
        same_day = (entry["finished_at"] or entry["started_at"])[:10] == day.isoformat()
        codes = retry_codes(live, failed_only=True) if day == today and same_day else []
        entry["retry_job_id"] = getattr(live, "failed_retry_id", None)
        entry["retry_count"] = len(codes) if not entry["retry_job_id"] else 0
        entry["failed_codes"] = codes[:25]
    return {"day": day.isoformat(), "today": today.isoformat(),
            "jpx_open": is_business_day(day, load_settings().get("holidays")),
            "sources": market, "jobs": history, "jobs_truncated": jobs_truncated}


class TablePreview:
    """既存の表取り込みを読み取り専用の比較先に流す。ファイル内の重複も書込順で比較する。"""

    def __init__(self, conn):
        self.conn = conn
        self.current = {}
        self.counts = dict(new=0, update=0, same=0, held=0)
        self.details = []
        self.digest = hashlib.sha256()

    def compare(self, table, code, rows, overwrite, *, source=None):
        writes = 0
        fields = TABLE_FIELDS[table]
        for row in rows:
            day = row["date"]
            key = (table, code, day)
            if key not in self.current:
                old = self.conn.execute(f"SELECT * FROM {table} WHERE code=? AND date=?", (code, day)).fetchone()
                self.current[key] = dict(old) if old else None
            old = self.current[key]
            incoming = {field: row[field] for field in fields}
            if source:
                incoming["source"] = source
            protected = bool(old and source and old["source"] not in (None, source))
            change = {field: [old[field], val] for field, val in incoming.items() if old and old[field] != val}
            if old is None:
                status, reason = "new", ""
            elif not change:
                status, reason = "same", ""
            elif protected or not overwrite:
                status, reason = "held", "公式データ優先" if protected else "既存データを優先"
            else:
                status, reason = "update", ""
            if old is None or (overwrite and not protected):
                self.current[key] = incoming
                writes += 1
            self.counts[status] += 1
            detail = dict(table=table, code=code, date=day, status=status, reason=reason, changes=change)
            self.digest.update(json.dumps(detail, ensure_ascii=False, sort_keys=True).encode())
            if len(self.details) < DETAIL_LIMIT:
                self.details.append(detail)
        return writes

    def upsert_prices(self, code, rows, overwrite):
        return self.compare("prices", code, rows, overwrite, source="Y")

    def upsert_margins(self, code, rows, overwrite):
        return self.compare("margins", code, rows, overwrite)

    def upsert_margin_detail(self, code, day, payload):
        return self.compare("margin_detail", code, [{"date": day, "payload": json.dumps(payload, ensure_ascii=False)}], True)


def _market_bundle(data, apply):
    obj = json.loads(data.decode("utf-8-sig"))
    if not isinstance(obj, dict) or not any(isinstance(obj.get(k), list) for k in ("results", "apiResponses")):
        raise UnsupportedImport("市場データ225の点検JSONまたはブラウザ保存JSONを選んでください")
    seen = set()

    def inspect(name, raw, *, url, http_status, content_type, store):
        result = dict(name=name, rows=0, status="held")
        if http_status != 200:
            return dict(result, reason=f"HTTP {http_status}")
        sha = market225._hash(raw)
        if (name, sha) in seen or store.market_seen(name, sha):
            return dict(result, status="same", reason="原本が一致")
        try:
            records, _ = market225.parse(name, raw)
        except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            return dict(result, reason=f"{type(exc).__name__}: {str(exc)[:150]}")
        if not records:
            return dict(result, reason="有効なレコードが0件")
        seen.add((name, sha))
        if apply:
            saved = market225.ingest_raw(name, raw, url, http_status, content_type, store=store)
            if saved.get("skipped"):
                return dict(result, status="same", reason=saved.get("reason"))
            if saved.get("error"):
                return dict(result, reason=str(saved["error"])[:150])
        return dict(result, rows=len(records), status="new")

    results = market225.ingest_inspection_bundle(obj, store=store, inspect=inspect)
    counts = dict(new=0, update=0, same=0, held=0)
    for result in results:
        result.setdefault("status", "held")
        counts[result["status"]] += 1
    return {"kind": "market", "counts": counts, "details": results[:DETAIL_LIMIT],
            "total": len(results), "rows": sum(r["rows"] for r in results),
            "comparison": hashlib.sha256(json.dumps(results, sort_keys=True).encode()).hexdigest()}


class UnsupportedImport(ValueError):
    pass


def process_import(data, name, policy, *, apply=False):
    suffix = Path(name).suffix.lower()
    if suffix == ".json":
        return _market_bundle(data, apply)
    if suffix not in (".csv", ".xls", ".xlsx", ".xlsm"):
        raise UnsupportedImport("CSV・Excel・市場データ225の保存JSONを選んでください")
    if apply:
        return {"kind": "table", "report": importer.import_bytes(data, name, policy)}
    with closing(read_connection()) as conn:
        conn.execute("BEGIN")
        preview = TablePreview(conn)
        report = importer.import_bytes(data, name, policy, target=preview)
    held = sum(s["rows"] for s in report["sheets"] if "written" not in s) + report["invalid_rows"]
    preview.counts["held"] += held
    return {"kind": "table", "counts": preview.counts, "details": preview.details, "report": report,
            "total": sum(preview.counts.values()), "unmapped": held, "comparison": preview.digest.hexdigest()}
