# -*- coding: utf-8 -*-
"""국가데이터처 보도자료 속보(갱신 속도 3단계). 본문은 2026-10~11월 실제 글에서 줄인 것."""
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch_data as fd  # noqa: E402
import kostat_flash as K  # noqa: E402

CPI = "<p>□ 11월 소비자물가지수는 전월대비 0.3% 하락, 전년동월대비 2.7% 상승</p> o 전월비는 전체 0.3% 하락 □ 식료품및에너지제외지수는 전월대비 0.1% 하락"
CPI_BOTH = "□ 10월 소비자물가지수는 전월대비 0.2%, 전년동월대비 2.8% 각각 상승 o 전월비는 □ 식료품"
JOB = "▣ 15~64세 고용률은 70.5%로 상승 ▣ 실업률은 2.0%로 0.2%p 하락 ○ 청년층 실업률은 4.8%로 ▣ 2026년 11월 취업자는 29,139천명으로 증가"
IND = "□ (생산) 전산업 생산은 광공업(-3.6%)*, 서비스업(-1.6%)** 등에서 생산이 줄어 전월대비 2.1% 감소 □ (소비) 소매판매는 판매가 줄어 전월대비 4.2% 감소 □ (투자)"
IND_TIGHT = "□(생산)전산업생산은 광공업(9.0%)*과 생산이 늘어 전월대비 3.0% 증가 □(소비)소매판매는 판매가 늘어 전월대비 3.6% 증가 □(투자)"


@pytest.mark.parametrize("kind,text,want", [
    ("소비자물가동향", CPI, {"mom": -0.3, "yoy": 2.7}),
    ("소비자물가동향", CPI_BOTH, {"mom": 0.2, "yoy": 2.8}),
    ("소비자물가동향", CPI_BOTH.replace("전월대비 0.2%", "전월대비 보합"), {"mom": 0.0, "yoy": 2.8}),
    ("고용동향", JOB, {"unemployment_kr": 2.0, "employed_kr": 29139.0}),
    ("산업활동동향", IND, {"ip_all_kr": -2.1, "retail_kr": -4.2}),
    ("산업활동동향", IND_TIGHT, {"ip_all_kr": 3.0, "retail_kr": 3.6}),
    ("산업활동동향", "모양이 바뀐 글", {}),
])
def test_parse(kind, text, want):
    assert K.parse(kind, text) == want


def test_cpi_rejected_when_mom_and_yoy_disagree():
    h = {"cpi_kr": {"202511": 117.2, "202610": 120.73}}
    assert K.values("소비자물가동향", {"mom": -0.3, "yoy": 2.7}, h, "202611") == {"cpi_kr": 120.36}
    assert K.values("소비자물가동향", {"mom": 0.3, "yoy": 2.7}, h, "202611") == {}


def test_missing_previous_month_is_not_guessed():
    assert K.values("산업활동동향", {"ip_all_kr": 1.0}, {"ip_all_kr": {"202608": 119.1}}, "202610") == {}


NOW = datetime(2026, 12, 30, 8, 20, tzinfo=K.KST)


def _data():
    leaf = lambda v: {"value": v, "period": "202610", "source": "ECOS", "history": {"202610": v}, "read": {"x": 1}}   # noqa: E731
    return {"economicIndicators": {"kr": {"ip_all_kr": leaf(120.3), "retail_kr": leaf(100.4)}},
            "economicCalendar": {"events": [{"iso": "2026-12-30", "dt": "12.30 08:00", "name": "한국 산업활동동향", "refPeriod": "2026-11", "act": ""}]}}


def _get(u):
    if "act=view" in u:
        return IND
    return '<a href="?act=view&list_no=9">2026년 11월 산업활동동향</a><a href="?act=view&list_no=9">2026년 11월 산업활동동향의 pdf파일</a>'


def test_apply_then_carry_then_official():
    d = _data()
    assert sorted(K.apply(d, None, _get, NOW, log=lambda *_: None)) == ["ip_all_kr", "retail_kr"]
    leaf = d["economicIndicators"]["kr"]["ip_all_kr"]
    assert (leaf["value"], leaf["period"], leaf["kind"]) == (117.8, "202611", "속보") and "read" not in leaf
    # 다음 런: 게시판을 다시 부르지 않고 잇는다
    d2 = _data()

    def boom(u):
        raise AssertionError("다시 불렀다")
    assert len(K.apply(d2, d, boom, NOW, log=lambda *_: None)) == 2
    # 통계가 오면 확정값 + 차이
    d3 = _data()
    d3["economicIndicators"]["kr"]["ip_all_kr"] = {"value": 117.9, "period": "202611", "source": "ECOS", "history": {"202610": 120.3, "202611": 117.9}}
    K.apply(d3, d2, _get, NOW, log=lambda *_: None)
    got = d3["economicIndicators"]["kr"]["ip_all_kr"]
    assert got["value"] == 117.9 and got["revised_from"] == {"kind": "속보", "value": 117.8, "diff": 0.1}


def test_not_before_release_and_missing_post():
    assert K.apply(_data(), None, _get, NOW.replace(hour=7, minute=59), log=lambda *_: None) == []
    assert K.apply(_data(), None, lambda u: "", NOW, log=lambda *_: None) == []


def test_press_value_does_not_fill_calendar_act(monkeypatch):
    d = _data()
    K.apply(d, None, _get, NOW, log=lambda *_: None)
    ev = d["economicCalendar"]["events"]

    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW
    monkeypatch.setattr(fd, "datetime", Fixed)
    fd.backfill_calendar_actuals(ev, d)
    assert not ev[0]["act"]
    d["economicIndicators"]["kr"]["ip_all_kr"].update(kind=None, source="ECOS")     # 확정값이면 종전처럼 채운다
    fd.backfill_calendar_actuals(ev, d)
    assert ev[0]["act"] == "-2.1%"


CN = ("In November 2026, China’s Consumer Price Index (CPI) increased by 0.6% year on year. Specifically, the price index in urban areas increased by 0.7%. "
      "From January to November, on average, China’s CPI increased by 0.9% year on year.")


def test_china_cpi():
    assert K.parse_cn(CN, 2026, 11) == 0.6
    assert K.parse_cn(CN.replace("increased by 0.6%", "decreased by 0.2%"), 2026, 11) == -0.2
    assert K.parse_cn(CN.replace("increased by 0.6%", "remained unchanged"), 2026, 11) == 0.0
    assert K.parse_cn(CN, 2026, 10) is None
    leaf = {"value": 0.7, "period": "2026-10-01", "source": "OECD", "history": {"2026-10-01": 0.7}}
    get = lambda u: CN if u.endswith(".html") else '<a href="./202612/t20261210_1.html">11.Consumer Price Index in November 2026</a>'     # noqa: E731
    now = datetime(2026, 12, 10, 11, 10, tzinfo=K.KST)
    d = {"economicIndicators": {"cn": {"cpi_cn": dict(leaf)}}}
    assert K.apply_cn(d, None, get, now, log=lambda *_: None)
    got = d["economicIndicators"]["cn"]["cpi_cn"]
    assert (got["value"], got["period"], K.is_press(got)) == (0.6, "2026-11-01", True)
    assert not K.apply_cn({"economicIndicators": {"cn": {"cpi_cn": dict(leaf)}}}, None, get, now.replace(day=5), log=lambda *_: None)
