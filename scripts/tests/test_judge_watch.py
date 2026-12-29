"""알림 판정 끊김 · 대기 런 · 수집 공백 · 만료 예정 — 모두 가짜 응답으로."""
import datetime as dt
import io
import json
import os
import re
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import judge_trace as J
import watchdog as W

KST = J.KST


def at(h, m, day=23):
    return dt.datetime(2026, 12, day, h, m, tzinfo=KST)


def every(start, end):
    out = []
    while start <= end:
        out.append(start)
        start += dt.timedelta(minutes=1)
    return out


def test_one_warning_and_one_recovery_per_incident():
    traces = every(at(9, 1), at(10, 0))
    assert J.decide(traces, at(10, 4), at(9, 59))[0] is None          # 4분 — 아직
    assert J.decide(traces, at(10, 8), at(10, 3))[0] == "warn"
    assert J.decide(traces, at(10, 13), at(10, 8))[0] is None         # 같은 끊김은 한 번
    back = traces + every(at(10, 16), at(10, 18))
    assert J.decide(back, at(10, 18), at(10, 13))[0] == "recover"
    assert J.decide(back, at(10, 23), at(10, 18))[0] is None


def test_outside_market_hours_and_unknown_are_quiet():
    traces = [at(8, 0)]
    assert J.decide(traces, at(9, 4), None)[0] is None                 # 개장 직후 5분 여유
    assert J.decide(traces, at(9, 8), at(9, 3))[0] == "warn"
    assert J.decide(traces, at(20, 0), at(19, 55))[0] is None
    assert J.decide(traces, at(10, 0, 25), None)[0] is None            # 성탄절 휴장
    assert J.times({"artifacts": []}) is None and J.decide(None, at(10, 0), None)[0] is None


def test_only_own_runs_leave_a_trace(monkeypatch):
    """이 저장소의 런이 올린 흔적만 센다 — 출처를 모르는 것도 뺀다."""
    art = lambda h, m, run: {"created_at": at(h, m).isoformat(), "workflow_run": run}
    own, other = {"repository_id": 1, "head_repository_id": 1}, {"repository_id": 1, "head_repository_id": 2}
    listing = {"artifacts": [art(10, 7, other), art(10, 7, None), art(10, 7, {}), art(10, 0, own)]}
    assert J.times(listing) == [at(10, 0)]
    monkeypatch.setattr(W, "_api", lambda _p: listing)
    assert W.check_judge(at(10, 8), at(10, 3))[0][0][0] == "알림 판정"


def test_queued_run_is_told_once(monkeypatch):
    run = {"name": "Stock Alerts", "id": 7, "created_at": at(10, 0).isoformat(), "path": ".github/workflows/stock-alerts.yml"}
    monkeypatch.setattr(W, "_api", lambda p: {"workflow_runs": [run]})
    assert W.check_queued(at(10, 9), None) == []
    assert W.check_queued(at(10, 13), at(10, 8))[0][0] == "Stock Alerts"
    assert W.check_queued(at(10, 18), at(10, 13)) == []


def test_runs_left_queued_by_an_old_outage_are_ignored(monkeypatch):
    """GitHub 장애 때 남은 기록 — 3시간 경계를 지날 때마다 다시 알리지 않는다."""
    old = [{"name": "Stock Alerts", "id": i, "created_at": (at(10, 0) - dt.timedelta(days=d)).isoformat(), "path": "x.yml"}
           for i, d in enumerate((2, 16, 77, 126))]
    monkeypatch.setattr(W, "_api", lambda p: {"workflow_runs": old})
    for m in range(0, 400, 5):
        now = at(10, 0) + dt.timedelta(minutes=m)
        assert W.check_queued(now, now - dt.timedelta(minutes=5)) == []


def test_toss_gap_only_in_market_hours(tmp_path, monkeypatch):
    p = tmp_path / "toss_snapshot.json"
    p.write_text(json.dumps({"generatedAt": at(10, 0).isoformat()}), encoding="utf-8")
    monkeypatch.setattr(W, "TOSS_SNAPSHOT", str(p))
    assert W.check_toss_gap(at(10, 30), at(10, 25)) == []
    assert W.check_toss_gap(at(10, 42), at(10, 37))[0][0] == "토스 수집"
    assert W.check_toss_gap(at(10, 47), at(10, 42)) == []
    assert W.check_toss_gap(at(20, 0), None) == []


def test_expiry_is_told_at_30_and_7_days():
    end = at(0, 0, 23) + dt.timedelta(days=40)
    day = lambda left: end - dt.timedelta(days=left)
    assert W.check_expiry(day(31), day(32), end) == []
    assert W.check_expiry(day(29.9), day(30.1), end)
    assert W.check_expiry(day(20), day(20.1), end) == []
    assert W.check_expiry(day(6.9), day(7.1), end)


def _health(monkeypatch, answer):
    def open_(req, timeout=None):
        assert req.full_url == W.ca.WORKER + "/health" and "Authorization" not in req.headers
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())
    monkeypatch.setattr(W.urllib.request, "urlopen", open_)


def test_expiry_comes_from_the_server(monkeypatch):
    _health(monkeypatch, {"ghTokenExpires": "2027-12-29 03:00:00 UTC"})
    assert W._token_expiry() == dt.datetime(2027, 12, 29, 3, 0, tzinfo=dt.timezone.utc)
    for answer in ({"ok": True}, {"ghTokenExpires": None}, {"ghTokenExpires": "later"}):    # 아직 멀거나 서버가 모르면 지어내지 않는다
        _health(monkeypatch, answer)
        assert W._token_expiry() is None


def test_unknown_or_far_expiry_asks_github_nothing(monkeypatch):
    monkeypatch.setattr(W, "_prev_check", lambda *_a: pytest.fail("GitHub 에 물었다"))
    for end in (None, dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=31)):
        monkeypatch.setattr(W, "_token_expiry", lambda end=end: end)
        assert W._tell_expiry() is True


def test_alert_job_leaves_a_trace_and_has_a_time_limit():
    with open(os.path.join(ROOT, ".github", "workflows", "stock-alerts.yml"), encoding="utf-8") as f:
        text = f.read()
    assert f"name: {J.NAME}" in text and "steps.judge_v2.outcome == 'success'" in text
    assert len(re.findall(r"id: judge_(?:v2|old)\n        timeout-minutes: [2-4]\b", text)) == 2
    for p in ("scripts/check_alerts.py", "scripts/alerts_v2/run.py"):
        with open(os.path.join(ROOT, p), encoding="utf-8") as f:
            assert "faulthandler.dump_traceback_later(170)" in f.read()


def test_expiry_header_in_both_forms():
    utc = dt.datetime(2027, 1, 2, 3, 0, tzinfo=dt.timezone.utc)
    assert W._expiry_time("2027-01-02 03:00:00 UTC") == utc == W._expiry_time("2027-01-02 12:00:00 +0900")


def test_half_hour_watch_tells_expiry(monkeypatch):
    """만료 예정은 30분 감시가 본다(비밀값 없이 서버 상태로). 못 알린 런은 감시로 세지 않는다."""
    wf = os.path.join(ROOT, ".github", "workflows")
    assert not os.path.exists(os.path.join(wf, "token-expiry.yml"))
    now, sent, ok = dt.datetime.now(dt.timezone.utc), [], [True]
    left = [6.99]
    monkeypatch.setenv("WATCHDOG_MODE", "silence")
    monkeypatch.setattr(W, "_prev_check", lambda wf="watchdog.yml": now - dt.timedelta(minutes=30))
    monkeypatch.setattr(W, "_token_expiry", lambda: now + dt.timedelta(days=left[0]))
    monkeypatch.setattr(W, "_tell_screen_errors", lambda: True)
    rounds = []
    monkeypatch.setattr(W, "_silence_round", lambda: rounds.append(1))
    monkeypatch.setattr(W.notify_discord, "system", lambda b, title="", **_k: sent.append(title + b) or ok[0])
    W.main()
    assert len(sent) == 1 and "만료" in sent[0] and "GH_ACTIONS_TOKEN" in sent[0]
    left[0] = 20
    W.main()
    assert len(sent) == 1
    left[0], ok[0] = 6.99, False
    with pytest.raises(SystemExit):
        W.main()
    def down():
        raise W.urllib.error.URLError("down")
    monkeypatch.setattr(W, "_token_expiry", down)
    W.main()                                                   # 서버를 못 물은 것은 화면 오류 점검이 이미 실패로 남긴다
    assert len(rounds) == 4                                    # 어느 때든 나머지 점검은 돈다

