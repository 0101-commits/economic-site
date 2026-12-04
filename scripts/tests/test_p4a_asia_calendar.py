# -*- coding: utf-8 -*-
"""가지 A(점검 판 3 후속) — 아시아 휴장표 · 일본 콜금리 진행 중인 달. 고정 시각 fixture 만 쓴다(data.json 을 읽지 않는다)."""
import datetime as dt
import os
import sys
import zoneinfo

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import data_sla  # noqa: E402
import flash_lifecycle as fl  # noqa: E402
import intl_sources  # noqa: E402
import market_dates as md  # noqa: E402
import spot_sla  # noqa: E402

TOKYO, SH, HK = (zoneinfo.ZoneInfo(z) for z in ("Asia/Tokyo", "Asia/Shanghai", "Asia/Hong_Kong"))
KST = dt.timezone(dt.timedelta(hours=9))


def _t(y, m, d, h, mi, tz):
    return dt.datetime(y, m, d, h, mi, tzinfo=tz)


def test_tables_only_weekdays_and_sorted_years():
    for mk, years in md._ASIA_HOLIDAYS.items():
        for y, ds in years.items():
            for s in ds:
                d = dt.date.fromisoformat(s)
                assert d.year == y and d.weekday() < 5, (mk, s)


def test_jp_holiday_and_day_after():
    assert md.session_date("JP", _t(2026, 11, 23, 10, 0, TOKYO)) == "2026-11-20"      # 근로감사의 날(월) → 직전 금
    assert md.session_date("JP", _t(2026, 11, 24, 9, 1, TOKYO)) == "2026-11-24"       # 휴장 다음날 개장 직후
    assert md.session_date("JP", _t(2027, 1, 1, 10, 0, TOKYO)) == "2026-12-30"        # 12-31(대납회 다음날) · 1-1 휴장


def test_hk_holiday_and_day_after():
    assert md.session_date("HK", _t(2026, 12, 25, 10, 0, HK)) == "2026-12-24"
    assert md.session_date("HK", _t(2026, 12, 28, 9, 31, HK)) == "2026-12-28"
    assert md.session_date("HK", _t(2027, 2, 9, 10, 0, HK)) == "2027-02-05"           # 설 연휴 2/8 · 2/9


def test_cn_golden_week_and_day_after():
    assert md.session_date("CN", _t(2026, 10, 7, 10, 0, SH)) == "2026-09-30"
    assert md.session_date("CN", _t(2026, 10, 8, 9, 31, SH)) == "2026-10-08"
    assert md.session_date("CN", _t(2026, 2, 24, 9, 31, SH)) == "2026-02-24"


def test_weekend_and_before_open():
    assert md.session_date("JP", _t(2026, 12, 5, 12, 0, TOKYO)) == "2026-12-04"       # 토요일
    assert md.session_date("HK", _t(2026, 12, 7, 9, 0, HK)) == "2026-12-04"           # 월 개장 전


def test_year_missing_falls_back_to_weekday_rule(capsys):
    md._WARNED.clear()
    assert md.session_date("CN", _t(2027, 1, 1, 10, 0, SH)) == "2027-01-01"          # 2027 중국 표 없음 → 평일 규칙
    assert md.session_date("CN", _t(2027, 1, 4, 10, 0, SH)) == "2027-01-04"
    out = capsys.readouterr().out
    assert out.count("CN 2027 휴장표 없음") == 1                                      # 경고는 한 줄만


def test_spot_sla_closed_on_asian_holiday():
    now = _t(2026, 12, 31, 10, 0, TOKYO)
    assert spot_sla.window_start("indices.Nikkei", now) is None                     # 일본 연말 휴장
    assert spot_sla.window_start("indices.Nikkei", _t(2026, 12, 30, 10, 0, TOKYO)) is not None
    assert spot_sla.window_start("indices.HSI", _t(2026, 12, 25, 10, 0, HK)) is None
    assert spot_sla.window_start("indices.Shanghai", _t(2026, 10, 2, 10, 0, SH)) is None
    leaf = {"srcAt": "2026-12-30T15:30:00+09:00"}
    it = spot_sla.judge_spot("indices.Nikkei", leaf, now)
    assert it["state"] == "ok" and it["judged"] is False                              # 지연 경고 안 냄


# ── 일본 콜금리: 진행 중인 달 ──
def test_boj_current_month_marked_partial(monkeypatch):
    for n in ("fetch_ecb", "fetch_oecd", "fetch_ons", "fetch_eurostat", "fetch_dbnomics", "fetch_ons_gdp"):
        monkeypatch.setattr(intl_sources, n, lambda *a, **k: [])
    this = dt.datetime.now(KST).strftime("%Y-%m")
    monkeypatch.setattr(intl_sources, "fetch_boj", lambda key, n=60: [("2000-01", 0.1), (this, 1.2)])
    jp = intl_sources.fetch_all(log=lambda *_: None)["jp"]["base_rate_jp"]
    assert jp["partial"] is True
    monkeypatch.setattr(intl_sources, "fetch_boj", lambda key, n=60: [("2000-01", 0.1), ("2000-02", 0.2)])
    assert "partial" not in intl_sources.fetch_all(log=lambda *_: None)["jp"]["base_rate_jp"]


def _jp(value, period, hist, partial=False):
    leaf = {"value": value, "period": period, "source": "BOJ:STRDCLUCON", "history": hist}
    if partial:
        leaf["partial"] = True
    return {"economicIndicators": {"jp": {"base_rate_jp": leaf}}}


def test_partial_month_age_zero_and_no_mixed_state():
    hist = {"2026-%02d-01" % m: 1.0 for m in range(1, 12)}
    hist["2026-12-01"] = 1.227
    d = _jp(1.227, "2026-12-01", hist, partial=True)
    d["economicIndicators"]["jp"]["base_rate_jp"]["read"] = {"ref": "2026-12"}
    h = data_sla.build_health(d, today=dt.date(2026, 12, 4), probe={}, prev_items={}, cal_map={}, now=dt.datetime(2026, 12, 4, 12, tzinfo=KST))
    it = next(i for i in h["items"] if i["path"] == "economicIndicators.jp.base_rate_jp")
    assert it["ageDays"] == 0 and it["state"] == "ok"


def test_partial_month_changes_are_not_revisions_and_not_reverted_by_keep_newer():
    now = dt.datetime(2026, 12, 4, 12, tzinfo=KST)
    prev = _jp(1.227, "2026-12-01", {"2026-11-01": 1.228, "2026-12-01": 1.227}, partial=True)
    d = _jp(1.231, "2026-12-01", {"2026-11-01": 1.228, "2026-12-01": 1.231}, partial=True)
    assert fl.keep_newer_periods(d, prev, now) == []                                   # 같은 원천 · 같은 기간 — 막지 않는다
    fl.track_lifecycle(d, prev, now)
    assert "revisions" not in d["economicIndicators"]["jp"]["base_rate_jp"]
    # 달이 넘어가 11월이 확정되며 값이 조금 달라져도(진행 중이던 달) 수정으로 기록하지 않는다
    prev2 = _jp(1.228, "2026-11-01", {"2026-10-01": 1.227, "2026-11-01": 1.228}, partial=True)
    d2 = _jp(1.231, "2026-12-01", {"2026-10-01": 1.227, "2026-11-01": 1.2285, "2026-12-01": 1.231}, partial=True)
    assert fl.keep_newer_periods(d2, prev2, now) == []                                 # 앞선 기간 — 막지 않는다
    fl.track_lifecycle(d2, prev2, now)
    assert "revisions" not in d2["economicIndicators"]["jp"]["base_rate_jp"]
    # 다른 원천이 앞선 기간(FRED 10월)을 가져오면 막는다
    d3 = _jp(1.0, "2026-10-01", {"2026-10-01": 1.0})
    d3["economicIndicators"]["jp"]["base_rate_jp"]["source"] = "FRED:IRSTCI01JPM156N"
    assert fl.keep_newer_periods(d3, prev, now) == ["jp.base_rate_jp 2026-10-01<2026-12-01"]

