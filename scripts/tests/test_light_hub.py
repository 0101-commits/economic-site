"""경량 런이 허브(실시간 층) 값을 쓰고, 못 미더우면 Yahoo 로 간다."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fetch_data as F  # noqa: E402

NOW = dt.datetime(2026, 12, 23, 13, 30, tzinfo=F.KST)
REAL_HUB_ITEMS = F._hub_items
WTI = {"p": 83.91, "c": -0.43, "cp": -0.509841, "b": 84.34, "bd": "2026-12-22", "t": "2026-12-23T04:18:44.000Z", "src": "yahoo", "delayMin": 10}


def test_same_shape_as_yahoo_quote():
    assert F._hub_quote("CL=F", {"wti": WTI}, NOW) == {
        "price": 83.91, "change": -0.51, "base": 84.34, "baseDate": "2026-12-22", "srcAt": "2026-12-23T13:18:44+09:00"}


def test_us_index_base_comes_from_the_change_and_calendar():
    now = dt.datetime(2026, 12, 29, 0, 0, tzinfo=F.KST)              # 뉴욕 12-28(월) 10:00 — 앞 거래일은 12-24(목)
    it = {"p": 7318.1, "c": -31.06, "cp": -0.42, "t": "2026-12-28T14:59:58.000Z", "src": "naver"}
    q = F._hub_quote("^GSPC", {"sp500": it}, now)
    assert (q["price"], q["change"], q["base"], q["baseDate"]) == (7318.1, -0.42, 7349.16, "2026-12-24")


@pytest.mark.parametrize("bad", [
    {"closed": True}, {"t": "2026-12-23T04:05:00.000Z"}, {"t": "2026-12-23T04:40:00.000Z"}, {"t": None}, {"cp": None}, {"p": 0},
    {"b": None}, {"bd": None}, {"b": 80.0},
])
def test_doubtful_items_are_not_used(bad):
    assert F._hub_quote("CL=F", {"wti": dict(WTI, **bad)}, NOW) is None


def test_unknown_symbol_or_broken_body():
    assert F._hub_quote("ZW=F", {"wti": WTI}, NOW) is None and F._hub_quote("CL=F", None, NOW) is None
    assert REAL_HUB_ITEMS(lambda *a, **k: 1 / 0) == {}


def test_light_build_takes_hub_first_and_yahoo_for_the_rest(tmp_path, monkeypatch):
    now = dt.datetime.now(dt.timezone.utc)
    prev = {"lastUpdated": "2026-12-04T11:00:00+09:00", "commodities": {"WTI": {"price": 84.0, "srcAt": "2026-12-04T11:00:00+09:00"}, "Gold": {"price": 100.0, "srcAt": "2099-01-01T00:00:00+09:00"},
            "Silver": {"price": 100.0}, "Corn": {"price": 100.0}}, "indices": {}, "fx": {}}
    monkeypatch.setattr(F, "_load_prev_data", lambda p: prev)
    monkeypatch.setattr(F, "_hub_items", lambda: {k: dict(WTI, t=now.isoformat()) for k in ("wti", "gold", "silver")})
    asked = []
    monkeypatch.setattr(F, "fetch_yf", lambda s: asked.append(s) or {"price": 101.0, "change": 1.0})
    monkeypatch.setattr(F, "_light_toss", lambda d: 0)
    monkeypatch.setattr(F, "_light_flows", lambda d: 0)
    d, n = F.build_light_data()
    assert d["commodities"]["WTI"]["price"] == 83.91 and d["commodities"]["WTI"]["baseDate"] == "2026-12-22"
    assert d["commodities"]["Corn"]["price"] == 101.0 and "CL=F" not in asked and "ZC=F" in asked and "^GSPC" in asked
    assert "GC=F" in asked and "SI=F" in asked          # 허브가 지금 값보다 옛것 · 지금 값의 시각을 모름
