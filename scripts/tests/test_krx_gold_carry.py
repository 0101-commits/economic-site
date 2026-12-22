"""KRX 금(원/g) 직전 값 잇기 — KRX 가 막혀도 원자재 화면의 금(KRX) 칸 · 금 국내외 가격차가 빠지지 않는다(오프라인).

2026-12-12 KST 10~15시 KRX 가 403 · 읽기 시간초과로 막힌 동안 data.json 에서 commodities.GoldKRW 가 키째 사라졌다 —
다른 현재가는 _prev_spot 로 직전 값을 「낡음」 표시와 함께 잇는데 KRX 금만 그 길이 없었고, 판정표 기대 목록에도 없어
흔적이 남지 않았다. 실행: python -m pytest scripts/tests/test_krx_gold_carry.py
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_bundles as bb  # noqa: E402
import data_sla  # noqa: E402
import fetch_data as fd  # noqa: E402

_TODAY = dt.datetime.now(fd.KST).strftime("%Y-%m-%d")
_GOLD = {"price": 156960.0, "change": -2.57, "as_of": "2026-12-11", "srcAt": "2026-12-11T15:30:00+09:00"}


def _run(monkeypatch, prev, gold=None, oil=None, krx=True):
    seen = []

    def fake(endpoint, isu):
        seen.append((endpoint, isu))
        return (gold if "gold" in endpoint else oil)

    monkeypatch.setattr(fd, "krx_commodity", fake)
    data = {"commodities": {}, "sources": {}}
    fd._krx_gold_oil(data, prev, krx)
    return data, seen


def test_krx_down_carries_previous_gold_marked_stale(monkeypatch):
    data, _ = _run(monkeypatch, {"commodities": {"GoldKRW": dict(_GOLD)}})
    g = data["commodities"]["GoldKRW"]
    assert g["price"] == 156960.0 and g["change"] is None                       # 오늘 등락은 모른다
    assert g["stale"] is True and g["staleSince"] == _TODAY
    assert g["preserved"] is True and g["preservedAt"][:10] == _TODAY
    assert (g["as_of"], g["srcAt"]) == (_GOLD["as_of"], _GOLD["srcAt"])         # 기준일 · 원천 시각은 그대로(지어내지 않는다)
    assert "OilKR" not in data["commodities"]                                  # 읽는 곳 없는 휘발유는 잇지 않는다


def test_carry_keeps_first_preserved_time_and_four_day_cap(monkeypatch):
    since = (dt.datetime.now(fd.KST) - dt.timedelta(days=2)).strftime("%Y-%m-%d")
    old = dict(_GOLD, change=None, stale=True, staleSince=since, preserved=True, preservedAt=since + "T10:14:31+09:00")
    g = _run(monkeypatch, {"commodities": {"GoldKRW": old}})[0]["commodities"]["GoldKRW"]
    assert g["staleSince"] == since and g["preservedAt"] == since + "T10:14:31+09:00"
    too_old = (dt.datetime.now(fd.KST) - dt.timedelta(days=5)).strftime("%Y-%m-%d")
    data, _ = _run(monkeypatch, {"commodities": {"GoldKRW": dict(old, staleSince=too_old)}})
    assert "GoldKRW" not in data["commodities"]                                # 4일 상한 — 판정표가 실종으로 드러낸다
    assert "GoldKRW" not in _run(monkeypatch, {})[0]["commodities"]            # 직전 값도 없으면 비운다


def test_fresh_krx_value_has_no_stale_marks(monkeypatch):
    data, seen = _run(monkeypatch, {"commodities": {"GoldKRW": dict(_GOLD, stale=True, staleSince=_TODAY, preserved=True)}},
                      gold={"price": 158000.0, "change": 0.66, "as_of": "2026-12-12"},
                      oil={"price": 1700.0, "change": 0.1, "as_of": "2026-12-12"})
    g = data["commodities"]["GoldKRW"]
    assert g == {"price": 158000.0, "change": 0.66, "as_of": "2026-12-12", "srcAt": "2026-12-12T15:30:00+09:00"}
    assert data["commodities"]["OilKR"]["price"] == 1700.0
    assert seen[0] == ("/gen/gold_bydd_trd", "금 99.99_1Kg")


def test_no_key_still_carries_previous(monkeypatch):
    data, seen = _run(monkeypatch, {"commodities": {"GoldKRW": dict(_GOLD)}}, krx=False)
    assert seen == [] and data["commodities"]["GoldKRW"]["stale"] is True


def test_health_table_reports_missing_krx_gold_but_not_oil():
    items = {i["path"]: i for i in data_sla.build_health({"commodities": {}}, today=dt.date(2026, 12, 12))["items"]}
    assert items["commodities.GoldKRW"]["state"] == "missing"
    assert "commodities.OilKR" not in items
    kept = {"commodities": {"GoldKRW": dict(_GOLD, change=None, stale=True, staleSince="2026-12-12", preserved=True)}}
    items = {i["path"]: i for i in data_sla.build_health(kept, today=dt.date(2026, 12, 12))["items"]}
    assert items["commodities.GoldKRW"]["state"] == "preserved"


def test_bundle_shows_carried_gold_as_kept_with_premium():
    """묶음은 이은 금을 「직전 값」(kept)으로 싣고, 기준일 그날의 국제 금 · 달러원으로 가격차를 잰다."""
    d = "2026-12-10"                                      # 끝점(그 세션 = 지금 값으로 바뀜)이 아닌 날로 잰다
    data = {
        "lastUpdated": "2026-12-12T12:00:00+09:00",
        "commodities": {"GoldKRW": dict(_GOLD, as_of=d, change=None, stale=True, staleSince="2026-12-12",
                                        preserved=True, preservedAt="2026-12-12T10:14:31+09:00"),
                        "Gold": {"price": 4300.0, "change": 0.2}},
        "fx": {"USDKRW": {"rate": 1470.0, "change": 0.1}},
        "history": {"commodities": {"Gold": [{"date": d, "close": 4250.0}, {"date": "2026-12-11", "close": 4280.0}]},
                    "fx": {"USDKRW": [{"date": d, "close": 1465.0}, {"date": "2026-12-11", "close": 1468.0}]}},
    }
    b = bb.build_all(data, {}, bb._iso_dt("2026-12-12T12:05:00+09:00"))
    com = b["market-commodities"]["views"]
    gk = next(x for x in com["items"] if x["id"] == "goldkrw")
    assert gk["state"] == "kept" and gk["value"] == 156960.0 and gk["changePct"] is None
    gp = com["goldPremium"]
    assert gp["state"] == "kept" and gp["basis"] == "sameDay" and gp["date"] == d
    assert gp["pct"] == bb.gold_premium(156960.0, 4250.0, 1465.0)



def test_bundle_keeps_gold_row_even_when_key_is_missing():
    """키가 4일 넘게 빠져도 원자재 목록에서 칸이 사라지지 않고 「자료 없음」으로 남는다(레지스트리 결정 행)."""
    b = bb.build_all({"lastUpdated": "2026-12-12T12:00:00+09:00", "commodities": {"Gold": {"price": 4300.0, "change": 0.2}}},
                     {}, bb._iso_dt("2026-12-12T12:05:00+09:00"))
    gk = next(x for x in b["market-commodities"]["views"]["items"] if x["id"] == "goldkrw")
    assert gk["state"] == "missing" and gk["value"] is None
    assert b["market-commodities"]["views"]["goldPremium"]["state"] == "missing"
