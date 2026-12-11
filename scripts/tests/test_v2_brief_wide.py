"""브리핑 아침 · 점심 · 마감 넓은 그림(2:1)과 정확성 T1~T4 · D5(2026-12-11 명세 · 사용자 결정 D1~D5).

그림 글자 하한은 카톡 말풍선 폭(약 270칸) 기준으로 다시 셈한다 — 화면 글자 높이 = 원본 px × 270 ÷ 그림 폭 ≥ 9px,
그리고 시험 발송(P0) 뒤 정한 하한: 800 폭 기준 34px(띠 · 칸 이름 · 보조 줄), 큰 숫자 52px(칸이 좁으면 줄이되 하한 위).
"""
import copy
import datetime as dt
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import nyse_calendar  # noqa: E402
import send_kakao_digest as k  # noqa: E402
from alerts_v2.context import KST, Context  # noqa: E402


@pytest.fixture(scope="module")
def real_ctx():
    return Context.load(now=dt.datetime.now(KST))


# ---------- T2 미국 10년 = 발송 직전 값 + 날짜 ----------
def test_live_tnx_reaches_strip_with_its_date(real_ctx):
    """apply_live_quotes 가 심은 ^TNX 오버레이(값 · bp · 봉 날짜)가 띠로 옮겨져 브리핑이 읽는다. 날짜를 모르면 옮기지 않는다."""
    ctx = copy.copy(real_ctx)
    ctx._strip = dict(real_ctx._strip)
    ctx.data = dict(real_ctx.data)
    base = dict(ctx.strip("us10y") or {"asOf": "2026-12-08", "value": 5.01, "change": 0.0, "unit": "%"})
    ctx._strip[ctx.rid("us10y")] = dict(base, asOf="2026-12-08")
    ctx.data["_liveTiles"] = {"US10Y": {"value": 4.987, "change": -3, "asOf": None}}
    assert ctx.apply_live_tiles() == [] and ctx.strip("us10y")["asOf"] == "2026-12-08"
    ctx.data["_liveTiles"] = {"US10Y": {"value": 4.987, "change": -3, "asOf": "2026-12-09"}}
    assert ctx.apply_live_tiles() == ["us10y"]
    s = ctx.strip("us10y")
    assert s["asOf"] == "2026-12-09" and s["value"] == 4.987 and abs(s["change"] + 0.03) < 1e-9


def test_apply_live_quotes_records_tnx_bar_day(monkeypatch):
    monkeypatch.setattr(k, "_yahoo_live_quote", lambda sym: (5.0, -0.6) if sym == "^TNX" else None)
    monkeypatch.setitem(k._LIVE_DAY, "^TNX", "2026-12-09")
    d = {}
    k.apply_live_quotes(d)
    t = d["_liveTiles"]["US10Y"]
    assert t["asOf"] == "2026-12-09" and t["value"] == 5.0 and t["change"] == -3


# ---------- T3 미국 휴장 이름 ----------
def test_nyse_holiday_names():
    assert nyse_calendar.holiday_name(dt.date(2026, 11, 26)) == "추수감사절"
    assert nyse_calendar.holiday_name(dt.date(2026, 12, 25)) == "성탄절"
    assert nyse_calendar.holiday_name(dt.date(2026, 11, 27)) is None
    for y in (2025, 2026, 2027):                        # 이름 표와 휴장일 집합이 같은 규칙
        assert set(nyse_calendar.holiday_names(y)) == nyse_calendar.holidays(y)
