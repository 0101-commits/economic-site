"""갱신 속도 개편 1단계(2026-12-28) — 새 값을 옛 값으로 되돌리지 않기, 멈추지 않기, 유로·달러 현재가."""
import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import direct_sources as ds   # noqa: E402
import fetch_data as fd       # noqa: E402


def _curve(*pts):
    return {"source": "FRED: DGS10", "current": [None] * 7 + [pts[-1][1], None, None],
            "series": [{"tenor": "10Y", "data": [{"date": d, "value": v} for d, v in pts]}]}


def _data(curve):
    us = {"us10y": {"value": 4.97, "period": "2026-11-01", "source": "FRED:GS10", "history": {"2026-11-01": 4.97}},
          "ff_rate": {"value": 3.88, "period": "2026-11-01", "source": "FRED:FEDFUNDS", "history": {"2026-11-01": 3.88}},
          "tga_us": {"value": 1.0, "period": "2026-12-16", "source": "FRED:WTREGEN", "history": {"2026-12-16": 1.0}}}
    return {"yieldCurve": {"us": curve}, "economicIndicators": {"us": us}}


class Net:
    """주소별 응답. 없는 주소는 접속 실패."""

    def __init__(self, table=None):
        self.table, self.urls = table or {}, []

    def __call__(self, url, *a, **k):
        self.urls.append(url)
        for part, doc in self.table.items():
            if part in url:
                r = type("R", (), {"status_code": 200, "text": json.dumps(doc), "content": json.dumps(doc).encode()})()
                r.json, r.raise_for_status = (lambda: doc), (lambda: None)
                return r
        raise OSError("offline")


TREASURY = {ds.TREASURY_CURVE: {"current": {"Date": "12/24/2026", "10 Yr": "5.04"}}}


def test_hourly_run_adds_treasury_without_calling_eurostat():
    d, net = _data(_curve(("2026-12-21", 5.0), ("2026-12-22", 5.02))), Net(TREASURY)
    ds.apply_all(d, {}, set(), log=lambda *_: None, get=net)
    assert d["yieldCurve"]["us"]["series"][0]["data"][-1] == {"date": "2026-12-24", "value": 5.04}
    assert d["yieldCurve"]["us"]["current"][7] == 5.04
    assert d["economicIndicators"]["us"]["us10y"]["period"] == "2026-12-24"
    assert not [u for u in net.urls if "eurostat" in u]


def test_all_sources_down_never_moves_dates_back():
    good = _data(_curve(("2026-12-22", 5.02), ("2026-12-23", 5.03), ("2026-12-24", 5.04)))
    us = good["economicIndicators"]["us"]
    us["ff_rate"] = {"value": 4.14, "period": "2026-12-23", "kind": "일별", "source": "NY Fed EFFR", "history": {}}
    us["tga_us"] = {"value": 9.0, "period": "2026-12-23", "kind": "일별", "history": {"2026-12-23": 9.0, "2026-12-22": 8.0}}
    d = _data(_curve(("2026-12-21", 5.0), ("2026-12-22", 5.02)))
    ds.apply_all(d, good, set(), log=lambda *_: None, get=Net())
    assert [p["date"] for p in d["yieldCurve"]["us"]["series"][0]["data"]][-2:] == ["2026-12-23", "2026-12-24"]
    assert d["yieldCurve"]["us"]["current"][7] == 5.04
    got = d["economicIndicators"]["us"]
    assert (got["us10y"]["value"], got["us10y"]["period"]) == (5.04, "2026-12-24")
    assert (got["ff_rate"]["value"], got["ff_rate"]["period"], got["ff_rate"]["source"]) == (4.14, "2026-12-23", "NY Fed EFFR")
    assert got["ff_rate"]["monthly_avg"]["value"] == 3.88 and got["ff_rate"]["history"]
    assert got["tga_us"]["period"] == "2026-12-23" and set(got["tga_us"]["history"]) == {"2026-12-16", "2026-12-22", "2026-12-23"}


def test_fred_replaces_carried_point_when_it_catches_up():
    d = _data(_curve(("2026-12-23", 5.01), ("2026-12-24", 5.06)))
    ds.apply_all(d, _data(_curve(("2026-12-23", 5.03), ("2026-12-24", 5.04))), set(), log=lambda *_: None, get=Net())
    assert d["yieldCurve"]["us"]["series"][0]["data"][-1]["value"] == 5.06


def test_missing_fred_leaf_is_not_created_without_history():
    d = _data(_curve(("2026-12-22", 5.02)))
    d["economicIndicators"]["us"] = {}
    ds.apply_all(d, {}, set(), log=lambda *_: None, get=Net(TREASURY))
    assert "us10y" not in d["economicIndicators"]["us"] and "ff_rate" not in d["economicIndicators"]["us"]
    assert "bond10y_jp" not in d["economicIndicators"].get("jp", {})


@pytest.mark.parametrize("url,given,want", [
    ("https://data.krx.co.kr/comm/x.cmd", None, (5, 30)), ("https://data.krx.co.kr/comm/x.cmd", 7, 7),
    ("https://example.com/", None, None), ("https://notkrx.co.kr/", None, None)])
def test_krx_requests_always_have_a_timeout(monkeypatch, url, given, want):
    import requests as rq
    seen = {}
    monkeypatch.setattr(rq.sessions.Session, "request", lambda self, m, u, *a, **k: seen.update(k))
    restore = fd._krx_default_timeout()
    try:
        rq.Session().post(url, data={}, **({"timeout": given} if given else {}))
    finally:
        restore()
    assert seen.get("timeout") == want


def test_light_run_reuses_release_times_without_network(tmp_path, monkeypatch):
    import release_schedule
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(release_schedule, "leaf_wake_times", lambda *a, **k: pytest.fail("경량 런이 발표 일정을 원천에 물음"))
    (tmp_path / "data_meta.json").write_text(json.dumps(
        {"releaseAt": ["2026-12-28T01:00Z", "2026-12-28T05:30Z", "2026-12-29T13:30Z"]}), encoding="utf-8")
    now = dt.datetime(2026, 12, 28, 15, 0, tzinfo=fd.KST)
    assert fd.calendar_wake_times({}, now, light=True) == ["2026-12-28T05:30Z", "2026-12-29T13:30Z"]
    (tmp_path / "data_meta.json").write_text("{", encoding="utf-8")
    assert fd.calendar_wake_times({}, now, light=True) == []


def test_light_run_takes_live_eurusd_with_four_decimals(monkeypatch):
    q = {"price": 1.0763, "change": -1.18, "base": 1.0892, "baseDate": "2026-12-10", "srcAt": "2026-12-28T15:00:00+09:00"}
    prev = {"indices": {}, "commodities": {}, "fx": {"EURUSD": {"rate": 1.0698, "change": 0.1, "srcAt": "2026-12-28T09:02:31+09:00"}}}
    monkeypatch.setattr(fd, "_LIGHT_INDICES", ())
    monkeypatch.setattr(fd, "_LIGHT_COMMODITIES", ())
    monkeypatch.setattr(fd, "_LIGHT_FX", (("EURUSD", "EURUSD=X"),))
    monkeypatch.setattr(fd, "_load_prev_data", lambda *a, **k: prev)
    monkeypatch.setattr(fd, "_hub_items", lambda *a, **k: {})
    monkeypatch.setattr(fd, "_cnbc_second", lambda: {})
    monkeypatch.setattr(fd, "_light_toss", lambda d: 0)
    monkeypatch.setattr(fd, "_light_flows", lambda d: 0)
    monkeypatch.setattr(fd, "fetch_yf", lambda s: dict(q) if s == "EURUSD=X" else None)
    got = fd.build_light_data()[0]["fx"]["EURUSD"]
    assert (got["rate"], got["srcAt"]) == (1.0763, q["srcAt"])
    assert fd._px_digits("EURUSD=X") == 4 and fd._px_digits("USDKRW=X") == 2
