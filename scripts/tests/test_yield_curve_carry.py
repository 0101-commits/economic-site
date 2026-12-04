"""수익률 곡선 만기 일부만 받은 런 — 못 받은 만기만 직전 값을 잇는다(2026-12-04 ECB 5Y~20Y 빠짐).

fixture 만 쓴다(커밋된 data.json 을 읽지 않는다).
실행: python -m pytest scripts/tests/test_yield_curve_carry.py -q
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import data_sla  # noqa: E402
import fetch_data as fd  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 4, 13, 10, tzinfo=KST)
T = fd._YC_TERMS


def _s(tenor, last_date, v):
    return {"tenor": tenor, "label": tenor,
            "data": [{"date": "2026-11-30", "value": v - 0.02}, {"date": last_date, "value": v}]}


def _curve(vals, last_date="2026-12-03"):
    """vals = {만기: 값} → 10칸 축 곡선 블록(ECB 모양)."""
    cur = [vals.get(t) for t in T]
    return {"current": cur, "prev_month": [None if v is None else round(v - 0.1, 3) for v in cur],
            "series": [_s(t, last_date, v) for t, v in vals.items()],
            "label": "유로존(AAA)", "source": "ECB Data Portal (AAA 국채 수익률 곡선)"}


FULL = {"3M": 1.9, "6M": 2.7, "1Y": 2.848, "2Y": 3.011, "5Y": 3.089, "7Y": 3.1, "10Y": 3.348, "20Y": 3.667, "30Y": 3.666}


def test_partial_curve_keeps_missing_tenors_from_prev():
    prev = _curve(FULL, "2026-12-02")
    part = {k: v + 0.01 for k, v in FULL.items() if k not in ("5Y", "7Y", "10Y", "20Y")}
    blk = _curve(part, "2026-12-03")
    got = fd._carry_curve_tenors(blk, prev, now=NOW)
    assert got == ["5Y", "7Y", "10Y", "20Y"]
    by = {s["tenor"]: s for s in blk["series"]}
    assert set(by) == set(FULL)                                        # 10Y 가 곡선에서 사라지지 않는다
    assert by["10Y"]["preserved"] is True and by["10Y"]["preservedAt"]   # 이은 만기에 표식
    assert "preserved" not in by["2Y"]                                  # 이번 런에 받은 만기는 그대로
    assert by["2Y"]["data"][-1] == {"date": "2026-12-03", "value": 3.011 + 0.01}
    i10 = T.index("10Y")
    assert blk["current"][i10] == 3.348 and blk["prev_month"][i10] == prev["prev_month"][i10]
    assert blk["current"][T.index("2Y")] == 3.011 + 0.01                 # 받은 값은 덮지 않는다
    assert blk["preserved_reason"] == "tenor"
    assert "preserved_reason" not in prev and "preserved" not in prev["series"][0]   # prev 불변


def test_full_curve_untouched():
    prev = _curve(FULL, "2026-12-02")
    blk = _curve(FULL, "2026-12-03")
    assert fd._carry_curve_tenors(blk, prev, now=NOW) == []
    assert "preserved_reason" not in blk and all("preserved" not in s for s in blk["series"])


def test_first_failure_time_kept_across_runs():
    prev = _curve(FULL, "2026-12-02")
    blk1 = _curve({k: v for k, v in FULL.items() if k != "10Y"})
    fd._carry_curve_tenors(blk1, prev, now=NOW)
    first = next(s for s in blk1["series"] if s["tenor"] == "10Y")["preservedAt"]
    blk2 = _curve({k: v for k, v in FULL.items() if k != "10Y"})
    fd._carry_curve_tenors(blk2, blk1, now=NOW + dt.timedelta(hours=1))
    assert next(s for s in blk2["series"] if s["tenor"] == "10Y")["preservedAt"] == first


def test_long_gone_tenor_not_carried_forever():
    prev = _curve(FULL, "2026-10-01")                                   # 64일 전이 마지막 값
    blk = _curve({k: v for k, v in FULL.items() if k != "10Y"}, "2026-12-03")
    assert fd._carry_curve_tenors(blk, prev, now=NOW) == []
    assert "10Y" not in {s["tenor"] for s in blk["series"]}


def test_no_prev_or_no_block_is_noop():
    blk = _curve({"2Y": 3.0})
    assert fd._carry_curve_tenors(blk, None, now=NOW) == []
    assert fd._carry_curve_tenors(None, _curve(FULL), now=NOW) == []


def test_health_table_reads_tenor_carry_and_oldest_date():
    prev = _curve(FULL, "2026-12-02")
    blk = _curve({k: v for k, v in FULL.items() if k != "10Y"}, "2026-12-03")
    fd._carry_curve_tenors(blk, prev, now=NOW)
    h = data_sla.build_health({"yieldCurve": {"eu": blk}}, today=dt.date(2026, 12, 4), now=NOW, probe={}, prev_items={})
    it = {i["path"]: i for i in h["items"]}["yieldCurve.eu"]
    assert it["carryLabel"].startswith("이어 씀")                      # 이어 씀 표시
    assert it["asOf"] == "2026-12-02"                                   # 곡선 기준일 = 이은 만기(가장 오래된) 날짜
