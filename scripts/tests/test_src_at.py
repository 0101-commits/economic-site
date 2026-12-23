#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""소스 시각(srcAt) — 수집기가 칸에 적고(네이버 localTradedAt · Yahoo regularMarketTime · 토스 스냅샷), 번들 live asOf 가 수집 시각 대신 쓴다.
없으면 종전대로 수집 시각. 화면은 이 시각으로 「실시간」(90초 안) · 「N분 지연」을 가른다(app/src/lib/format.ts liveSrcLabel)."""
import copy
import datetime as dt
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_bundles as bb  # noqa: E402
import fetch_data as fd  # noqa: E402
import naver_realtime  # noqa: E402

KST = bb.KST
DATA = bb.load("data.json")
MER = bb.load("mer_signals.json", {})
ROWS = bb.bi.build(DATA, MER)[0]
NOW = dt.datetime(2026, 10, 14, 11, 0, 0, tzinfo=KST)          # 수요일 낮 — 선물(globex) 열림


def _quote(srcat, updated="2026-10-14T10:59:00+09:00"):
    d = copy.deepcopy(DATA)
    d["lastUpdated"] = updated
    d["commodities"]["WTI"] = {"price": 60.5, "change": 0.4, **({"srcAt": srcat} if srcat else {})}
    return bb.Quotes(d, ROWS, bb.Clock(NOW, d.get("marketCalendarKr"))).get("wti")


def test_live_asof_uses_source_time_when_known():
    q = _quote("2026-10-14T10:58:30+09:00")
    assert q["state"] == "live"
    assert q["asOf"] == q["srcAt"] == "2026-10-14T10:58:30+09:00"                      # 수집 10:59:00 이 아니라 소스 10:58:30
    assert q["liveUntil"] == "2026-10-14T11:13:30+09:00"


def test_collection_time_fallback_without_src_at():
    q = _quote(None)
    assert q["state"] == "live" and q["asOf"] == "2026-10-14T10:59:00+09:00" and "srcAt" not in q


def test_src_at_future_or_garbage_is_ignored():
    assert _quote("2026-10-14T11:30:00+09:00")["asOf"] == "2026-10-14T10:59:00+09:00"   # 미래(시계 어긋남) → 수집 시각
    assert _quote("garbage")["asOf"] == "2026-10-14T10:59:00+09:00"


def test_old_source_time_is_not_live():
    q = _quote("2026-10-14T10:30:00+09:00")                                              # 소스가 30분 전 값 — 수집만 방금
    assert q["state"] != "live" and "srcAt" not in q


def test_naver_localtradedat_becomes_node_src_at(monkeypatch):
    mod = types.SimpleNamespace(quote=lambda t: {"live": True, "value": 5500.123, "changePct": 1.234, "prevClose": 5430.0,
                                                 "asOf": "2026-10-14T10:58:55+09:00"})
    monkeypatch.setitem(sys.modules, "naver_realtime", mod)
    d = {"indices": {"KOSPI": {"price": 1.0, "change": 0.0, "srcAt": "2026-10-14T09:00:00+09:00"}}}
    fd._apply_naver_kr_indices(d)
    assert d["indices"]["KOSPI"]["srcAt"] == "2026-10-14T10:58:55+09:00" and d["indices"]["KOSPI"]["price"] == 5500.12


def test_naver_parse_exposes_traded_time():
    p = naver_realtime.parse({"datas": [{"closePriceRaw": "5500.1", "fluctuationsRatioRaw": "1.2",
                                         "compareToPreviousClosePriceRaw": "10", "localTradedAt": "2026-10-14T10:58:55+09:00"}]},
                             dt.datetime(2026, 10, 14, 11, 0, tzinfo=KST))
    assert p["asOf"] == "2026-10-14T10:58:55+09:00" and p["live"] is True


def test_yf_src_at_parses_regular_market_time():
    now = dt.datetime(2026, 10, 14, 11, 0, tzinfo=KST)
    tk = lambda t: types.SimpleNamespace(history_metadata={"regularMarketTime": t})
    assert fd._yf_src_at(tk(dt.datetime(2026, 10, 14, 1, 58, 30, tzinfo=dt.timezone.utc)), now) == "2026-10-14T10:58:30+09:00"
    assert fd._yf_src_at(tk(int(dt.datetime(2026, 10, 14, 1, 58, 30, tzinfo=dt.timezone.utc).timestamp())), now) == "2026-10-14T10:58:30+09:00"
    assert fd._yf_src_at(tk(dt.datetime(2026, 10, 14, 3, 0, tzinfo=dt.timezone.utc)), now) is None     # 미래
    assert fd._yf_src_at(tk(None), now) is None
    assert fd._yf_src_at(types.SimpleNamespace(), now) is None                                          # 메타가 없다


def test_fetch_yf_carries_src_at(monkeypatch):
    import pandas as pd
    hist = pd.DataFrame({"Close": [59.0, 60.0]},
                        index=pd.DatetimeIndex([pd.Timestamp("2026-10-13", tz="America/New_York"),
                                                pd.Timestamp("2026-10-14", tz="America/New_York")]))
    tk = types.SimpleNamespace(history=lambda **kw: hist,
                               history_metadata={"regularMarketTime": dt.datetime.now(dt.timezone.utc)})
    monkeypatch.setattr(fd.yf, "Ticker", lambda s: tk)
    q = fd.fetch_yf("^GSPC")
    assert q["price"] == 60.0 and q["srcAt"].endswith("+09:00")
    tk.history_metadata = {}
    assert "srcAt" not in fd.fetch_yf("^GSPC")
