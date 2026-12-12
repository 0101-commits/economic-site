"""KRX 금 · 휘발유 현재가 — 수집 실패 때 직전 값을 잇는다(2026-12-12).

KRX(data-dbg.krx.co.kr) 시간 초과 한 번에 commodities.GoldKRW · OilKR 가 키째 사라져 화면 칸 · 지표 레지스트리에서
금 KRX 가 빠졌다. 해외 원자재와 같은 `_prev_spot` 규칙(change=None · stale · staleSince, 4일 상한)으로 잇는다.
출처 라벨은 이은 값을 KRX 수집이라 적지 않는다. 판정표는 이은 칸만 「보존」으로 센다.
"""
import datetime as dt
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import data_sla  # noqa: E402
import fetch_data as fd  # noqa: E402

TODAY = dt.datetime.now(fd.KST).strftime("%Y-%m-%d")
GOLD = {"price": 196850.0, "change": 0.42, "as_of": "2026-12-11", "srcAt": "2026-12-11T15:30:00+09:00"}
OIL = {"price": 1712.5, "change": -0.1, "as_of": "2026-12-11"}


def _prev(**extra):
    return {"commodities": {"GoldKRW": dict(GOLD, **extra), "OilKR": dict(OIL)}}


def test_missing_krx_spots_are_carried_as_stale():
    com = {"Gold": {"price": 4300.0, "change": 0.1}}
    assert fd._carry_krx_spots(com, _prev()) == ["GoldKRW", "OilKR"]
    g = com["GoldKRW"]
    assert g["price"] == GOLD["price"] and g["as_of"] == "2026-12-11" and g["srcAt"] == GOLD["srcAt"]   # 기준일 · 원천 시각은 그대로
    assert g["change"] is None and g["stale"] is True and g["staleSince"] == TODAY                   # 오늘 등락은 모른다


def test_fresh_krx_value_wins():
    com = {"GoldKRW": {"price": 197000.0, "change": 0.08, "as_of": "2026-12-12"}}
    assert fd._carry_krx_spots(com, _prev()) == ["OilKR"]
    assert com["GoldKRW"]["price"] == 197000.0 and "stale" not in com["GoldKRW"]


def test_carry_stops_after_four_days_and_without_prev():
    old = (dt.datetime.now(fd.KST) - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    com = {}
    assert fd._carry_krx_spots(com, _prev(stale=True, staleSince=old)) == ["OilKR"]
    assert "GoldKRW" not in com                                                    # 4일 넘게 이은 값은 비운다
    assert fd._carry_krx_spots({}, None) == [] and fd._carry_krx_spots({}, {}) == []


def test_source_label_tells_carried_from_fresh():
    assert fd._commodities_source({"GoldKRW": GOLD}).startswith("KRX OpenAPI")
    carried = {"GoldKRW": dict(GOLD, change=None, stale=True, staleSince=TODAY)}
    label = fd._commodities_source(carried)
    assert label.startswith("KRX 직전 값")
    assert fd._commodities_source({"Gold": {"price": 1}}) == "yfinance"


def test_health_table_counts_only_the_carried_leaf():
    """이은 금 KRX 칸은 판정표에 보존으로 드러나고, 이번 런에 받은 해외 금은 보존이 아니다."""
    data = {"lastUpdated": dt.datetime.now(fd.KST).isoformat(timespec="seconds"),
            "commodities": {"Gold": {"price": 4300.0, "change": 0.1, "as_of": TODAY},
                            "GoldKRW": dict(GOLD, change=None, stale=True, staleSince=TODAY)}}
    data["sources"] = {"commodities": fd._commodities_source(data["commodities"])}
    items = [i for i in data_sla.build_health(data)["items"] if i["path"].startswith("commodities.")]
    state = {i["path"]: i["state"] for i in items}
    assert state["commodities.GoldKRW"] == "preserved"
    assert state["commodities.Gold"] != "preserved"
