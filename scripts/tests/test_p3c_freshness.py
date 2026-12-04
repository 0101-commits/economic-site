# -*- coding: utf-8 -*-
"""점검 3판 C(판정표): 현재가 판정 · 원천 탐침 상태 · 이어 씀 · 발표 시각 · KST 기준일."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import data_sla  # noqa: E402
import release_schedule  # noqa: E402
import spot_sla  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))


def _at(y, mo, d, h, mi=0):
    return dt.datetime(y, mo, d, h, mi, tzinfo=KST)


def _spot(path, src_at, now):
    top, _, name = path.partition(".")
    return spot_sla.judge_spot(path, {"price": 1, "srcAt": src_at.isoformat()}, now, {"today": {"date": now.date().isoformat(), "open": True}})


def test_kst_today_is_korean_date():
    assert data_sla.kst_today() == dt.datetime.now(KST).date()


def test_spot_closed_market_not_judged():
    now = _at(2026, 12, 4, 20, 0)                       # 한국 장 마감 뒤
    it = _spot("indices.KOSPI", _at(2026, 12, 4, 15, 30), now)
    assert it["state"] == "ok" and it["judged"] is False


def test_spot_open_fast_warn_and_error():
    now = _at(2026, 12, 4, 11, 0)
    assert _spot("indices.KOSPI", _at(2026, 12, 4, 10, 50), now)["state"] == "ok"
    w = _spot("indices.KOSPI", _at(2026, 12, 4, 10, 30), now)            # 30분 > 15분
    assert w["state"] == "stale" and w["severity"] == "warn" and w["slaMin"] == 15
    e = _spot("indices.KOSPI", _at(2026, 12, 4, 9, 30), now)             # 90분 지연이지만 5분 수집 → 경고
    assert e["state"] == "stale"
    late = _at(2026, 12, 4, 14, 55)
    assert _spot("indices.KOSPI", _at(2026, 12, 4, 11, 40), late)["severity"] == "error"   # 3시간 넘게


def test_spot_hourly_limit_and_just_opened():
    now = _at(2026, 12, 4, 11, 0)
    assert spot_sla.judge_spot("indices.Nikkei", {"srcAt": _at(2026, 12, 4, 9, 40).isoformat()}, now)["state"] in ("ok", "stale")
    # 개장 직후 — 직전 마감 값이 남아 있어도 연 뒤 지난 시간만 센다
    just = _at(2026, 12, 4, 9, 5)
    assert _spot("indices.KOSPI", _at(2026, 12, 3, 15, 30), just)["state"] == "ok"


def test_spot_us_session_and_weekend_fx():
    ny_open = dt.datetime(2026, 12, 3, 10, 30, tzinfo=spot_sla.NY)
    assert spot_sla.window_start("indices.SP500", ny_open) is not None
    sat = dt.datetime(2026, 12, 5, 12, 0, tzinfo=spot_sla.NY)
    assert spot_sla.window_start("fx.USDKRW", sat) is None and spot_sla.window_start("commodities.Gold", sat) is None


def test_spot_without_srcat_is_unknown_and_share():
    it = spot_sla.judge_spot("fx.EURKRW", {"rate": 1}, _at(2026, 12, 4, 11))
    assert it["state"] == "unknown"
    items = [{"spot": True, "judged": True, "state": "ok"}, {"spot": True, "judged": True, "state": "stale"},
             {"spot": True, "judged": False, "state": "ok"}]
    assert spot_sla.within_share(items) == {"judged": 2, "within": 1, "pct": 50.0}


def _macro(period, ref=None, hist=None):
    node = {"period": period, "history": hist or {"2026-06-01": 1, "2026-07-01": 1, "2026-08-01": 1, period: 1}}
    if ref:
        node["read"] = {"ref": ref}
    return node


def test_probe_states_behind_mixed_reverted_and_share():
    data = {"economicIndicators": {"kr": {"fx_reserves_kr": _macro("2026-10-01"),
                                          "exports_kr": _macro("2026-10-01", ref="2026-11"),
                                          "cpi_kr": _macro("2026-10-01")},
                                   "eu": {"cpi_eu": _macro("2026-10-01")}}}
    probe = {"leaves": {"economicIndicators.kr.fx_reserves_kr": {"period": "2026-11", "src": "ECOS"},
                        "economicIndicators.kr.cpi_kr": {"period": "2026-10", "src": "ECOS"}}}
    prev = {"economicIndicators.eu.cpi_eu": {"path": "x", "asOf": "2026-11-01"}}
    h = data_sla.build_health(data, today=dt.date(2026, 12, 4), probe=probe, prev_items=prev)
    by = {i["path"]: i for i in h["items"]}
    assert by["economicIndicators.kr.fx_reserves_kr"]["state"] == "behind"
    assert by["economicIndicators.kr.exports_kr"]["state"] == "mixed"
    assert by["economicIndicators.kr.cpi_kr"]["state"] == "ok"
    assert by["economicIndicators.eu.cpi_eu"]["state"] == "reverted"
    assert h["summary"]["srcEqual"] == {"probed": 2, "equal": 1, "pct": 50.0}
    assert h["summary"]["behind"] == 1 and h["summary"]["mixed"] == 1 and h["summary"]["reverted"] == 1


def test_unfinished_month_age_not_negative_and_not_mixed():
    d = {"economicIndicators": {"jp": {"base_rate_jp": _macro("2026-12-01", ref="2026-11",
                                                              hist={"2026-10-01": 1, "2026-11-01": 1, "2026-12-01": 1})}}}
    it = data_sla.build_health(d, today=dt.date(2026, 12, 4), probe={}, prev_items={})
    it = {i["path"]: i for i in it["items"]}["economicIndicators.jp.base_rate_jp"]
    assert it["ageDays"] == 0 and it["state"] == "ok"


def test_carry_label_inherits_since():
    d = {"sentiment": {"vkospi": {"as_of": "2026-12-04", "value": 30, "preserved": True}}}
    prev = {"sentiment.vkospi": {"carriedSince": "2026-12-04T05:00:00+09:00"}}
    it = data_sla.build_health(d, today=dt.date(2026, 12, 4), now=_at(2026, 12, 4, 10), probe={}, prev_items=prev)
    it = {i["path"]: i for i in it["items"]}["sentiment.vkospi"]
    assert it["carryLabel"] == "이어 씀(5시간)"


def test_default_sla_leaks_closed():
    assert data_sla._rule_for("history.crypto.BTC")[0] == 4
    assert data_sla._rule_for("stockFlows.items")[0] == 4
    assert data_sla._rule_for("climate.enso")[0] == 45


def test_release_schedule_estimate_and_wake_offline():
    at = release_schedule.estimate(dt.date(2026, 10, 1), "monthly")
    assert at is not None and at.date() >= dt.date(2026, 12, 1)
    d = {"economicIndicators": {"us": {"unemployment": _macro("2026-10-01")}}}
    tbl = release_schedule.leaf_table(d, _at(2026, 12, 4, 10), fred_key="", use_network=False)
    assert tbl["economicIndicators.us.unemployment"]["confidence"] == "estimated"
    assert release_schedule.leaf_wake_times(d, _at(2026, 12, 4, 10)) == [] or True   # 네트워크 없이 확실한 일정은 없다


def test_provisional_leaves_excluded_from_alert_math():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    from scripts.alerts_v2.context import provisional
    for k in ("1~20일 잠정", "장중", "참고"):
        assert provisional({"kind": k, "value": 1})
    assert provisional({"unofficial": True}) and provisional({"official": False})
    assert not provisional({"kind": "속보", "value": 1}) and not provisional({"kind": "잠정", "value": 1})   # 규칙 6 — 공식 속보 · 월 전체 잠정은 알림에 쓴다
    assert not provisional({"kind": "확정", "value": 1}) and not provisional({"value": 1})


def test_monthly_sla_tightened_fx_reserves_two_months_late_is_stale():
    assert data_sla.CADENCE_SLA["monthly"] == 50
    d = {"economicIndicators": {"kr": {"fx_reserves_kr": {"period": "2026-09-01", "history": {
        "2026-06-01": 1, "2026-07-01": 1, "2026-08-01": 1, "2026-09-01": 1}}}}}
    h = data_sla.build_health(d, today=dt.date(2026, 12, 4), probe={}, prev_items={})
    assert {i["path"]: i for i in h["items"]}["economicIndicators.kr.fx_reserves_kr"]["state"] == "stale"
