"""나스닥이 답하지 않을 때 미국 발표값을 FRED 로 채운다."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import consensus  # noqa: E402
import fetch_data as F  # noqa: E402
from check_releases import act_confirmed  # noqa: E402

KST = F.KST
NOW = dt.datetime(2026, 12, 23, 22, 42, tzinfo=KST)


def _ev(**kw):
    return dict({"iso": "2026-12-23", "dt": "12.23 22:30", "cc": "US", "name": "미국 GDP", "stars": 3, "fore": "+4.3%", "act": ""}, **kw)


def test_fills_only_after_the_series_is_updated_on_release_day():
    old = _ev(act="+3.8%")                      # 지표 이력이 먼저 채운 지난 값
    assert F.fill_fred_act([old], NOW, lambda s: "2026-11-25", lambda *a, **k: 1 / 0) == 0
    assert not act_confirmed(old)
    ev = _ev(act="+3.8%")
    assert F.fill_fred_act([ev], NOW, lambda s: "2026-12-23", lambda s, limit, units: [{"date": "2026-07-01", "value": 4.4}]) == 1
    assert (ev["act"], ev["actSrc"]) == ("+4.4%", F.FRED_ACT_SRC) and act_confirmed(ev)


def test_not_before_release_not_after_a_day_not_over_official():
    seen = []
    v = lambda s: seen.append(s) or "2026-12-23"          # noqa: E731
    F.fill_fred_act([_ev(dt="12.23 23:15")], NOW, v)
    F.fill_fred_act([_ev(iso="2026-12-22", dt="12.22 22:30")], NOW, v)
    F.fill_fred_act([_ev(act="+4.1%", actSrc=consensus.SOURCE)], NOW, v)
    F.fill_fred_act([_ev(name="한국 소비자물가동향")], NOW, v)
    assert seen == []


def test_formats_match_the_calendar():
    for name, value, want in (("미국 비농업고용(NFP)", 119.0, "+119K"), ("미국 주택착공 (Housing Starts)", 1191.0, "1191.0"),
                              ("미국 PCE 물가지수", 0.27, "+0.3%")):
        ev = _ev(name=name)
        F.fill_fred_act([ev], NOW, lambda s: "2026-12-23", lambda *a, value=value, **k: [{"date": "2026-11-01", "value": value}])
        assert ev["act"] == want
    assert set(F._FRED_ACT) <= set(consensus.CONSENSUS_MAP)


def test_value_is_carried_while_nasdaq_is_silent():
    def silent(q):
        raise TimeoutError
    ev, old = _ev(), _ev(act="+4.4%", actSrc=F.FRED_ACT_SRC)
    consensus.apply_consensus([ev], [old], now=NOW, fetch=silent, pause=0)
    assert (ev["act"], ev["actSrc"]) == ("+4.4%", F.FRED_ACT_SRC)


def test_one_nasdaq_value_is_settled_by_fred():
    fill = lambda ev: F.fill_fred_act([ev], NOW, lambda s: "2026-12-23", lambda *a, **k: [{"date": "2026-07-01", "value": 4.4}])   # noqa: E731
    same = _ev(act="+4.4%", actSrc=consensus.SOURCE, actN=1, consAt="2026-12-23T22:41+09:00")
    assert not act_confirmed(same) and fill(same) == 1 and act_confirmed(same) and same["actSrc"] == consensus.SOURCE
    fresh = _ev(act="+4.3%", actSrc=consensus.SOURCE, actN=1, consAt="2026-12-23T22:41+09:00")
    assert fill(fresh) == 0 and fresh["act"] == "+4.3%"
    stuck = _ev(act="+4.3%", actSrc=consensus.SOURCE, actN=1, consAt="2026-12-23T22:31+09:00")
    assert fill(stuck) == 1 and (stuck["act"], stuck["actSrc"]) == ("+4.4%", F.FRED_ACT_SRC) and act_confirmed(stuck)
