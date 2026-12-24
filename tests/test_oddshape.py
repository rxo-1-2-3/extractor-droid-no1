"""いつもと違う中身（行が急に減った・列が無い）の見分け（core/oddshape.py）。通信しない。"""

import threading
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from core import freshness as fr
from core import oddshape
from core.bulk import MODE_ITEMS
from core.listbatch import LIST_MODES

CFG = {"stale_retry_enabled": True, "stale_retry_min": 15}
SHEET = "ODX取扱銘柄一覧"


def table(rows, cols=("コード", "銘柄名", "売買単位")):
    return pd.DataFrame({c: [str(i) for i in range(rows)] for c in cols}, columns=list(cols))


def run(df, day, hhmm="18:30", mode="odx", sheet=SHEET, codes=("BULK",)):
    """1回取って、更新待ちに入れるところまで。返すのは (理由, ログ)。"""
    now = datetime(2026, 12, day, *map(int, hhmm.split(":")))
    logs = []
    job = SimpleNamespace(mode=mode, opts={"list_mode": "batch_list_evening"}, tickers=list(codes), error_urls=[],
                          log=lambda lv, m: logs.append(m), stop_flag=threading.Event())
    fr.check(job, {sheet: df}, now)
    fr.register(job, CFG, now)
    return job.fresh_result.get(mode, {}).get(sheet), logs


@pytest.fixture
def usual():
    """12/21〜23 の3営業日、いつもどおり取れている。"""
    for day, n in ((21, 4000), (22, 4010), (23, 3990)):
        assert run(table(n), day)[0] == ""


def test_sudden_drop_and_recovery(usual):
    why, _ = run(table(120), 24)
    assert "いつもは 3,990〜4,010行なのに、120行しかありません" in why
    [row] = fr.status(CFG, datetime(2026, 12, 24, 18, 31))["pending"]
    assert (row["sheet"], row["next_at"]) == (SHEET, "18:45")
    assert run(table(4000), 24, "18:46")[0] == ""
    assert fr.status(CFG, datetime(2026, 12, 24, 18, 47))["pending"] == []


def test_missing_column_and_empty(usual):
    assert "いつもある列がありません（売買単位）" in run(table(4000, ("コード", "銘柄名")), 24)[0]
    assert "空でした" in run(table(0), 24)[0]


def test_gives_up_after_four_retries_and_accepts_the_new_shape(usual):
    new = table(4000, ("コード", "銘柄名", "新しい列"))
    for i in range(4):                                   # はじめの1回と、取り直し3回
        assert run(new, 24, f"19:{i:02}")[0]
    why, logs = run(new, 24, "19:30")
    assert why == "" and any("もう取り直しません" in m for m in logs)
    [row] = fr.status(CFG, datetime(2026, 12, 24, 19, 31))["pending"]
    assert row["next_at"] == "もう取り直しません" and row["sheet"] == SHEET
    assert run(new, 25)[0] == ""                         # 次の日からは、その形がふつう


def test_small_changes_dates_in_names_and_new_columns_are_normal(usual):
    assert run(table(3500, ("コード", "銘柄名", "売買単位", "追加")), 24)[0] == ""
    for day in (21, 22, 23, 24):
        cols = ("コード", f"残高 12/{day}")
        assert run(table(50, cols), day, sheet="日付入り")[0] == ""


def test_not_judged_without_three_days_or_when_rows_vary():
    assert run(table(4000), 22)[0] == "" and run(table(4000), 23)[0] == ""
    assert run(table(100), 24)[0] == ""                  # まだ2日分しか無い
    for day, n in ((21, 30), (22, 200), (23, 90), (24, 5)):
        assert run(table(n), day, sheet="日で変わる表")[0] == ""


def test_same_day_growth_is_not_a_stable_table():
    """朝は少なく夕方に増える表を、夕方だけの行数で決めつけない。"""
    for day in (21, 22, 23):
        run(table(30), day, "09:00", sheet="増える表")
        run(table(300), day, "18:00", sheet="増える表")
    assert run(table(28), 24, "08:00", sheet="増える表")[0] == ""


@pytest.mark.parametrize("mode,codes", [("tdnet", ["BULK"]), ("jpxnews", ["BULK"]), ("jpxquote", ["7203.T"])])
def test_counts_of_events_and_chosen_codes_are_not_judged(mode, codes):
    cols = ("コード", "表題")
    for day in (21, 22, 23):
        run(table(100, cols), day, mode=mode, sheet="X", codes=codes)
    assert run(table(3, cols), 24, mode=mode, sheet="X", codes=codes)[0] == ""


def test_holiday_and_stale_are_left_alone(usual):
    assert run(table(0), 26)[0] == ""                    # 土曜
    old = {"銘柄別残高一覧": 1}
    assert oddshape.check(SimpleNamespace(mode="odx", opts={"list_mode": "batch_list"}, log=print),
                          {k: table(1) for k in old}, datetime(2026, 12, 24, 18), skip=old) == {}


def test_broken_state_starts_over(usual):
    with open(oddshape._path(), "w") as f:
        f.write("[")
    assert run(table(1), 24)[0] == ""


def test_jpts_items_can_be_retried_one_by_one():
    assert oddshape.again("jpts", "相場情報_昼") and not oddshape.again("jpts", "知らない表")
    items = {i for v in LIST_MODES.values() for i in v["batch_items"].get("jpts", [])}
    assert items <= set(MODE_ITEMS["jpts"])
