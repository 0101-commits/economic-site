"""수집 시간 줄이기 — 답하지 않는 서버에서 멈추기 · ECB 곡선 묶음 조회 · 저장 재시도의 얕은 fetch."""
import datetime as dt
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import consensus  # noqa: E402
import fetch_data as F  # noqa: E402
import intl_sources  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
UTC = dt.timezone.utc
TENORS = [t for t in F._YC_TERMS if t != "1M"]


def test_silent_server_stops_after_two_timeouts():
    asked, st = [], {"requests": 0, "failed": 0}

    def silent(q):
        asked.append(q)
        raise TimeoutError("The read operation timed out")
    consensus._fetch_days([f"2026-12-{d:02d}" for d in range(1, 21)], silent, 0, st)
    assert len(asked) == 2 and st["silent"]


def test_other_errors_keep_going_and_a_success_resets():
    st, n = {"requests": 0, "failed": 0}, []

    def flaky(q):
        n.append(q)
        if len(n) % 2:
            raise TimeoutError("timed out")
        return [q]
    got = consensus._fetch_days([f"2026-12-{d:02d}" for d in range(1, 7)], flaky, 0, st)
    assert len(n) == 6 and len(got) == 3 and "silent" not in st


def _curve(day):
    return {"current": [None] + [1.0] * 9, "source": "ECB", "preserved_reason": "tenor",
            "series": [{"tenor": t, "data": [{"date": day, "value": 1.0}]} for t in TENORS]}


def test_curve_is_asked_only_when_a_newer_day_can_exist(monkeypatch):
    at = lambda *a: dt.datetime(*a, tzinfo=UTC)          # noqa: E731
    assert F._ecb_curve_current(_curve("2026-12-21"), at(2026, 12, 23, 3))
    assert not F._ecb_curve_current(_curve("2026-12-21"), at(2026, 12, 23, 13))
    assert F._ecb_curve_current(_curve("2026-12-18"), at(2026, 12, 21, 13))      # 월요일 — 금요일 값이 최신
    short = _curve("2026-12-22")
    short["series"].pop()
    assert not F._ecb_curve_current(short, at(2026, 12, 23, 13)) and not F._ecb_curve_current(None)


def _payload(tenors):
    return {"structure": {"dimensions": {"observation": [{"values": [{"id": "2026-12-21"}, {"id": "2026-12-22"}]}],
                                         "series": [{"values": [{"id": "B"}]}, {"values": [{"id": f"SR_{t}"} for t in tenors]}]}},
            "dataSets": [{"series": {f"0:{i}": {"observations": {"1": [i + 0.5], "0": [i + 0.1]}} for i in range(len(tenors))}}]}


def test_batch_gives_each_tenor_its_own_rows_and_missing_ones_are_asked(monkeypatch):
    monkeypatch.setattr(intl_sources, "_get_json", lambda *a, **k: _payload(TENORS[:-1]))
    one = []
    monkeypatch.setattr(intl_sources, "fetch_ecb", lambda k, n: one.append(k) or [("2026-12-22", 9.9)])
    out = F.fetch_ecb_yield_curve_eu()
    assert out["current"] == [None, 0.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 9.9]
    assert len(one) == 1 and one[0].endswith("SR_30Y")


def test_batch_failure_tries_singles_but_gives_up_after_two(monkeypatch):
    def down(*a, **k):
        raise TimeoutError
    one = []
    monkeypatch.setattr(intl_sources, "fetch_ecb_many", down)
    monkeypatch.setattr(intl_sources, "fetch_ecb", lambda k, n: one.append(k) or down())
    assert F.fetch_ecb_yield_curve_eu() is None and len(one) == 2


def test_push_retry_never_pulls_the_whole_history():
    for p in glob.glob(os.path.join(ROOT, ".github", "workflows", "*.yml")):
        for line in open(p, encoding="utf-8"):
            if "git fetch" in line and "origin" in line and not line.lstrip().startswith("#"):
                assert "--depth=1" in line, (os.path.basename(p), line.strip())


def test_reused_curve_drops_every_carried_mark(monkeypatch):
    prev = _curve("2099-01-01")
    prev["series"][0].update(preserved=True, preservedAt="x")
    monkeypatch.setattr(intl_sources, "fetch_ecb_many", lambda *a, **k: 1 / 0)
    out = F.fetch_ecb_yield_curve_eu(prev)
    assert "preserved" not in str(out) and prev["series"][0]["preserved"]


def test_silent_stop_does_not_mark_unasked_days_as_scanned():
    src = open(os.path.join(ROOT, "scripts", "consensus.py"), encoding="utf-8").read()
    assert src.count("scanned_to = min(") == src.count('st.get("silent") or st.get("budgetHit")) else min(qs)') == 2
