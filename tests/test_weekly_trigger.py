# -*- coding: utf-8 -*-
"""週次トリガー（曜日を決めて週1回）の判定。

週1回しか公表されないもの（株券等貸借の週間など）を取りに行くための仕組み。
いちばん怖いのは「休業日に当たった週が丸ごと抜ける」ことと「同じ週に二度動く」こと
なので、そこを重点的に見る。時刻を差し替えて調べるだけで、通信もDBも触らない。
"""

from datetime import date, datetime

import pytest

from core import scheduler as S

# 2026年12月 … 7(月) 8(火) 9(水) 10(木) 11(金) 12(土) 13(日)
THU = datetime(2026, 12, 10, 9, 0)
RULES = [["木", "09:00", "kabutaiw"]]
CFG = {"weekly_enabled": True, "weekly_rules": RULES}


def biz(d):
    """土日だけ休みとする営業日判定。"""
    return d.weekday() < 5


def ok(cfg, now, fired=None, **kw):
    return S.due_weekly(cfg, now, fired if fired is not None else set(),
                        is_business=biz, **kw)


class TestParse:
    def test_曜日の書き方いろいろ(self):
        for raw in ("木", "木曜", "木曜日", "thu", "Thu", "THURSDAY", "3"):
            assert S.parse_weekday(raw) == 3, raw

    def test_読めない曜日(self):
        for raw in ("ほ", "", None, "7", "-1", "きのう"):
            assert S.parse_weekday(raw) is None

    def test_月曜が0で日曜が6(self):
        assert S.parse_weekday("月") == 0 and S.parse_weekday("日") == 6
        assert S.WEEKDAY_JP == ("月", "火", "水", "木", "金", "土", "日")

    def test_pythonのweekdayと並びが合っている(self):
        # ここがずれると「木曜」のつもりで別の日に動く
        for i, name in enumerate(S.WEEKDAY_JP):
            assert S.weekday_jp(date(2026, 12, 7 + i).weekday()) == name

    def test_配列でも辞書でも読める(self):
        a = S.parse_weekly_rule(["木", "09:00", "kabutaiw"])
        b = S.parse_weekly_rule({"weekday": "木", "time": "9:00", "mode": "kabutaiw"})
        assert a == b == {"weekday": 3, "time": (9, 0), "mode": "kabutaiw"}

    def test_書き間違いは理由を返す(self):
        assert "曜日" in S.parse_weekly_rule(["ほ", "09:00", "x"])["error"]
        assert "時刻" in S.parse_weekly_rule(["木", "99:99", "x"])["error"]
        assert "空" in S.parse_weekly_rule(["木", "09:00", ""])["error"]
        assert "読めません" in S.parse_weekly_rule("まるごと文字列")["error"]

    def test_一覧表示(self):
        got = S.weekly_summary({"weekly_rules": [["木", "9:00", "kabutaiw"], ["ほ", "x", "y"]]})
        assert got[0] == {"weekday": "木", "time": "09:00", "mode": "kabutaiw", "error": ""}
        assert got[1]["error"]


class TestFire:
    def test_指定の曜日と時刻に動く(self):
        got = ok(CFG, THU)
        assert len(got) == 1 and got[0]["mode"] == "kabutaiw" and got[0]["skip"] == ""

    def test_ほかの曜日では動かない(self):
        for day in (7, 8, 9, 11, 12, 13):
            assert ok(CFG, datetime(2026, 12, day, 9, 0)) == []

    def test_時刻前には動かない(self):
        assert ok(CFG, datetime(2026, 12, 10, 8, 59)) == []

    def test_遅れても追いかける(self):
        # ループが遅れて9:08になっても拾う（既定の追いかけは10分）
        assert ok(CFG, datetime(2026, 12, 10, 9, 8))[0]["skip"] == ""

    def test_追いかける時間を過ぎたら動かない(self):
        assert ok(CFG, datetime(2026, 12, 10, 9, 30)) == []

    def test_同じ週に二度動かない(self):
        fired = set()
        first = ok(CFG, THU, fired)
        fired.add(first[0]["key"])
        assert ok(CFG, datetime(2026, 12, 10, 9, 5), fired) == []

    def test_翌週はまた動く(self):
        fired = {ok(CFG, THU)[0]["key"]}
        nxt = ok(CFG, datetime(2026, 12, 17, 9, 0), fired)
        assert len(nxt) == 1 and nxt[0]["skip"] == ""

    def test_週をまたぐとkeyが変わる(self):
        a = ok(CFG, THU)[0]["key"]
        b = ok(CFG, datetime(2026, 12, 17, 9, 0))[0]["key"]
        assert a != b and "W" in a

    def test_オフなら何もしない(self):
        assert ok(dict(CFG, weekly_enabled=False), THU) == []

    def test_予定が空なら何もしない(self):
        assert ok({"weekly_enabled": True, "weekly_rules": []}, THU) == []

    def test_複数の予定を別々に動かす(self):
        cfg = {"weekly_enabled": True,
               "weekly_rules": [["木", "09:00", "kabutaiw"], ["木", "09:00", "batch"]]}
        got = ok(cfg, THU)
        assert {g["mode"] for g in got} == {"kabutaiw", "batch"}
        assert len({g["key"] for g in got}) == 2        # keyが衝突していない


class TestHoliday:
    """いちばん大事なところ。休業日で週が抜けないか。"""

    def nobiz_thu(self, d):
        return d.weekday() < 5 and d != date(2026, 12, 10)      # 木曜を休業日にする

    def test_休業日なら次の営業日にずらす(self):
        # 木曜が休業日 → 金曜の同じ時刻に動く
        assert S.due_weekly(CFG, THU, set(), is_business=self.nobiz_thu) == []
        got = S.due_weekly(CFG, datetime(2026, 12, 11, 9, 0), set(),
                           is_business=self.nobiz_thu)
        assert len(got) == 1 and got[0]["skip"] == ""
        assert "休業日" in got[0]["note"]

    def test_ずらしても同じ週に一度だけ(self):
        got = S.due_weekly(CFG, datetime(2026, 12, 11, 9, 0), set(),
                           is_business=self.nobiz_thu)
        fired = {got[0]["key"]}
        # 土日は営業日でないので動かないが、念のため翌日も見る
        assert S.due_weekly(CFG, datetime(2026, 12, 11, 9, 5), fired,
                            is_business=self.nobiz_thu) == []

    def test_見送る設定なら動かない(self):
        cfg = dict(CFG, weekly_holiday="skip")
        assert S.due_weekly(cfg, THU, set(), is_business=self.nobiz_thu) == []
        assert S.due_weekly(cfg, datetime(2026, 12, 11, 9, 0), set(),
                            is_business=self.nobiz_thu) == []

    def test_休業日でも実行する設定(self):
        cfg = dict(CFG, weekly_holiday="run")
        got = S.due_weekly(cfg, THU, set(), is_business=self.nobiz_thu)
        assert len(got) == 1 and got[0]["skip"] == ""

    def test_土日指定なら月曜にずれる(self):
        cfg = {"weekly_enabled": True, "weekly_rules": [["土", "09:00", "kabutaiw"]]}
        assert ok(cfg, datetime(2026, 12, 12, 9, 0)) == []        # 土曜は休み
        got = ok(cfg, datetime(2026, 12, 14, 9, 0))               # 翌週の月曜
        assert len(got) == 1 and got[0]["skip"] == ""

    def test_日曜指定が月曜にずれても週をまたいで取りこぼさない(self):
        # 日曜(13日)の予定が月曜(14日)にずれる。14日はISO週が変わる日
        cfg = {"weekly_enabled": True, "weekly_rules": [["日", "09:00", "kabutaiw"]]}
        got = ok(cfg, datetime(2026, 12, 14, 9, 0))
        assert len(got) == 1 and got[0]["skip"] == ""

    def test_営業日判定が無ければそのまま動く(self):
        got = S.due_weekly(CFG, THU, set())
        assert len(got) == 1 and got[0]["skip"] == ""


class TestSkipReasons:
    def test_実行中はスキップして理由を残す(self):
        got = ok(CFG, THU, running=True)
        assert got[0]["skip"] == "ほかのジョブが実行中"

    def test_対応していないモードはスキップ(self):
        got = ok(CFG, THU, mode_ok=lambda m: False)
        assert "自動実行に対応していません" in got[0]["skip"]

    def test_書き間違いは黙って捨てない(self):
        cfg = {"weekly_enabled": True, "weekly_rules": [["ほ", "09:00", "kabutaiw"]]}
        got = ok(cfg, THU)
        assert len(got) == 1 and "曜日が読めません" in got[0]["skip"]

    def test_書き間違いの通知も一度だけ(self):
        cfg = {"weekly_enabled": True, "weekly_rules": [["ほ", "09:00", "kabutaiw"]]}
        fired = {ok(cfg, THU)[0]["key"]}
        assert ok(cfg, THU, fired) == []


class TestNextRun:
    def test_次の予定時刻を出す(self):
        got = S.next_weekly_at(CFG, datetime(2026, 12, 9, 10, 0), biz)
        assert got == datetime(2026, 12, 10, 9, 0)

    def test_過ぎていれば翌週(self):
        got = S.next_weekly_at(CFG, datetime(2026, 12, 10, 10, 0), biz)
        assert got == datetime(2026, 12, 17, 9, 0)

    def test_オフならNone(self):
        assert S.next_weekly_at(dict(CFG, weekly_enabled=False),
                                datetime(2026, 12, 9, 10, 0), biz) is None

    def test_日次と週次の早い方を返す(self):
        cfg = dict(CFG, trigger_enabled=True, trigger_times=["08:45"],
                   trigger_mode="batch")
        now = datetime(2026, 12, 9, 10, 0)       # 水曜10時
        # 翌木曜は 08:45(日次) のほうが 09:00(週次) より早い
        assert S.next_run_at(cfg, now, biz) == datetime(2026, 12, 10, 8, 45)

    def test_日次がオフでも週次は出る(self):
        got = S.next_run_at(CFG, datetime(2026, 12, 9, 10, 0), biz)
        assert got == datetime(2026, 12, 10, 9, 0)

    def test_週次がオフでも日次は出る(self):
        cfg = {"trigger_enabled": True, "trigger_times": ["08:45"]}
        assert S.next_run_at(cfg, datetime(2026, 12, 9, 10, 0), biz) == \
            datetime(2026, 12, 10, 8, 45)

    def test_両方オフならNone(self):
        assert S.next_run_at({}, datetime(2026, 12, 9, 10, 0), biz) is None


class TestSettings:
    def test_既定値(self):
        from core.settings import DEFAULT_SETTINGS
        assert DEFAULT_SETTINGS["weekly_enabled"] is False
        assert DEFAULT_SETTINGS["weekly_rules"] == []
        assert DEFAULT_SETTINGS["weekly_holiday"] == "shift"

    def test_設定画面に出る(self):
        from core.preferences import settings_fields
        found = {f["key"]: f for fs in settings_fields().values() for f in fs}
        assert found["weekly_holiday"]["kind"] == "choice"
        assert set(found["weekly_holiday"]["choices"]) == {"shift", "skip", "run"}
        for key in ("weekly_enabled", "weekly_rules", "weekly_holiday"):
            assert found[key]["help"], f"{key} の説明が無い"

    def test_正しい予定は保存できる(self):
        from core.preferences import validate_preferences
        got = validate_preferences({"weekly_rules": [["木曜", "9:00", "kabutaiw"]]})
        assert got["weekly_rules"] == [["木", "09:00", "kabutaiw"]]   # 形をそろえる

    def test_重複は1つにまとめる(self):
        from core.preferences import validate_preferences
        got = validate_preferences({"weekly_rules":
                                    [["木", "09:00", "kabutaiw"],
                                     ["Thursday", "9:00", "kabutaiw"]]})
        assert len(got["weekly_rules"]) == 1

    @pytest.mark.parametrize("bad", [
        [["ほ", "09:00", "kabutaiw"]],      # 曜日が違う
        [["木", "25:00", "kabutaiw"]],      # 時刻が違う
        [["木", "09:00", "nosuch"]],        # 知らないモード
        [["木", "09:00", "jpxquote"]],      # 銘柄指定が要るモード
        ["まるごと文字列"],
    ])
    def test_おかしい予定は保存前に止める(self, bad):
        from core.preferences import validate_preferences
        with pytest.raises(ValueError, match="週次トリガー"):
            validate_preferences({"weekly_rules": bad})

    def test_休業日の選択肢外は止める(self):
        from core.preferences import validate_preferences
        with pytest.raises(ValueError):
            validate_preferences({"weekly_holiday": "てきとう"})


class TestDailyUntouched:
    """日次トリガーの動きを変えていないこと（§7 既存機能を削除しない）。"""

    def test_日次はこれまでどおり動く(self):
        cfg = {"trigger_enabled": True, "trigger_times": ["15:30"], "trigger_mode": "batch"}
        got = S.due_triggers(cfg, datetime(2026, 12, 10, 15, 30), set(), is_business=biz)
        assert len(got) == 1 and got[0]["skip"] == "" and got[0]["mode"] == "batch"

    def test_週次をオンにしても日次は変わらない(self):
        cfg = {"trigger_enabled": True, "trigger_times": ["15:30"], "trigger_mode": "batch",
               "weekly_enabled": True, "weekly_rules": RULES}
        got = S.due_triggers(cfg, datetime(2026, 12, 10, 15, 30), set(), is_business=biz)
        assert len(got) == 1 and got[0]["mode"] == "batch"

    def test_日次と週次でkeyがぶつからない(self):
        cfg = {"trigger_enabled": True, "trigger_times": ["09:00"], "trigger_mode": "batch",
               "weekly_enabled": True, "weekly_rules": RULES}
        a = S.due_triggers(cfg, THU, set(), is_business=biz)[0]["key"]
        b = S.due_weekly(cfg, THU, set(), is_business=biz)[0]["key"]
        assert a != b

    def test_同じ時刻に両方動く(self):
        cfg = {"trigger_enabled": True, "trigger_times": ["09:00"], "trigger_mode": "batch",
               "weekly_enabled": True, "weekly_rules": RULES}
        fired = set()
        daily = S.due_triggers(cfg, THU, fired, is_business=biz)
        fired.update(d["key"] for d in daily)
        weekly = S.due_weekly(cfg, THU, fired, is_business=biz)
        assert len(daily) == 1 and len(weekly) == 1


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
