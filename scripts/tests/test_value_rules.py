"""정합 규칙 — 값 · 기준가 · 등락률 · 기준일이 서로 맞는가, 어긴 칸은 등락과 알림 판정에서 빠지는가."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data_sla  # noqa: E402
import value_rules as vr  # noqa: E402

SP = {"price": 7318.07, "change": -0.42, "base": 7349.16, "baseDate": "2026-12-21", "srcAt": "2026-12-23T06:00:00+09:00"}
OIL = {"price": 84.24, "change": -0.12, "base": 84.34, "baseDate": "2026-12-22", "srcAt": "2026-12-23T08:20:00+09:00"}


def _why(top, name, leaf, **data):
    return vr.check({top: {name: leaf}, **data}).get(f"{top}.{name}")


def test_consistent_quotes_pass():
    assert _why("indices", "SP500", SP) is None and _why("commodities", "WTI", OIL) is None
    assert _why("commodities", "WTI", {"price": 84.0, "change": None, "stale": True}) is None      # 되살린 칸 — 등락이 비었다


def test_change_must_match_base():
    assert _why("commodities", "WTI", {**OIL, "change": 2.81})[1] == "검증 필요"                    # 이틀치 등락


def test_rounded_price_is_not_a_mismatch():
    gas = {**OIL, "price": 3.45, "base": 3.3999, "change": 1.62}        # 원값 3.4549 → 저장 3.45
    assert _why("commodities", "NatGas", gas) is None
    assert _why("commodities", "NatGas", {**gas, "change": 2.0}) is not None


def test_base_day_is_the_previous_trading_day():
    assert "2026-12-21" in _why("indices", "SP500", {**SP, "baseDate": "2026-12-18"})[0]
    assert _why("commodities", "WTI", {**OIL, "baseDate": "2026-12-23"}) is not None
    cal = {"today": {"date": "2026-12-22"}, "previousBusinessDay": {"date": "2026-12-21"}}
    kospi = {"price": 5173.41, "change": -2.21, "base": 5290.34, "baseDate": "2026-12-21", "as_of": "2026-12-22"}
    assert _why("indices", "KOSPI", kospi, marketCalendarKr=cal) is None
    assert _why("indices", "KOSPI", {**kospi, "baseDate": "2026-12-18"}, marketCalendarKr=cal) is not None


def test_undated_change_and_zero_cells():
    assert _why("indices", "KOSPI", {"price": 5173.41, "change": -2.21})[1] == "기준일 없음"
    bad = vr.check({"history": {"commodities": {"Dubai": [{"date": "2026-11-09", "close": 0.0}]}}, "commodities": {"Dubai": {**OIL}}})
    assert list(bad) == ["history.commodities.Dubai"]                                             # 시계열만 — 등락은 둔다


def test_health_marks_suspect_without_blocking():
    h = data_sla.build_health({"commodities": {"WTI": {**OIL, "change": 2.81}, "Gold": {**OIL}}})
    st = {i["path"]: (i["state"], i.get("flag")) for i in h["items"]}
    assert st["commodities.WTI"] == ("suspect", "검증 필요") and "commodities.WTI" not in h["blocking"]
    assert st.get("commodities.Gold", ("ok",))[0] != "suspect"
