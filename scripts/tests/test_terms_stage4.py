"""용어 정제 4단계(2026-12-04) — 이름 · 날짜 · 꼬리표 · AI 요약 검사 시험."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "alerts_v2"))

KST = dt.timezone(dt.timedelta(hours=9))


def test_period_ko_titles():
    from alerts_v2.judges_flow_cal import _period_ko
    today = dt.date(2026, 12, 4)
    assert _period_ko("2026-10", today) == "10월"
    assert _period_ko("202610", today) == "10월"
    assert _period_ko("2026-10-01", today) == "10월"
    assert _period_ko("2026Q3", today) == "3분기"
    assert _period_ko("2026-Q3", today) == "3분기"
    assert _period_ko("2025-12", today) == "25년 12월"
    assert _period_ko("2026-12-04", today) == "2026-12-04"   # 일간은 그대로


def test_reg_name_country_prefix():
    from alerts_v2.judges_flow_cal import _reg_name
    assert _reg_name("us", {"short": "실업률"}, "x") == "미국 실업률"
    assert _reg_name("kr", {"short": "한국 기준금리"}, "x") == "한국 기준금리"
    assert _reg_name("uk", {"label": "GDP 성장률"}, "x") == "영국 GDP 성장률"


def test_ai_market_day_uses_spot_time_and_market_calendar():
    import ai_briefing as ab
    assert ab._market_day("KOSPI", "2026-12-04T10:26:19+09:00") == "2026-12-04"
    assert ab._market_day("SP500", "2026-12-04T06:39:21+09:00") == "2026-12-03"   # 뉴욕 12/3 장
    assert ab._market_day("KOSPI", "garbage") is None


def test_ai_banned_causal_translationese_and_name_variants():
    import ai_briefing as ab
    for w in ("때문에", "에 의해", "원/달러", "달러원", "공포탐욕"):
        assert w in ab.BRIEF_BANNED
    assert "S&P500" not in ab.BRIEF_BANNED    # 근거 목록의 이름 그대로 쓴다


def test_kr_last_traded_day_before_open():
    import fetch_data as fd
    assert fd._kr_last_traded_day(dt.datetime(2026, 12, 7, 8, 0, tzinfo=KST)) == "2026-12-04"   # 월요일 개장 전 = 금요일
    assert fd._md_ko("2026-12-03") == "12/3"


def test_duplicate_names():
    import build_bundles as bb
    rows = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
    assert bb.duplicate_names(rows, {"a": ("X", ""), "b": ("X", ""), "c": ("Y", "")}) == {"X": ["a", "b"]}


def test_oni_season_ko():
    import one_liners as ol
    assert ol._oni_season_ko("ASO 2026") == "2026년 8~10월"
    assert ol._oni_season_ko("DJF 2026") == "2026년 12~2월"
