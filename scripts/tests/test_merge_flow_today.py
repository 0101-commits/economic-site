"""저장이 겹칠 때 오늘 수급 행은 늦게 받은 쪽이 남는다."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import merge_newer as M  # noqa: E402


def _inv(full_at, portal_at, today, past=100, day="2026-12-23"):
    rows = lambda v: [{"date": "2026-12-22", "foreign": past}, {"date": day, "foreign": v}]      # noqa: E731
    return {"lastFetched": f"2026-12-23T{full_at}+09:00", "portalFetchedAt": f"2026-12-23T{portal_at}+09:00",
            "daily": rows(today), "kosdaq": {"daily": rows(today * 10)}}


def _merge(run, origin):
    base = {"lastUpdated": "2026-12-23T12:10:00+09:00"}
    return M.merge(dict(base, investorTrading=run), dict(base, investorTrading=origin))["investorTrading"]


def test_full_run_keeps_its_past_rows_and_takes_the_later_today_row():
    out = _merge(_inv("12:08:28", "12:08:20", 5, past=111), _inv("11:08:00", "12:12:00", 9))
    assert [r["foreign"] for r in out["daily"]] == [111, 9] and out["kosdaq"]["daily"][-1]["foreign"] == 90
    assert out["portalFetchedAt"].startswith("2026-12-23T12:12") and out["lastFetched"].startswith("2026-12-23T12:08")


def test_light_run_keeps_its_today_row_over_a_newer_full_block():
    out = _merge(_inv("11:08:00", "12:12:00", 9), _inv("12:08:28", "12:08:20", 5, past=111))
    assert [r["foreign"] for r in out["daily"]] == [111, 9]


def test_older_or_missing_portal_time_changes_nothing():
    run = _inv("12:08:28", "12:08:20", 5)
    assert _merge(dict(run), _inv("11:08:00", "12:01:00", 9))["daily"] == run["daily"]
    old = _inv("11:08:00", "12:12:00", 9)
    del old["portalFetchedAt"]
    assert _merge(dict(run), old)["daily"] == run["daily"]


def test_row_that_is_not_from_that_day_is_not_used():
    run = _inv("12:08:28", "12:08:20", 5)
    assert _merge(dict(run), _inv("11:08:00", "12:12:00", 9, day="2026-12-21"))["daily"] == run["daily"]
