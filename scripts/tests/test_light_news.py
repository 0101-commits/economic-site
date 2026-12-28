# -*- coding: utf-8 -*-
"""장중 뉴스 20분(2026-12-28 갱신 속도 4단계)과 영국 물가 ONS 직접(3단계)."""
import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch_data as fd  # noqa: E402
import intl_sources  # noqa: E402
import merge_newer  # noqa: E402

MON = datetime(2026, 12, 28, 10, 0, tzinfo=fd.KST)


def _news(at, by=None, topics=("채권", "외환")):
    n = {"lastFetched": at.isoformat(), **{t: [{"title": at.isoformat()}] for t in topics}}
    return {**n, "by": by} if by else n


@pytest.mark.parametrize("now,age,due", [
    (MON, 19, False), (MON, 20, True),
    (MON.replace(hour=8, minute=29), 60, False), (MON.replace(hour=16), 60, False),
    (MON - timedelta(days=1), 60, False),                      # 일요일
])
def test_news_due(now, age, due):
    assert fd._news_due({"news": _news(now - timedelta(minutes=age))}, now) is due


def test_news_due_without_previous():
    assert fd._news_due({}, MON) is True


class _Got:
    def __init__(self, v):
        self.v = v

    def take(self, fn):
        return self.v


def test_light_news_keeps_previous_when_topic_missing():
    old = _news(MON)
    d = {"news": old}
    assert fd._light_news(d, _Got(_news(MON + timedelta(minutes=20), topics=("채권",)))) == 0 and d["news"] is old
    assert fd._light_news(d, _Got({})) == 0 and d["news"] is old
    assert fd._light_news(d, _Got(_news(MON + timedelta(minutes=20)))) == 1 and d["news"]["by"] == "light"


def test_merge_newer_news_wins_either_way():
    old, new = _news(MON), _news(MON + timedelta(minutes=20), by="light")
    for run, origin in ((old, new), (new, old)):
        out = merge_newer.merge({"news": dict(run)}, {"news": dict(origin)}, this_run="light", now=MON)
        assert out["news"]["lastFetched"] == new["lastFetched"]


def test_light_part_carries_only_its_own_news():
    old, new = _news(MON), _news(MON + timedelta(minutes=20), by="light")
    assert "news" not in merge_newer.light_part({"news": old})
    part = merge_newer.light_part({"news": new})
    assert merge_newer.with_light({"news": old}, part)["news"] == new
    newer = _news(MON + timedelta(minutes=40))
    assert merge_newer.with_light({"news": newer}, part)["news"] == newer


def test_uk_cpi_comes_from_ons_only(monkeypatch):
    assert "cpi_uk" in intl_sources.ONS_SERIES and "cpi_uk" not in intl_sources.OECD_SERIES
    monkeypatch.setattr(intl_sources, "_get_json", lambda u: {"months": [
        {"label": "2026 OCT", "value": "3.6"}, {"label": "2026 NOV", "value": "3.6"}]} if "/d7g7/mm23/data" in u else {})
    assert intl_sources.fetch_ons(intl_sources.ONS_SERIES["cpi_uk"][0]) == [("2026-10", 3.6), ("2026-11", 3.6)]
