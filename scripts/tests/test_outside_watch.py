"""바깥 감시 — 가짜 응답으로. 알림 주소가 없으면 아무것도 읽지 않고, 한 번의 이상에 한 번만 알린다."""
import ast
import datetime as dt
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import outside_watch as O

NOW = dt.datetime(2026, 12, 23, 11, 0, tzinfo=O.KST)


def test_does_nothing_without_the_webhook(monkeypatch, tmp_path):
    monkeypatch.delenv("DISCORD_WEBHOOK_SYSTEM", raising=False)
    monkeypatch.setenv("ECOM_WATCH_STATE", str(tmp_path / "s.json"))
    monkeypatch.setattr(O, "run", lambda *a: (_ for _ in ()).throw(AssertionError))
    O.main()
    assert not (tmp_path / "s.json").exists()


def test_one_warning_then_one_recovery(monkeypatch):
    sent, bad = [], [True]
    monkeypatch.setattr(O, "CHECKS", {"site": (lambda now: (bad[0], "멈춤"), "사이트 자료")})
    state = {}
    for _ in range(3):
        O.run(NOW, state, lambda m: sent.append(m) or True)
    bad[0] = False
    for _ in range(2):
        O.run(NOW, state, lambda m: sent.append(m) or True)
    assert sent == ["바깥 감시: 멈춤", "바깥 감시: ✅ 사이트 자료 회복"] and state == {}


def test_failed_send_is_retried(monkeypatch):
    monkeypatch.setattr(O, "CHECKS", {"site": (lambda now: (True, "멈춤"), "x")})
    assert O.run(NOW, {}, lambda m: False) == {}


def test_checks_read_public_answers():
    assert O.check_site(NOW, lambda u: {"lastUpdated": "2026-12-23T10:55:00+09:00"})[0] is False
    assert O.check_site(NOW, lambda u: {"lastUpdated": "2026-12-23T09:50:00+09:00"})[0] is True
    assert O.check_wake(NOW, lambda u: {"ghTokenValid": True, "lastDispatchFail": None})[0] is False
    assert O.check_wake(NOW, lambda u: {"lastDispatchFail": {"t": NOW.timestamp() * 1000, "event": "alerts-cron"}})[0] is True
    own = {"repository_id": 1, "head_repository_id": 1}
    traces = lambda m, run=own: (lambda u: {"artifacts": [{"created_at": f"2026-12-23T01:{m:02d}:00Z", "workflow_run": run}]})
    assert O.check_judge(NOW, traces(55))[0] is False and O.check_judge(NOW, traces(30))[0] is True
    assert O.check_judge(NOW, lambda u: {"artifacts": []})[0] is None
    assert O.check_judge(NOW, traces(55, {"repository_id": 1, "head_repository_id": 2}))[0] is None   # 이 저장소의 런이 아니다


def test_server_reaches_the_watch_and_python_stays_old_friendly():
    with open(os.path.join(ROOT, "scripts", "server", "run_toss_snapshot.sh"), encoding="utf-8") as f:
        sh = f.read()
    assert sh.index("RC=$?") < sh.index("scripts/outside_watch.py") < sh.index('exit $RC"')
    with open(os.path.join(ROOT, "scripts", "server", "setup_toss_collector.sh"), encoding="utf-8") as f:
        assert "DISCORD_WEBHOOK_SYSTEM=%q" in f.read()
    for name in ("outside_watch", "judge_trace", "market_dates", "nyse_calendar", "notify_discord", "app_url"):
        with open(os.path.join(ROOT, "scripts", name + ".py"), encoding="utf-8") as f:
            ast.parse(f.read(), feature_version=(3, 10))


def test_one_broken_check_does_not_stop_the_rest(monkeypatch):
    def boom(now):
        raise TypeError("x")
    monkeypatch.setattr(O, "CHECKS", {"a": (boom, "a"), "b": (lambda now: (True, "멈춤"), "b")})
    assert list(O.run(NOW, {}, lambda m: True)) == ["b"]
