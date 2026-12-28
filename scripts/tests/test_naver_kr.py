"""국내 순위 · 국내 금의 네이버 장중 값 — 받기, 거래소 확정치로 교체, 저장 병합, 화면 시각."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import build_bundles as bb   # noqa: E402
import fetch_data as fd      # noqa: E402
import merge_newer as mn     # noqa: E402
import naver_kr as nk        # noqa: E402

NOW = dt.datetime(2026, 12, 28, 13, 0, tzinfo=nk.KST)
DAY = "2026-12-28"


def _stock(i, kind="stock", day=DAY):
    return {"stockEndType": kind, "itemCode": f"{i:06d}", "stockName": f"종목{i}", "closePrice": "1,000", "fluctuationsRatio": "-2.72",
            "accumulatedTradingVolume": str(i), "accumulatedTradingValue": "3", "marketValue": f"{10000 - i:,}",
            "localTradedAt": f"{day}T13:00:00+09:00"}


class Resp:
    def __init__(self, j):
        self.j = j

    def json(self):
        return self.j

    def raise_for_status(self):
        pass


def _net(rows, lose_page=None):
    def get(url, **k):
        if "metals" in url:
            return Resp({"unit": "원/g", "closePrice": "155,770", "fluctuationsRatio": "-1.12", "localTradedAt": f"{DAY}T12:59:00+09:00"})
        p = int(url.split("page=")[1].split("&")[0])
        return Resp({"totalCount": len(rows), "stocks": [] if p == lose_page else rows[(p - 1) * 100:p * 100]})
    return get


ROWS = [_stock(0, "etf")] + [_stock(i) for i in range(1, 1401)]


def test_rankings_sort_units_and_drop_etf():
    r = nk.rankings(NOW, _net(ROWS))
    top = r["marketCap"]["kospi"][0]
    assert (top["code"], top["mktcap"], top["amount"], top["chg"], top["as_of"]) == ("000001", 9999e8, 3e6, -2.72, DAY)
    assert r["volume"]["kosdaq"][0]["code"] == "001400" and len(r["volume"]["kosdaq"]) == 20
    assert set(top) >= set(fd._RANK_KEEP)


@pytest.mark.parametrize("rows,lose", [(ROWS, 3), (ROWS[:300], None), ([_stock(i, day="2026-12-24") for i in range(1400)], None)])
def test_partial_or_old_lists_are_refused(rows, lose):
    with pytest.raises(ValueError):
        nk.rankings(NOW, _net(rows, lose))


def test_newer_prefers_later_day_then_exchange_then_later_fetch():
    krx24, krx28 = {"as_of": "2026-12-24"}, {"as_of": DAY}
    a, b = {"as_of": DAY, "src": "naver", "at": "2026-12-28T13:00"}, {"as_of": DAY, "src": "naver", "at": "2026-12-28T13:08"}
    assert nk.newer(krx24, a) is a and nk.newer(a, krx28) is krx28 and nk.newer(krx28, a) is krx28
    assert nk.newer(a, b) is b and nk.newer(b, a) is b and nk.newer(None, a) is a and nk.newer(a, None) is a


def _light(monkeypatch, data, get, session=True):
    monkeypatch.setattr(fd, "_kr_in_session", lambda now=None: session)
    monkeypatch.setattr(fd.requests, "get", get)
    return fd._light_kr_live(data, NOW)


def test_light_run_fills_and_waits_between_fetches(monkeypatch):
    d = {"rankingsKr": {"marketCap": {"as_of": "2026-12-24"}, "high52": {"as_of": "2026-12-24"}},
         "commodities": {"GoldKRW": {"price": 157540.0, "as_of": "2026-12-24", "srcAt": "2026-12-24T15:30:00+09:00"}}}
    assert _light(monkeypatch, d, _net(ROWS)) == 3
    assert d["rankingsKr"]["marketCap"]["src"] == "naver" and d["rankingsKr"]["high52"] == {"as_of": "2026-12-24"}
    assert (d["commodities"]["GoldKRW"]["price"], d["commodities"]["GoldKRW"]["as_of"]) == (155770.0, DAY)
    calls = []
    net = _net(ROWS)
    _light(monkeypatch, d, lambda u, **k: calls.append(u) or net(u, **k))
    assert calls == [nk.GOLD]                                    # 8분 안에는 전 종목 목록을 다시 받지 않는다
    assert _light(monkeypatch, d, _net(ROWS), session=False) == 0


def test_light_run_keeps_old_lists_when_source_fails(monkeypatch):
    d = {"rankingsKr": {"marketCap": {"as_of": "2026-12-24", "kospi": [1]}}}

    def down(*a, **k):
        raise OSError("x")
    assert _light(monkeypatch, d, down) == 0 and d["rankingsKr"]["marketCap"] == {"as_of": "2026-12-24", "kospi": [1]}


def _krx_rank(monkeypatch, day, prev):
    row = {"name": "가", "code": "1", "price": 1.0, "chg": 0.1, "vol": 5, "amount": 1, "mktcap": 9, "market": "KOSPI", "as_of": day,
           "sect": "", "base": 1, "high": 1, "low": 1, "shares": 1}
    monkeypatch.setattr(fd, "fetch_krx_latest", lambda ep: ([1], day))
    monkeypatch.setattr(fd, "_krx_stock_rows", lambda rows, basd, m: [dict(row, market=m)])
    monkeypatch.setattr(fd, "_kr_src", lambda *a: "KRX")
    monkeypatch.setattr(fd, "_hilo_load", lambda: {"days": {}})
    for f in ("_hilo_ingest", "_hilo_prune", "_hilo_save", "_hilo_lists"):
        monkeypatch.setattr(fd, f, lambda *a: None)
    monkeypatch.setattr(fd, "_hilo_days_in", lambda *a: [])
    d = {"sources": {}}
    fd._krx_rankings(d, prev)
    return d["rankingsKr"]


def test_full_run_keeps_live_until_exchange_publishes_that_day(monkeypatch):
    prev = {"rankingsKr": nk.rankings(NOW, _net(ROWS))}
    assert _krx_rank(monkeypatch, "2026-12-24", prev)["marketCap"]["src"] == "naver"
    got = _krx_rank(monkeypatch, DAY, prev)
    assert "src" not in got["marketCap"] and got["marketCap"]["as_of"] == DAY and "src" not in got["volume"]


@pytest.mark.parametrize("krx_day,price", [("2026-12-24", 155770.0), (DAY, 155900.0)])
def test_full_run_gold(monkeypatch, krx_day, price):
    monkeypatch.setattr(fd, "krx_commodity", lambda ep, m: {"price": 155900.0, "change": -1.0, "as_of": krx_day} if "gold" in ep else None)
    d = {"commodities": {}}
    fd._krx_gold_oil(d, {"commodities": {"GoldKRW": nk.gold(NOW, _net([]))}}, True)
    assert d["commodities"]["GoldKRW"]["price"] == price


def test_merge_keeps_live_lists_both_ways():
    live = nk.rankings(NOW, _net(ROWS))
    gold = nk.gold(NOW, _net([]))
    old = {"as_of": "2026-12-24", "kospi": [], "kosdaq": []}
    base = {"lastUpdated": "2026-12-28T13:05:00+09:00", "rankingsKr": {"as_of": DAY, "marketCap": old, "volume": old, "high52": old},
            "commodities": {"GoldKRW": {"price": 1.0, "as_of": "2026-12-24"}}, "indices": {}, "fx": {}}
    light = {**base, "lastUpdated": "2026-12-28T13:01:00+09:00", "rankingsKr": {**base["rankingsKr"], **live}, "commodities": {"GoldKRW": gold}}
    part = mn.light_part(light)
    assert set(part["krLive"]) == {"marketCap", "volume", "GoldKRW"} and "marketCap" not in part["rankingsKr"]
    out = mn.with_light(base, part)
    assert out["rankingsKr"]["marketCap"]["src"] == "naver" and out["commodities"]["GoldKRW"] == gold and out["rankingsKr"]["high52"] == old
    final = {**base, "rankingsKr": {**base["rankingsKr"], "marketCap": {"as_of": DAY, "kospi": []}}}
    assert "src" not in mn.with_light(final, part)["rankingsKr"]["marketCap"]      # 확정치는 되돌리지 않는다


def test_rank_view_shows_fetch_time_only_while_open(monkeypatch):
    seen = {}
    monkeypatch.setattr(bb, "block_state", lambda *a: "prev")
    monkeypatch.setattr(bb, "list_when", lambda c, d, s, t: seen.update(t=t) or {"asOf": "T", "state": "live", "liveUntil": "U"})
    node = {"as_of": DAY, "at": NOW.isoformat(), "src": "naver", "kospi": [], "kosdaq": []}
    assert bb.krx_rank_view({}, {"volume": node}, "volume", object())["liveUntil"] == "U" and seen["t"] == NOW
    assert bb.krx_rank_view({}, {"volume": {"as_of": "2026-12-24"}}, "volume", object())["asOf"] == "2026-12-24"
