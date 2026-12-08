# -*- coding: utf-8 -*-
"""JPX-LEI 全件ファイルの読み取りと差分（tools/lei_import.py）。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import lei_import as L  # noqa: E402

HEAD = ('<?xml version="1.0" encoding="UTF-8"?>'
        '<lei:LEIData xmlns:lei="http://www.gleif.org/data/schema/leidata/2016">'
        "<lei:LEIHeader><lei:RecordCount>2</lei:RecordCount></lei:LEIHeader>"
        "<lei:LEIRecords>")
TAIL = "</lei:LEIRecords></lei:LEIData>"


def record(lei, name, name_en="", status="ACTIVE", reg="ISSUED",
           cat="GENERAL", events=(), ra="RA000412", eid="0100-01-000001"):
    ev = "".join(
        f"<lei:LegalEntityEvent><lei:LegalEntityEventType>{k}</lei:LegalEntityEventType>"
        f"<lei:LegalEntityEventEffectiveDate>{d}T00:00:00+09:00"
        f"</lei:LegalEntityEventEffectiveDate>"
        f"<lei:LegalEntityEventRecordedDate>{d}T00:00:00+09:00"
        f"</lei:LegalEntityEventRecordedDate></lei:LegalEntityEvent>"
        for k, d in events)
    other = (f'<lei:OtherEntityNames><lei:OtherEntityName xml:lang="en" '
             f'type="ALTERNATIVE_LANGUAGE_LEGAL_NAME">{name_en}'
             f"</lei:OtherEntityName></lei:OtherEntityNames>" if name_en else "")
    return (
        "<lei:LEIRecord>"
        f"<lei:LEI>{lei}</lei:LEI>"
        "<lei:Entity>"
        f'<lei:LegalName xml:lang="ja">{name}</lei:LegalName>{other}'
        '<lei:LegalAddress xml:lang="ja"><lei:FirstAddressLine>丸の内一丁目</lei:FirstAddressLine>'
        "<lei:City>東京都 千代田区</lei:City><lei:Country>JP</lei:Country>"
        "<lei:PostalCode>100-0005</lei:PostalCode></lei:LegalAddress>"
        f"<lei:RegistrationAuthority><lei:RegistrationAuthorityID>{ra}"
        f"</lei:RegistrationAuthorityID><lei:RegistrationAuthorityEntityID>{eid}"
        "</lei:RegistrationAuthorityEntityID></lei:RegistrationAuthority>"
        "<lei:LegalJurisdiction>JP</lei:LegalJurisdiction>"
        f"<lei:EntityCategory>{cat}</lei:EntityCategory>"
        "<lei:LegalForm><lei:EntityLegalFormCode>T417</lei:EntityLegalFormCode></lei:LegalForm>"
        f"<lei:EntityStatus>{status}</lei:EntityStatus>"
        "<lei:EntityCreationDate>2000-03-31T15:00:00+00:00</lei:EntityCreationDate>"
        f"{'<lei:LegalEntityEvents>' + ev + '</lei:LegalEntityEvents>' if ev else ''}"
        "</lei:Entity>"
        "<lei:Registration>"
        "<lei:InitialRegistrationDate>2014-08-01T00:00:00+09:00</lei:InitialRegistrationDate>"
        "<lei:LastUpdateDate>2026-08-20T00:00:00+09:00</lei:LastUpdateDate>"
        f"<lei:RegistrationStatus>{reg}</lei:RegistrationStatus>"
        "<lei:NextRenewalDate>2027-08-01T00:00:00+09:00</lei:NextRenewalDate>"
        "</lei:Registration></lei:LEIRecord>")


def write(tmp_path, name, records):
    p = tmp_path / name
    p.write_text(HEAD + "".join(records) + TAIL, encoding="utf-8")
    return str(p)


@pytest.fixture()
def new_file(tmp_path):
    return write(tmp_path, "new.xml", [
        record("A" * 20, "ＮＧＫ株式会社", "NGK Insulators, Ltd.",
               events=[("CHANGE_LEGAL_NAME", "2026-04-01")]),
        record("B" * 20, "みらいファンド", cat="FUND", ra="RA000413", eid="T390757000"),
        record("C" * 20, "新しい会社", reg="ISSUED"),
    ])


@pytest.fixture()
def old_file(tmp_path):
    return write(tmp_path, "old.xml", [
        record("A" * 20, "日本碍子株式会社", "NGK Insulators, Ltd."),
        record("B" * 20, "みらいファンド", cat="FUND", ra="RA000413", eid="T390757000"),
        record("D" * 20, "消えた会社", status="INACTIVE", reg="RETIRED"),
    ])


class TestParse:
    def test_件数と基本項目(self, new_file):
        rows, events = L.parse(new_file)
        assert len(rows) == 3
        r = rows[0]
        assert r["LEI"] == "A" * 20
        assert r["法人名"] == "ＮＧＫ株式会社"
        assert r["英語名"] == "NGK Insulators, Ltd."
        assert r["種別"] == "一般法人"

    def test_状態を日本語にする(self, new_file):
        rows, _ = L.parse(new_file)
        assert rows[0]["法人の状態"] == "活動中"
        assert rows[0]["登録の状態"] == "有効"

    def test_ファンドを見分ける(self, new_file):
        rows, _ = L.parse(new_file)
        assert rows[1]["種別"] == "ファンド"
        assert rows[1]["登録機関"] == "RA000413"
        assert rows[1]["登録機関の法人ID"] == "T390757000"

    def test_住所と日付(self, new_file):
        rows, _ = L.parse(new_file)
        r = rows[0]
        assert r["住所"] == "東京都 千代田区 丸の内一丁目"
        assert r["郵便番号"] == "100-0005"
        assert r["初回登録日"] == "2014-08-01"       # 日付だけに切る
        assert r["最終更新日"] == "2026-08-20"
        assert r["次回更新期限"] == "2027-08-01"

    def test_イベントを取り出す(self, new_file):
        _, events = L.parse(new_file)
        assert len(events) == 1
        e = events[0]
        assert e["イベント"] == "社名変更"            # 原文は英語なので訳す
        assert e["イベント原文"] == "CHANGE_LEGAL_NAME"
        assert e["発効日"] == "2026-04-01"

    def test_イベントが無いレコードでも落ちない(self, new_file):
        rows, events = L.parse(new_file)
        assert len(rows) == 3 and len(events) == 1

    def test_英語名が無ければ空(self, tmp_path):
        rows, _ = L.parse(write(tmp_path, "x.xml", [record("E" * 20, "名前だけ")]))
        assert rows[0]["英語名"] == ""

    def test_知らないイベントは原文のまま(self, tmp_path):
        p = write(tmp_path, "y.xml",
                  [record("F" * 20, "会社", events=[("SOMETHING_NEW", "2026-01-01")])])
        _, events = L.parse(p)
        assert events[0]["イベント"] == "SOMETHING_NEW"


class TestDiff:
    def test_社名変更を見つける(self, new_file, old_file):
        new_rows, _ = L.parse(new_file)
        old_rows, _ = L.parse(old_file)
        d = L.diff(new_rows, old_rows)
        hit = [x for x in d if x["変化"] == "社名変更"]
        assert len(hit) == 1
        assert hit[0]["前"] == "日本碍子株式会社"
        assert hit[0]["後"] == "ＮＧＫ株式会社"

    def test_新規を見つける(self, new_file, old_file):
        d = L.diff(L.parse(new_file)[0], L.parse(old_file)[0])
        hit = [x for x in d if x["変化"] == "新規"]
        assert [x["法人名"] for x in hit] == ["新しい会社"]

    def test_消えたものを見つける(self, new_file, old_file):
        d = L.diff(L.parse(new_file)[0], L.parse(old_file)[0])
        hit = [x for x in d if x["変化"] == "一覧から消えた"]
        assert [x["法人名"] for x in hit] == ["消えた会社"]

    def test_変わっていないものは出さない(self, new_file, old_file):
        d = L.diff(L.parse(new_file)[0], L.parse(old_file)[0])
        assert all(x["法人名"] != "みらいファンド" for x in d)

    def test_状態の変化を見つける(self, tmp_path):
        new = write(tmp_path, "n2.xml", [record("G" * 20, "会社", status="INACTIVE",
                                                reg="RETIRED")])
        old = write(tmp_path, "o2.xml", [record("G" * 20, "会社")])
        d = L.diff(L.parse(new)[0], L.parse(old)[0])
        kinds = {x["変化"] for x in d}
        assert kinds == {"登録状態の変化", "法人状態の変化"}
        reg = [x for x in d if x["変化"] == "登録状態の変化"][0]
        assert reg["前"] == "有効" and reg["後"] == "失効"

    def test_同じファイルなら差分は空(self, new_file):
        rows, _ = L.parse(new_file)
        assert L.diff(rows, rows) == []

    def test_片方が空でも動く(self, new_file):
        rows, _ = L.parse(new_file)
        assert len(L.diff(rows, [])) == 3
        assert len(L.diff([], rows)) == 3


class TestDocumented:
    def test_証券コードは入っていないと書いてある(self):
        # 上場銘柄と結合できないことを使う前に分かるようにしておく
        assert "証券コードは入っていない" in L.__doc__

    def test_イベントの訳が用意されている(self):
        for key in ("CHANGE_LEGAL_NAME", "MERGERS_AND_ACQUISITIONS",
                    "DISSOLUTION", "BANKRUPTCY"):
            assert key in L.EVENTS


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
