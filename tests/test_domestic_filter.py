"""銘柄一覧（jlist）が市場区分の書き方を変えても、内国株の選び方が変わらないこと（KI-32）。

2026-12-22 の利用者の実行ログで、「ストップ予想 大引け後」の JPX株価情報が 45 銘柄だけになった。
"""
import pytest

from core import bulk, runner, store
import pandas as pd


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    store.upsert_stocks([
        {"code": "1301", "market": "プライム（内国株式）"},
        {"code": "1305", "market": "ETF・ETN"},
        {"code": "1909", "market": "スタンダード（内国株式）"},      # 上場廃止。一覧には載らない
        {"code": "2134", "market": "スタンダード（内国株式）"},
        {"code": "4394", "market": "グロース（内国株式）"},
        {"code": "4875", "market": "グロース（外国株式）"},
        {"code": "9999", "market": "PRO Market"},
    ])


def _jlist():
    """東証の銘柄検索の書き方（市場区分は「プライム」だけ、コードは5桁）で上書きする。"""
    df = pd.DataFrame({"コード": ["13010", "13050", "21340", "43940", "48750", "99990", "130A0"],
                       "銘柄名": list("abcdefg"),
                       "市場区分": ["プライム", "ETF", "スタンダード", "グロース", "外国株グロース",
                                "TOKYO PRO Market", "グロース"]})
    store.upsert_stocks(bulk._jlist_to_stocks(df, set()))


def test_domestic_is_same_after_jlist(db):
    before = store.filter_stocks(domestic=True)
    assert before == ["1301", "1909", "2134", "4394"]
    _jlist()
    assert store.filter_stocks(domestic=True) == ["1301", "130A", "1909", "2134", "4394"]   # 新しい銘柄も入る
    assert store.stock_facets()["domestic"] == 5


def test_market_choice_matches_both_spellings(db):
    _jlist()
    assert store.filter_stocks(market="プライム（内国株式）") == ["1301"]
    assert store.filter_stocks(market=["スタンダード"]) == ["1909", "2134"]
    assert store.filter_stocks(market="グロース（外国株式）") == []
    assert store.filter_stocks(market="無い市場") == []


def test_batch_stop_targets_all_domestic(db):
    from types import SimpleNamespace
    _jlist()
    job = SimpleNamespace(mode="batch_stop", tickers=["BULK"])
    assert runner.batch_child_tickers(job, "jpxquote") == ["1301", "130A", "1909", "2134", "4394"]
