"""미국 발표 일정 — FRED 가 빈 답이나 거절을 주어도 일정이 조용히 사라지지 않는다(2026-12-29).

12-29 자료에서 1월 미국 고용 · 물가 일정이 통째로 없었고, 기록도 알림도 없었다. FRED 는 200 으로 답했으나 이듬해 날짜가 비어 있었다.
"""
import os
import sys
import types
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import fetch_data as fd  # noqa: E402
import net_count  # noqa: E402
import release_schedule  # noqa: E402
import us_release_dates as us  # noqa: E402

NOW = datetime(2026, 12, 29, 16, 0, tzinfo=fd.KST)
CPI, NFP = "미국 CPI (전월비)", "미국 비농업고용(NFP)"


class _Res:
    def __init__(self, code=200, dates=()):
        self.status_code, self._d = code, [{"release_id": 1, "date": x} for x in dates]

    def json(self):
        return {"release_dates": self._d}


def _fred(monkeypatch, answer):
    """answer(rid, 앞으로인가) → _Res. 열쇠와 지금 시각을 고정한다."""
    monkeypatch.setattr(fd, "FRED_API_KEY", "SECRETKEY")
    monkeypatch.setattr(fd, "requests", types.SimpleNamespace(
        get=lambda url, params=None, **kw: answer(params["release_id"], params["include_release_dates_with_no_data"] == "true")))


def _by_name(cal, name):
    return [e for e in cal["events"] if e["name"] == name]


# ── 공식 표 ──────────────────────────────────────────────

def test_official_table_covers_every_release_on_weekdays():
    assert set(us.TABLE[2027]) == set(fd.FRED_KEY_RELEASES)
    for rid, days in us.TABLE[2027].items():
        assert len(days) == 12, rid
        assert all(date(2027, m, d).weekday() < 5 for m, d in enumerate(days, 1)), rid
    assert us.between(10, "2026-12-29", "2027-02-12") == ["2027-01-13", "2027-02-11"]
    assert us.between(50, "2027-01-08", "2027-01-08") == ["2027-01-08"]
    assert us.between(10, "2028-01-01", "2028-03-01") == [] and us.between(999, "2027-01-01", "2027-12-31") == []


# ── 일정 채우기 ────────────────────────────────────────────

def test_empty_fred_future_is_filled_from_official_table(monkeypatch):
    _fred(monkeypatch, lambda rid, ahead: _Res(200, [] if ahead else ["2026-12-10"]))
    cal = fd.fetch_economic_calendar(now=NOW)
    cpi = _by_name(cal, CPI)
    assert [(e["iso"], e["dt"]) for e in cpi] == [("2026-12-10", "12.10 22:30"), ("2027-01-13", "01.13 22:30"), ("2027-02-11", "02.11 22:30")]
    assert cpi[0]["source"].startswith("FRED:") and cpi[1]["source"].startswith("OMB:")
    st = cal["us"]
    assert CPI in st["fredEmpty"] and st["filled"] >= 8 and not st.get("missing") and not st.get("failed")


def test_fred_date_wins_and_difference_is_recorded(monkeypatch):
    def answer(rid, ahead):
        if rid == 10:
            return _Res(200, ["2027-01-14"] if ahead else ["2026-12-10"])
        return _Res(200, us.between(rid, "2026-12-29", "2027-02-12") if ahead else ["2026-12-15"])
    _fred(monkeypatch, answer)
    cal = fd.fetch_economic_calendar(now=NOW)
    assert [e["iso"] for e in _by_name(cal, CPI)] == ["2026-12-10", "2027-01-14", "2027-02-11"]      # 1월은 FRED, 빈 2월은 공식 표
    assert cal["us"]["mismatch"] == [{"name": CPI, "fred": "2027-01-14", "official": "2027-01-13"}]


def test_refused_release_keeps_previous_events_and_says_why(monkeypatch):
    _fred(monkeypatch, lambda rid, ahead: _Res(400) if rid == 10 else _Res(200, [] if ahead else ["2026-12-15"]))
    prev = [{"dt": "12.10 22:30", "cc": "US", "name": CPI, "act": "+0.3%", "source": "FRED:release_id=10", "iso": "2026-12-10"},
            {"dt": "09.11 21:30", "cc": "US", "name": CPI, "act": "+0.1%", "source": "FRED:release_id=10", "iso": "2026-09-11"}]
    cal = fd.fetch_economic_calendar(prev, now=NOW)
    cpi = _by_name(cal, CPI)
    assert [e["iso"] for e in cpi] == ["2026-12-10", "2027-01-13", "2027-02-11"]                        # 창 밖(9월)은 잇지 않는다
    assert cpi[0]["preserved"] is True and cpi[0]["act"] == "+0.3%"
    assert cal["us"]["failed"] == {CPI: "HTTP 400"} and "SECRETKEY" not in str(cal["us"])


def test_past_official_date_is_not_shown_as_released(monkeypatch):
    """FRED 가 답했는데 그 날이 없으면 발표가 미뤄진 것이다 — 지난 예정일을 발표된 것처럼 싣지 않는다."""
    _fred(monkeypatch, lambda rid, ahead: _Res(200, []))
    cal = fd.fetch_economic_calendar(now=datetime(2027, 1, 20, 9, 0, tzinfo=fd.KST))
    assert "2027-01-13" not in [e["iso"] for e in _by_name(cal, CPI)]
    cal = fd.fetch_economic_calendar(now=datetime(2027, 1, 14, 0, 30, tzinfo=fd.KST))                     # 발표 두 시간 뒤 — 아직 싣는다
    assert "2027-01-13" in [e["iso"] for e in _by_name(cal, CPI)]


def test_month_without_any_date_is_reported_as_missing(monkeypatch):
    _fred(monkeypatch, lambda rid, ahead: _Res(200, []))
    monkeypatch.setattr(us, "TABLE", {})
    st = fd.fetch_economic_calendar(now=NOW)["us"]
    assert f"{NFP} 2027-01" in st["missing"] and not any(x.endswith("2027-02") for x in st["missing"])      # 2월은 창에 일부만 걸린다


def test_us_calendar_alert_is_sent_once_per_problem(monkeypatch):
    sent = []
    monkeypatch.setitem(sys.modules, "notify_discord", types.SimpleNamespace(system=lambda text, **kw: sent.append(text) or True))
    st = fd._alert_us_calendar({"fredEmpty": [CPI, NFP], "filled": 8}, {}, NOW)
    assert len(sent) == 1 and "FRED" in sent[0] and "공식 일정표" in sent[0]
    st = fd._alert_us_calendar({"fredEmpty": [CPI], "filled": 7}, st, NOW)
    assert len(sent) == 1                                                                                # 같은 문제는 다시 알리지 않는다
    st = fd._alert_us_calendar({"fredEmpty": [CPI], "missing": [f"{CPI} 2028-01"], "filled": 0}, st, NOW)
    assert len(sent) == 2 and "2028-01" in sent[1]
    st = fd._alert_us_calendar({"filled": 0}, st, NOW)
    assert not st["alerted"]
    fd._alert_us_calendar({"fredEmpty": [CPI], "filled": 1}, st, NOW)
    assert len(sent) == 3                                                                                # 풀렸다가 다시 생기면 또 한 번


def test_single_refusal_is_not_alerted_until_it_repeats(monkeypatch):
    sent = []
    monkeypatch.setitem(sys.modules, "notify_discord", types.SimpleNamespace(system=lambda text, **kw: sent.append(text) or True))
    st = {}
    for _ in range(2):
        st = fd._alert_us_calendar({"failed": {CPI: "HTTP 500"}, "filled": 0}, st, NOW)
    assert sent == [] and st["failRuns"] == 2
    st = fd._alert_us_calendar({"failed": {CPI: "HTTP 500"}, "filled": 0}, st, NOW)
    assert len(sent) == 1 and "HTTP 500" in sent[0]


def test_failed_send_is_tried_again(monkeypatch):
    monkeypatch.setitem(sys.modules, "notify_discord", types.SimpleNamespace(system=lambda text, **kw: False))
    assert not fd._alert_us_calendar({"fredEmpty": [CPI], "filled": 1}, {}, NOW)["alerted"]


def test_official_events_count_as_us_events():
    """미국 일정을 직전 값으로 이을 때 공식 표로 채운 줄도 함께 잇는다."""
    prev = [{"iso": "2027-01-13", "name": CPI, "source": "OMB:release_id=10"}]
    out = fd._merge_calendar([], [], prev, date(2026, 12, 29))
    assert out and out[0]["preserved"] is True


def test_next_release_uses_official_date_when_fred_is_empty(monkeypatch):
    class R:
        def __init__(self, j):
            self._j = j

        def json(self):
            return self._j
    monkeypatch.setattr(release_schedule, "requests", types.SimpleNamespace(
        get=lambda url, **kw: R({"releases": [{"id": 10}]} if "series/release" in url else {"release_dates": []})))
    at = release_schedule.fred_next("CPIAUCSL", date(2026, 12, 29), "k", {})
    assert at.isoformat() == "2027-01-13T13:30:00+00:00"


# ── 오래 답이 없는 출처는 하루 한 번 ─────────────────────────────

def _rec(streak, at):
    return {"consecutiveFailRuns": streak, "lastCallAt": at}


def test_long_dead_secondary_source_rests_for_the_day():
    ss = {"api.nasdaq.com": _rec(40, "2026-12-29T09:13:07+09:00"), "api.allorigins.win": _rec(3, "2026-12-29T09:13:07+09:00"),
          "kr.investing.com": _rec(12, "2026-12-28T22:10:00+09:00"), "data-dbg.krx.co.kr": _rec(30, "2026-12-29T09:13:07+09:00")}
    assert fd._resting_hosts(ss, NOW) == {"api.nasdaq.com"}      # 열 번 미만 · 어제 물은 곳 · 본 원천은 계속 묻는다
    assert fd._resting_hosts(None, NOW) == set()


def test_resting_host_is_not_called_and_keeps_its_record():
    hb, calls = fd._HostBreaker(), []
    hb.rest = {"api.nasdaq.com"}
    for fn in (lambda: hb._call(lambda u, *a, **k: calls.append(u), "https://api.nasdaq.com/x"),):
        try:
            fn()
            raise AssertionError("쉬는 출처를 불렀다")
        except fd._requests.exceptions.ConnectionError as e:
            assert "하루 한 번" in str(e)
    assert calls == [] and hb.status_snapshot() == {}            # 안 부른 것은 세지 않는다 → 직전 기록이 그대로 남는다


def test_urllib_window_respects_resting_hosts(monkeypatch):
    called = []
    monkeypatch.setattr(net_count.urllib.request, "urlopen", lambda *a, **k: called.append(a))
    monkeypatch.setattr(net_count, "_gate", lambda host: host == "api.nasdaq.com")
    assert net_count.resting("api.nasdaq.com") and not net_count.resting("example.com")
    try:
        net_count.urlopen("https://api.nasdaq.com/x")
        raise AssertionError("쉬는 출처를 불렀다")
    except OSError as e:
        assert "하루 한 번" in str(e)
    assert called == []


def test_dead_source_is_reported_after_three_days_even_when_asked_once_a_day(monkeypatch):
    sent = []
    monkeypatch.setitem(sys.modules, "notify_discord", types.SimpleNamespace(system=lambda text, **kw: sent.append(text) or True))
    down = {"api.nasdaq.com": {"calls": 2, "fails": 2, "lastError": "timed out", "lastOkAt": None}}
    ss = fd._source_status(down, {"api.nasdaq.com": {"consecutiveFailRuns": 11, "failSince": "2026-12-28T09:00:00+09:00"}}, NOW)
    assert ss["api.nasdaq.com"]["failSince"] == "2026-12-28T09:00:00+09:00"
    fd._alert_dead_sources(ss, now=NOW)
    assert sent == []                                            # 아직 이틀째
    ss = fd._source_status(down, {"api.nasdaq.com": {"consecutiveFailRuns": 12, "failSince": "2026-12-25T09:00:00+09:00"}}, NOW)
    fd._alert_dead_sources(ss, now=NOW)
    assert len(sent) == 1 and "api.nasdaq.com" in sent[0]
    up = fd._source_status({"api.nasdaq.com": {"calls": 1, "fails": 0, "lastOkAt": "x"}}, ss, NOW)
    assert "failSince" not in up["api.nasdaq.com"]
    first = fd._source_status(down, {}, NOW)
    assert first["api.nasdaq.com"]["failSince"] == NOW.isoformat(timespec="seconds")
