# -*- coding: utf-8 -*-
"""영국 실업률 신선도 — 허용 지연이 실제 발표 지연보다 짧아 늘 「낡음」으로 뜨던 것(감사 2026-12-12).

ONS 실업률은 3개월 이동 평균(끝 달 기준)이고 노동시장 개요가 끝 달 뒤 약 6~7주(화요일)에 나온다.
그래서 다음 발표 직전엔 기간 끝에서 80일 안팎이 정상이다 — 예: 2025-01-21 발표 직전 최신 값은
2024년 8~10월(10-31 끝)이라 82일. 허용치 70일(월간 50 + 20)이던 동안 12-12 판정표가 73일 「낡음」이었다.
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import data_sla  # noqa: E402
import release_schedule  # noqa: E402

PATH = "economicIndicators.uk.unemployment_uk"


def _uk(period):
    hist = {"2026-06-01": 4.9, "2026-07-01": 4.9, "2026-08-01": 4.7, "2026-09-01": 4.6, "2026-10-01": 4.6}
    return {"economicIndicators": {"uk": {"unemployment_uk": {
        "period": period, "value": 4.6, "source": "ONS:MGSX",
        "history": {k: v for k, v in hist.items() if k <= period}}}}}


def _item(data, today):
    h = data_sla.build_health(data, today=today, probe={}, prev_items={})
    return {i["path"]: i for i in h["items"]}[PATH]


def test_waiting_for_december_release_is_not_stale():
    # 12-12 실측: 9월 끝 값(11-17 발표)으로 다음 발표(12월 중순)를 기다리는 중 — 73일
    it = _item(_uk("2026-09-01"), dt.date(2026, 12, 12))
    assert it["ageDays"] == 73
    assert it["state"] == "ok", it


def test_longest_normal_wait_still_ok():
    # 10월 끝 값(12월 중순 발표) → 다음 발표 1월 하순(2025-01-21 처럼). 1-23 = 84일
    it = _item(_uk("2026-10-01"), dt.date(2027, 1, 23))
    assert it["ageDays"] == 84 and it["sla"] == 85
    assert it["state"] == "ok", it


def test_missed_release_is_stale():
    # 9월 끝 값을 크리스마스 넘어서도 들고 있으면 12월 발표를 놓친 것 — 86일
    it = _item(_uk("2026-09-01"), dt.date(2026, 12, 25))
    assert it["state"] == "stale", it


def test_other_monthly_leaves_keep_their_allowance():
    assert data_sla.CADENCE_SLA["monthly"] == 50
    d = {"economicIndicators": {"uk": {"cpi_uk": {"period": "2026-09-01", "history": {
        "2026-07-01": 1, "2026-08-01": 1, "2026-09-01": 1}}}}}
    h = data_sla.build_health(d, today=dt.date(2026, 12, 12), probe={}, prev_items={})
    it = {i["path"]: i for i in h["items"]}["economicIndicators.uk.cpi_uk"]
    assert it["sla"] == 50 and it["state"] == "stale"


def test_next_release_estimate_is_after_the_wait():
    # 추정 「다음 발표」가 이미 지난 날(11-15)로 찍히지 않는다 — 10월 끝 + 약 6~7주 = 12월 중순
    it = _item(_uk("2026-09-01"), dt.date(2026, 12, 12))
    nxt = dt.date.fromisoformat(it["nextRelease"][:10])
    assert dt.date(2026, 12, 12) <= nxt <= dt.date(2026, 12, 23), it["nextRelease"]
    tbl = release_schedule.leaf_table(_uk("2026-09-01"), dt.datetime(2026, 12, 12, 10, tzinfo=release_schedule.KST),
                                      fred_key="", use_network=False)
    assert tbl[PATH]["next"] == it["nextRelease"]
    # 다른 월간 잎의 추정은 그대로(기간 끝 + 15일)
    at = release_schedule.estimate(dt.date(2026, 9, 1), "monthly")
    assert at.date() == dt.date(2026, 11, 15)
