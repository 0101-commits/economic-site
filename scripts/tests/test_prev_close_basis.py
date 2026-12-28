#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""시세 등락률의 기준값 = 일봉 직전 종가 · 국내 지수 기준일(as_of) 줄 세우기 (2026-12-12 점검 묶음 1).

· 금이 +1.94%(실제 −0.06%), 코스피가 −5.70%(공식 −5.36%)로 떴다 — Yahoo fast_info.previous_close 는 1주치 1시간 봉을
  날짜로 묶은 값이라 정산가 · 공식 종가가 아니었다. 저장되는 등락률은 마지막 두 일봉으로 잰 값과 같아야 한다.
· 12-11(금) 장 마감 뒤 커밋마다 코스피가 −5.70 · +1.71 · −5.36% 로 바뀌었다 — 하루 앞(12-10) KRX 값이 새 값을 덮었다.
  더 오래된 기준일 값은 새 값을 덮지 못하고, 장 밖에서는 그 거래일 마감 값 하나만 잇는다.
· AI 요약이 12-10 값에 이력 끝 날짜를 붙여 「12/11(금) 상승 마감」이라고 썼다 — 날짜는 그 값의 것만.

자료 파일(data.json)을 읽지 않는다 — 고정 값으로만 잰다."""
import copy
import datetime as dt
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ai_briefing as ab  # noqa: E402
import fetch_data as fd  # noqa: E402
import merge_newer  # noqa: E402

KST = fd.KST

# 2026-12-11(금) 실측 — (직전 일봉 종가, 마지막 일봉 종가, fast_info.previous_close(틀린 기준))
BARS = {
    "^KS11":    ("Asia/Seoul",       5351.09, 5064.32, 5370.67),    # 공식 −5.36% ↔ −5.70%
    "^KQ11":    ("Asia/Seoul",       733.79,  707.88,  735.00),     # 공식 −3.53%
    "GC=F":     ("America/New_York", 3745.8,  3743.7,  3672.5),     # −0.06% ↔ +1.94%
    "SI=F":     ("America/New_York", 50.0,    49.305,  48.68),      # −1.39%
    "CL=F":     ("America/New_York", 81.91,   77.20,   79.81),      # −5.75% ↔ −3.27%
    "USDKRW=X": ("Europe/London",    1480.0,  1477.5,  1470.0),
}
_OTHER = ("^GSPC", "^IXIC", "^SOX", "EURUSD=X", "USDJPY=X", "EURKRW=X",
          "HG=F", "NG=F", "ZW=F", "ZC=F", "ZS=F")
for _i, _s in enumerate(_OTHER):                                   # 경량 런이 묻는 나머지 — 서로 다른 등락
    BARS[_s] = ("America/New_York", 100.0 + _i, 101.0 + _i * 1.5, 90.0)


class FakeTicker:
    """yfinance Ticker 대역 — 일봉 표(history)만 준다. fast_info 를 읽으면 실패한다(틀린 기준이라 쓰지 않아야 한다)."""

    def __init__(self, sym, days=("2026-12-10", "2026-12-11"), closes=None):
        tz, prev, last, _ = BARS[sym]
        self.tz, self.days = tz, list(days)
        self.closes = list(closes) if closes is not None else [prev, last]
        self.history_metadata = {"regularMarketTime": dt.datetime(2026, 12, 11, 11, 5, 40, tzinfo=dt.timezone.utc)}

    @property
    def fast_info(self):
        raise AssertionError("fast_info 는 등락률 기준으로 쓰지 않는다")

    def history(self, period=None, interval=None, auto_adjust=None, **kw):
        if interval == "30m":                                    # 원화 환율의 기준 = 앞 평일 15:30(KST)에 끝나는 30분봉
            return pd.DataFrame({"Close": [self.closes[-2]]}, index=pd.DatetimeIndex([pd.Timestamp("2026-12-10 15:00", tz="Asia/Seoul")]))
        assert interval == "1d"
        idx = pd.DatetimeIndex([pd.Timestamp(d).tz_localize(self.tz) for d in self.days])
        return pd.DataFrame({"Close": self.closes}, index=idx)


def _pct(prev, last):
    return round((last / prev - 1) * 100, 2)


@pytest.fixture
def fake_yahoo(monkeypatch):
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(s))


# ── 1. 등락률 = 마지막 두 일봉 ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("sym", ["^KS11", "GC=F", "SI=F", "CL=F", "USDKRW=X"])
def test_fetch_yf_change_is_last_two_daily_bars(fake_yahoo, sym):
    _, prev, last, fast_prev = BARS[sym]
    q = fd.fetch_yf(sym)
    assert q["price"] == round(last, 2)
    assert q["change"] == _pct(prev, last)
    assert q["change"] != _pct(fast_prev, last)                     # 종전 기준(fast_info.previous_close)이 아니다


def test_kospi_dec11_is_official_minus_5_36(fake_yahoo):
    q = fd.fetch_yf("^KS11")
    assert (q["price"], q["change"], q["as_of"]) == (5064.32, -5.36, "2026-12-11")
    assert "as_of" not in fd.fetch_yf("GC=F")                        # 기준일 칸은 국내 지수만


def test_kr_index_with_missing_previous_bar_is_not_guessed(monkeypatch):
    """개장 무렵 Yahoo 가 전일 봉을 빼면 앞 봉은 그저께 종가 — 국내 지수는 등락률을 비운다(가짜 등락률보다 비움)."""
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(s, days=("2026-12-09", "2026-12-11")))
    assert fd.fetch_yf("^KS11") is None
    assert fd.fetch_yf("GC=F")["change"] == _pct(3745.8, 3743.7)    # 선물 · 환율은 Yahoo 일봉 경계를 그대로 쓴다


def test_nan_and_single_bar(monkeypatch):
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(s, days=("2026-12-10", "2026-12-11", "2026-12-12"),
                                                             closes=[3745.8, 3743.7, float("nan")]))
    assert fd.fetch_yf("GC=F")["change"] == _pct(3745.8, 3743.7)    # 빈 오늘 봉은 버린다
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(s, days=("2026-12-11",), closes=[3743.7]))
    assert fd.fetch_yf("GC=F") is None                              # 봉 하나로는 등락률을 모른다


def _prev_data():
    """직전 빌드 — 잎마다 직전 일봉 종가 · 엉뚱한 등락률(경량 런이 고쳐야 한다). 코스피 · 코스닥은 하루 앞 거래일 잎."""
    def leaf(sym, key="price"):
        return {key: BARS[sym][1], "change": 9.99}
    d = {"lastUpdated": "2026-12-11T15:00:00+09:00",
         "indices": {k: leaf(s) for k, s in fd._LIGHT_INDICES},
         "fx": {k: leaf(s, "rate") for k, s in fd._LIGHT_FX},
         "commodities": {k: leaf(s) for k, s in fd._LIGHT_COMMODITIES}}
    for k in ("KOSPI", "KOSDAQ"):
        d["indices"][k].update(as_of="2026-12-10", srcAt="2026-12-10T15:30:00+09:00")
    return d


def test_light_run_stores_change_of_last_two_daily_bars(monkeypatch, fake_yahoo):
    """경량 런이 저장한 지수 · 환율 · 원자재 등락률 = 마지막 두 일봉으로 잰 값(±0.05%p). 종전엔 5분마다 틀린 기준으로 덮었다."""
    prev = _prev_data()
    monkeypatch.setattr(fd, "_load_prev_data", lambda *a, **k: prev)
    monkeypatch.setattr(fd, "_light_toss", lambda data: 0)
    d, n = fd.build_light_data()
    assert n >= len(fd._LIGHT_INDICES) + len(fd._LIGHT_FX) + len(fd._LIGHT_COMMODITIES)
    for group, pairs in (("indices", fd._LIGHT_INDICES), ("fx", fd._LIGHT_FX), ("commodities", fd._LIGHT_COMMODITIES)):
        for key, sym in pairs:
            _, p, last, _ = BARS[sym]
            assert abs(d[group][key]["change"] - _pct(p, last)) <= 0.05, (group, key, d[group][key])
    assert d["indices"]["KOSPI"]["as_of"] == "2026-12-11"


def test_light_run_keeps_same_contract_from_second_source(monkeypatch, fake_yahoo):
    """경량 런도 월물이 어긋난 원자재는 둘째 원천 값을 쓴다 — 풀 런이 바로잡은 값을 5분마다 되덮지 않게."""
    prev = _prev_data()
    monkeypatch.setattr(fd, "_load_prev_data", lambda *a, **k: prev)
    monkeypatch.setattr(fd, "_light_toss", lambda data: 0)
    y = fd.fetch_yf("CL=F")
    good = {"price": round(y["base"] * 1.05, 2), "change": round(y["change"] + 5, 2), "base": y["base"],
            "srcAt": "2026-12-11T23:00:00+09:00", "source": "CNBC", "baseDate": y["baseDate"]}
    monkeypatch.setattr(fd, "_cnbc_second", lambda: {"WTI": good})
    d, _ = fd.build_light_data()
    assert (d["commodities"]["WTI"]["change"], d["commodities"]["WTI"]["source"]) == (good["change"], "CNBC")
    assert "source" not in d["commodities"]["Gold"]


# 2026-12-11 실측 Yahoo 환율 일봉(런던 날짜). 원·달러만 토요일(12-12) 봉이 있다 — 다리마다 마지막 두 봉의 세션이 다르다.
FX_DEC11 = {
    "USDKRW=X": (("2026-12-11", "2026-12-12"), (1325.91, 1323.7)),     # −0.17%
    "EURUSD=X": (("2026-12-10", "2026-12-11"), (1.0892, 1.0763)),
    "USDJPY=X": (("2026-12-10", "2026-12-11"), (161.094, 161.56)),     # +0.29%
    "EURKRW=X": (("2026-12-10", "2026-12-11"), (1434.03, 1428.44)),    # −0.39%
    "JPYKRW=X": (("2026-12-10", "2026-12-11"), (8.1756, 8.2061)),      # +0.37% — 이력(history.fx.JPYKRW)도 이 쌍의 일봉
}


class FxTicker(FakeTicker):
    def __init__(self, sym):
        days, closes = FX_DEC11[sym]
        self.tz, self.days, self.closes = "Europe/London", list(days), list(closes)
        self.history_metadata = {"regularMarketTime": dt.datetime(2026, 12, 11, 21, 59, tzinfo=dt.timezone.utc)}


def test_fx_five_pairs_change_is_last_two_daily_bars(monkeypatch):
    """환율 5종 — 저장된 등락률 = 그 쌍 Yahoo 값의 기준 대비(원화 쌍 = 앞 평일 15:30, 그 밖 = 앞 일봉, ±0.05%p). 엔·원을 다리 등락률의 차(원·달러 −0.17 − 달러·엔 +0.29
    = −0.46%)로 두면 두 다리의 세션이 어긋나(원·달러만 토요일 봉) 방향이 뒤집힌다(실제 +0.37%, 점검 「엔·원 방향 뒤집힘」)."""
    pct = lambda s: _pct(*FX_DEC11[s][1])
    prev = {"lastUpdated": "2026-12-12T09:00:00+09:00", "indices": {}, "commodities": {},
            "fx": {"USDKRW": {"rate": 1325.91, "change": 9.99}, "EURUSD": {"rate": 1.0793, "change": 9.99},
                   "USDJPY": {"rate": 161.094, "change": 9.99}, "EURKRW": {"rate": 1434.03, "change": 9.99},
                   # 풀 런이 남긴 값 = 다리 차(−0.17 − 0.29)
                   "JPYKRW": {"rate": 8.2306, "change": round(pct("USDKRW=X") - pct("USDJPY=X"), 2)}}}
    monkeypatch.setattr(fd, "_LIGHT_INDICES", ())
    monkeypatch.setattr(fd, "_LIGHT_COMMODITIES", ())
    monkeypatch.setattr(fd, "_load_prev_data", lambda *a, **k: prev)
    monkeypatch.setattr(fd, "_light_toss", lambda data: 0)
    monkeypatch.setattr(fd.yf, "Ticker", FxTicker)
    fx = fd.build_light_data()[0]["fx"]
    for key, sym in (("USDKRW", "USDKRW=X"), ("EURUSD", "EURUSD=X"), ("USDJPY", "USDJPY=X"),
                     ("EURKRW", "EURKRW=X"), ("JPYKRW", "JPYKRW=X")):
        assert abs(fx[key]["change"] - pct(sym)) <= 0.05, (key, fx[key], pct(sym))
    assert fx["JPYKRW"]["rate"] == round(1323.7 / 161.56, 4)            # 값은 그대로 교차값(소수 4자리) — 등락률만 그 쌍의 일봉


def test_fx_cross_jpykrw_change_from_its_own_bars():
    """풀 런 — 엔·원 등락률은 다리 차로 먼저 채운 뒤 _fx_cross 가 그 쌍의 등락률로 바꾼다. 값이 교차값과 5% 넘게 다르거나(다른 심볼) 못 받으면 비운다."""
    fxd = {"USDKRW": {"rate": 1323.7, "change": -0.17}, "USDJPY": {"rate": 161.56, "change": 0.29},
           "JPYKRW": {"rate": 1.0, "change": -0.46}}
    fd._fx_cross(fxd, None, {"price": 8.21, "change": 0.37})
    assert fxd["JPYKRW"]["change"] == 0.37 and fxd["JPYKRW"]["rate"] == round(1323.7 / 161.56, 4)
    fxd["JPYKRW"]["change"] = -0.46
    fd._fx_cross(fxd, None, {"price": 0.82, "change": 0.37})              # 100엔 단위 등 엉뚱한 값 → 비움
    assert fxd["JPYKRW"]["change"] is None
    fxd["JPYKRW"]["change"] = -0.46
    fd._fx_cross(fxd, None, None)
    assert fxd["JPYKRW"]["change"] is None


class EveningOil(FakeTicker):
    """미 동부 18시 뒤 — 당일 일봉이 새 거래일 값으로 덮이고, 정산가는 1일 조회의 chartPreviousClose 에만 있다(2026-12-22 실측)."""

    def __init__(self, settle=84.34):
        self.tz, self.days, self.closes, self.settle = "America/New_York", ["2026-12-21", "2026-12-22"], [81.94, 84.24], settle
        self.history_metadata = {"regularMarketTime": dt.datetime(2026, 12, 22, 23, 20, tzinfo=dt.timezone.utc)}

    def history(self, period=None, interval=None, auto_adjust=None, **kw):
        self.history_metadata["chartPreviousClose"] = self.settle if period == "1d" else 71.0
        return super().history(period=period, interval=interval)


def test_empty_last_bar_takes_last_trade_not_yesterday(monkeypatch):
    """당일 봉이 비어 온 지수 — 값은 메타의 마지막 체결, 기준은 앞 거래일 종가(2026-12-22 항셍 실측)."""
    class Hsi(FakeTicker):
        def __init__(self):
            self.tz, self.days, self.closes = "Asia/Hong_Kong", ["2026-12-18", "2026-12-21"], [22006.64, 22214.80]
            self.history_metadata = {"regularMarketPrice": 22230.68}
    monkeypatch.setattr(fd, "_yf_src_at", lambda t, now=None: "2026-12-22T17:08:28+09:00")
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: Hsi())
    got = fd.fetch_yf("^HSI")
    assert (got["price"], got["change"], got["baseDate"]) == (22230.68, 0.07, "2026-12-21")


def test_futures_evening_uses_settlement_not_two_days(monkeypatch):
    monkeypatch.setattr(fd, "_yf_src_at", lambda t, now=None: "2026-12-23T08:20:00+09:00")
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: EveningOil())
    got = fd.fetch_yf("CL=F")
    assert (got["change"], got["base"], got["baseDate"]) == (-0.12, 84.34, "2026-12-22")   # 두 봉 규칙이면 +2.81%
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: EveningOil(settle=None))
    assert fd.fetch_yf("CL=F") is None                                                      # 정산가를 모르면 지어내지 않는다


def test_futures_evening_with_old_contract_bar_keeps_bar_basis(monkeypatch):
    """새 일봉이 비어 옛 만기 값이 남은 선물 — 새 만기 정산가로 나누지 않고 같은 일봉의 앞 종가를 쓴다(2026-12-28 알루미늄, 쌀 실측)."""
    class Old(EveningOil):
        def __init__(self, closes, live, settle):
            super().__init__(settle)
            self.days, self.closes = ["2026-12-23", "2026-12-24"], closes
            self.history_metadata["regularMarketPrice"] = live
    monkeypatch.setattr(fd, "_yf_src_at", lambda t, now=None: "2026-12-28T08:20:00+09:00")
    for closes, live, settle, change in (([2756.25, 2735.5], 2644.5, 2644.5, -0.75), ([19.37, 19.58], 19.955, 20.06, 1.08)):
        monkeypatch.setattr(fd.yf, "Ticker", lambda s, a=(closes, live, settle): Old(*a))
        got = fd.fetch_yf("ALI=F")
        assert (got["change"], got["baseDate"]) == (change, "2026-12-23")
    # 끝 일봉이 지금 값이면(일요일 저녁, 금요일 봉이 덮인 때) 종전처럼 정산가가 기준이다
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: Old([80.0, 81.29], 81.29, 80.93))
    assert fd.fetch_yf("CL=F")["base"] == 80.93


# ── 2. 국내 지수 — 더 오래된 기준일은 덮지 못하고, 장 밖에서는 마감 값 하나만 ────────────────────────
FINAL = {"price": 5064.32, "change": -5.36, "as_of": "2026-12-11", "srcAt": "2026-12-11T20:15:00+09:00"}   # 네이버 마감 뒤 값


def _light_kospi(monkeypatch, node, in_session, ticker):
    prev = {"lastUpdated": "2026-12-11T20:15:00+09:00", "indices": {"KOSPI": copy.deepcopy(node)}}
    monkeypatch.setattr(fd, "_LIGHT_INDICES", (("KOSPI", "^KS11"),))
    monkeypatch.setattr(fd, "_LIGHT_FX", ())
    monkeypatch.setattr(fd, "_LIGHT_COMMODITIES", ())
    monkeypatch.setattr(fd, "_fx_cross", lambda *a, **k: None)
    monkeypatch.setattr(fd, "_load_prev_data", lambda *a, **k: prev)
    monkeypatch.setattr(fd, "_light_toss", lambda data: 0)
    monkeypatch.setattr(fd, "_kr_in_session", lambda now=None: in_session)
    monkeypatch.setattr(fd.yf, "Ticker", ticker)
    return fd.build_light_data()[0]["indices"]["KOSPI"]


def test_light_run_keeps_kr_close_outside_session(monkeypatch):
    """장 밖 — 잎이 이미 12-11 마감 값이면 Yahoo 값(기준이 조금 다른 값)으로 다시 덮지 않는다."""
    other = lambda s: FakeTicker(s, closes=[5347.69, 5064.32])       # 같은 날 다른 기준(−5.30%)
    assert _light_kospi(monkeypatch, FINAL, False, other) == FINAL


def test_light_run_replaces_midsession_value_after_close(monkeypatch):
    """장 밖이어도 잎이 장중 값(15:30 전 시각)이면 마감 값으로 바꾼다 — 장중 값이 굳지 않게."""
    mid = dict(FINAL, price=5100.0, change=-4.69, srcAt="2026-12-11T14:00:00+09:00")
    got = _light_kospi(monkeypatch, mid, False, lambda s: FakeTicker(s))
    assert (got["price"], got["change"], got["as_of"]) == (5064.32, -5.36, "2026-12-11")


def test_light_run_never_writes_older_session_over_newer(monkeypatch):
    """장중이어도 Yahoo 가 아직 오늘 봉을 안 냈으면(어제 날짜 값) 오늘 값을 덮지 않는다."""
    today = dict(FINAL, as_of="2026-12-14", price=5100.0, change=0.71, srcAt="2026-12-14T09:03:00+09:00")
    assert _light_kospi(monkeypatch, today, True, lambda s: FakeTicker(s)) == today


def test_light_run_takes_new_session_outside_hours(monkeypatch):
    """새 거래일 값은 장 밖에서도 받는다(직전 잎이 12-10 마감 값 · Yahoo 가 12-11 마감 값)."""
    old = dict(FINAL, price=5351.09, change=1.71, as_of="2026-12-10", srcAt="2026-12-10T15:30:00+09:00")
    got = _light_kospi(monkeypatch, old, False, lambda s: FakeTicker(s))
    assert (got["price"], got["change"], got["as_of"]) == (5064.32, -5.36, "2026-12-11")


def test_krx_previous_session_value_is_rejected():
    """KRX 는 그날 확정치를 다음 날 아침에 낸다 — 12-12 07:07 런이 받은 12-10 값(+1.71%)은 최근 거래일(12-11) 값이 아니다."""
    assert fd._krx_index_leaf({"price": 5351.09, "change": 1.71, "as_of": "2026-12-10"}, "2026-12-11", "KOSPI") is None
    assert fd._krx_index_leaf(None, "2026-12-11", "KOSPI") is None
    leaf = fd._krx_index_leaf({"price": 5064.32, "change": -5.36, "as_of": "2026-12-11"}, "2026-12-11", "KOSPI")
    assert leaf == {"price": 5064.32, "change": -5.36, "as_of": "2026-12-11", "srcAt": "2026-12-11T15:30:00+09:00"}
    assert fd._kr_leaf_final(leaf, "2026-12-11")                     # 확정치 = 그날 마감 값


@pytest.fixture
def no_snapshot(monkeypatch):
    monkeypatch.setattr(fd, "_toss_snapshot", lambda *a, **k: {})


SAT = dt.datetime(2026, 12, 12, 7, 7, tzinfo=KST)                     # 토요일 아침 — 최근 거래일 12-11
FRI_DAY = dt.datetime(2026, 12, 11, 10, 0, tzinfo=KST)               # 금요일 장중


def test_in_session_window(no_snapshot):
    assert fd._kr_in_session(FRI_DAY)
    assert not fd._kr_in_session(SAT)
    assert not fd._kr_in_session(dt.datetime(2026, 12, 11, 8, 59, tzinfo=KST))
    assert not fd._kr_in_session(dt.datetime(2026, 12, 11, 16, 0, tzinfo=KST))


def test_carry_last_session_close_outside_hours(no_snapshot):
    prev = {"indices": {"KOSPI": dict(FINAL)}}
    kept = fd._kr_index_carry(prev, "KOSPI", SAT)
    assert kept == FINAL and kept is not prev["indices"]["KOSPI"]
    assert fd._kr_index_carry(prev, "KOSPI", FRI_DAY) is None        # 장중엔 새로 받는다
    for bad in (dict(FINAL, as_of="2026-12-10"),                       # 지난 거래일 값
                dict(FINAL, stale=True),                               # 되살린 값
                dict(FINAL, change=None),
                dict(FINAL, srcAt="2026-12-11T14:00:00+09:00"),        # 장중 값
                {k: v for k, v in FINAL.items() if k != "srcAt"}):     # 시각을 모름
        assert fd._kr_index_carry({"indices": {"KOSPI": bad}}, "KOSPI", SAT) is None, bad


def test_merge_keeps_newer_session_leaf():
    """풀 런(strict) · 재시도 병합 — 기준일이 더 새 잎이 이긴다(코스피 · 코스닥은 원천 시각을 비교하지 않으므로 날짜가 유일한 잣대)."""
    krx_old = {"price": 5351.09, "change": 1.71, "as_of": "2026-12-10", "srcAt": "2026-12-10T15:30:00+09:00"}
    run, origin = {"indices": {"KOSPI": dict(krx_old)}}, {"indices": {"KOSPI": dict(FINAL)}}
    assert merge_newer.keep_newer_leaves(run, origin, "full", strict=True) == [("indices", "KOSPI")]
    assert run["indices"]["KOSPI"] == FINAL
    run, origin = {"indices": {"KOSPI": dict(FINAL)}}, {"indices": {"KOSPI": dict(krx_old)}}
    assert merge_newer.keep_newer_leaves(run, origin, "full", strict=True) == []


def test_naver_value_carries_session_date(monkeypatch):
    import types
    q = {"live": True, "value": 5064.32, "changePct": -5.36, "prevClose": 5351.09, "asOf": "2026-12-11T20:15:00+09:00"}
    monkeypatch.setitem(sys.modules, "naver_realtime", types.SimpleNamespace(quote=lambda t: q))
    d = {"indices": {"KOSPI": {"price": 5064.32, "change": None, "stale": True, "staleSince": "2026-12-11"}}}
    fd._apply_naver_kr_indices(d)
    k = d["indices"]["KOSPI"]
    assert (k["change"], k["as_of"], k["srcAt"]) == (-5.36, "2026-12-11", "2026-12-11T20:15:00+09:00") and "stale" not in k
    newer = {"price": 5100.0, "change": 0.71, "as_of": "2026-12-14"}
    d = {"indices": {"KOSPI": dict(newer)}}
    fd._apply_naver_kr_indices(d)
    assert d["indices"]["KOSPI"] == newer                            # 더 새 기준일 값은 덮지 않는다


# ── 3. AI 요약의 기준일 = 그 값의 날짜만 ──────────────────────────────────────────────────────
class _Sat(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return SAT


def _brief(kospi):
    return {"lastUpdated": SAT.isoformat(), "indices": {"KOSPI": kospi},
            "history": {"indices": {"KOSPI": [{"date": "2026-12-10", "close": 5351.09},
                                              {"date": "2026-12-11", "close": 5064.32}]}}}


def test_brief_date_comes_from_value_not_history_end(monkeypatch):
    """12-10 값(날짜 칸 없음)에 이력 끝 12-11 을 붙여 「12/11(금) 상승 마감」이라고 썼다 — 날짜를 모르면 비운다."""
    monkeypatch.setattr(ab, "datetime", _Sat)
    d = _brief({"price": 5351.09, "change": 1.71})
    snap = ab.build_snapshot(d)
    assert "기준일" not in snap["KOSPI"]
    src = ab.build_sources(d, snap, SAT)
    assert "at" not in next(s for s in src if s.get("_key") == "KOSPI")


def test_brief_date_is_value_as_of(monkeypatch):
    monkeypatch.setattr(ab, "datetime", _Sat)
    d = _brief({"price": 5351.09, "change": 1.71, "as_of": "2026-12-10"})
    snap = ab.build_snapshot(d)
    assert snap["KOSPI"]["기준일"] == "12/10(목)"
    assert next(s for s in ab.build_sources(d, snap, SAT) if s.get("_key") == "KOSPI")["at"] == "12/10(목)"
    d = _brief(dict(FINAL))
    assert ab.build_snapshot(d)["KOSPI"]["기준일"] == "12/11(금)"


@pytest.mark.parametrize("sym,days,want", [
    ("^N225", ("2026-12-18", "2026-12-22"), None),              # 12-21(월) 봉이 행째 빠짐 — 이틀치 등락을 내지 않는다
    ("^N225", ("2026-12-21", "2026-12-22"), "2026-12-21"),
    ("^GSPC", ("2026-12-24", "2026-12-28"), "2026-12-24"),      # 성탄절 휴장은 빠진 날이 아니다
])
def test_missing_session_bar_is_not_skipped_over(monkeypatch, sym, days, want):
    monkeypatch.setattr(fd, "_naver_change", lambda *a: None)
    monkeypatch.setattr(fd, "_yf_src_at", lambda t, now=None: None)
    monkeypatch.setitem(BARS, sym, ("Asia/Tokyo" if sym == "^N225" else "America/New_York", 100.0, 110.0, 90.0))
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(sym, days=days, closes=[100.0, 110.0]))
    got = fd.fetch_yf(sym)
    assert (got and got["baseDate"]) == want


def test_asia_index_keeps_fresh_price_when_prev_bar_is_blank(monkeypatch):
    """등락 기준이 없다고 값까지 버리면 며칠 전 종가가 남는다(2026-12-23 상하이). 미국 지수는 종전대로 통째로 보류."""
    monkeypatch.setattr(fd, "_yf_src_at", lambda t, now=None: "2026-12-22T15:00:00+09:00")
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(s, days=("2026-12-18", "2026-12-22"), closes=[100.0, 110.0]))
    monkeypatch.setitem(BARS, "^N225", ("Asia/Tokyo", 100.0, 110.0, 90.0))
    monkeypatch.setattr(fd, "_naver_change", lambda *a: None)
    assert fd.fetch_yf("^N225") == {"price": 110.0, "change": None, "srcAt": "2026-12-22T15:00:00+09:00"}
    monkeypatch.setitem(BARS, "^GSPC", ("America/New_York", 100.0, 110.0, 90.0))
    assert fd.fetch_yf("^GSPC") is None


@pytest.mark.parametrize("sym,tz,day_at,close,diff,pct,want", [
    ("^GSPC", "America/New_York", "2026-12-23T11:00:00-05:00", "110.0", "5.0", "4.76", (4.76, 105.0)),
    ("^N225", "Asia/Tokyo", "2026-12-23T11:00:00+09:00", "110.0", "5.0", "4.76", (4.76, 105.0)),
    ("^GSPC", "America/New_York", "2026-12-22T16:00:00-05:00", "110.0", "5.0", "4.76", None),       # 네이버가 하루 전 값
    ("^GSPC", "America/New_York", "2026-12-23T11:00:00-05:00", "112.0", "5.0", "4.67", None),       # 값이 0.5% 넘게 다름
    ("^GSPC", "America/New_York", "2026-12-23T11:00:00-05:00", "110.0", "-5.0", "4.76", None),      # 부호가 어긋남
])
def test_blank_prev_bar_takes_naver_change(monkeypatch, sym, tz, day_at, close, diff, pct, want):
    class R:
        def json(self):
            return {"closePrice": close, "compareToPreviousClosePrice": diff, "fluctuationsRatio": pct, "localTradedAt": day_at}
    monkeypatch.setattr(fd, "_yf_src_at", lambda t, now=None: "2026-12-23T16:00:00+00:00" if tz.startswith("America") else "2026-12-23T11:00:00+09:00")
    monkeypatch.setattr(fd.requests, "get", lambda *a, **k: R())
    monkeypatch.setitem(BARS, sym, (tz, 100.0, 110.0, 90.0))
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: FakeTicker(s, days=("2026-12-21", "2026-12-23"), closes=[100.0, 110.0]))
    got = fd.fetch_yf(sym)
    if want:
        assert (got["change"], got["base"], got["baseDate"]) == (*want, "2026-12-22")
    else:
        assert got is None


def test_krw_base_steps_over_fx_holiday():
    kst = dt.timezone(dt.timedelta(hours=9))
    at = lambda *a: dt.datetime(*a, tzinfo=kst)   # noqa: E731
    now = at(2026, 12, 28, 10, 0)
    thu = [at(2026, 12, 24, 15, 0).timestamp()]
    assert fd.quote_base.pick_krw(now, thu, [1340.0]) == (1340.0, dt.date(2026, 12, 24))      # 금요일 봉이 하나도 없음 = 휴장
    fri = thu + [at(2026, 12, 25, 9, 0).timestamp()]
    assert fd.quote_base.pick_krw(now, fri, [1340.0, 1341.0]) == (None, None)                 # 열렸는데 15:30 봉이 없음 = 모름
