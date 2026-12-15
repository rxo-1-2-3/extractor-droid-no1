"""JPXマスター（core/bulk.py _merge_by_code）の列名の頭がぶつかって値が消える件（KI-16）。"""
import pandas as pd

from core import bulk


class _Job:
    def __init__(self):
        self.logs = []

    def log(self, level, msg):
        self.logs.append((level, msg))


def _pair():
    return {
        "制度信用貸借_選定銘柄_1": pd.DataFrame({"コード": ["1301", "1332"], "選定日": ["12/1", "12/1"]}),
        "制度信用貸借_選定銘柄_2": pd.DataFrame({"コード": ["1333", "1301"], "選定日": ["12/8", "12/8"]}),
    }


def test_頭12文字が同じ表も値が消えない():
    master, used = bulk._merge_by_code(_Job(), _pair())
    assert used == ["制度信用貸借_選定銘柄_1", "制度信用貸借_選定銘柄_2"]
    rows = master.set_index("証券コード")
    # 1つ目の表の列名は今までと同じ（12文字で切った頭）
    assert rows.loc["1301", "制度信用貸借_選定銘柄__選定日"] == "12/1"
    # 2つ目の表は切らない名前を頭にして、値が残る
    assert rows.loc["1301", "制度信用貸借_選定銘柄_2_選定日"] == "12/8"
    assert rows.loc["1333", "制度信用貸借_選定銘柄_2_選定日"] == "12/8"


def test_ぶつからない表の列名は変わらない():
    p = {"注意喚起情報": pd.DataFrame({"コード": ["1301", "1332"], "会社名": ["a", "b"]}),
         "委託保証金率": pd.DataFrame({"コード": ["1301", "1332"], "委託保証金率": ["50", "70"]})}
    master, used = bulk._merge_by_code(_Job(), p)
    assert list(master.columns) == ["証券コード", "注意喚起情報_会社名", "委託保証金率_委託保証金率"]


def test_同じ名前が3つでも全部残る():
    p = {
        "指数F_mei2_12_size.pdf": pd.DataFrame({"コード": ["1301", "1332"], "銘柄名": ["a", "b"]}),
        "指数F_mei2_12_size2025.p": pd.DataFrame({"コード": ["1301", "1332"], "銘柄名": ["c", "d"]}),
        "指数F_mei2_12_size.pdf_2": pd.DataFrame({"コード": ["1301", "1332"], "銘柄名": ["e", "f"]}),
    }
    master, used = bulk._merge_by_code(_Job(), p)
    assert len(used) == 3
    vals = set(master.drop(columns="証券コード").stack())
    assert vals == {"a", "b", "c", "d", "e", "f"}


def test_記号を除くと同じ名前になる表には番号を付ける():
    p = {"空売り/規制": pd.DataFrame({"コード": ["1301", "1332"], "日付": ["1", "2"]}),
         "空売り規制": pd.DataFrame({"コード": ["1301", "1332"], "日付": ["3", "4"]})}
    master, used = bulk._merge_by_code(_Job(), p)
    assert list(master.columns) == ["証券コード", "空売り規制_日付", "空売り規制2_日付"]
