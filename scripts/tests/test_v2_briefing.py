"""브리핑(B5) — 슬롯 6 실데이터 드라이런 · 제목 48자 · 상대 시점어 0 · 휴장일 아침 · 밤사이 합류 · 오늘 바뀐 것 ≤4줄 · 꺼진 슬롯 0통.

네트워크는 conftest 가 막고, 시세 조회 · 수급 · AI 한 문장은 여기서 스텁으로 바꾼다(재시도 대기로 느려지지 않게).
"""
import copy
import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import investor_flows  # noqa: E402
import send_kakao_digest as k  # noqa: E402
from alerts_v2 import board, briefing, compose, deliver  # noqa: E402
from alerts_v2.context import KST, Context  # noqa: E402
from alerts_v2.ledger import Ledger  # noqa: E402

ALL_ON = {"briefings": {s: True for s in briefing.SLOTS}}


@pytest.fixture(scope="module")
def real_ctx():
    return Context.load(now=dt.datetime.now(KST))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    empty = lambda *a, **kw: ([], [], None, "")          # noqa: E731
    monkeypatch.setattr(k, "_session_chain", empty)
    monkeypatch.setattr(k, "_intraday_chain", empty)
    monkeypatch.setattr(k, "_verified_investor", lambda market="KOSPI": None)
    monkeypatch.setattr(k, "slot_ai_line", lambda *a, **kw: "")
    monkeypatch.setattr(investor_flows, "week_sum", lambda *a, **kw: None)


def _no_cards(monkeypatch):
    monkeypatch.setattr(k, "_build_kakao_card", lambda *a, **kw: "card.png")
    monkeypatch.setattr(briefing.dc, "close_report", lambda *a, **kw: "card.png")


def _row(key, level="alert", ts="2026-10-03T01:00:00+09:00", held=False, why="나스닥 동반"):
    return {"key": key, "event": key.split(":")[0], "target": "kospi", "dir": "up", "level": level, "value": 1,
            "unit": "", "asOf": ts[:10], "fresh": "live", "title": f"제목 {key}", "why": why, "next": "",
            "url": "#/alerts", "ts": ts,
            "sent": {"push": 0, "kakao": False, "discord": True, "bundled": False, "held": held}}


def _holiday_ctx(ctx, now):
    """10/3 가짜 달력 — 오늘 휴장, 직전 영업일 10/2, 다음 개장 10/6."""
    c = copy.copy(ctx)
    c.now = now
    c.data = {**ctx.data, "marketCalendarKr": {"today": {"date": now.date().isoformat(), "open": False},
                                               "previousBusinessDay": {"date": "2026-10-02", "open": True},
                                               "nextBusinessDay": {"date": "2026-10-06", "open": True}}}
    return c


def _no_relative(out):
    texts = [out["title"]] + out["lines"] + [f"{a} {b}" for a, b in out["items"]]
    return [t for t in texts if compose.has_relative_time(t)]


@pytest.mark.parametrize("slot", list(briefing.SLOTS))
def test_six_slots_dry_run_on_real_data(slot, real_ctx, tmp_path):
    led = Ledger(day=real_ctx.now.date(), root=str(tmp_path))
    out = briefing.build(slot, real_ctx, led, ALL_ON)
    assert out["title"] and len(out["title"]) <= compose.BRIEF_TITLE_MAX, out["title"]
    assert len(out["lines"]) == 3 and len(out["items"]) <= briefing.ITEMS_MAX
    assert not _no_relative(out), _no_relative(out)
    # 한글 폰트가 없으면(경량 수집 런의 테스트 단계 — 폰트 캐시를 건너뛴다) 카드는 두부 대신 None 이고 글로 나간다
    assert out["card_png"] or not briefing.dc._setup()[1], f"{slot} 카드 없음"
    res = briefing.send(slot, real_ctx, led, ALL_ON, dry_run=True, log=lambda *a: None)
    assert res == {"push": 0, "kakao": False, "memo": False}


def test_holiday_morning(real_ctx, tmp_path, monkeypatch):
    _no_cards(monkeypatch)
    now = dt.datetime(2026, 10, 3, 7, 30, tzinfo=KST)
    ctx = _holiday_ctx(real_ctx, now)
    out = briefing.build("morning", ctx, Ledger(day=now.date(), root=str(tmp_path)), ALL_ON)
    assert out["title"].startswith("휴장일 아침"), out["title"]           # B안(2026-11-20): 제목 = 결론 한 줄, 날짜는 카톡이 말한다
    assert "휴장" in out["title"] and not _no_relative(out)
    # 넓은 그림 B안(2026-12-11): 휴장은 카톡 행이 아니라 제목 사실 하나(행 = 그림에 없는 숫자)
    assert out["holiday"] == "10/3 한국 휴장 · 다음 개장 10/6" and out["kakao"]["title"] == out["holiday"]
    assert all(board.row_ok(lab, v) for lab, v in out["items"]) and len(out["items"]) <= 4
    assert "코스피" not in out["title"] and "코스닥" not in out["title"]       # 한국 장 칸 없음
    assert not any(lab in ("국내증시", "수급") for lab, _ in out["items"])
    # 한국 장 슬롯은 휴장일에 아무것도 안 보낸다
    sent = []
    monkeypatch.setattr(briefing, "build", lambda *a, **kw: sent.append(a) or {})
    for slot in briefing.KR_SLOTS:
        assert briefing.send(slot, ctx, Ledger(day=now.date(), root=str(tmp_path)), ALL_ON, log=lambda *a: None) \
            == {"push": 0, "kakao": False, "memo": False}
    assert sent == []


def test_stale_calendar_rolls_to_holiday():
    """금요일 달력(today 10/2 · next 10/6)이 멈춘 연휴 월요일 10/5 — 오늘은 휴장, 10/6 은 개장, 10/7 은 모름."""
    stale = {"today": {"date": "2026-10-02", "open": True}, "previousBusinessDay": {"date": "2026-10-01", "open": True},
             "nextBusinessDay": {"date": "2026-10-06", "open": True}}
    d = {"marketCalendarKr": dict(stale)}
    briefing.roll_calendar(d, dt.date(2026, 10, 5))
    assert briefing.dc.kr_closed(d, dt.datetime(2026, 10, 5, 16, 30, tzinfo=KST)) == "2026-10-02"
    d = {"marketCalendarKr": dict(stale)}
    briefing.roll_calendar(d, dt.date(2026, 10, 6))
    assert d["marketCalendarKr"]["today"] == {"date": "2026-10-06", "open": True}
    d = {"marketCalendarKr": dict(stale)}
    briefing.roll_calendar(d, dt.date(2026, 10, 7))
    assert d["marketCalendarKr"] == stale


def test_held_rows_join_morning(real_ctx, tmp_path, monkeypatch):
    _no_cards(monkeypatch)
    now = dt.datetime(2026, 10, 6, 7, 30, tzinfo=KST)
    ctx = copy.copy(real_ctx)
    ctx.now = now
    yday = Ledger(day=now.date() - dt.timedelta(days=1), root=str(tmp_path))
    yday.append(_row("A2:usdkrw:down:2026-10-05", ts="2026-10-05T23:30:00+09:00", held=True, why="엔화 동반 약세"))
    yday.save()
    led = Ledger(day=now.date(), root=str(tmp_path))
    led.append(_row("A1:sp500:up:2026-10-06", ts="2026-10-06T01:00:00+09:00", held=True))
    led.append(_row("C7:us10y:up:2026-10-06", level="notice", ts="2026-10-06T02:00:00+09:00"))   # 보류 아님
    out = briefing.build("morning", ctx, led, ALL_ON)
    # 넓은 그림 B안(2026-12-11): 앞 브리핑(전날 16:30) 뒤 경보 · 주의 첫 건이 카톡 제목(시각순), 안내는 제목이 안 된다.
    # 행은 그림에 없는 숫자만 — 이름 6자 · 값 25자 안
    assert out["kakao"]["title"].startswith("23:30 제목 A2:usdkrw") and out["kakao"]["title"].endswith("알림"), out["kakao"]
    assert compose.width(out["kakao"]["title"]) <= board.TITLE_W
    assert not any(lab == "알림" for lab, _ in out["items"]) and all(board.row_ok(lab, v) for lab, v in out["items"])
    assert [r["key"] for r in out["held_rows"]] == ["A2:usdkrw:down:2026-10-05", "A1:sp500:up:2026-10-06"]
    assert out["push"][0].startswith("아침 브리핑") and compose.width(out["push"][1]) <= compose.BODY_W

    briefing.send("morning", ctx, led, ALL_ON, dry_run=True, log=lambda *a: None)
    assert len(deliver.held_rows(led)) == 1                 # 드라이런은 원장을 건드리지 않는다
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **kw: False)
    q = str(tmp_path / "push_queue.json")
    res = briefing.send("morning", ctx, led, ALL_ON, log=lambda *a: None, queue_path=q)
    assert res == {"push": 1, "kakao": False, "memo": False}
    assert briefing.send("us", ctx, led, ALL_ON, log=lambda *a: None, queue_path=q)["push"] == 0   # 폰 알림 = 아침 · 점심 · 마감만(판 4)
    assert deliver.held_rows(led) == []
    sent = led.get("A1:sp500:up:2026-10-06")["sent"]
    assert sent["held"] is False and sent["joined"] is True and not sent.get("push")   # 합류 = 따로 울리지 않음
    on_disk = Ledger(day=now.date() - dt.timedelta(days=1), root=str(tmp_path))
    d = on_disk.get("A2:usdkrw:down:2026-10-05")["sent"]
    assert d["held"] is False and d["joined"] is True                             # 전날 원장도 합류 표시 · 저장
    assert briefing.build("morning", ctx, led, ALL_ON)["held_rows"] == []          # 다음 아침엔 다시 안 실린다


def test_brief_push_slots_three_and_others_kakao_only(real_ctx, tmp_path, monkeypatch):
    """폰 알림 = 아침 · 점심 · 마감(설정 판 4, 2026-11-20) — 저녁 · 미국 개장 등은 카톡(마스터)만, 멤버는 세 슬롯만 받는다."""
    _no_cards(monkeypatch)
    now = dt.datetime(2026, 10, 6, 18, 40, tzinfo=KST)
    ctx = copy.copy(real_ctx)
    ctx.now = now
    led = Ledger(day=now.date(), root=str(tmp_path))
    calls = []
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **kw: calls.append(a[1]) or True)
    monkeypatch.setattr(deliver, "memo_mode", lambda log=print: False)
    q = str(tmp_path / "push_queue.json")
    res = briefing.send("evening", ctx, led, ALL_ON, log=lambda *a: None, queue_path=q, uid="own",
                        members=[("mem", ALL_ON)])
    assert res["push"] == 0 and res["kakao"] is True and res["members"] == 0 and calls == ["evening"]
    assert not os.path.exists(q)                                     # 큐에 마스터 · 멤버 몫 모두 없음
    monkeypatch.setattr(deliver, "memo_mode", lambda log=print: True)
    res = briefing.send("us", ctx, led, ALL_ON, log=lambda *a: None, queue_path=q)
    assert res["push"] == 0 and res["memo"] is True and res["kakao"] is False
    ctx.now = now.replace(hour=12, minute=0)                          # 점심 = 폰 알림 기본 끔(2026-12-23), 카톡은 그대로
    res = briefing.send("noon", ctx, led, ALL_ON, log=lambda *a: None, queue_path=q, uid="own", members=[("mem", ALL_ON)])
    assert res["push"] == 0 and res["members"] == 0 and res["memo"] is True and not os.path.exists(q)
    on = {**ALL_ON, "briefPush": {"noon": True}}
    for slot in ("morning", "noon", "close"):                        # 폰 칸을 켜면 세 슬롯 모두 마스터 · 멤버 폰 알림
        ctx.now = now.replace(hour={"morning": 7, "noon": 12, "close": 16}[slot], minute=30)
        res = briefing.send(slot, ctx, led, on, log=lambda *a: None, queue_path=q, uid="own",
                            members=[("mem", on)])
        assert res["push"] == 1 and res["members"] == 1, slot
    items = json.load(open(q, encoding="utf-8"))
    assert sorted(i["uid"] for i in items) == ["mem", "mem", "mem", "own", "own", "own"]
    assert all(compose.width(i["title"]) <= compose.TITLE_W and compose.width(i["body"]) <= compose.BODY_W for i in items)


def test_ai_fallback_skips_user_condition_why(real_ctx, tmp_path, monkeypatch):
    """AI 실패 시 사전 문장 — 사용자 조건(U1)의 「내 조건」은 건너뛴다(10/12 점심 · 마감 · 저녁 본문이 「내 조건」이었다)."""
    _no_cards(monkeypatch)
    now = dt.datetime(2026, 10, 12, 18, 30, tzinfo=KST)
    ctx = copy.copy(real_ctx)
    ctx.now = now
    mine = [_row("U1:0051G0:down:2c7eb47d59a8", ts="2026-10-12T09:04:00+09:00", why="내 조건"),
            _row("U2:005930:up:2026-10-12", ts="2026-10-12T10:00:00+09:00", why="내 조건 ±3%"),
            {**_row("B1:005930:up:2026-10-12", ts="2026-10-12T11:00:00+09:00", why="직전 신고가 9만 (10/1)"),
             "cond": "abc"},                                                  # 종목 B1 사용자 조건
            _row("BUNDLE:2026-10-12:1", ts="2026-10-12T12:00:00+09:00", why="SOL 미국원자력… · ACE…")]
    led = Ledger(day=now.date(), root=str(tmp_path))
    for r in mine + [_row("D1:kospi:sell:2026-10-12", ts="2026-10-12T18:06:00+09:00", why="5일 누적 −8.6조")]:
        led.append(r)
    assert briefing.build("evening", ctx, led, ALL_ON)["caption"] == "제목 D1:kospi:sell:2026-10-12"   # 대상이 든 제목
    only_mine = Ledger(day=now.date(), root=str(tmp_path / "u"))
    for r in mine:
        only_mine.append(r)
    monkeypatch.setattr(briefing, "_moves", lambda spec, title: "카드의 큰 움직임")
    assert briefing.build("evening", ctx, only_mine, ALL_ON)["caption"] == "카드의 큰 움직임"


def test_close_notice_row_and_board_card(real_ctx, tmp_path, monkeypatch):
    """마감(넓은 그림 B안, 2026-12-11): 경보 · 주의 첫 건 = 카톡 제목, 오늘 안내는 「안내 N건, 첫 제목」 설명 한 줄
    (합침 사건 G3 · E5 가 카톡에 닿는 길), 그림은 넓은 그림."""
    _no_cards(monkeypatch)
    monkeypatch.setattr(briefing.cards, "wide_card_png", lambda spec: b"PNG")
    monkeypatch.setattr(briefing, "calendar_lines", lambda *a, **kw: [])   # 다음 일정 없음 → 설명 = 안내(일정이 있으면 일정이 먼저)
    now = dt.datetime(2026, 10, 6, 16, 30, tzinfo=KST)
    ctx = copy.copy(real_ctx)
    ctx.now = now
    led = Ledger(day=now.date(), root=str(tmp_path))
    for i in range(5):
        led.append(_row(f"B2:k{i}:up:2026-10-06", level="notice", ts=f"2026-10-06T1{i}:00:00+09:00"))
    led.append(_row("A1:kospi:up:2026-10-06", level="alert", ts="2026-10-06T13:00:00+09:00"))
    out = briefing.build("close", ctx, led, ALL_ON)
    assert len(out["changed_rows"]) == 5 and all(r["level"] == "notice" for r in out["changed_rows"])
    kak = out["kakao"]
    assert kak["desc"].startswith("안내 5건, ") and out["caption"] == out["lines"][0]
    assert kak["title"].startswith("13:00 제목") and compose.width(kak["title"]) <= board.TITLE_W   # 넘으면 낱말째 「…」
    assert compose.width(kak["desc"]) <= board.DESC_W
    assert out["title"].startswith("마감") and out["card_png"] == b"PNG" and kak["png"] == b"PNG"
    assert out["spec"]["strip"] == "마감 10/6(화) 15:30" and out["spec"]["cols"][0]["label"].startswith("코스피")
    assert all(board.row_ok(lab, v) for lab, v in out["items"]) and len(out["items"]) <= 4
    assert not _no_relative(out)


def test_weekly_applies_corrections(real_ctx, tmp_path, monkeypatch):
    """주간도 정정 규칙(board.corrections) — 12/10 04:06 FOMC 「4.00% · 예상 밑돎」은 07:10 에 4.25% 로 바뀌었는데
    12/12 주간 카톡 행에 틀린 값 그대로 다시 실렸다(감사 es-alerts-07). 정정된 행은 빼고 「정정」 한 줄을 싣는다."""
    _no_cards(monkeypatch)
    monkeypatch.setattr(briefing.cards, "board_card_png", lambda spec: b"PNG")
    monkeypatch.setattr(briefing, "_moves", lambda spec, title: "카드의 큰 움직임")
    now = dt.datetime(2026, 12, 12, 9, 5, tzinfo=KST)
    ctx = copy.copy(real_ctx)
    ctx.now = now
    ctx.data = {**real_ctx.data, "economicCalendar": {"events": [
        {"dt": "12.10 04:00", "cc": "US", "name": "미국 FOMC 회의", "stars": 3, "iso": "2026-12-10",
         "prev": "4.00%", "fore": "4.25%", "act": "4.25%", "actSrc": "나스닥 경제 일정"}]}}
    wrong = {"key": "E2:calendar:down:2026-12-10:미국 FOMC 회의", "event": "E2", "target": "calendar", "dir": "down",
             "level": "alarm", "value": "4.00%", "unit": "", "asOf": "2026-12-10:미국 FOMC 회의", "fresh": "live",
             "title": "미국 FOMC 4.00% · 예상 밑돎", "why": "실제 4.00% · 예상 4.25%", "next": "", "url": "#/calendar",
             "ts": "2026-12-10T04:06:00+09:00", "sent": {"push": 1, "kakao": False}}
    old = Ledger(day=dt.date(2026, 12, 10), root=str(tmp_path))
    old.append(wrong)
    old.save()
    led = Ledger(day=now.date(), root=str(tmp_path))
    out = briefing.build("weekly", ctx, led, ALL_ON)
    texts = [f"{a} {b}" for a, b in out["items"]] + out["lines"] + out["public_lines"]
    assert not any("4.00%" in t and "틀린 값" not in t for t in texts), texts       # 틀린 값을 사실처럼 다시 싣지 않는다
    assert not any("예상 밑돎" in t for t in texts), texts
    assert out["kakao"]["desc"].startswith("정정:") and "4.25%" in out["kakao"]["desc"], out["kakao"]      # 주간은 설명 줄이 정정
    assert briefing._fix_when({"at": "04:06", "ts": "2026-12-12T04:06:00+09:00"}, now) == "04:06"   # 오늘 알림은 시각만
    assert briefing._fix_when({"at": "04:06", "ts": "2026-12-11T19:06:00+00:00"}, now) == "04:06"   # UTC 로 적힌 오늘(KST) 알림
    assert all(compose.width(a) <= 20 and len(b) <= 60 for a, b in out["items"])
    assert not _no_relative(out)


def test_off_slot_sends_nothing(real_ctx, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(briefing, "build", lambda *a, **kw: calls.append("build"))
    monkeypatch.setattr(deliver, "enqueue_push", lambda *a, **kw: calls.append("push"))
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **kw: calls.append("kakao"))
    led = Ledger(day=real_ctx.now.date(), root=str(tmp_path))
    for slot in ("evening", "us"):                          # 기본 꺼짐(점심은 판 4 부터 기본 켬)
        assert briefing.send(slot, real_ctx, led, None, log=lambda *a: None) == {"push": 0, "kakao": False, "memo": False}
    off = {"briefings": {"morning": False}}
    assert briefing.send("morning", real_ctx, led, off, log=lambda *a: None) == {"push": 0, "kakao": False, "memo": False}
    assert calls == []


def test_late_auto_wake_sends_nothing(monkeypatch):
    """GHA schedule 이 9시간 늦게 깬 어제 마감(10/13 01:53)은 「10/13 마감」으로 보내지 않는다 — 오늘 몫 표시가 진짜 마감을 막았다."""
    at = lambda s: dt.datetime.fromisoformat(s).replace(tzinfo=KST)   # noqa: E731
    assert briefing.late_min("close", at("2026-10-13T01:53")) is None       # 오늘 정시 전 = 어제 몫
    assert briefing.late_min("us", at("2026-10-14T00:10")) is None          # 자정 넘은 미국 개장 = 어제 몫
    assert briefing.late_min("close", at("2026-10-13T16:31")) == 1
    assert briefing.late_min("close", at("2026-10-13T16:25")) == 0          # 5분 일찍은 정시
    assert briefing.late_min("close", at("2026-10-13T16:24")) is None       # 6분 일찍은 아님
    assert briefing.late_min("close", at("2026-10-13T18:30")) == briefing.LATE_MAX_MIN
    assert briefing.late_min("weekly", at("2026-10-10T09:05")) == 5         # 토요일
    assert briefing.late_min("weekly", at("2026-10-12T09:05")) is None      # 월요일엔 주간 없음
    from alerts_v2 import run
    monkeypatch.setattr(run, "Context", None)                                # 막는 자리를 지나면 AttributeError
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    assert run._brief("close", at("2026-10-13T01:53"), dry_run=True) == 0
    assert run._brief("close", at("2026-10-13T18:31"), dry_run=True) == 0    # 121분 늦음
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("AUTO_RUN", "1")                                      # 서버가 작업 파일을 바로 부른 것도 자동이다
    assert run._brief("close", at("2026-10-13T18:31"), dry_run=True) == 0
    monkeypatch.delenv("AUTO_RUN")
    for ev, t in (("schedule", "2026-10-13T18:30"), ("repository_dispatch", "2026-10-13T16:31"), (None, "2026-10-13T01:53")):
        if ev:                                                               # 120분까지 · Worker 정시 깨움 · 수동 · 로컬은 보낸다
            monkeypatch.setenv("GITHUB_EVENT_NAME", ev)
        else:
            monkeypatch.delenv("GITHUB_EVENT_NAME")
        with pytest.raises(AttributeError):
            run._brief("close", at(t), dry_run=True)


def test_workflow_runs_tests_before_briefing():
    from test_workflows_have_pytest import WORKFLOWS_DIR, problems
    with open(os.path.join(WORKFLOWS_DIR, "briefing.yml"), encoding="utf-8") as f:
        text = f.read()
    assert problems(text, "alerts_v2/run.py") == []
    assert "if: vars.ALERTS_V2 == '1'" in text


def test_card_failure_keeps_briefing(real_ctx, tmp_path, monkeypatch):
    """카드 렌더가 죽어도 build 는 글을 돌려준다(카톡은 텍스트로 내려가고 경고가 남는다) — 브리핑 통째 유실 방지."""
    def boom(spec):
        raise RuntimeError("렌더 실패")
    monkeypatch.setattr(briefing.cards, "brief_card_png", boom)
    monkeypatch.setattr(briefing.cards, "board_card_png", boom)
    monkeypatch.setattr(briefing.cards, "wide_card_png", boom)
    out = briefing.build("close", real_ctx, Ledger(day=real_ctx.now.date(), root=str(tmp_path)), ALL_ON)
    assert out["card_png"] is None and out["title"] and out["kakao"]["png"] is None and out["kakao"]["rows"]


def test_next_event_rolls_into_next_year(real_ctx, monkeypatch):
    """12/30 에 본 1/2 일정은 다음 해 — 요일 · 「내일」이 틀리던 자리(P3 검토)."""
    ctx = copy.copy(real_ctx)
    ctx.now = dt.datetime(2026, 12, 31, 7, 0, tzinfo=KST)
    monkeypatch.setattr(briefing, "calendar_lines", lambda *a, **k: ["1/1 09:00 새해 지표 ★★★"])
    assert briefing._next_event("morning", ctx) == "내일 09:00 새해 지표"


def test_next_event_row_is_absolute_when_card_fails(real_ctx, tmp_path, monkeypatch):
    """카드를 못 그리면(경량 수집 런 = 한글 폰트 없음) 「다음 일정」 칩이 행으로 내려간다 — 행은 날짜로 쓴다.
    12/3 저녁 Market Data Fetch 가 「다음 일정 내일 22:30 미국 비농업고용(NFP)」 행에 걸려 두 번 실패했다."""
    now = dt.datetime(2026, 12, 3, 22, 58, tzinfo=KST)
    ctx = copy.copy(real_ctx)
    ctx.now = now
    monkeypatch.setattr(briefing, "calendar_lines", lambda *a, **kw: ["12/4 22:30 미국 비농업고용(NFP) ★★★"])
    monkeypatch.setattr(briefing.cards, "board_card_png", lambda *a, **kw: None)
    out = briefing.build("evening", ctx, Ledger(day=now.date(), root=str(tmp_path)), ALL_ON)
    assert ("다음 일정", "12/4(금) 22:30 미국 비농업고용(NFP)") in out["items"], out["items"]
    assert not _no_relative(out), _no_relative(out)


def test_tomorrow_lines_for_close_push():
    """마감 폰 본문의 내일 일정 — 같은 시각은 묶고, 20칸 안에 드는 후보가 있고, 내일 일정이 없으면 빈 목록."""
    from types import SimpleNamespace
    now = dt.datetime(2026, 12, 22, 16, 30, tzinfo=KST)
    ev = lambda iso, hm, name, st: {"iso": iso, "dt": f"12.23 {hm}", "name": name, "stars": st}   # noqa: E731
    say = lambda *evs: board.tomorrow_lines(SimpleNamespace(calendar=list(evs)), now)   # noqa: E731
    fit = lambda ls: next(x for x in ls if compose.width(x) <= compose.BODY_W)   # noqa: E731
    assert fit(say(ev("2026-12-23", "22:30", "미국 GDP", 3), ev("2026-12-23", "22:30", "미국 PCE", 3))) == "내일 22:30 미국 GDP, PCE"
    assert fit(say(ev("2026-12-23", "22:30", "미국 소매판매", 2), ev("2026-12-23", "08:00", "한국 고용동향", 3))).startswith("내일 08:00")
    assert say(ev("2026-12-24", "22:30", "미국 GDP", 3)) == [] and say(ev("2026-12-23", "22:30", "가", 1)) == []


def test_retry_wake_is_not_late():
    """10분 뒤 재발송 깨움 + 잡 준비 몇 분이 「늦음」으로 버려지지 않는다."""
    for slot, (h, m, days) in briefing.SLOT_AT.items():
        day = next(d for d in range(21, 28) if dt.date(2026, 12, d).weekday() in days)
        late = briefing.late_min(slot, dt.datetime(2026, 12, day, h, m, tzinfo=KST) + dt.timedelta(minutes=15))
        assert late is not None and late <= briefing.LATE_MAX_MIN, slot


def test_brief_push_survives_server_upgrade():
    """화면에서 켠 점심 폰 알림이 서버 설정 변환을 지나도 남는다."""
    from alerts_v2 import subscribe
    st = lambda **k: subscribe.upgrade_prefs({"v": 2, "alerts": [], "settings": {"package": "normal", "sv": 4, **k}})["settings"]   # noqa: E731
    assert briefing.push_on("noon", st(briefPush={"noon": True})) and not briefing.push_on("noon", st())
    assert briefing.push_on("morning", st(briefPush={"noon": True}))
