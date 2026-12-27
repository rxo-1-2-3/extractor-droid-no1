# -*- coding: utf-8 -*-
"""取得記録（manifest）。1回の実行で保存したファイルの一覧を JSON で残す。

なぜ要るか
  原本は output/raw/<保存した瞬間の日付>/ に入る。夜の取得が 0 時をまたぐと
  1回の取得が2つのフォルダに分かれ、フォルダ名からは「どの取得の分か」も
  「何日の相場向けか」も分からない。表（抽出roid君1号_<モード>_<日時>.xlsx）は
  output/ の直下に日時入りで並ぶだけで、原本との対応も無い。
  そこで、実行ごとに「いつ・どのモードで・どのファイルを・どこに保存したか」を
  output/manifest/<開始日時>_<モード>.json に書く。予想側（仲良し君 nakayoshikun の
  `python -m stoppred collect`）はこれを読み、予想日のフォルダに必要な分だけを集めて _READY を置く。

使い方（runner.run_job が自動で呼ぶ。ほかのモジュールは record だけ呼べばよい）
  begin(job) … 一番外側のジョブの開始時。一括の子ジョブは同じスレッドで動くので親の記録に入る
  record(path, kind=..., ...) … ファイルを保存したとき（bulk._save_raw・_save_parsed_csv・exporter.export）
  warn(msg) … 取得はしたが中身に問題がある（待っても前営業日の分が出なかった等）
  finish(job) … ジョブの終了時。JSON を書いて場所を返す

ファイルの中身（schema = "extractor-manifest/1"）
  {"schema", "app", "mode", "label", "job_id", "state", "note",
   "started_at", "finished_at", "out_dir", "warnings": [...],
   "files": [{"path": output/ からの相対パス, "kind": raw|parsed|export, "source", "sheet",
              "rows", "saved_at", "size", "sha256", "url", "reused", "mode",
              "market_date": 何日の相場か（分からなければ空）, "market_date_from": どこで分かったか}]}
  このほかに app_version（版）・app_commit（コミット。分からなければ null）。
  sha256 は、終わるときに空のものを埋める（設定 manifest_hash_enabled。記録したときに分かっていたものはそのまま）。
  state は done（完了）／partial（一部だけ）／error（失敗）／blocked（アクセス制限）。理由は note（core/outcome.py）。
  取得を始めたときに state="running" で1度書き、終わったら上書きする。途中でツールが閉じると
  finished_at が空のまま残り、次に起動したとき「途中で終わりました」と書き足す（mark_interrupted）。
  時刻はこの PC の現地時刻（ISO 8601、秒まで）。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime

SCHEMA = "extractor-manifest/1"
_local = threading.local()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _out_dir() -> str:
    from .settings import OUT_DIR
    return OUT_DIR


def _enabled() -> bool:
    try:
        from .settings import load_settings
        return bool(load_settings().get("manifest_enabled", True))
    except Exception:
        return True


def _tne_on() -> bool:
    """T_N_E に保存するか（core/tne.py）。取得記録を切っていても T_N_E への保存には記録が要る。"""
    try:
        from . import tne
        return tne.active() is not None
    except Exception:
        return False


def active():
    """いま記録中なら記録の辞書、そうでなければ None。"""
    return getattr(_local, "current", None)


def begin(job) -> dict | None:
    """一番外側のジョブで記録を始める。すでに記録中（一括の子ジョブ）なら何もしない。"""
    if active() is not None or getattr(job, "is_child", False):
        return None
    if not _enabled() and not _tne_on():
        return None
    from .settings import MODES
    from .version import APP_VERSION, running_commit
    rec = {
        "schema": SCHEMA,
        "app": "extractor-droid-no1",
        "app_version": APP_VERSION,
        "app_commit": running_commit(),
        "mode": job.mode,
        "label": MODES.get(job.mode, {}).get("label", job.mode),
        "job_id": getattr(job, "id", ""),
        "state": "running",
        "note": "",
        "started_at": _now(),
        "finished_at": None,
        "pid": os.getpid(),
        "out_dir": _out_dir(),
        "warnings": [],
        "results": [],          # 取れなかったものの記録（失敗／該当なし／見送り）
        "files": [],
        "_owner": job,
        "_mode_stack": [job.mode],
    }
    _local.current = rec
    if _enabled():
        write(rec)              # 途中でツールが閉じても「始めたこと」が残るように、先に1度書く
    return rec


def enter_child(mode: str) -> None:
    """一括の子ジョブに入る（記録する各ファイルにどの子モードの分かを付けるため）。"""
    rec = active()
    if rec is not None:
        rec["_mode_stack"].append(mode)


def leave_child() -> None:
    rec = active()
    if rec is not None and len(rec["_mode_stack"]) > 1:
        rec["_mode_stack"].pop()


def record(path, *, kind: str, source: str = "", sheet: str = "", rows=None,
           sha256: str = "", url: str = "", reused: bool = False,
           market_date: str = "", market_date_from: str = "") -> None:
    """保存したファイルを1件記録する。記録中でなければ何もしない（単体の関数呼び出し・テスト）。"""
    rec = active()
    if rec is None or not path:
        return
    try:
        out = os.path.abspath(rec["out_dir"])
        ap = os.path.abspath(str(path))
        try:
            rel = os.path.relpath(ap, out)
        except ValueError:                      # Windows で別ドライブ
            rel = ap
        if rel.startswith(".."):
            rel = ap                            # output/ の外は絶対パスのまま
        size = os.path.getsize(ap) if os.path.isfile(ap) else None
        rec["files"].append({
            "path": rel.replace(os.sep, "/"),
            "kind": kind,
            "source": source,
            "sheet": str(sheet or ""),
            "rows": int(rows) if isinstance(rows, (int, float)) and rows == rows else None,
            "saved_at": _now(),
            "size": size,
            "sha256": sha256 or "",
            "url": url or "",
            "reused": bool(reused),
            "mode": rec["_mode_stack"][-1],
            "market_date": market_date or "",
            "market_date_from": market_date_from or "",
        })
    except Exception:
        pass                                    # 記録は補助。取得そのものは止めない


def note_reused(path) -> None:
    """原本を再利用した（通信しなかった）ファイル。取得記録には載せず、T_N_E への写しにだけ使う。"""
    rec = active()
    if rec is not None and path:
        try:
            rec.setdefault("_reused", []).append(os.path.abspath(str(path)))
        except Exception:
            pass


def warn(message: str) -> None:
    rec = active()
    if rec is not None and message:
        rec["warnings"].append(str(message))


# 取れなかったものの扱い。失敗と「その日は該当が無い」は別物なので分ける。
OUTCOME_FAILED = "失敗"        # 取れるはずのものが取れなかった
OUTCOME_NONE = "該当なし"      # その日は元から無い（異常ではない）
OUTCOME_SKIPPED = "見送り"     # 条件が揃わないので取りに行かなかった


def record_result(sheet, outcome, *, source="", url="", reason="", status=None):
    """取れなかった項目を1件記録する。

    記録に残らないと「黙って抜けた」ことに後から気づけない。
    JAXの株式相場表が12-11版から消えていて、失敗の記録も無かったのがそれ。

    outcome は OUTCOME_FAILED / OUTCOME_NONE / OUTCOME_SKIPPED のどれか。
    「該当なし」は失敗に数えない（福証の空売り規制など、無い日はファイルも無い）。
    """
    if not sheet:
        return
    rec = active()
    row = {
        "sheet": str(sheet),
        "outcome": str(outcome),
        "source": str(source or ""),
        "url": str(url or ""),
        "reason": str(reason or "")[:300],
        "status": int(status) if isinstance(status, int) else None,
        "at": _now(),
        "mode": rec["_mode_stack"][-1] if rec is not None else "",
    }
    try:                                        # 完了・一部だけ・失敗の判定に使う（core/outcome.py）
        from . import jobs
        results = getattr(jobs.get_current(), "results", None)
        if results is not None:
            results.append(row)
    except Exception:
        pass
    if rec is not None:
        rec.setdefault("results", []).append(row)


def forget_failed(mode, sheet):
    """あとから取り直せた項目の「失敗」を、いまの取得記録から外す。"""
    rec = active()
    if rec is not None:
        rec["results"] = [r for r in rec.get("results") or [] if not (
            r.get("mode") == mode and r.get("sheet") == sheet and r.get("outcome") == OUTCOME_FAILED)]


def coverage(source, **counts):
    """全銘柄を取る取得の、対象・取れた・該当なし・失敗の銘柄数を残す（全銘柄そろったかを後から確かめるため）。"""
    rec = active()
    if rec is not None:
        rec.setdefault("coverage", {})[str(source)] = counts


def failed(sheet, reason="", **kw):
    """取れなかった（失敗）。"""
    record_result(sheet, OUTCOME_FAILED, reason=reason, **kw)


def none_today(sheet, reason="", **kw):
    """その日は該当が無い。異常ではない。"""
    record_result(sheet, OUTCOME_NONE, reason=reason, **kw)


def skipped(sheet, reason="", **kw):
    """条件が揃わないので取りに行かなかった。"""
    record_result(sheet, OUTCOME_SKIPPED, reason=reason, **kw)


def _fill_hashes(rec) -> None:
    """sha256 が空のファイル（主に、解析後の CSV と表）を、終わったときの中身で埋める。"""
    import hashlib

    from .settings import load_settings
    if not load_settings().get("manifest_hash_enabled", True):
        return
    done = {}
    for f in rec["files"]:
        if f.get("sha256"):
            continue
        p = os.path.join(rec["out_dir"], f["path"])      # 絶対パスのものは、そのまま使われる
        if p not in done:
            try:
                h = hashlib.sha256()
                with open(p, "rb") as fh:
                    for block in iter(lambda: fh.read(1 << 20), b""):
                        h.update(block)
                done[p] = h.hexdigest(), os.path.getsize(p)
            except OSError:
                done[p] = "", f.get("size")
        f["sha256"], f["size"] = done[p]


RESULT_SCHEMA = "extractor-result/1"


def result(job) -> dict:
    """1回の取得の結果を短くまとめる（cli.py run --result-json）。取得記録があれば、その値をそのまま使う。"""
    rec = getattr(job, "record", None) or {}
    path = getattr(job, "record_path", None)
    days = sorted({f["market_date"] for f in rec.get("files") or [] if f.get("market_date")})
    iso = lambda t: datetime.fromtimestamp(t).isoformat(timespec="seconds") if t else None
    return {
        "schema": RESULT_SCHEMA,
        "mode": job.mode,
        "state": rec.get("state") or job.state,
        "manifest": os.path.relpath(path, rec["out_dir"]).replace(os.sep, "/") if path else None,
        "started_at": rec.get("started_at") or iso(job.started),
        "finished_at": rec.get("finished_at") or iso(job.finished),
        "files": len(rec.get("files") or []),
        "market_date": days[-1] if days else None,       # いちばん新しい相場日
        "market_dates": days,
        "missing": sum(r.get("outcome") == OUTCOME_FAILED for r in rec.get("results") or []),
        "note": rec.get("note") or job.note or "",
    }


def finish(job) -> str | None:
    """記録を閉じて JSON を書く。begin したジョブ以外（子ジョブ）からは何もしない。"""
    rec = active()
    if rec is None or rec.get("_owner") is not job:
        return None
    _local.current = None
    rec["state"] = getattr(job, "state", "") or ""
    rec["note"] = getattr(job, "note", "") or ""
    rec["finished_at"] = _now()
    try:
        _fill_hashes(rec)
    except Exception as e:                      # 印は補助。取得の結果は変えない
        job.log("warn", f"ファイルの sha256 を計算できませんでした: {str(e)[:80]}")
    path = write(rec) if _enabled() else None
    job.record, job.record_path = rec, path     # 終わったあとにコマンドが結果を出すため（result）
    try:                                        # フォルダごとの「何日の相場か」の一覧
        from . import marketdate
        for e in marketdate.write_all(rec["out_dir"], rec["files"]):
            job.log("warn", e)
    except Exception as e:
        job.log("warn", f"相場日の一覧を書けませんでした: {str(e)[:80]}")
    try:
        from . import tne
        res = tne.mirror(rec)
        if res:
            rec["_tne"] = res
            log = getattr(job, "log", None)
            if callable(log):
                log("info", f"T_N_E に {res['placed']} 件を保存 → {res['original']} / {res['processed']}")
                for e in res.get("errors") or []:
                    log("warn", f"T_N_E に置けなかった: {e}")
    except Exception:
        pass                                    # 写しの失敗で抽出は止めない
    return path


def write(rec: dict) -> str | None:
    """output/manifest/<開始日時>_<モード>.json に原子的に書く。"""
    try:
        d = os.path.join(rec["out_dir"], "manifest")
        os.makedirs(d, exist_ok=True)
        stamp = rec["started_at"].replace("-", "").replace(":", "").replace("T", "_")
        path = os.path.join(d, f"{stamp}_{rec['mode']}.json")
        body = {k: v for k, v in rec.items() if not k.startswith("_")}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return path
    except Exception:
        return None


def mark_interrupted(directory=None) -> int:
    """前の起動で始めたまま終わっていない取得記録に、途中で終わったと書く。起動したときに1度だけ呼ぶ。

    finished_at は空のままにする（仲良し君は、終わった時刻の無い記録を「取れた分」に数えない）。
    """
    d = directory or os.path.join(_out_dir(), "manifest")
    n = 0
    try:
        names = [x for x in os.listdir(d) if x.endswith(".json")]
    except OSError:
        return 0
    for name in names:
        path = os.path.join(d, name)
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            if not isinstance(rec, dict) or rec.get("schema") != SCHEMA or rec.get("state") != "running":
                continue
            if _alive(rec.get("pid")):          # コマンド（cli.py）で動いている最中のもの
                continue
            rec["state"] = "error"
            rec["note"] = "途中で終わりました（取得の途中でツールが閉じたか、パソコンが止まりました）"
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            n += 1
        except (OSError, ValueError):
            continue
    return n


def _alive(pid) -> bool:
    try:
        import psutil
        return int(pid or 0) != os.getpid() and psutil.pid_exists(int(pid or 0)) \
            and "python" in psutil.Process(int(pid)).name().lower()
    except Exception:
        return False
