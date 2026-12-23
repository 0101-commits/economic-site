"""묶음 동시 수집 — 값 · 오류 · 마감 처리가 차례 수집과 같고, 공유 집계가 어긋나지 않는다."""
import os
import re
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fetch_data as F  # noqa: E402
from ahead import Ahead  # noqa: E402

quiet = lambda *_: None      # noqa: E731


def test_groups_overlap_and_keep_their_own_order():
    seen, gate = [], threading.Barrier(2, timeout=5)

    def a1():
        gate.wait()                      # 두 묶음이 함께 돌아야만 지나간다
        seen.append("a1")
        return 1

    def a2():
        seen.append("a2")
        return 2

    def b1():
        gate.wait()
        return 3
    h = Ahead(quiet)
    h.start("a", [a1, a2], 5)
    h.start("b", [b1], 5)
    assert (h.take(a2), h.take(b1), h.take(a1)) == (2, 3, 1) and seen == ["a1", "a2"]


def test_late_group_gives_empty_and_is_recorded():
    stop = threading.Event()

    def slow():
        stop.wait(5)
        return {"late": 1}

    def after():
        return {"x": 1}
    h = Ahead(quiet)
    h.start("s", [slow, after], 0.1)
    t = time.monotonic()
    assert h.take(slow) == {} and h.take(after) == {} and h.late == ["slow", "after"]
    assert time.monotonic() - t < 2
    stop.set()


def test_error_is_raised_where_the_value_is_used_and_does_not_stop_the_group():
    def bad():
        raise ValueError("x")

    def good():
        return 7
    h = Ahead(quiet)
    h.start("g", [bad, good], 5)
    with pytest.raises(ValueError):
        h.take(bad)
    assert h.take(good) == 7


def test_not_started_or_serial_mode_calls_in_place(monkeypatch):
    def f():
        return threading.current_thread() is threading.main_thread()
    assert Ahead(quiet).take(f) is True
    monkeypatch.setenv("COLLECT_SERIAL", "1")
    h = Ahead(quiet)
    h.start("g", [f], 5)
    assert h.take(f) is True


def test_shared_counters_are_exact_under_threads():
    b = F._HostBreaker()

    class R:
        status_code = 200
    ts = [threading.Thread(target=lambda: [b._call(lambda u: R(), "https://h.test/x") for _ in range(200)]) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert b.status_snapshot()["h.test"]["calls"] == 1600


def test_fred_calls_from_two_groups_stay_spaced(monkeypatch):
    monkeypatch.setattr(F, "FRED_MIN_GAP_S", 0.05)
    at = []

    def go():
        for _ in range(4):
            F._fred_pace()
            at.append(time.monotonic())
    ts = [threading.Thread(target=go) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    at.sort()
    assert at[-1] - at[0] >= 0.05 * 11 * 0.9


def test_every_started_function_is_taken_in_the_build():
    src = open(F.__file__, encoding="utf-8").read()
    body = src[src.index("def build_data("):]
    body = body[:body.index("\ndef ", 10)]
    started = set(re.findall(r"\bfetch_\w+", "".join(re.findall(r"ahead\.start\((.*?)\n    (?=ahead|\w|#)", body, re.S)) + body[body.index("ahead.start"):body.index("ahead.start(\"news\"") + 60]))
    taken = set(re.findall(r"ahead\.take\((\w+)\)", body))
    assert started == taken and len(taken) == 8
