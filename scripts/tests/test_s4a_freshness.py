"""데이터 신선도 4a(2026-12-03) — 소스 시각 가드 · 원장 qt · 비트코인 실시간 · E4 한국 기록 강등 · 금통위 시각 · ECOS 일별 빠른 채움."""
import copy
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fetch_data as fd  # noqa: E402
from alerts_v2 import judges_flow_cal as JF  # noqa: E402,F401
from alerts_v2 import judges_market as JM  # noqa: E402
from alerts_v2 import schema  # noqa: E402
from alerts_v2.context import KST, Context  # noqa: E402
from alerts_v2.events import JUDGES, extract, run_event  # noqa: E402
from alerts_v2.ledger import Ledger, Row  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "v2")
EVS = schema.by_id(schema.load_events())
NOW = dt.datetime(2026, 10, 5, 10, 30, tzinfo=KST)


def _ctx(now=NOW):
    return Context.load(now=now, root=FIX)


# ---- 소스 시각 가드(천연가스 되풀이) ----
def _with_src(c, target, at):
    s = dict(c.strip(target))
    s["srcAt"] = at.isoformat()
    c._strip[c.rid(target)] = s


def test_stale_source_print_does_not_fire_again():
    c = _ctx()
    assert {h.target for h in run_event(c, EVS["A1"])} >= {"kospi"}
    _with_src(c, "kospi", NOW - dt.timedelta(minutes=5))        # 5분 전 소스 시각 = 정상
    assert "kospi" in {h.target for h in run_event(c, EVS["A1"])}
    _with_src(c, "kospi", NOW - dt.timedelta(minutes=90))       # 90분 전 인쇄 = 묵은 시세
    assert "kospi" not in {h.target for h in run_event(c, EVS["A1"])}


def test_unknown_source_time_keeps_old_behaviour():
    c = _ctx()
    assert c.src_at("kospi") is None and not JM._src_stale(c, "kospi")


def test_src_at_reads_leaf_when_strip_has_none():
    c = _ctx()
    row = c.row("kospi")
    leaf = JM._get(c.data, row["dataPath"])
    leaf["srcAt"] = "2026-10-05T10:29:00+09:00"
    assert c.src_at("kospi") == dt.datetime(2026, 10, 5, 10, 29, tzinfo=KST)


# ---- 원장 qt ----
def test_ledger_rows_carry_qt_and_same_print_is_not_repeated(tmp_path):
    c = _ctx()
    _with_src(c, "kospi", NOW - dt.timedelta(minutes=2))
    led = Ledger(day=NOW.date(), root=str(tmp_path / "ev"))
    rows = extract(c, [EVS["A1"]], led)
    k = next(r for r in rows if r.target == "kospi")
    assert k.qt == "2026-10-05T10:28:00+09:00" and k.to_dict()["qt"] == k.qt
    assert k.key.startswith("A1:kospi:down:2026-10-05")             # 키 모양은 그대로
    led.save()
    # 다음 날 같은 소스 시각의 같은 사건(키만 새 날짜) → 되풀이로 막힌다
    nxt = Ledger(day=NOW.date() + dt.timedelta(days=1), root=str(tmp_path / "ev"))
    again = Row(key="A1:kospi:down:2026-10-06:t3", event="A1", target="kospi", dir="down", level="alert", value=1, unit="",
                asOf="2026-10-06", fresh="live", title="t", why="", next="", url="", ts="x", qt=k.qt)
    assert nxt.append(again) is False
    assert nxt.append(Row(**{**again.to_dict(), "qt": "2026-10-06T09:10:00+09:00"})) is True


def test_non_quote_rows_have_no_qt_key():
    r = Row(key="E2:calendar:new:x", event="E2", target="calendar", dir="new", level="alert", value=1, unit="", asOf="x",
            fresh="live", title="t", why="", next="", url="", ts="x")
    assert "qt" not in r.to_dict()


# ---- 비트코인 실시간 ----
def test_apply_live_btc_updates_last_bar_and_strip():
    c = _ctx()
    last = c.series("btc", 1)[0]
    at = dt.datetime(2026, 10, 5, 1, 29, tzinfo=dt.timezone.utc)              # 10:29 KST
    done = c.apply_live_btc(lambda: {"price": 51000.0, "prev": 59000.0, "at": at.isoformat()})
    assert done == ["btc"] and c.value("btc") == 51000.0 and c.fresh("btc") == "live"
    assert c.src_at("btc") == at.astimezone(KST)
    assert c.series("btc", 1)[0]["close"] == 51000.0


def test_apply_live_btc_rejects_bad_quote():
    c = _ctx()
    before = c.value("btc")
    assert c.apply_live_btc(lambda: None) == []
    fut = (NOW + dt.timedelta(hours=1)).isoformat()
    assert c.apply_live_btc(lambda: {"price": 1.0, "prev": 1.0, "at": fut}) == []
    assert c.apply_live_btc(lambda: {"price": 100.0, "prev": 1.0, "at": NOW.isoformat()}) == []   # 50 배 — 오염
    assert c.value("btc") == before


def test_a4_runs_in_light_mode():
    assert EVS["A4"]["run"] == "light" and EVS["A4"] in schema.for_run(list(EVS.values()), "light")


# ---- E4 한국 기록 강등 ----
def test_e4_korea_is_record_others_unchanged():
    p = EVS["E4"]["params"]
    assert p["record_targets"] == ["base_rate_kr"]
    root = os.path.join(os.path.dirname(__file__), "fixtures", "v2", "flow_ctx.json")
    raw = json.load(open(root, encoding="utf-8"))
    data = copy.deepcopy(raw["data"])
    data["economicIndicators"]["kr"]["base_rate_kr"] = {"value": 2.75, "period": "2026-10", "history": {"2026-09": 2.5, "2026-10": 2.75}}
    c = Context(now=dt.datetime.fromisoformat("2026-10-01T18:30:00+09:00"), data=data, bundles={},
                registry={r["id"]: r for r in raw["registry"]}, mer=raw["mer"], root=FIX)
    hits = {h.target: h for h in JUDGES["policy_rate_change"](c, EVS["E4"])}
    assert hits["base_rate_kr"].fields.get("level") == "record"
    assert "level" not in hits["ff_target"].fields


# ---- 금통위 시각 · ECOS 일별 빠른 채움 ----
def test_bok_mpc_time_is_ten_without_approx():
    html = '<option value="2026" selected>2026</option><th scope="row">11월 26일(목)</th>'
    ev = fd._parse_bok_mpc(html)[0]
    assert ev["dt"] == "11.26 10:00" and "timeApprox" not in ev


def _mpc(act=""):
    return {"name": fd.BOK_MPC_NAME, "iso": "2026-11-26", "dt": "11.26 10:00", "stars": 3, "act": act}


def test_bok_fast_act_needs_today_row_and_release_time():
    now = dt.datetime(2026, 11, 26, 10, 3, tzinfo=KST)
    rows = lambda s, e: [{"TIME": "20261125", "DATA_VALUE": "2.50"}]            # noqa: E731 어제 행만 = 아직 결정 값 아님
    ev = [_mpc()]
    assert fd.fill_bok_rate_act(ev, now=now, rows=rows) == 0 and ev[0]["act"] == ""
    rows = lambda s, e: [{"TIME": "20261125", "DATA_VALUE": "2.50"}, {"TIME": "20261126", "DATA_VALUE": "2.75"}]  # noqa: E731
    assert fd.fill_bok_rate_act([_mpc()], now=dt.datetime(2026, 11, 26, 9, 59, tzinfo=KST), rows=rows) == 0     # 발표 전
    ev = [_mpc()]
    assert fd.fill_bok_rate_act(ev, now=now, rows=rows) == 1
    assert ev[0]["act"] == "2.75%" and ev[0]["actSrc"] == fd.BOK_ACT_SRC
    done = [_mpc(act="2.50%")]
    assert fd.fill_bok_rate_act(done, now=now, rows=rows) == 0 and done[0]["act"] == "2.50%"    # 이미 채워진 값은 안 건드린다


def test_bok_fast_act_carries_previous_run():
    now = dt.datetime(2026, 11, 26, 10, 8, tzinfo=KST)
    prev = [_mpc(act="2.75%") | {"actSrc": fd.BOK_ACT_SRC}]
    ev = [_mpc()]

    def boom(s, e):
        raise AssertionError("다시 묻지 않는다")
    assert fd.fill_bok_rate_act(ev, prev, now=now, rows=boom) == 1 and ev[0]["act"] == "2.75%"


def _boj(iso, **kw):
    return {"iso": iso, "dt": f"{iso[5:7]}.{iso[8:10]} 12:00", "name": fd.BOJ_MPM_NAME, "stars": 3, "timeApprox": True, "act": "", **kw}


def test_boj_decision_from_official_statement():
    """일본은행 결정값 = 발표문 PDF 의 유도목표. 월평균 콜금리(1.23 · 1.25%)로 남던 값을 덮는다(2026-12-18 인상)."""
    text = ("1 December 18, 2026 Bank of Japan Change in the Guideline for Money Market Operations ... The Bank will encourage the "
            "uncollateralized overnight call rate to remain at around 1.5 percent.1 2. In accordance")
    now = dt.datetime(2026, 12, 23, 10, 30, tzinfo=KST)
    rows = lambda: [_boj("2026-10-30", act="1.25%", actSrc="나스닥 경제 일정"), _boj("2026-12-18", act="1.25%", prev="1.23%"),   # noqa: E731
                    _boj("2027-01-22")]
    ev = rows()
    assert fd.fill_boj_rate_act(ev, now=now, statement=lambda d: text) == 1
    assert [e["act"] for e in ev] == ["1.25%", "1.50%", ""] and ev[1]["prev"] == "1.25%" and ev[1]["actSrc"] == fd.BOJ_ACT_SRC
    boom = lambda d: (_ for _ in ()).throw(OSError("막힘"))   # noqa: E731
    again = rows()
    assert fd.fill_boj_rate_act(again, ev, now=now, statement=boom) == 1 and again[1]["act"] == "1.50%"      # 이어받기
    assert fd.fill_boj_rate_act(rows(), now=now, statement=boom) == 0
    assert fd.fill_boj_rate_act(rows(), now=now, statement=lambda d: text.replace("18, 2026", "17, 2026")) == 0   # 다른 날 문서
    assert fd.fill_boj_rate_act(rows(), now=now, statement=lambda d: "") == 0                               # 아직 안 올라옴
    nas = [_boj("2026-12-18", act="1.50%", actSrc="나스닥 경제 일정")]
    assert fd.fill_boj_rate_act(nas, now=now, statement=boom) == 0                                         # 나스닥 값이 있으면 그대로
