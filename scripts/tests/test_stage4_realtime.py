"""데이터 확보 개편 4단계 — 허브 값을 알림 판정에, 국내 지수 값 시각, 발표값 직접 조회, 장중 수급 갱신."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fetch_data as F  # noqa: E402
from alerts_v2 import judges_flow_cal as FC  # noqa: E402
from alerts_v2 import judges_market as JM  # noqa: E402
from alerts_v2 import schema  # noqa: E402
from alerts_v2.context import KST, Context, release_lane  # noqa: E402
from alerts_v2.events import run_event  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "v2")
EVS = schema.by_id(schema.load_events())


def _ctx(now):
    return Context.load(now=now, root=FIX)


def _item(p, cp, at):
    return {"p": p, "c": round(p - p / (1 + cp / 100), 4), "cp": cp, "t": at.isoformat(), "src": "naver"}


# ---- 허브 → 판정 ----
def test_delayed_asian_index_is_judged():
    now = dt.datetime(2026, 10, 6, 11, 0, tzinfo=KST)
    c = _ctx(now)
    v = 60000.0
    assert c.apply_live_hub(lambda: {"nikkei": _item(v * 0.96, -3.4, now - dt.timedelta(minutes=17))}) == ["nikkei"]
    assert [h.target for h in run_event(c, EVS["A1"]) if h.target == "nikkei"] == ["nikkei"]
    late = _ctx(now)
    assert late.apply_live_hub(lambda: {"nikkei": _item(v * 0.96, -3.4, now - dt.timedelta(minutes=31))}) == []


def test_hub_value_in_other_unit_is_ignored():
    now = dt.datetime(2026, 10, 6, 11, 0, tzinfo=KST)
    c = _ctx(now)
    v = c.value("gold")
    assert v and c.apply_live_hub(lambda: {"gold": _item(v * 2204.6, 1.0, now)}) == []
    assert c.value("gold") == v


def test_kr_swing_uses_naver_time_even_if_data_file_is_old():
    now = dt.datetime(2026, 10, 6, 10, 30, tzinfo=KST)
    c = _ctx(now)
    c._strip["kospi"] = dict(c.strip("kospi") or {"id": "kospi"}, srcAt="2026-10-06T10:00:00+09:00")   # 30분 멈춘 자료 파일
    q = {"value": 5000.0, "change": -200.0, "changePct": -3.85, "asOf": "2026-10-06T10:29:50+09:00", "live": True}
    c.apply_live_kr(lambda t, n: q if t == "kospi" else None)
    assert not JM._src_stale(c, "kospi")


# ---- 발표값 ----
DAY = "2026-10-14"
AT = dt.datetime(2026, 10, 14, 21, 30, tzinfo=KST)


def _ev(**kw):
    return dict({"iso": DAY, "dt": "10.14 21:30", "cc": "US", "name": "미국 CPI (전월비)", "stars": 3, "fore": "+0.3%", "act": "", "prev": "+0.2%"}, **kw)


def _rows(actual):
    return [{"country": "United States", "eventName": "CPI", "actual": actual, "consensus": "0.3%", "previous": "0.2%", "gmt": "08:30"},
            {"country": "United States", "eventName": "CPI", "actual": "2.9%", "consensus": "2.9%", "previous": "2.8%", "gmt": "08:30"}]


def test_lane_splits_runs_without_overlap():
    m = lambda x: AT + dt.timedelta(minutes=x)          # noqa: E731
    assert [release_lane(_ev(), m(x)) for x in (-1, 0, 35, 36, 38, 39)] == ["", "light", "light", "", "", "full"]
    assert release_lane(_ev(name="한국 고용동향"), m(1)) == "full"


def _cal_ctx(minute, ev):
    c = _ctx(AT + dt.timedelta(minutes=minute))
    c.data["economicCalendar"] = {"events": [ev]}
    c.release_run = "light"
    return c


def test_release_needs_same_value_in_two_runs():
    asked = []

    def fetch(q):
        asked.append(q)
        return _rows("0.5%")
    c1 = _cal_ctx(1, _ev())
    seen = c1.apply_live_calendar({}, fetch)
    assert asked and c1.calendar[0]["act"] == "+0.5%" and FC._released_today(c1, EVS["E2"]) == []
    c2 = _cal_ctx(2, _ev())
    seen = c2.apply_live_calendar(seen, fetch)
    assert [e["name"] for e, _ in FC._released_today(c2, EVS["E2"])] == ["미국 CPI (전월비)"]
    c3 = _cal_ctx(3, _ev())
    c3.apply_live_calendar(seen, fetch)
    assert len(asked) == 2 and c3.calendar[0]["act"] == "+0.5%"      # 확정된 값은 매분 다시 묻지 않고 잇는다
    c3.release_run = "full"
    assert FC._released_today(c3, EVS["E2"]) == []                       # 풀 런은 light 런 몫을 건드리지 않는다


def test_held_decision_counts_by_time_not_by_run():
    """결정 직후 나스닥이 「실제 = 이전」을 몇 분 줘도 1분 간격 4번으로 확정하지 않는다."""
    row = [{"country": "United States", "eventName": "Fed Interest Rate Decision", "actual": "4.00%", "consensus": "3.75%", "previous": "4.00%"}]
    ev = lambda: _ev(name="미국 FOMC 회의", fore="3.75%", prev="4.00%")          # noqa: E731
    seen, first = {}, None
    for m in range(1, 20):
        c = _cal_ctx(m, ev())
        seen = c.apply_live_calendar(seen, lambda q: row)
        assert c.calendar[0]["act"]
        if first is None and FC._released_today(c, EVS["E2"]):
            first = m
    assert first == 10


def test_run_wires_release_state():
    """run.py 배선 — light 런이 발표 일정이 있으면 E2 를 할 일에 넣고, 첫 값을 상태 파일에 남긴다."""
    import inspect

    from alerts_v2 import run
    src = inspect.getsource(run.main)
    assert '("E2", "E3")' in src and "_releases" in src and 'args.mode == "light"' in src


def test_release_fetch_failure_keeps_file_value():
    def boom(q):
        raise OSError("down")
    c = _cal_ctx(7, _ev(act="+0.4%", actSrc="나스닥 경제 일정", actN=2, consSrc="나스닥 경제 일정", consAt="2026-10-14T20:00+09:00"))
    c.apply_live_calendar({}, boom)
    assert [e["act"] for e, _ in FC._released_today(c, EVS["E2"])] == ["+0.4%"]


def test_no_release_no_request():
    c = _cal_ctx(60, _ev())
    assert c.apply_live_calendar({}, lambda q: 1 / 0) == {}


# ---- 수집 ----
NOW = dt.datetime(2026, 12, 23, 10, 30, tzinfo=KST)


def test_naver_failure_keeps_recent_naver_value():
    old = {"price": 5200.0, "change": 0.5, "src": "naver", "srcAt": "2026-12-23T10:27:00+09:00"}
    yahoo = {"price": 5180.0, "change": 0.1, "src": "naver", "srcAt": "2026-12-23T10:10:00+09:00"}
    ind = {"KOSPI": dict(yahoo)}
    assert F._keep_naver_index(ind, "KOSPI", {"indices": {"KOSPI": old}}, NOW) and ind["KOSPI"] == old
    ind = {"KOSPI": dict(yahoo)}
    stale = dict(old, srcAt="2026-12-23T10:05:00+09:00")
    assert not F._keep_naver_index(ind, "KOSPI", {"indices": {"KOSPI": stale}}, NOW)
    assert ind["KOSPI"]["price"] == 5180.0 and "src" not in ind["KOSPI"]


def test_light_flows_refreshes_today_only(monkeypatch):
    import investor_flows
    monkeypatch.setattr(F, "_kr_in_session", lambda now=None: True)
    monkeypatch.setattr(investor_flows, "naver_day", lambda m, d, timeout=10: {"date": "2026-12-23", "foreign": 7.0, "inst": 1.0, "retail": -8.0})
    d = {"investorTrading": {"daily": [{"date": "2026-12-22", "foreign": 1.0}], "lastFetched": "L", "portalFetchedAt": "2026-12-23T10:08:00+09:00",
                             "kosdaq": {"daily": [{"date": "2026-12-23", "foreign": 2.0}]}}}
    assert F._light_flows(d, NOW) == 2
    inv = d["investorTrading"]
    assert [r["foreign"] for r in inv["daily"]] == [1.0, 7.0] and inv["kosdaq"]["daily"][-1]["foreign"] == 7.0
    assert inv["lastFetched"] == "L" and inv["portalFetchedAt"].startswith("2026-12-23T10:30")
    assert F._light_flows(d, NOW + dt.timedelta(minutes=5)) == 0          # 8분이 안 지났다
