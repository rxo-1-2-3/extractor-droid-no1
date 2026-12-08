# -*- coding: utf-8 -*-
"""JPX-LEI の全件ファイル（XML）を表に変換する。2本渡すと差分も出す。

JPXは本邦のLEI付番機関（LOU）で、付番した全法人・全ファンドの一覧を
XMLで公開している。1件あたりの項目が多く入れ子も深いので、見るには表に直す。

できること
  ・LEI_法人     ：LEI・法人名（日英）・状態・登録機関の法人ID・住所・各種日付
  ・LEI_イベント ：社名変更・合併・解散・破産などの法人イベント（発効日つき）
  ・LEI_差分     ：2本渡したときだけ。新規・消滅・社名変更・状態変化

できないこと（先に書く）
  ・証券コードは入っていない。上場銘柄との結合は法人名か会社法人等番号のみ。
  ・8割以上がファンドで、一般法人は2割程度。上場企業の株価データではない。

使い方:
  python tools/lei_import.py 新しいファイル.xml [古いファイル.xml]
"""

import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

NS = "{http://www.gleif.org/data/schema/leidata/2016}"

# 法人イベントの訳（GLEIFの定義語）
EVENTS = {
    "CHANGE_LEGAL_NAME": "社名変更",
    "CHANGE_OTHER_NAMES": "別名変更",
    "CHANGE_LEGAL_ADDRESS": "登記住所変更",
    "CHANGE_HQ_ADDRESS": "本店住所変更",
    "CHANGE_LEGAL_FORM": "法人形態変更",
    "MERGERS_AND_ACQUISITIONS": "合併・買収",
    "DISSOLUTION": "解散",
    "BANKRUPTCY": "破産",
    "ABSORPTION": "吸収",
    "BREAKUP": "分割",
    "DEMERGER": "会社分割",
    "SPINOFF": "スピンオフ",
    "TRANSFORMATION": "組織変更",
    "VOLUNTARY_ARRANGEMENT": "任意整理",
    "INSOLVENCY": "支払不能",
    "LIQUIDATION": "清算",
}
CATEGORY = {"GENERAL": "一般法人", "FUND": "ファンド", "BRANCH": "支店",
            "SOLE_PROPRIETOR": "個人事業主",
            "RESIDENT_GOVERNMENT_ENTITY": "政府機関"}
STATUS = {"ACTIVE": "活動中", "INACTIVE": "活動なし", "NULL": "不明"}
REG_STATUS = {"ISSUED": "有効", "LAPSED": "更新切れ", "RETIRED": "失効",
              "ANNULLED": "取消", "DUPLICATE": "重複", "MERGED": "統合",
              "PENDING_ARCHIVAL": "保存待ち", "PENDING_TRANSFER": "移管中",
              "PENDING_VALIDATION": "検証中"}


def _text(node, *path):
    """入れ子をたどって文字列を取る。無ければ空文字。"""
    cur = node
    for tag in path:
        if cur is None:
            return ""
        cur = cur.find(NS + tag)
    return (cur.text or "").strip() if cur is not None and cur.text else ""


def _date(v):
    return (v or "")[:10]


def parse(path):
    """XMLを1レコードずつ読んで (法人の行, イベントの行) を返す。

    60MB級なので iterparse で流し読みし、使い終わった要素は捨てる。
    """
    rows, events = [], []
    for _, el in ET.iterparse(path, events=("end",)):
        if el.tag != NS + "LEIRecord":
            continue
        lei = _text(el, "LEI")
        ent = el.find(NS + "Entity")
        reg = el.find(NS + "Registration")
        name = _text(ent, "LegalName")
        name_en = ""
        others = ent.find(NS + "OtherEntityNames") if ent is not None else None
        if others is not None:
            for o in others.findall(NS + "OtherEntityName"):
                if (o.get("{http://www.w3.org/XML/1998/namespace}lang") == "en"
                        and o.text):
                    name_en = o.text.strip()
                    break
        cat = _text(ent, "EntityCategory")
        rows.append({
            "LEI": lei,
            "法人名": name,
            "英語名": name_en,
            "種別": CATEGORY.get(cat, cat),
            "法人の状態": STATUS.get(_text(ent, "EntityStatus"), _text(ent, "EntityStatus")),
            "登録の状態": REG_STATUS.get(_text(reg, "RegistrationStatus"),
                                   _text(reg, "RegistrationStatus")),
            "登録機関": _text(ent, "RegistrationAuthority", "RegistrationAuthorityID"),
            "登録機関の法人ID": _text(ent, "RegistrationAuthority",
                               "RegistrationAuthorityEntityID"),
            "法人形態コード": _text(ent, "LegalForm", "EntityLegalFormCode"),
            "設立国": _text(ent, "LegalJurisdiction"),
            "住所": (_text(ent, "LegalAddress", "City") + " "
                   + _text(ent, "LegalAddress", "FirstAddressLine")).strip(),
            "郵便番号": _text(ent, "LegalAddress", "PostalCode"),
            "設立日": _date(_text(ent, "EntityCreationDate")),
            "初回登録日": _date(_text(reg, "InitialRegistrationDate")),
            "最終更新日": _date(_text(reg, "LastUpdateDate")),
            "次回更新期限": _date(_text(reg, "NextRenewalDate")),
        })
        evs = ent.find(NS + "LegalEntityEvents") if ent is not None else None
        if evs is not None:
            for e in evs.findall(NS + "LegalEntityEvent"):
                kind = _text(e, "LegalEntityEventType")
                events.append({
                    "LEI": lei, "法人名": name,
                    "種別": CATEGORY.get(cat, cat),
                    "イベント": EVENTS.get(kind, kind),
                    "イベント原文": kind,
                    "発効日": _date(_text(e, "LegalEntityEventEffectiveDate")),
                    "記録日": _date(_text(e, "LegalEntityEventRecordedDate")),
                })
        el.clear()
    return rows, events


def diff(new_rows, old_rows):
    """2時点を比べて、増えた・消えた・変わったを並べる。"""
    old = {r["LEI"]: r for r in old_rows}
    new = {r["LEI"]: r for r in new_rows}
    out = []
    for lei, r in new.items():
        was = old.get(lei)
        if was is None:
            out.append({"変化": "新規", "LEI": lei, "法人名": r["法人名"],
                        "種別": r["種別"], "前": "", "後": r["登録の状態"]})
            continue
        if was["法人名"] != r["法人名"]:
            out.append({"変化": "社名変更", "LEI": lei, "法人名": r["法人名"],
                        "種別": r["種別"], "前": was["法人名"], "後": r["法人名"]})
        if was["登録の状態"] != r["登録の状態"]:
            out.append({"変化": "登録状態の変化", "LEI": lei, "法人名": r["法人名"],
                        "種別": r["種別"], "前": was["登録の状態"], "後": r["登録の状態"]})
        if was["法人の状態"] != r["法人の状態"]:
            out.append({"変化": "法人状態の変化", "LEI": lei, "法人名": r["法人名"],
                        "種別": r["種別"], "前": was["法人の状態"], "後": r["法人の状態"]})
    for lei, was in old.items():
        if lei not in new:
            out.append({"変化": "一覧から消えた", "LEI": lei, "法人名": was["法人名"],
                        "種別": was["種別"], "前": was["登録の状態"], "後": ""})
    return out


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    import pandas as pd

    from core.exporter import export

    new_path = argv[0]
    print(f"読み込み: {os.path.basename(new_path)}")
    rows, events = parse(new_path)
    print(f"  法人 {len(rows):,}件 / イベント {len(events):,}件")

    sheets = {"LEI_法人": pd.DataFrame(rows)}
    if events:
        sheets["LEI_イベント"] = pd.DataFrame(events)

    if len(argv) > 1:
        print(f"読み込み: {os.path.basename(argv[1])}（差分の比較用）")
        old_rows, _ = parse(argv[1])
        print(f"  法人 {len(old_rows):,}件")
        d = diff(rows, old_rows)
        print(f"  差分 {len(d):,}件")
        if d:
            sheets["LEI_差分"] = pd.DataFrame(d)

    path = export("lei", sheets, "xlsx")
    print(f"出力: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
