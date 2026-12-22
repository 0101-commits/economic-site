# -*- coding: utf-8 -*-
"""VKOSPI 기준일 — 수집일이 아니라 원천 날짜 또는 한국 증시의 최근 거래일(감사 2026-12-12).

네이버 시세 페이지 · investing.com · yfinance 폴백이 기준일에 `datetime.now(KST)`(수집일)를 적어,
토요일 런이면 12-11(금) 종가에 「2026-12-12」가 찍혔다. KRX(_krx_asof) · Stooq(마지막 봉 날짜)는 원천 날짜를 썼다.
오프라인 — 네트워크는 부르지 않는다.
"""
import os
import sys
import types
from datetime import datetime as _dt

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch_data as fd  # noqa: E402

_REAL_FETCH_YF = fd.fetch_yf

PAGE = '<em id="now_value">31.25</em><em id="change_value_and_rate"><span>0.5</span> +1.63%</em>'


def _freeze(monkeypatch, y, mo, d, h, mi=0):
    fixed = _dt(y, mo, d, h, mi, tzinfo=fd.KST)

    class _FrozenDT(_dt):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

    monkeypatch.setattr(fd, "datetime", _FrozenDT)


class _Resp:
    def __init__(self, text="", code=200):
        self.status_code, self.text, self.encoding = code, text, None


def _offline(monkeypatch, naver_page=None, yf=None, investing=None, daily=False):
    monkeypatch.setattr(fd, "KRX_API_KEY", "")
    monkeypatch.setattr(fd, "_toss_snapshot", lambda: {})          # 토스 달력 없음 → 거래일 목록(market_dates)
    monkeypatch.setattr(fd, "_naver_chart_history", lambda *a, **k: {})
    monkeypatch.setattr(fd, "_stooq_history", lambda *a, **k: {})
    monkeypatch.setattr(fd, "fetch_yf_history", lambda *a, **k: [])
    monkeypatch.setattr(fd, "_is_daily_run", lambda: daily)
    sess = types.SimpleNamespace(get=lambda url, **k: _Resp(naver_page, 200) if naver_page else _Resp("", 404))
    monkeypatch.setattr(fd, "_naver_session", lambda: sess)
    monkeypatch.setattr(fd, "requests", types.SimpleNamespace(
        get=lambda url, **k: _Resp(investing, 200) if investing else _Resp("", 403)))
    monkeypatch.setattr(fd, "fetch_yf", lambda sym: yf)


def test_naver_page_on_saturday_is_friday(monkeypatch):
    _freeze(monkeypatch, 2026, 12, 12, 15)            # 토 15:00 KST
    _offline(monkeypatch, naver_page=PAGE)
    vk = fd.fetch_vkospi()
    assert vk["source"].startswith("Naver") and vk["value"] == 31.25
    assert vk["as_of"] == "2026-12-11"


def test_yfinance_on_saturday_is_friday(monkeypatch):
    _freeze(monkeypatch, 2026, 12, 12, 9)
    _offline(monkeypatch, yf={"price": 30.1, "change": -1.2})
    vk = fd.fetch_vkospi()
    assert vk["source"] == "yfinance" and vk["as_of"] == "2026-12-11"


def test_yfinance_bar_date_wins_when_given(monkeypatch):
    _freeze(monkeypatch, 2026, 12, 14, 10)            # 월 10:00 — 거래일이지만 원천이 날짜를 주면 그것
    _offline(monkeypatch, yf={"price": 30.1, "change": -1.2, "as_of": "2026-12-11"})
    assert fd.fetch_vkospi()["as_of"] == "2026-12-11"


def test_investing_on_holiday_is_last_session(monkeypatch):
    _freeze(monkeypatch, 2026, 12, 25, 11)            # 성탄절(휴장) 금 11:00 → 12-24(목)
    _offline(monkeypatch, investing='<div data-test="instrument-price-last">29.80</div>', daily=True)
    vk = fd.fetch_vkospi()
    assert vk["source"].startswith("investing.com") and vk["as_of"] == "2026-12-24"


def test_trading_day_keeps_today_and_pre_open_is_previous(monkeypatch):
    _freeze(monkeypatch, 2026, 12, 14, 10)            # 월 장중 → 오늘
    _offline(monkeypatch, naver_page=PAGE)
    assert fd.fetch_vkospi()["as_of"] == "2026-12-14"
    _freeze(monkeypatch, 2026, 12, 14, 8, 30)         # 월 개장 전 → 직전 거래일(금)
    assert fd.fetch_vkospi()["as_of"] == "2026-12-11"


def test_yfinance_stale_bar_keeps_its_own_date(monkeypatch):
    """실제 fetch_yf 길 — Yahoo ^VKOSPI 일봉이 며칠 늦게 멈춰 있으면(마지막 봉 12-09) 기준일은 그 봉 날짜다.
    수집 시점의 최근 거래일(12-14)을 적으면 묵은 값이 오늘 값처럼 보인다(as-of 는 원천이 준 날짜만)."""
    import pandas as pd
    _freeze(monkeypatch, 2026, 12, 14, 10)            # 월 10:00 — 한국 장중
    _offline(monkeypatch)
    idx = pd.DatetimeIndex(["2026-12-08", "2026-12-09"]).tz_localize("Asia/Seoul")
    hist = pd.DataFrame({"Close": [31.0, 30.1]}, index=idx)

    class _Ticker:
        history_metadata = {}

        def __init__(self, sym):
            self.sym = sym

        def history(self, **k):
            return hist

    monkeypatch.setattr(fd, "fetch_yf", _REAL_FETCH_YF)                # _offline 이 바꿔 둔 것을 실제 함수로
    monkeypatch.setattr(fd, "yf", types.SimpleNamespace(Ticker=_Ticker))
    monkeypatch.setattr(fd.requests, "note", lambda *a, **k: None, raising=False)
    vk = fd.fetch_vkospi()
    assert vk["source"] == "yfinance" and vk["value"] == 30.1
    assert vk["as_of"] == "2026-12-09"
