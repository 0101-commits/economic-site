"""알림 v2 판정 A7 — D 수급 · E 일정 · F 공시 · G 렌즈 · H2~H4. 함수마다 「걸림 1 · 안 걸림 1」.

고정 데이터 = fixtures/v2/flow_ctx.json(기준 2026-10-01 목 18:30 KST). 원장은 tmp_path/events.
"""
import copy
import datetime as dt
from types import SimpleNamespace
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from alerts_v2 import judges_flow_cal as J  # noqa: E402
from alerts_v2 import compose, schema  # noqa: E402
from alerts_v2.context import Context  # noqa: E402
from alerts_v2.events import JUDGES  # noqa: E402
from alerts_v2.ledger import Ledger  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "v2", "flow_ctx.json")
NOW = "2026-10-01T18:30:00+09:00"
EV = schema.by_id(schema.load_events())
with open(FIX, encoding="utf-8") as _f:
    RAW = json.load(_f)


def _ctx(tmp_path, now=NOW, edit=None):
    raw = copy.deepcopy(RAW)
    for e in raw["data"]["economicCalendar"]["events"]:       # 자료 파일은 출처 칸이 생기기 전에 떴다 — 공식 값으로 둔다
        if e.get("act"):
            e.setdefault("actSrc", "나스닥 경제 일정")
    if edit:
        edit(raw["data"], raw["mer"])
    return Context(now=dt.datetime.fromisoformat(now), data=raw["data"], bundles={},
                   registry={r["id"]: r for r in raw["registry"]}, mer=raw["mer"], root=str(tmp_path))


def _run(ev_id, ctx, **params):
    ev = EV[ev_id] if not params else dict(EV[ev_id], params={**EV[ev_id].get("params", {}), **params})
    return JUDGES[ev["judge"]](ctx, ev)


def _ledger(tmp_path, day, *rows):
    led = Ledger(day=dt.date.fromisoformat(day), root=str(tmp_path / "events"))
    for r in rows:
        led.append({"ts": f"{day}T18:00:00+09:00", **r})
    led.save()


def _add_flow(date, foreign, inst=0, retail=0):
    return lambda d, m: d["investorTrading"]["daily"].append(
        {"date": date, "foreign": foreign, "inst": inst, "retail": retail})


def test_every_a7_judge_is_registered():
    mine = [ev for ev in EV.values() if ev["family"] in "DEFG" or ev["id"] in ("H2", "H3", "H4")]
    assert len(mine) == 22
    assert all(ev["judge"] in JUDGES for ev in mine)


# ---- D 수급 ----
def test_d1_fires_exactly_on_fifth_day(tmp_path):
    hits = _run("D1", _ctx(tmp_path))
    assert len(hits) == 1
    h = hits[0]
    assert (h.target, h.dir, h.value, h.asOf) == ("kospi", "sell", -2040, "2026-10-01")
    assert h.fields["streak"] == 5 and h.fields["supporter"] == "기관"
    assert h.fields["cum5"] == "−1.7조" and h.fields["dir_rev_ko"] == "순매수"
    # 18시 전 = 오늘 행은 잠정치 → 4일째 → 안 걸림
    assert _run("D1", _ctx(tmp_path, "2026-10-01T17:00:00+09:00")) == []
    # 6일째 → 안 걸림(정확히 5일째만)
    assert _run("D1", _ctx(tmp_path, "2026-10-02T18:30:00+09:00", _add_flow("2026-10-02", -1000))) == []


def test_d1_not_again_from_ledger(tmp_path):
    _ledger(tmp_path, "2026-10-01", {"key": "D1:kospi:sell:2026-10-01", "event": "D1"})
    assert _run("D1", _ctx(tmp_path, "2026-10-02T18:30:00+09:00")) == []      # 휴장 다음 날 같은 확정치


def test_d2_streak_end(tmp_path):
    hits = _run("D2", _ctx(tmp_path, "2026-10-02T18:30:00+09:00", _add_flow("2026-10-02", 3000, -1000, -2000)))
    assert len(hits) == 1 and hits[0].dir == "buy"
    assert hits[0].fields["streak"] == 5 and hits[0].fields["prev_dir_ko"] == "순매도"
    assert hits[0].fields["cum"] == "−1.7조" and hits[0].fields["streak_min"] == 5
    assert _run("D2", _ctx(tmp_path)) == []


def test_d3_first_day_only(tmp_path):
    hits = _run("D3", _ctx(tmp_path), sell_le=-15000)
    assert len(hits) == 1 and hits[0].dir == "sell"
    assert hits[0].fields["cum"] == "−1.7조" and hits[0].fields["band_ko"] == "−1.5조 이하"
    # 다음 날도 구간 안이지만 어제 이미 안 → 안 걸림
    assert _run("D3", _ctx(tmp_path, "2026-10-02T18:30:00+09:00", _add_flow("2026-10-02", -1000)),
                sell_le=-15000) == []


def test_d4_big_day(tmp_path):
    assert _run("D4", _ctx(tmp_path)) == []

    def big(d, m):
        d["investorTrading"]["daily"][-1].update(foreign=-25000, inst=20000, retail=5000)
    hits = _run("D4", _ctx(tmp_path, edit=big))
    assert len(hits) == 1 and hits[0].fields["inst"] == "+2조" and hits[0].fields["retail"] == "+5,000억"
    assert hits[0].fields["dir_ko"] == "순매도"


def test_d5_stock_flip(tmp_path):
    hits = _run("D5", _ctx(tmp_path))
    assert [(h.target, h.dir, h.value, h.unit) for h in hits] == [("005930", "sell", -300, "주")]
    assert hits[0].fields["name"] == "삼성전자" and hits[0].fields["prev_days"] == 2
    assert _run("D5", _ctx(tmp_path, "2026-10-01T17:00:00+09:00")) == []       # 오늘 행 잠정 → 전환 없음


# ---- E 일정 ----
def test_e1_eve(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "_CAL_MAP", {"미국 산업생산": ("economicIndicators.us.ip_us", "mom1", False)})
    ctx = _ctx(tmp_path, "2026-10-01T21:00:00+09:00")
    hits = _run("E1", ctx)
    assert len(hits) == 1
    h = hits[0]
    assert (h.target, h.dir, h.asOf, h.value) == ("calendar", "new", "2026-10-02", 2)
    assert h.fields["first"] == "08:00 한국 소비자물가동향"
    assert h.fields["list"] == "08:00 한국 소비자물가동향\n22:15 미국 산업생산"
    assert [i["stars"] for i in h.fields["items"]] == [3, 2] and h.fields["related"] == "산업생산지수"
    assert _run("E1", _ctx(tmp_path, "2026-10-02T21:00:00+09:00")) == []       # 10/3 일정 없음


def test_e1_skips_late_schedule_run(tmp_path):
    """예약 런이 밀려 낮에 돌면 판정하지 않는다 — 다음 정시 런을 중복으로 막던 자리(2026-12-14 12:25)."""
    assert _run("E1", _ctx(tmp_path, "2026-10-01T12:25:00+09:00")) == []
    assert len(_run("E1", _ctx(tmp_path, "2026-10-01T20:35:00+09:00"))) == 1


def test_e1_rings_only_on_weekday_holiday(tmp_path, monkeypatch):
    """마감 브리핑이 없는 평일 휴장일만 예고가 폰으로 간다."""
    monkeypatch.setattr(J, "_CAL_MAP", {})
    ctx = lambda: _ctx(tmp_path, "2026-10-01T21:00:00+09:00")   # noqa: E731
    assert "level" not in _run("E1", ctx())[0].fields
    monkeypatch.setattr(J.market_dates, "is_open_day", lambda m, d: False)
    assert _run("E1", ctx())[0].fields["level"] == "alert"


def test_release_value_says_unit():
    assert J._say("미국 주택착공 (Housing Starts)", "1191.0") == "119.1만 채"
    assert J._say("미국 CPI", "2.9%") == "2.9%" and J._say("미국 주택착공 (Housing Starts)", "") == ""


def test_e2_release_time_guard(tmp_path):
    names = lambda hits: [h.fields["event_name"] for h in hits]   # noqa: E731
    assert names(_run("E2", _ctx(tmp_path, "2026-10-01T09:20:00+09:00"))) == []   # timeApprox → 09:30 부터
    assert names(_run("E2", _ctx(tmp_path, "2026-10-01T09:31:00+09:00"))) == ["한국은행 금통위 (통화정책방향)"]
    assert "미국 PCE 물가지수" not in names(_run("E2", _ctx(tmp_path, "2026-10-01T21:29:00+09:00")))
    hits = [h for h in _run("E2", _ctx(tmp_path, "2026-10-01T21:30:00+09:00"))
            if h.fields["event_name"] == "미국 PCE 물가지수"]
    assert len(hits) == 1
    h = hits[0]
    assert h.asOf == "2026-10-01:미국 PCE 물가지수" and h.fields["verdict_ko"] == "높음"
    assert h.fields["vs_fore"] == "예상 웃돎"   # 제목 한 줄 — 컨센서스 값은 본문 「컨센서스 {fore}」
    ev = schema.by_id(schema.load_events())["E2"]
    assert compose.render(ev, h, None)["title"] == "미국 PCE +0.3% · 예상 웃돎"   # 폭 18 — 일정 이름을 줄이고 판정은 남긴다
    # 컨센서스가 없으면 「컨센서스」 조각이 통째로 빠진다(「… · 컨센서스」가 남지 않게)
    h.fields.update(fore="", vs_fore="", verdict_ko="")
    assert compose.render(ev, h, None)["title"] == "미국 PCE 물가지수 +0.3%"
    assert h.fields["level"] == "alarm" and h.fields["next_event"] == "10/2 08:00 한국 소비자물가동향"


def test_e2_e3_wait_for_official_decision_value(tmp_path):
    """금리 결정 일정은 공식 원천(actSrc)이 채운 값이 올 때까지 E2 · E3 를 보류한다 — 12/10 04:06 FOMC 행에 결정 전
    4.00% 가 실제로 들어가 「미국 FOMC 회의 4.00% · 예상 밑돎」 경보가 나갔다(실제 4.25% = 예상). 공식 값이 오는 런에 판정한다."""
    def fomc(act, src=None):
        def edit(data, _mer):
            ev = {"dt": "12.10 04:00", "cc": "US", "name": "미국 FOMC 회의", "stars": 3, "prev": "4.00%", "fore": "4.25%",
                  "act": act, "iso": "2026-12-10"}
            if src:
                ev["actSrc"] = src
            data["economicCalendar"]["events"].append(ev)
            data["economicCalendar"]["consensusHistory"] = {"stats": {"미국 FOMC 회의": {"n": 8, "meanAbs": 0.0, "unit": "%"}}}
        return edit
    at = "2026-12-10T04:06:00+09:00"
    names = lambda hits: [h.fields["event_name"] for h in hits]   # noqa: E731
    assert names(_run("E2", _ctx(tmp_path, at, edit=fomc("4.00%")))) == []          # 이력이 채운 결정 전 금리 — 판정 안 함
    assert names(_run("E3", _ctx(tmp_path, at, edit=fomc("4.00%")))) == []
    hits = _run("E2", _ctx(tmp_path, "2026-12-10T07:11:00+09:00", edit=fomc("4.25%", "나스닥 경제 일정")))
    assert names(hits) == ["미국 FOMC 회의"] and hits[0].fields["vs_fore"] == "인상"
    assert _run("E3", _ctx(tmp_path, "2026-12-10T07:11:00+09:00", edit=fomc("4.25%", "나스닥 경제 일정"))) == []


def test_e2_waits_for_second_look_then_corrects(tmp_path):
    """첫 값은 잠정 — 다음 조회가 같을 때 보내고, 보낸 뒤 값이 바뀌면 정정 한 건. 자정을 넘긴 확인도 놓치지 않는다."""
    name = "미국 소매판매"

    def row(act, n, src="나스닥 경제 일정", **kw):
        def edit(data, _mer):
            data["economicCalendar"]["events"].append({"dt": "12.16 22:30", "name": name, "stars": 2, "prev": "+0.1%", "fore": "+0.3%",
                                                       "act": act, "iso": "2026-12-16", "actSrc": src, "actN": n, **kw})
        return edit
    run = lambda at, e: [h for h in _run("E2", _ctx(tmp_path, at, edit=e)) if h.fields["event_name"] == name]   # noqa: E731
    at = "2026-12-16T22:50:00+09:00"
    assert run(at, row("+0.5%", 1)) == [] and run(at, row("+0.5%", 5, src="")) == []
    first = run(at, row("+0.5%", 2))
    assert [h.asOf for h in first] == [f"2026-12-16:{name}"]
    assert len(run("2026-12-17T00:10:00+09:00", row("+0.5%", 2))) == 1
    assert run("2026-12-17T03:10:00+09:00", row("+0.5%", 2)) == []
    sent = {"event": "E2", "target": "calendar", "dir": "new", "sent": {"push": True}}
    _ledger(tmp_path, "2026-12-16", {**sent, "key": f"E2:calendar:new:2026-12-16:{name}", "asOf": f"2026-12-16:{name}", "value": "+0.5%"})
    assert run("2026-12-16T23:30:00+09:00", row("+0.5%", 3)) == []
    assert run("2026-12-16T23:30:00+09:00", row("+0.2%", 1)) == []             # 바뀐 값도 두 번 확인한 뒤
    fix = run("2026-12-16T23:40:00+09:00", row("+0.2%", 2))
    assert [h.asOf for h in fix] == [f"2026-12-16:{name}:정정:1:+0.2%"]
    r = compose.render(EV["E2"], fix[0], None)
    assert "값 정정" in r["title"] and r["body_push"] == "앞서 보낸 값 +0.5%", r


def test_board_releases_skip_unofficial_decision_value(tmp_path):
    """아침 브리핑 「밤사이 발표」 줄도 결정 일정은 공식 값만."""
    from alerts_v2 import board

    def edit(data, _mer):
        data["economicCalendar"]["events"] += [
            {"dt": "12.10 04:00", "name": "미국 FOMC 회의", "stars": 3, "fore": "4.25%", "act": "4.00%", "iso": "2026-12-10"},
            {"dt": "12.09 22:30", "name": "미국 PPI", "stars": 2, "fore": "+0.1%", "act": "+0.3%", "iso": "2026-12-09"}]
    ctx = _ctx(tmp_path, "2026-12-10T07:30:00+09:00", edit=edit)
    assert [r["name"] for r in board.releases(ctx)] == ["미국 PPI"]
    ctx.calendar[-2]["actSrc"] = "나스닥 경제 일정"
    assert [r["name"] for r in board.releases(ctx)] == ["미국 PPI", "미국 FOMC 회의"]


def test_e2_three_cells_and_revised_prev(tmp_path):
    """본문 = 「실제 · 예상 · 이전」 세 칸(2026-11-20). 예상이 없으면 두 칸, 이전이 지난 발표 실제와 다르면 「(수정)」(D12)."""
    ev = schema.by_id(schema.load_events())["E2"]
    ctx = _ctx(tmp_path, "2026-10-01T21:30:00+09:00")
    h = next(h for h in _run("E2", ctx) if h.fields["event_name"] == "미국 PCE 물가지수")
    f = h.fields
    r = compose.render(ev, h, None)
    assert r["body_push"] == f"실제 {f['act']} 예상 {f['fore']} 이전 {f['prev']}".replace("-", compose.MINUS), r
    assert compose.width(r["body_push"]) <= compose.BODY_W
    h.fields.update(fore="", vs_fore="")
    assert compose.render(ev, h, None)["body_push"].startswith(f"실제 {f['act']} · 이전")
    e = {"name": "미국 소매판매", "iso": "2026-11-17", "prev": "+0.8%"}
    hist = {"series": {"미국 소매판매": [{"q": "2026-10-16", "a": 0.6}, {"q": "2026-11-18", "a": 0.2}]}}
    c2 = _ctx(tmp_path, "2026-11-17T23:00:00+09:00")
    c2.data.setdefault("economicCalendar", {})["consensusHistory"] = hist
    assert J._prev_revised(c2, e) is True                      # 지난 발표 실제 +0.6% → 이번 「이전」 +0.8% = 수정
    hist["series"]["미국 소매판매"][0]["a"] = 0.8
    assert J._prev_revised(c2, e) is False


def test_e3_surprise(tmp_path):
    """E3 = 컨센서스 대비 차이가 평소 폭의 2.5배 이상(「매우 큼」). 픽스처 PCE = 발표 +0.3% · 컨센서스 +0.1% → 차이 +0.2%p."""
    def hist(meanAbs, n=12):
        def edit(data, _mer):
            data["economicCalendar"]["consensusHistory"] = {"stats": {"미국 PCE 물가지수": {"n": n, "meanAbs": meanAbs, "unit": "%"}}}
        return edit
    at = "2026-10-01T21:31:00+09:00"
    hits = _run("E3", _ctx(tmp_path, at, edit=hist(0.05)))                     # 0.2 ÷ 0.05 = 4배
    assert len(hits) == 1 and hits[0].fields["gap"] == "+0.2%p"
    assert hits[0].fields["why_line"] == "평소 어긋나는 폭 ±0.05%p의 4.0배"
    assert _run("E3", _ctx(tmp_path, at, edit=hist(0.1))) == []                # 2배 = 「큼」 — 울리지 않는다
    assert _run("E3", _ctx(tmp_path, at, edit=hist(0.05, n=3))) == []          # 기록 6회 미만
    assert _run("E3", _ctx(tmp_path, at)) == []                                # 기록 없음
    z = _run("E3", _ctx(tmp_path, at, edit=hist(0.0)))                        # 늘 컨센서스대로였던 지표가 어긋남
    assert len(z) == 1 and z[0].fields["why_line"] == "지난 1년 12회 모두 예상대로였다"


def test_e4_policy_rate(tmp_path):
    hits = _run("E4", _ctx(tmp_path))
    assert [(h.target, h.dir, h.value, h.asOf) for h in hits] == [("ff_target", "up", 4.0, "2026-09-30")]
    f = hits[0].fields
    assert (f["chg_bp"], f["verb_ko"], f["prev_n"], f["prev_dir_ko"], f["next_meeting"]) == (25, "인상", 3, "인하", "10/28")
    assert _run("E4", _ctx(tmp_path, "2026-10-05T09:00:00+09:00")) == []      # 변경 5일 뒤 → 지난 일


def test_e4_fires_on_first_observation_after_fred_delay(tmp_path):
    """FRED 일별은 1~2일 늦게 실린다 — 12/10 FOMC 인상이 12/12 00:10 런에 처음 보였을 때 울려야 한다(감사 es-alerts-missed-1)."""
    def fomc(d, m):
        d["economicIndicators"]["us"]["ff_target"]["history"] = {
            "2026-12-08": 4.0, "2026-12-09": 4.0, "2026-12-10": 4.25, "2026-12-11": 4.25}
    hits = _run("E4", _ctx(tmp_path, "2026-12-12T00:15:00+09:00", fomc))
    assert [(h.target, h.dir, h.value, h.asOf) for h in hits] == [("ff_target", "up", 4.25, "2026-12-10")]

    def batch(d, m):                                        # FRED 는 며칠을 한꺼번에 싣는다(12/10 · 12/11 이 함께 왔다) — 하루 더 늦어
        d["economicIndicators"]["us"]["ff_target"]["history"] = {   # 12/10~12/12 가 한 번에 와도 처음 본 런에 울린다
            "2026-12-09": 4.0, "2026-12-10": 4.25, "2026-12-11": 4.25, "2026-12-12": 4.25}
    hits = _run("E4", _ctx(tmp_path, "2026-12-13T00:15:00+09:00", batch))
    assert [(h.target, h.asOf) for h in hits] == [("ff_target", "2026-12-10")]

    def old_change(d, m):                                   # 변경일이 max_age_days(3) 넘게 지난 것 = 지난 일
        d["economicIndicators"]["us"]["ff_target"]["history"] = {
            "2026-12-07": 4.0, "2026-12-08": 4.25, "2026-12-09": 4.25, "2026-12-10": 4.25, "2026-12-11": 4.25}
    assert _run("E4", _ctx(tmp_path, "2026-12-12T09:00:00+09:00", old_change)) == []

    _ledger(tmp_path, "2026-12-12", {"key": "E4:ff_target:up:2026-12-10", "event": "E4", "target": "ff_target",
                                     "dir": "up", "asOf": "2026-12-10"})
    assert _run("E4", _ctx(tmp_path, "2026-12-12T09:00:00+09:00", fomc)) == []   # 같은 변경은 원장이 한 번만


def test_e4_title_keeps_two_decimals():
    """정책금리는 0.25%p 단위가 뜻이다 — 레지스트리 자릿수(거시 1자리)로 자르면 3.25 가 「3.2%」로 나갔다(감사 es-alerts-05)."""
    class Ctx:
        registry = {"ff_target": {"id": "ff_target", "label": "미국 기준금리", "decimals": 1},
                    "base_rate_kr": {"id": "base_rate_kr", "label": "기준금리", "decimals": 1}}
        now = dt.datetime(2026, 12, 12, 0, 15, tzinfo=dt.timezone(dt.timedelta(hours=9)))

        def rid(self, t):
            return t
    ev = EV["E4"]
    for t, v, want in (("ff_target", 3.75, "3.75%"), ("ff_target", 4.25, "4.25%"), ("base_rate_kr", 3.25, "3.25%")):
        h = J.Hit(target=t, dir="up", value=v, unit="%", asOf="2026-12-10", fresh="live",
                  fields={"name": Ctx.registry[t]["label"], "chg_bp": 25, "verb_ko": "인상", "prev_n": 0, "prev_dir_ko": ""})
        assert want in compose.render(ev, h, Ctx())["title"], (t, v)


def test_e5_holiday(tmp_path):
    hits = _run("E5", _ctx(tmp_path))
    assert len(hits) == 1
    f = hits[0].fields
    assert (f["from_md"], f["to_md"], f["next_md"]) == ("10/2", "10/5", "10/6")
    assert f["us_status"] == "10/2 · 10/5 개장" and hits[0].value == 4

    def weekend(d, m):
        d["marketCalendarKr"] = {"today": {"date": "2026-10-02", "open": True},
                                 "nextBusinessDay": {"date": "2026-10-05", "open": True}}
    assert _run("E5", _ctx(tmp_path, "2026-10-02T18:00:00+09:00", weekend)) == []   # 보통 주말


# ---- F 공시 ----
def test_f1_new_disclosure(tmp_path):
    hits = _run("F1", _ctx(tmp_path))
    assert [(h.target, h.asOf) for h in hits] == [("005930", "2026-10-01:20261001800123")]   # 결산 배당(작년)은 빠짐
    assert hits[0].fields["kind_ko"] == "실적"
    assert hits[0].fields["rcp_url"].endswith("rcpNo=20261001800123")
    _ledger(tmp_path, "2026-09-01", {"key": "F1:005930:new:2026-10-01:20261001800123", "event": "F1",
                                     "target": "005930", "asOf": "2026-10-01:20261001800123"})
    assert _run("F1", _ctx(tmp_path)) == []


def test_f2_warning_change(tmp_path):
    assert _run("F2", _ctx(tmp_path)) == []                         # 기준선 없음 = 첫 관측 → 알리지 않음
    with open(tmp_path / "alerts_state.json", "w", encoding="utf-8") as f:
        json.dump({"_tossWarnings": {"005930": {"labels": []}, "000660": {"labels": []}}}, f)
    hits = _run("F2", _ctx(tmp_path))
    assert [(h.target, h.dir, h.value) for h in hits] == [("005930", "enter", "투자주의")]
    assert hits[0].fields["verb_ko"] == "지정" and hits[0].fields["prev_labels"] == "직전 지정 없음"
    _ledger(tmp_path, "2026-09-30", {"key": "F2:005930:enter:2026-09-30:투자주의", "event": "F2",
                                     "target": "005930", "dir": "enter", "value": "투자주의"})
    assert _run("F2", _ctx(tmp_path)) == []                         # 어제 원장에 이미 지정


def test_f4_stock_news_first_of_day(tmp_path):
    def news(d, m):
        d["stockNews"] = {"asOf": "2026-10-01T18:00:00+09:00", "items": {
            "005930": [{"title": "삼성전자 주가 오후 반등", "url": "https://a.example/2", "src": "a.example", "at": "2026-10-01T15:10:00+09:00"},
                       {"title": "삼성전자 아침 약세", "url": "https://a.example/1", "src": "a.example", "at": "2026-10-01T09:05:00+09:00"}],
            "000660": [{"title": "SK하이닉스 어제 기사", "url": "https://b.example/1", "src": "b.example", "at": "2026-09-30T20:00:00+09:00"}],
            "035720": [{"title": "", "url": "https://c.example/1", "at": "2026-10-01T10:00:00+09:00"}]}}
    os.makedirs(tmp_path / "bundles", exist_ok=True)
    with open(tmp_path / "bundles" / "stocks-kr.json", "w", encoding="utf-8") as f:
        json.dump({"rows": [["005930", "삼성전자", 0, 1]]}, f, ensure_ascii=False)
    hits = _run("F4", _ctx(tmp_path, edit=news))
    assert [(h.target, h.asOf, h.value) for h in hits] == [("005930", "2026-10-01", "삼성전자 주가 오후 반등")]   # 그날 가장 새 것 · 어제 기사 · 빈 제목 빠짐
    assert hits[0].fields["name"] == "삼성전자" and hits[0].fields["news_url"] == "https://a.example/2"
    assert EV["F4"]["level"] == "record"                             # 시트에서 켠 사람만 울린다
    _ledger(tmp_path, "2026-10-01", {"key": "F4:005930:new:2026-10-01", "event": "F4", "target": "005930", "asOf": "2026-10-01"})
    assert _run("F4", _ctx(tmp_path, edit=news)) == []               # 하루 한 번


def test_f3_movers_record(tmp_path):
    hits = _run("F3", _ctx(tmp_path))
    assert [h.target for h in hits] == ["217590", "000002", "000001"]   # ±30% 넘는 한창 제외

    def wild(d, m):
        for lst in d["stockMovers"].values():
            for r in lst:
                r["chg"] = 45.0
    assert _run("F3", _ctx(tmp_path, edit=wild)) == []


# ---- G 렌즈 · 메르 ----
def test_g1_regime(tmp_path):
    hits = _run("G1", _ctx(tmp_path))
    assert [(h.value, h.asOf, h.fields["prev"]) for h in hits] == [("지정학", "2026-10", "정책")]
    assert hits[0].fields["counts"] == "지정학 4 · 정책 1"
    assert _run("G1", _ctx(tmp_path, edit=lambda d, m: m["regime"]["dominant"].__setitem__(-1, "정책"))) == []


def test_g2_stance(tmp_path):
    hits = _run("G2", _ctx(tmp_path))
    assert [(h.target, h.dir, h.value) for h in hits] == [("banks", "down", "부정")]
    assert hits[0].fields["prev_ko"] == "긍정" and hits[0].fields["post_title"] == "은행이 위험하다"
    assert _run("G2", _ctx(tmp_path, "2026-10-05T12:00:00+09:00")) == []


def test_g3_kst_today(tmp_path):
    utc = "2026-09-30T15:30:00+00:00"                               # = 10/1 00:30 KST
    hits = _run("G3", _ctx(tmp_path, utc))
    assert len(hits) == 1 and hits[0].asOf == "2026-10-01"
    assert hits[0].fields["count"] == 1 and hits[0].fields["titles"] == "은행이 위험하다"
    assert hits[0].fields["month_count"] == 1

    def no_today(d, m):
        m["posts"] = [p for p in m["posts"] if p["date"] != "2026-10-01"]
    assert _run("G3", _ctx(tmp_path, utc, no_today)) == []          # UTC 날짜(9/30) 글은 오늘 글이 아니다


def test_g4_mri(tmp_path):
    hits = _run("G4", _ctx(tmp_path))
    assert len(hits) == 1 and hits[0].dir == "up" and hits[0].fields["reason"] == "60 선 위로"
    assert hits[0].fields["components"] == "기준선 돌파 40 · 부정 입장 16.5 · 위험 신호 4.5"
    assert _run("G4", _ctx(tmp_path, edit=lambda d, m: m["lens"].update(score=59))) == []


def test_g5_chain_hot(tmp_path):
    first = _run("G5", _ctx(tmp_path))
    assert [(h.target, h.fields["step"], h.fields["level"]) for h in first] == [("C1", "미국채 10년물", "record")]
    assert first[0].fields["trigger"] == "미국채 10년물 5.24% · 5.1 선 돌파"
    assert first[0].fields["next_step"] == "재정적자·국채 발행"
    _ledger(tmp_path, "2026-09-28", {"key": "G5:C9:enter:2026-09-28", "event": "G5", "target": "C9"})
    hits = _run("G5", _ctx(tmp_path))
    assert [h.target for h in hits] == ["C1"] and "level" not in hits[0].fields     # 기준선 뒤 = 보통 등급
    _ledger(tmp_path, "2026-09-30", {"key": "G5:C1:enter:2026-09-30", "event": "G5", "target": "C1"})
    assert _run("G5", _ctx(tmp_path)) == []


# ---- H 실물 · 월간 ----
def test_h2_monthly_new_value(tmp_path):
    hits = _run("H2", _ctx(tmp_path))
    assert sorted(h.target for h in hits) == ["base_rate_kr", "cpi_us"]   # 일간 ff_target 은 아님
    cpi = next(h for h in hits if h.target == "cpi_us")
    assert cpi.asOf == "2026-08-01" and cpi.fields["period"] == "8월"
    _ledger(tmp_path, "2026-09-15", {"key": "H2:cpi_us:new:2026-08-01", "event": "H2", "target": "cpi_us"})
    assert [h.target for h in _run("H2", _ctx(tmp_path))] == ["base_rate_kr"]


def test_h3_realestate(tmp_path):
    hits = _run("H3", _ctx(tmp_path))
    assert [(h.target, h.dir, h.chg) for h in hits] == [("sido_11", "up", 1.05), ("sido_26", "down", -0.05)]
    assert hits[0].fields["name"] == "서울" and hits[0].fields["national"] == "+0.39%"
    assert hits[0].fields["level"] == "record"                      # 첫 런 = 기준선
    _ledger(tmp_path, "2026-09-16", {"key": "H3:sido_11:up:202608", "event": "H3", "target": "sido_11"},
            {"key": "H3:sido_26:down:202608", "event": "H3", "target": "sido_26"})
    assert _run("H3", _ctx(tmp_path)) == []


def test_h4_enso(tmp_path):
    hits = _run("H4", _ctx(tmp_path))
    assert [(h.value, h.fields["prev"], h.asOf) for h in hits] == [("엘니뇨", "중립", "JAS 2026")]
    assert _run("H4", _ctx(tmp_path, edit=lambda d, m: d["climate"]["enso"]["oni_history"][0].update(v=0.55))) == []


def test_release_one_message_says_big_gap_and_direction(tmp_path):
    """금리 결정은 인상 · 인하 · 동결, 큰 차이는 같은 한 통의 본문에(E3 는 기록만)."""
    ctx = _ctx(tmp_path, "2026-10-02T12:00:00+09:00")
    name = "ECB 통화정책 결정"
    row = {"iso": "2026-10-02", "dt": "10.02 08:00", "name": name, "stars": 3, "act": "2.75%", "fore": "2.50%", "prev": "2.50%",
           "actSrc": "나스닥 경제 일정", "actN": 2}
    from types import SimpleNamespace
    data = {"economicCalendar": {"consensusHistory": {"stats": {name: {"n": 8, "meanAbs": 0}}}}}
    c = SimpleNamespace(now=ctx.now, calendar=[row], data=data, registry=ctx.registry, ledger=getattr(ctx, "ledger", None), history=getattr(ctx, "history", {}))
    orig, J._event_rows = J._event_rows, lambda *_a: []
    try:
        f = J.release_result(c, EV["E2"])[0].fields
    finally:
        J._event_rows = orig
    assert f["vs_fore"] == "인상" and f["big_line"] == "큰 차이, 예상 2.50% 이전 2.50%"
