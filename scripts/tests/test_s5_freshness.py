"""S5(2026-12-03) 신선도 개편: 발표 틈(gap) 판정 · 수익률 곡선 기준일 = 가장 오래된 만기."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import data_sla  # noqa: E402

MAP = {"미국 CPI (전월비)": "economicIndicators.us.cpi_us"}


def _data(read_ref="2026-10", hist_end="2026-10-01", act="+0.3%", ref="2026-11"):
    return {
        "economicIndicators": {"us": {"cpi_us": {
            "value": 1, "period": hist_end, "history": {hist_end: 1}, "read": {"ref": read_ref}}}},
        "economicCalendar": {"events": [{"name": "미국 CPI (전월비)", "act": act, "refPeriod": ref}]},
    }


def _item(d, path="economicIndicators.us.cpi_us"):
    h = data_sla.build_health(d, today=date(2026, 12, 11), cal_map=MAP)
    return {i["path"]: i for i in h["items"]}[path], h


def test_gap_when_calendar_act_is_newer_than_read_ref():
    it, h = _item(_data())
    assert it["gap"] == {"act": "2026-11", "read": "2026-10", "end": "2026-10"}
    assert h["summary"]["gap"] == 1


def test_no_gap_when_act_missing_or_same_period():
    assert "gap" not in _item(_data(act=""))[0]
    assert "gap" not in _item(_data(ref="2026-10"))[0]
    assert "gap" not in _item(_data(read_ref="2026-11", hist_end="2026-11-01"))[0]


def test_gap_falls_back_to_history_end_without_read():
    d = _data()
    d["economicIndicators"]["us"]["cpi_us"].pop("read")
    assert _item(d)[0]["gap"]["act"] == "2026-11"


def test_quarter_leaf_compares_quarters():
    d = _data(read_ref="2026-Q2", hist_end="2026-04-01", ref="2026-09")
    it, _ = _item(d)
    assert it["gap"]["act"] == "2026-Q3"


def test_curve_asof_is_oldest_tenor():
    node = {"series": [{"tenor": "2Y", "data": [{"date": "2026-12-03", "value": 1}]},
                       {"tenor": "10Y", "data": [{"date": "2026-12-01", "value": 1}]}]}
    assert data_sla._extract_asof(node) == date(2026, 12, 1)
    plain = {"items": [{"date": "2026-12-03"}, {"date": "2026-12-01"}]}
    assert data_sla._extract_asof(plain) == date(2026, 12, 3)     # 만기 칸 없는 묶음은 그대로 최신
