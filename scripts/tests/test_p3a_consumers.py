# -*- coding: utf-8 -*-
"""화면 묶음 · AI 요약 입력 · 알림 판정이 같은 잎 값을 읽는지(점검 판 3 6단계 소비자 대조 시험).

한 개의 작은 data.json 모양 dict 를 세 소비자에게 먹인다 — ① build_bundles.Quotes.get(id)["value"] ·
② ai_briefing.build_snapshot(d) 의 칸 · ③ alerts_v2.context.Context.value(id) / src_at(id).
기준 시각 2026-12-04 10:15 KST 고정, 네트워크 없음(conftest 가 막는다 · 세 소비자 모두 메모리 값만 읽는다).

노출 범위: 화면 묶음 · 알림 판정은 네 id 모두 / AI 요약 입력은 KOSPI · USDKRW 만(SOX · Brent 는 스냅샷에 칸이 없다 —
스냅샷은 SP500 · NASDAQ · WTI · Gold 를 싣는다)."""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import ai_briefing as ab  # noqa: E402
import build_bundles as bb  # noqa: E402
from alerts_v2.context import Context  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
NOW = dt.datetime(2026, 12, 4, 10, 15, tzinfo=KST)
# id → (data.json 경로, 값 키, 값, srcAt)
LEAVES = {
    "kospi": ("indices.KOSPI", "price", 2700.5, "2026-12-04T10:12:56+09:00"),
    "sox": ("indices.SOX", "price", 5100.2, "2026-12-04T10:12:10+09:00"),
    "brent": ("commodities.Brent", "price", 74.3, "2026-12-04T10:12:00+09:00"),
    "usdkrw": ("fx.USDKRW", "rate", 1400.5, "2026-12-04T10:12:30+09:00"),
}
# AI 스냅샷 칸: id → 키 (없으면 소비자가 그 id 를 싣지 않는다)
SNAP_KEY = {"kospi": "KOSPI", "usdkrw": "USDKRW"}


def make_data():
    d = {"lastUpdated": "2026-12-04T10:10:00+09:00", "indices": {}, "commodities": {}, "fx": {}, "history": {},
         "marketCalendarKr": {"today": {"date": "2026-12-04", "open": True}}}
    for _id, (path, key, val, src) in LEAVES.items():
        top, name = path.split(".")
        d[top][name] = {key: val, "change": 0.5, "srcAt": src}
    return d


@pytest.fixture(scope="module")
def consumers():
    d = make_data()
    rows = bb.bi.build(d, {})[0]
    quotes = bb.Quotes(d, rows, bb.Clock(NOW, d["marketCalendarKr"]))
    gets = {i: quotes.get(i) for i in LEAVES}
    # 알림 판정: 묶음 띠(화면과 같은 값) + 레지스트리 행 — 실제 Context.load 와 같은 재료
    reg = [{"id": i, "dataPath": LEAVES[i][0]} for i in LEAVES]
    with_strip = Context(now=NOW, data=d, bundles={"main": {"strip": [g for g in gets.values() if g]}},
                         registry={r["id"]: r for r in reg}, mer={})
    no_strip = Context(now=NOW, data=d, bundles={}, registry={r["id"]: r for r in reg}, mer={})
    return d, gets, ab.build_snapshot(d), with_strip, no_strip


def _leaf(d, i):
    top, name = LEAVES[i][0].split(".")
    return d[top][name]


@pytest.mark.parametrize("i", list(LEAVES))
def test_screen_bundle_equals_leaf(consumers, i):
    d, gets, *_ = consumers
    assert gets[i] and gets[i]["value"] == LEAVES[i][2] == _leaf(d, i)[LEAVES[i][1]]


@pytest.mark.parametrize("i", list(SNAP_KEY))
def test_ai_snapshot_equals_leaf(consumers, i):
    d, _g, snap, *_ = consumers
    node = snap[SNAP_KEY[i]]
    assert node.get(LEAVES[i][1]) == LEAVES[i][2]
    assert node.get("change") == _leaf(d, i)["change"]


@pytest.mark.parametrize("i", list(LEAVES))
def test_alert_judge_equals_leaf(consumers, i):
    d, gets, _s, with_strip, no_strip = consumers
    assert with_strip.value(i) == LEAVES[i][2]       # 띠 경로
    assert no_strip.value(i) == LEAVES[i][2]         # 레지스트리 dataPath 경로(띠 없을 때)
    # 소스 시각도 같은 잎의 srcAt — 다르면 값 차이의 까닭이 되므로 함께 못박는다
    want = dt.datetime.fromisoformat(LEAVES[i][3])
    assert no_strip.src_at(i) == want
    assert with_strip.src_at(i) == want
