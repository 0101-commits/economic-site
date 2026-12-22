#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""장 상태 · 신선도 판정 — 토스 달력이 오늘 것이 아닐 때(주말 · 평일 아침 첫 수집 전)와 아시아 지수의 현지 장.

2026-12-12(토) 번들에서 코스피 · 코스닥이 「19시간 전 값」(stale)으로 떴다: 토스 수집기는 평일에만 달력을 새로 쓰므로 주말 ·
평일 07~09시엔 달력의 today 가 지난 날이라 세션 날짜를 몰랐고, 「마감 뒤 확인 값은 수집 시각으로 잰다」 보정이 빠졌다.
닛케이 · 상하이 · 항셍은 한국 휴장만 보고 현지 장을 몰라 평일 저녁(현지 마감 4시간 뒤)마다 stale 이 됐다.
고정 시각 · 고정 자료만 쓴다(data.json 을 읽지 않는다)."""
import datetime as dt
import os
import re
import sys
import zoneinfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_bundles as bb  # noqa: E402
import market_dates as md  # noqa: E402

KST = bb.KST
SH = zoneinfo.ZoneInfo("Asia/Shanghai")


def t(s):
    return bb._iso_dt(s)


# 2026-12-11(금) 토스 달력 — 수집기가 주말엔 다시 쓰지 않는다
FRI_CAL = {"today": {"date": "2026-12-11", "open": True},
           "previousBusinessDay": {"date": "2026-12-10", "open": True},
           "nextBusinessDay": {"date": "2026-12-14", "open": True}}


# ── 국내 장: 달력을 모를 때도 거래일로 세션 · 다음 개장을 채운다 ─────────────────────────
def test_weekend_with_last_fridays_calendar():
    k = bb.kr_market(t("2026-12-12T15:30:00+09:00"), FRI_CAL)
    assert k["state"] == "holiday" and k["calendarKnown"] is False
    assert k["session"] == "2026-12-11" and k["nextOpen"] == "2026-12-14T09:00:00+09:00"


def test_weekend_without_calendar_uses_holiday_list():
    k = bb.kr_market(t("2026-12-13T10:00:00+09:00"), None)
    assert k["state"] == "holiday" and k["session"] == "2026-12-11" and k["nextOpen"] == "2026-12-14T09:00:00+09:00"


def test_weekday_morning_before_first_collector_run():
    """평일 07:35 — 달력 today 가 어제(12-10)다. 오늘은 거래일이고 장 전이라 세션 = 어제, 다음 개장 = 오늘 09:00."""
    cal = {"today": {"date": "2026-12-10", "open": True},
           "previousBusinessDay": {"date": "2026-12-09", "open": True},
           "nextBusinessDay": {"date": "2026-12-11", "open": True}}
    k = bb.kr_market(t("2026-12-11T07:35:00+09:00"), cal)
    assert (k["state"], k["session"], k["nextOpen"]) == ("closed", "2026-12-10", "2026-12-11T09:00:00+09:00")


def test_holiday_between_old_calendar_days_and_from_list():
    """성탄절(금) — 달력 today(12-24)와 nextBusinessDay(12-28) 사이면 휴장. 달력이 없으면 휴장일 목록(worker.js)으로."""
    cal = {"today": {"date": "2026-12-24", "open": True},
           "previousBusinessDay": {"date": "2026-12-23", "open": True},
           "nextBusinessDay": {"date": "2026-12-28", "open": True}}
    for c in (cal, None):
        k = bb.kr_market(t("2026-12-25T11:00:00+09:00"), c)
        assert (k["state"], k["session"], k["nextOpen"]) == ("holiday", "2026-12-24", "2026-12-28T09:00:00+09:00"), c
        assert k["openAt"] is None and k["closeAt"] is None


def test_known_calendar_still_wins():
    k = bb.kr_market(t("2026-10-09T10:00:00+09:00"), {"today": {"date": "2026-10-09", "open": False},
                                                       "previousBusinessDay": {"date": "2026-10-08", "open": True},
                                                       "nextBusinessDay": {"date": "2026-10-12", "open": True}})
    assert k["state"] == "holiday" and k["calendarKnown"] is True and k["session"] == "2026-10-08"


def _kr_data(updated, srcat="2026-12-11T20:05:40+09:00"):
    return {"lastUpdated": updated, "marketCalendarKr": FRI_CAL,
            "indices": {"KOSPI": {"price": 4110.5, "change": -1.2, "srcAt": srcat},
                        "KOSDAQ": {"price": 905.3, "change": -0.8, "srcAt": srcat}}}


def _q(data, now, ind_id):
    rows = bb.bi.build(data, {})[0]
    return bb.Quotes(data, rows, bb.Clock(now, data.get("marketCalendarKr"))).get(ind_id)


def test_kospi_is_last_close_not_stale_on_saturday():
    d = _kr_data("2026-12-12T15:25:00+09:00")
    for ind in ("kospi", "kosdaq"):
        q = _q(d, t("2026-12-12T15:30:00+09:00"), ind)
        assert q["state"] == "prev", (ind, q["state"])


def test_kospi_is_last_close_on_weekday_morning():
    d = _kr_data("2026-12-11T07:33:00+09:00", srcat="2026-12-10T20:05:40+09:00")
    d["marketCalendarKr"] = {"today": {"date": "2026-12-10", "open": True},
                             "nextBusinessDay": {"date": "2026-12-11", "open": True}}
    assert _q(d, t("2026-12-11T07:35:00+09:00"), "kospi")["state"] == "prev"


def test_kospi_still_stale_when_collection_stopped():
    """수집이 13시간 멈췄으면(마지막 수집 토 00:30 → 토 13:31, 휴장 임계 720분 초과) 여전히 지연이다 — 보정은 수집 시각으로 잰다."""
    d = _kr_data("2026-12-12T00:30:00+09:00")
    assert _q(d, t("2026-12-12T13:31:00+09:00"), "kospi")["state"] == "stale"


# ── 아시아 지수: 현지 거래일 · 마감 시각 ───────────────────────────────────────────
def _asia_data(updated, nikkei, shanghai, hsi):
    return {"lastUpdated": updated, "marketCalendarKr": FRI_CAL,
            "indices": {"Nikkei": {"price": 50500.0, "change": 0.5, "srcAt": nikkei},
                        "Shanghai": {"price": 3900.0, "change": -0.2, "srcAt": shanghai},
                        "HSI": {"price": 25500.0, "change": 0.3, "srcAt": hsi}}}


def test_asia_closes_are_prev_on_weekday_evening():
    """12-11(금) 21:07 KST — 닛케이 15:45 · 상하이 16:00 · 항셍 17:08(KST) 종가는 현지 마감 뒤 값이라 직전 종가(prev)."""
    d = _asia_data("2026-12-11T21:05:00+09:00", "2026-12-11T15:45:00+09:00", "2026-12-11T16:00:29+09:00",
                   "2026-12-11T17:08:00+09:00")
    for ind in ("nikkei", "shanghai", "hsi"):
        assert _q(d, t("2026-12-11T21:07:00+09:00"), ind)["state"] == "prev", ind


def test_asia_closes_are_prev_on_saturday_and_monday_morning():
    d = _asia_data("2026-12-12T15:25:00+09:00", "2026-12-11T15:45:00+09:00", "2026-12-11T16:00:29+09:00",
                   "2026-12-11T17:08:00+09:00")
    for ind in ("nikkei", "shanghai", "hsi"):
        assert _q(d, t("2026-12-12T15:30:00+09:00"), ind)["state"] == "prev", ind
    d["lastUpdated"] = "2026-12-14T07:30:00+09:00"                     # 월 07:35 — 세 시장 모두 개장 전
    for ind in ("nikkei", "shanghai", "hsi"):
        assert _q(d, t("2026-12-14T07:35:00+09:00"), ind)["state"] == "prev", ind


def test_asia_local_holiday_is_off_day():
    """일본 근로감사의 날(2026-11-23 월) — 한국은 거래일이지만 닛케이는 휴장. 직전 금요일 종가 = prev, 휴장일 임계."""
    d = _asia_data("2026-11-23T20:55:00+09:00", "2026-11-20T15:45:00+09:00", "2026-11-23T16:00:10+09:00",
                   "2026-11-23T17:08:00+09:00")
    now = t("2026-11-23T21:00:00+09:00")
    clock = bb.Clock(now, None)
    assert clock.market("nikkei")[2] is True and clock.market("shanghai")[2] is False
    assert _q(d, now, "nikkei")["state"] == "prev"


def test_asia_missing_day_is_still_stale():
    """금요일 저녁인데 닛케이 값이 목요일 종가 그대로면(원천이 금요일 값을 못 줌) 지연이다."""
    d = _asia_data("2026-12-11T21:05:00+09:00", "2026-12-10T15:45:00+09:00", "2026-12-11T16:00:29+09:00",
                   "2026-12-11T17:08:00+09:00")
    assert _q(d, t("2026-12-11T21:07:00+09:00"), "nikkei")["state"] == "stale"


def test_asia_is_still_never_live():
    d = _asia_data("2026-12-11T10:58:00+09:00", "2026-12-11T10:57:00+09:00", "2026-12-11T10:57:00+09:00",
                   "2026-12-11T10:57:00+09:00")
    for ind in ("nikkei", "shanghai", "hsi"):
        assert _q(d, t("2026-12-11T11:00:00+09:00"), ind)["state"] != "live", ind


# ── 미국 지수: 뉴욕 마감 뒤 값이면 직전 종가 ─────────────────────────────────────────────
def _us_data(updated, srcat):
    return {"lastUpdated": updated, "marketCalendarKr": FRI_CAL,
            "indices": {"SP500": {"price": 7046.57, "change": -2.91, "srcAt": srcat},
                        "NASDAQ": {"price": 23500.0, "change": -3.1, "srcAt": srcat},
                        "SOX": {"price": 7100.0, "change": -4.0, "srcAt": srcat}}}


def test_us_close_is_prev_through_korean_day_and_weekend():
    """12-11(금) 21:07 KST 실측 번들에서 S&P 500 · 나스닥이 stale(「12/10 기준」 주의색)이었다 — 뉴욕 12-10 16:26 ET 종가가
    마감 4시간 뒤부터 한국 낮 동안 내내 「지연」이 됐다. 마감 뒤 확인 값은 코스피 · 아시아처럼 수집 시각으로 잰다."""
    d = _us_data("2026-12-11T20:36:44+09:00", "2026-12-11T06:26:47+09:00")
    for ind in ("sp500", "nasdaq", "sox"):
        assert _q(d, t("2026-12-11T21:07:00+09:00"), ind)["state"] == "prev", ind
    d = _us_data("2026-12-13T19:55:00+09:00", "2026-12-12T06:39:52+09:00")      # 일요일 저녁 — 금 16:39 ET 종가
    for ind in ("sp500", "nasdaq", "sox"):
        assert _q(d, t("2026-12-13T20:00:00+09:00"), ind)["state"] == "prev", ind


def test_us_missing_session_is_still_stale():
    """금 21:07 KST 인데 값이 수요일 종가(12-10 06:26 KST)에 머물러 있으면 목요일 장을 못 받은 것 — 지연이다."""
    d = _us_data("2026-12-11T20:36:44+09:00", "2026-12-10T06:26:47+09:00")
    assert _q(d, t("2026-12-11T21:07:00+09:00"), "sp500")["state"] == "stale"


# ── 휴장표: 중국 2027 · 다음 해 목록이 시장마다 있는지 ─────────────────────────────────────
def test_cn_2027_holidays_from_state_council_notice():
    md._WARNED.clear()
    assert md.session_date("CN", dt.datetime(2027, 1, 1, 10, 0, tzinfo=SH)) == "2026-12-31"    # 원단
    assert md.session_date("CN", dt.datetime(2027, 2, 10, 10, 0, tzinfo=SH)) == "2027-02-04"   # 춘절 2/5~2/12
    assert md.session_date("CN", dt.datetime(2027, 2, 15, 9, 31, tzinfo=SH)) == "2027-02-15"   # 2/14(일) 조정 근무일은 휴장 그대로
    assert md.session_date("CN", dt.datetime(2027, 10, 7, 10, 0, tzinfo=SH)) == "2027-09-30"   # 국경절
    assert md.session_date("CN", dt.datetime(2027, 10, 8, 9, 31, tzinfo=SH)) == "2027-10-08"


def _worker_kr_years():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "cloudflare-worker", "worker.js"),
              encoding="utf-8") as f:
        m = re.search(r"KR_HOLIDAYS\s*=\s*new Set\(\[(.*?)\]\)", f.read(), re.S)
    return {int(d[:4]) for d in re.findall(r"\d{4}-\d{2}-\d{2}", m.group(1))}


def test_every_market_has_the_same_years():
    """한 시장에 다음 해 표를 넣으면 나머지 시장(일본 · 중국 · 홍콩 · 한국 worker.js)도 같은 해를 갖춰야 한다 —
    한 곳만 비면 그 해 1월 1일부터 그 시장 휴장일이 평일로 셈된다(2027 중국 표가 비어 있던 일, 2026-12-12 점검)."""
    years = {mk: set(v) for mk, v in md._ASIA_HOLIDAYS.items()}
    years["KR"] = _worker_kr_years()
    want = set.union(*years.values())
    assert all(ys == want for ys in years.values()), years
    assert 2027 in want
