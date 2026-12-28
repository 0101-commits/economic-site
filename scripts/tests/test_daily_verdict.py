"""판정표 — 하루에 한 번 나오는 값(국내 금 · 유로/달러)은 날마다 「늦음」이 되지 않는다."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import spot_sla as S

KST = dt.timezone(dt.timedelta(hours=9))


def at(y, m, d, h, mi=0):
    return dt.datetime(y, m, d, h, mi, tzinfo=KST)


@pytest.mark.parametrize("now,close,state", [
    (at(2026, 12, 23, 10), "2026-12-22", "ok"),
    (at(2026, 12, 23, 10), "2026-12-21", "ok"),       # 다음 날 오전 — 아직 공개 전
    (at(2026, 12, 23, 15), "2026-12-21", "stale"),    # 공개 시각이 지났다
    (at(2026, 12, 23, 10), "2026-12-18", "stale"),
    (at(2026, 12, 26, 12), "2026-12-23", "ok"),       # 성탄절 뒤 토요일 — 24일 종가는 아직 공개 전
    (at(2026, 12, 28, 10), "2026-12-23", "ok"),
])
def test_gold_is_judged_by_trading_day(now, close, state):
    it = S.judge_spot("commodities.GoldKRW", {"srcAt": close + "T15:30:00+09:00"}, now)
    assert it["state"] == state, it


def test_eurusd_is_judged_like_other_fx():
    """유로·달러도 Yahoo 현재가를 쓴다 — 하루 값 면제를 두면 다시 느려져도 감시가 못 잡는다."""
    leaf = {"srcAt": "2026-12-23T09:02:00+09:00"}
    now = at(2026, 12, 23, 11)
    a, b = S.judge_spot("fx.EURUSD", leaf, now), S.judge_spot("fx.USDJPY", leaf, now)
    assert a["state"] == "stale" and (a["state"], a["slaMin"]) == (b["state"], b["slaMin"])


def test_other_fx_stays_on_the_minute_rule():
    it = S.judge_spot("fx.USDKRW", {"srcAt": "2026-12-23T09:02:00+09:00"}, at(2026, 12, 23, 11))
    assert it["state"] == "stale"
