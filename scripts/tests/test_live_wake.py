"""데이터 신선도 4b(2026-12-03) — 허브(LiveHub) 즉시 깨움 단계가 사전과 같은지 · light 런의 허브 값 덧입히기 · 원장이 두 런을 한 번으로 막는지.

Worker 쪽(넘은 단계 · 하루 상한 · 사이 · 실패 다시 시도)은 node cloudflare-worker/test_live.mjs 가 본다.
"""
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import volatility as vol  # noqa: E402
from alerts_v2 import judges_market as JM  # noqa: E402,F401  (판정 함수 등록)
from alerts_v2 import schema  # noqa: E402
from alerts_v2.context import KST, LIVE_KEYS, Context  # noqa: E402
from alerts_v2.events import extract, run_event  # noqa: E402
from alerts_v2.ledger import Ledger  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIX = os.path.join(os.path.dirname(__file__), "fixtures", "v2")
EVS = schema.by_id(schema.load_events())
NOW = dt.datetime(2026, 10, 5, 23, 40, tzinfo=KST)          # 월 14:40Z — 미국 장중
UTC = dt.timezone.utc


def _js_const(name: str):
    """live.js 의 `export const NAME = {...};` 객체를 JSON 으로 읽는다(키에 따옴표 붙이기)."""
    src = open(os.path.join(ROOT, "cloudflare-worker", "live.js"), encoding="utf-8").read()
    m = re.search(rf"export const {name} = (\{{.*?\}});", src)
    assert m, f"live.js 에 {name} 이 없다"
    return json.loads(re.sub(r"(\w+):", r'"\1":', m.group(1)))


def _ctx(now=NOW):
    return Context.load(now=now, root=FIX)


def _item(p, cp, at, **kw):
    return {"p": p, "c": round(p - p / (1 + cp / 100), 2), "cp": cp, "t": at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "src": "naver", **kw}


# ---- 깨움 단계 = 사전 ----
def test_wake_tiers_match_a1_dictionary():
    tiers = _js_const("LIVE_WAKE_TIERS")
    p = EVS["A1"]["params"]["tiers"]
    assert set(tiers) <= set(EVS["A1"]["targets"])
    for k, lv in tiers.items():
        assert lv == (p.get(k) or p["default"]), k
    # 런이 덧입히는 대상 = 허브가 깨우는 대상 + 늦게 오는 아시아 지수(매분 런이 읽는다) + 환율 · 원자재
    assert set(LIVE_KEYS) >= set(tiers) | {"btc"} and set(EVS["A1"]["targets"]) <= set(LIVE_KEYS)
    assert set(EVS["A3"]["targets"]) <= set(LIVE_KEYS) and "usdkrw" in LIVE_KEYS


def test_wake_btc_level_matches_a4_dictionary():
    b = _js_const("LIVE_WAKE_BTC")
    p = EVS["A4"]["params"]
    assert EVS["A4"]["targets"] == ["btc"] and p.get("daily") is True
    assert b["sigma"] == p["sigma"] and b["clamp"] == list(p["clamp_pct"])
    assert b["window"] == vol.WINDOW and b["min"] == vol.MIN_SAMPLES


# ---- light 런 허브 덧입히기 ----
def test_hub_supplies_fresher_us_index_and_a1_fires():
    c = _ctx()
    assert "sp500" not in {h.target for h in run_event(c, EVS["A1"])}          # 묶음 값(+0.4%, 10:25) 으로는 조용
    at = NOW - dt.timedelta(seconds=40)
    done = c.apply_live_hub(lambda: {"sp500": _item(7420.0, -3.6, at), "nasdaq": _item(24000.0, -2.4, at)})
    assert done == ["sp500", "nasdaq"] and c.hub_err == ""
    assert c.value("sp500") == 7420.0 and c.change_pct("sp500") == -3.6 and c.fresh("sp500") == "live"
    assert c.src_at("sp500") == at
    hits = {h.target: h for h in run_event(c, EVS["A1"])}
    assert hits["sp500"].dir == "down" and hits["sp500"].fields["tier"] == 3 and hits["sp500"].asOf == "2026-10-05"
    assert hits["nasdaq"].fields["tier"] == 2


def test_hub_skips_stale_closed_and_older_values():
    c = _ctx()
    before = c.value("sp500")
    old = NOW - dt.timedelta(minutes=20)
    assert c.apply_live_hub(lambda: {"sp500": _item(7000.0, -9.0, old)}) == []                      # 15분 넘음
    assert c.apply_live_hub(lambda: {"sp500": _item(7000.0, -9.0, NOW, closed=True)}) == []         # 장 닫힘
    bundle_at = dt.datetime(2026, 10, 5, 10, 25, tzinfo=KST)
    c2 = _ctx(bundle_at + dt.timedelta(minutes=5))
    assert c2.apply_live_hub(lambda: {"sp500": _item(7000.0, -9.0, bundle_at - dt.timedelta(minutes=1))}) == []   # 묶음보다 앞선 값
    assert c.apply_live_hub(lambda: {"sp500": _item(7000.0, -9.0, NOW + dt.timedelta(minutes=10))}) == []         # 미래 시각
    assert c.apply_live_hub(lambda: {"sp500": {"p": 7000.0, "t": NOW.isoformat()}}) == []                         # 등락률 없음
    assert c.value("sp500") == before


def test_hub_failure_falls_back_silently():
    c = _ctx()
    before = (c.value("sp500"), c.value("kospi"), c.value("btc"))

    def boom():
        raise ConnectionError("down")
    assert c.apply_live_hub(boom) == [] and c.hub_err == "ConnectionError"
    assert c.apply_live_hub(lambda: ["not", "a", "dict"]) == [] and c.hub_err == "bad_body"
    assert (c.value("sp500"), c.value("kospi"), c.value("btc")) == before


def test_hub_btc_goes_through_daily_bar():
    c = _ctx()
    at = NOW - dt.timedelta(seconds=30)                                         # 14:39:30Z — UTC 10/5 봉
    assert c.apply_live_hub(lambda: {"btc": _item(80000.0, -5.2, at, src="yahoo")}) == ["btc"]
    assert c.series("btc", 1)[0] == {"date": "2026-10-05", "close": 80000.0}
    assert c.value("btc") == 80000.0 and c.fresh("btc") == "live"
    # 직접 받은 값(apply_live_btc)이 더 새로우면 허브 값은 안 쓴다
    c2 = _ctx()
    c2.apply_live_btc(lambda: {"price": 81000.0, "prev": 84000.0, "at": NOW.astimezone(UTC).isoformat()})
    assert c2.apply_live_hub(lambda: {"btc": _item(80000.0, -5.2, at)}) == [] and c2.value("btc") == 81000.0


def test_hub_does_not_override_fresher_direct_kr_value():
    c = _ctx(dt.datetime(2026, 10, 5, 10, 30, tzinfo=KST))
    direct = {"value": 5800.0, "change": -250.0, "changePct": -4.13, "asOf": "2026-10-05T10:29:50+09:00", "live": True}
    assert c.apply_live_kr(lambda t, now: direct if t == "kospi" else None) == ["kospi"]
    hub_at = dt.datetime(2026, 10, 5, 10, 29, 0, tzinfo=KST)                     # 직접 받은 값보다 50초 앞선 허브 값
    assert c.apply_live_hub(lambda: {"kospi": _item(5900.0, -2.5, hub_at)}) == []
    assert c.value("kospi") == 5800.0


# ---- 원장 = 두 런(매분 cron · 즉시 깨움)을 한 번으로 ----
def test_ledger_blocks_second_run_after_instant_wake(tmp_path):
    root = str(tmp_path / "events")
    at = NOW - dt.timedelta(seconds=40)
    hub = {"sp500": _item(7420.0, -3.6, at)}
    c1 = _ctx()
    c1.apply_live_hub(lambda: hub)
    led1 = Ledger(day=NOW.date(), root=root)
    rows = [r for r in extract(c1, [EVS["A1"]], led1) if r.target == "sp500"]
    assert [r.key for r in rows] == ["A1:sp500:down:2026-10-05:t3"]
    led1.save()
    # 즉시 깨움 런 — 1분 뒤 허브 값이 조금 더 빠졌어도 같은 단계 · 같은 거래일이면 원장이 막는다
    c2 = _ctx(NOW + dt.timedelta(minutes=1))
    c2.apply_live_hub(lambda: {"sp500": _item(7400.0, -3.85, NOW + dt.timedelta(seconds=50))})
    led2 = Ledger(day=NOW.date(), root=root)
    assert [r for r in extract(c2, [EVS["A1"]], led2) if r.target == "sp500"] == []
