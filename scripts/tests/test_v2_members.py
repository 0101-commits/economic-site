"""멤버 알림(Task 13) — 사람마다 판정, 공개 기록 키는 HMAC, 멤버 사용자 조건은 공개 원장 밖(/fired).

- 마스터 공개 기록 키는 조건 id 그대로, 멤버는 HMAC(uid:조건 id) — 원문 id · 임계는 공개 파일에 없다.
- 멤버 사용자 조건(U1 · U2 · 종목 B1)은 원장에 안 넣고 Worker /fired 로만 남긴다. 시장 사건은 원장 한 줄(uid 없음).
- 카톡은 마스터만. 푸시 큐 항목엔 uid. 정리(_prefs 가지치기)는 모든 사람 키의 합집합 밖만, 사람별 설정을 못 읽으면 안 한다.
원장 · 공개 기록 · 푸시 큐는 임시 폴더, Worker · 카톡 · 푸시는 전부 가짜(네트워크 없음).
"""
import datetime as dt
import json
import os
import sys
import urllib.error
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from alerts_v2 import deliver, run, subscribe  # noqa: E402
from alerts_v2 import ledger as ledger_mod  # noqa: E402
from alerts_v2.ledger import KST, Ledger  # noqa: E402
from alerts_v2.model import Send  # noqa: E402

OWNER, MEMBER, MEMBER2 = "own1", "mem1", "mem2"
SAVED = "2026-10-01T00:00:00Z"


def _at(day, hm):
    return dt.datetime.fromisoformat(f"{day}T{hm}:00").replace(tzinfo=KST)


def _ctx(at, root, value=None, chg=None):
    return SimpleNamespace(now=at, registry={}, rid=lambda t: t, value=lambda t: value, change_pct=lambda t: chg,
                           as_of=lambda t: at.date().isoformat(), fresh=lambda t: "live", scale=lambda t: None,
                           stock=lambda t: None, root=str(root))


def _u(cid, event="U1", **kw):
    return dict({"id": cid, "event": event, "target": "usdkrw", "dir": "up", "repeat": "each", "enabled": True}, **kw)


def _prefs(*alerts, **settings):
    return {"updatedAt": SAVED, "alerts": list(alerts), "settings": dict(settings)}


def _mk(uid, cid):
    return subscribe.state_key(uid, "member", cid)


def _mrow(at, key="A1:kospi:up:2026-10-02", level="alert"):
    return {"key": key, "event": key.split(":")[0], "target": "kospi", "dir": key.split(":")[2], "level": level, "value": 1,
            "unit": "", "asOf": at.date().isoformat(), "fresh": "live", "title": "코스피 급등", "why": "", "next": "",
            "url": "#/i/kospi", "ts": at.isoformat(timespec="seconds")}


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("ALERTS_STATE_SALT", "salt-for-test")
    monkeypatch.setenv("ALERTS_V2", "1")
    monkeypatch.delenv("PUSH_WRITE_KEY", raising=False)
    monkeypatch.setattr(ledger_mod, "EVENTS_DIR", str(tmp_path / "events"))   # 진짜 events/ 를 읽지도 쓰지도 않는다
    monkeypatch.setattr(run, "_render", lambda ctx: None)
    rec = SimpleNamespace(owner=[], pushes=[], fired=[], decisions=[])

    def send(s, ledger, ctx, log=print):                  # 마스터 경로(푸시 + 카톡) — 가짜, 원장 sent 만 갱신
        rec.owner.append((s.uid, s.row.get("cond"), s.row["key"]))
        ledger.update_sent(s.row["key"], push=1)
        return {"push": 1, "kakao": False, "memo": False}
    monkeypatch.setattr(deliver, "send", send)
    monkeypatch.setattr(deliver, "enqueue_push", lambda items, path=None: rec.pushes.extend(items) or True)
    monkeypatch.setattr(deliver, "post_fired", lambda uid, item, log=print: rec.fired.append((uid, item)) or True)
    match = subscribe.match

    def spy(*a, **k):
        out = match(*a, **k)
        rec.decisions.extend(out)
        return out
    monkeypatch.setattr(subscribe, "match", spy)

    def one(people, at, value=None, chg=None, mode="light", sides=None, rows=(), owner_prefs=None, dry_run=False):
        """한 런: 공개 기록을 읽고 판정 · 발송 · 원장 저장 → 공개 기록(바뀐 것, 없으면 읽은 그대로)."""
        monkeypatch.setattr(subscribe, "load_all_prefs", lambda log=print: people)
        monkeypatch.setattr(subscribe, "load_prefs", lambda log=print: owner_prefs)
        path = tmp_path / "alerts_state.json"
        if sides is not None:
            path.write_text(json.dumps({"_prefs": sides}), encoding="utf-8")
        led = Ledger(day=at.date(), root=str(tmp_path / "events"))
        for r in rows:                                      # 추출이 원장에 넣고 새 행으로 돌려준 것처럼
            led.append(dict(r))
        st = run._pipeline_b(_ctx(at, tmp_path, value, chg), [dict(r) for r in rows], led, dry_run=dry_run, mode=mode)
        led.save()
        if st is not None:
            run.save_state(str(path), st)
        one.ledger = led
        return json.loads(path.read_text(encoding="utf-8"))["_prefs"] if path.exists() else {}
    one.rec = rec
    one.root = str(tmp_path / "events")
    return one


def test_state_key_owner_plain_member_hmac(monkeypatch):
    monkeypatch.setenv("ALERTS_STATE_SALT", "salt-for-test")
    assert subscribe.state_key(OWNER, "owner", "c1") == "c1"                 # 마스터 키는 지금 그대로(바뀌지 않음)
    k = subscribe.state_key(MEMBER, "member", "c1")
    assert k == subscribe.hmac_key(MEMBER + ":c1") and len(k) == 12 and k != "c1"
    assert subscribe.state_key(MEMBER2, "member", "c1") != k                # 같은 조건 id 라도 사람마다 다른 키
    monkeypatch.delenv("ALERTS_STATE_SALT")
    assert subscribe.state_key(OWNER, "owner", "c1") == "c1"
    assert subscribe.state_key(MEMBER, "member", "c1") is None              # 소금 없으면 멤버 키를 만들지 않는다


def test_member_u1_cross_goes_to_fired_not_public_ledger(env):
    people = [(OWNER, "owner", _prefs(_u("c1", value=100))), (MEMBER, "member", _prefs(_u("m1", value=105)))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})               # 첫 관측 — 쪽만
    at = _at("2026-10-02", "10:00")
    sides = env(people, at, value=106)                                          # 둘 다 넘음
    rec = env.rec
    mine = [d for d in rec.decisions if d.cond_id == "m1"]
    assert len(mine) == 1 and mine[0].uid == MEMBER and mine[0].role == "member"
    assert [(d.uid, d.role) for d in rec.decisions if d.cond_id == "c1"] == [(OWNER, "owner")]
    on_disk = Ledger.load_days(1, end=at.date(), root=env.root)
    assert [r.get("cond") for r in on_disk] == ["c1"]                         # 공개 원장엔 마스터 행만
    assert "m1" not in json.dumps(on_disk, ensure_ascii=False)
    assert len(rec.fired) == 1 and rec.fired[0][0] == MEMBER                  # /fired 한 번
    item = rec.fired[0][1]
    assert item["event"] == "U1" and item["cond"] == "m1" and item["title"] and item["ts"]
    # 앱이 원장 행처럼 읽는 칸(lib/alerts/v2.ts memberFeed) — 그 사람 조건 id · 사건 · 방향 · 울린 때(ISO) · 묶임 · 보류
    assert item["dir"] == "up" and dt.datetime.fromisoformat(item["ts"]) == at
    assert item["bundled"] is False and item["held"] is False and item["level"] == "alert" and "why" in item
    assert len(json.dumps({"uid": MEMBER, "item": item}, ensure_ascii=False).encode("utf-8")) <= 2048   # Worker 한 건 상한
    assert [p.get("uid") for p in rec.pushes] == [MEMBER]                     # 멤버 푸시 항목엔 uid
    assert [(u, c) for u, c, _k in rec.owner] == [(OWNER, "c1")]              # 카톡 경로(deliver.send)는 마스터만
    mk = _mk(MEMBER, "m1")
    assert set(sides) == {"c1", mk, _mk(MEMBER, "@day")}
    assert sides["c1"]["side"] == "u" and sides["c1"]["ts"] == int(at.timestamp())
    assert set(sides[mk]) == {"side", "ts", "fd", "keys"} and sides[mk]["side"] == "u" and sides[mk]["fd"] == "u"
    assert sides[mk]["ts"] == int(at.timestamp()) and len(sides[mk]["keys"]) == 1
    assert sides[_mk(MEMBER, "@day")] == {"d": "2026-10-02", "n": 1}
    assert "m1" not in json.dumps(sides) and MEMBER not in json.dumps(sides)   # 멤버 원문 id · uid 는 공개 기록에 없다
    env(people, _at("2026-10-02", "10:05"), value=107)                        # 위에 머무는 동안 조용
    assert len(rec.fired) == 1 and len(rec.pushes) == 1


def test_prune_keeps_union_and_drops_only_deleted_member_condition(env):
    m1, m2, x1 = _mk(MEMBER, "m1"), _mk(MEMBER, "m2"), _mk(MEMBER2, "x1")
    sides = {"c1": {"side": "u"}, "gone": {"ts": 1, "fired": True}, m1: {"side": "d"}, m2: {"side": "d"},
             x1: {"side": "d"}}
    people = [(OWNER, "owner", _prefs(_u("c1", value=100, enabled=False))),   # 꺼 둔 마스터 조건은 남긴다
              (MEMBER, "member", _prefs(_u("m1", value=200))),                 # m2 를 지움
              (MEMBER2, "member", _prefs(_u("x1", value=200)))]
    out = env(people, _at("2026-10-02", "10:00"), value=99, sides=sides)
    assert set(out) == {"c1", m1, x1}                                         # 지운 것만(마스터 gone · 멤버 m2)
    assert out["c1"] == {"side": "u"}


def test_people_unreadable_falls_back_to_owner_without_pruning(env):
    m1 = _mk(MEMBER, "m1")
    sides = {"c1": {"side": "d"}, "gone": {"ts": 1}, m1: {"side": "d"}}
    owner = {"alerts": [_u("c1", value=100)], "settings": {}}
    out = env(None, _at("2026-10-02", "10:00"), value=101, sides=sides, owner_prefs=owner)
    assert out["gone"] == {"ts": 1} and out[m1] == {"side": "d"}              # 정리 없음
    assert out["c1"]["side"] == "u"
    assert [(u, c) for u, c, _k in env.rec.owner] == [(None, "c1")]           # 마스터만(uid 모름 = 옛 큐 = 마스터에게만)
    assert env.rec.fired == [] and {d.role for d in env.rec.decisions} == {"owner"}


def test_no_owner_or_unsaved_owner_or_no_salt_skips_pruning(env, monkeypatch):
    m1 = _mk(MEMBER, "m1")
    base = {"c1": {"side": "d"}, "gone": {"ts": 1}, m1: {"side": "d"}}
    member = (MEMBER, "member", _prefs(_u("m1", value=200)))
    owner = {"alerts": [_u("c1", value=200)], "settings": {}}
    out = env([member], _at("2026-10-02", "10:00"), value=99, sides=dict(base), owner_prefs=owner)   # 마스터 없음
    assert "gone" in out and env.rec.fired == [] and not env.rec.pushes
    unsaved = (OWNER, "owner", {"updatedAt": None, "alerts": [], "settings": {}})                     # 저장 전 빈 문서
    out = env([unsaved, member], _at("2026-10-02", "10:05"), value=99, sides=dict(base))
    assert "gone" in out and "c1" in out and m1 in out
    monkeypatch.delenv("ALERTS_STATE_SALT")                                    # 소금 없음 + 멤버 있음
    out = env([(OWNER, "owner", _prefs(_u("c1", value=200))), member], _at("2026-10-02", "10:10"), value=99,
              sides=dict(base))
    assert out == base


def test_member_u2_once_per_occurrence_and_cooldown(env):
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", event="U2", value=2)))]
    env(people, _at("2026-10-02", "10:00"), value=1400, chg=3.0, sides={})
    env(people, _at("2026-10-02", "10:05"), value=1400, chg=3.5)              # 같은 발생 — 원장 키 대신 공개 기록 keys
    assert len(env.rec.fired) == 1
    env(people, _at("2026-10-02", "11:00"), value=1400, chg=-3.0)             # 반대 방향 — 쿨다운은 방향마다
    assert len(env.rec.fired) == 2
    env(people, _at("2026-10-03", "09:00"), value=1400, chg=-3.0)             # 다음 날(KST) — 굴러가는 24시간 안이어도 새 날이라 울린다
    assert len(env.rec.fired) == 3
    sides = env(people, _at("2026-10-03", "11:30"), value=1400, chg=-3.0)     # 같은 KST 날짜 같은 방향 — 쿨다운
    assert len(env.rec.fired) == 3
    assert len(sides[_mk(MEMBER, "m1")]["keys"]) == 3 and sides[_mk(MEMBER, "m1")]["fd"] == "d"
    assert not any(r.get("cond") for r in Ledger.load_days(2, end=dt.date(2026, 10, 3), root=env.root))


def test_member_market_event_by_own_prefs_push_only(env):
    at = _at("2026-10-02", "10:00")
    row = _mrow(at)
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs()),
              (MEMBER2, "member", _prefs(families={"A": False}))]               # mem2 는 A 갈래를 껐다
    env(people, at, rows=[row], sides={})
    assert [p.get("uid") for p in env.rec.pushes] == [MEMBER]                 # 마스터 푸시는 deliver.send(가짜) 경로
    assert env.rec.fired == []                                                # 시장 사건은 /fired 에 안 쓴다
    assert [(u, k) for u, _c, k in env.rec.owner] == [(OWNER, row["key"])]
    on_disk = Ledger.load_days(1, end=at.date(), root=env.root)
    assert [r["key"] for r in on_disk] == [row["key"]] and "uid" not in on_disk[0]   # 원장 한 줄, uid 없음
    assert on_disk[0]["sent"]["push"] == 1                                    # 마스터 발송만 적힘
    assert {(d.uid, d.ring) for d in env.rec.decisions} == {(OWNER, True), (MEMBER, True), (MEMBER2, False)}


def test_member_market_cooldown_counts_rows_sent_or_not(env):
    """멤버 쿨다운 = 공개 원장에 같은 묶음 키 행이 있으면(마스터에게 나갔든 안 나갔든) 막는다."""
    day1, day2 = _at("2026-10-02", "10:00"), _at("2026-10-03", "09:00")
    people = [(OWNER, "owner", _prefs(families={"A": False})), (MEMBER, "member", _prefs())]
    env(people, day1, rows=[_mrow(day1)], sides={})
    assert [p.get("uid") for p in env.rec.pushes] == [MEMBER] and env.rec.owner == []
    day1b = _at("2026-10-02", "15:00")
    env(people, day1b, rows=[_mrow(day1b, key="A1:kospi:up:2026-10-02b")])        # 같은 KST 날짜 — 마스터는 안 받았어도 막는다
    assert [p.get("uid") for p in env.rec.pushes] == [MEMBER]                 # 새 푸시 없음(누적 기록 그대로)
    env(people, day2, rows=[_mrow(day2, key="A1:kospi:up:2026-10-03")])          # 다음 날(KST)이면 울린다 — 굴러가는 24시간이 아니다
    assert [p.get("uid") for p in env.rec.pushes] == [MEMBER, MEMBER]


def test_member_daily_cap_counter_bundles_without_touching_ledger(env):
    at = _at("2026-10-02", "10:00")
    day = _mk(MEMBER, "@day")
    people = [(OWNER, "owner", _prefs(families={"A": False})), (MEMBER, "member", _prefs())]
    sides = env(people, at, rows=[_mrow(at)], sides={day: {"d": "2026-10-02", "n": 10}})   # 기본 상한 10 — 꽉 참
    assert len(env.rec.pushes) == 1 and env.rec.pushes[0]["title"] == "하루 한도 넘은 알림 1건"
    assert env.rec.pushes[0]["uid"] == MEMBER
    assert sides[day] == {"d": "2026-10-02", "n": 11}       # 마스터 원장 셈과 같게 — 묶음은 한 통(안의 행은 안 셈, 2026-11-06)
    assert env.ledger.get(_mrow(at)["key"])["sent"]["bundled"] is False      # 공개 원장은 멤버 편성이 안 건드린다
    assert not any(r["key"].startswith("BUNDLE") for r in env.ledger.rows)
    at2 = _at("2026-10-03", "10:00")
    sides = env(people, at2, rows=[_mrow(at2, key="A1:kospi:down:2026-10-03")])   # 날이 바뀌면 다시 0부터
    assert sides[day] == {"d": "2026-10-03", "n": 1}


def test_member_quiet_hours_held_records_fired_without_push(env):
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", value=105)))]
    env(people, _at("2026-10-02", "23:20"), value=99, sides={})
    at = _at("2026-10-02", "23:30")
    sides = env(people, at, value=106)
    assert env.rec.pushes == []                                               # 조용한 시간 — 푸시 없음
    assert len(env.rec.fired) == 1 and env.rec.fired[0][1].get("held") is True
    assert sides[_mk(MEMBER, "m1")]["ts"] == int(at.timestamp())              # 보류도 나간 것(마스터와 같은 규칙)
    assert _mk(MEMBER, "@day") not in sides                                   # 울림 수엔 안 든다


def test_one_member_error_does_not_break_owner_or_others(env, monkeypatch, capsys, caplog):
    """마스터 발송이 끝난 뒤 멤버 판정이 터지면 원장이 저장되지 않아 다음 런이 마스터에게 또 보낸다 — 멤버 오류는 그 사람만."""
    people = [(OWNER, "owner", _prefs(_u("c1", value=100))), (MEMBER, "member", _prefs(_u("m1", value=105))),
              (MEMBER2, "member", _prefs(_u("x1", value=105)))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    fresh = subscribe.member_fresh
    calls = []

    def flaky(rows, prefs, *a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(f"{MEMBER} m1")   # 판정 오류 글에도 사람 번호 · 조건이 들어 있을 수 있다
        return fresh(rows, prefs, *a, **k)
    monkeypatch.setattr(subscribe, "member_fresh", flaky)
    sides = env(people, _at("2026-10-02", "10:00"), value=106)
    assert [(u, c) for u, c, _k in env.rec.owner] == [(OWNER, "c1")] and sides["c1"]["ts"]
    assert [u for u, _i in env.rec.fired] == [MEMBER2]                         # 다른 멤버는 그대로
    cap = capsys.readouterr()
    out = cap.out + cap.err + caplog.text
    assert "RuntimeError" in cap.out and MEMBER not in out and "m1" not in out


def test_dry_run_member_sends_nothing(env):
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", value=105)))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    env(people, _at("2026-10-02", "10:00"), value=106, dry_run=True)
    assert env.rec.fired == [] and env.rec.pushes == []


def test_member_logs_have_no_uid_or_condition(env, capsys):
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", value=105, target="005930")))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    env(people, _at("2026-10-02", "10:00"), value=106)
    out = capsys.readouterr().out
    assert len(env.rec.fired) == 1
    assert MEMBER not in out and "005930" not in out and "m1" not in out


def test_member_send_error_log_has_only_the_type(env, monkeypatch, capsys, caplog):
    """발송이 터졌을 때의 오류 글에도 사람 번호 · 조건 · 종목이 들어 있을 수 있다 — 공개 로그에는 오류 종류만 적는다."""
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", value=105, target="005930")))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})

    def boom(s, uid, *a, **k):
        raise RuntimeError(f"{uid} m1 005930")
    monkeypatch.setattr(deliver, "send_member", boom)
    env(people, _at("2026-10-02", "10:00"), value=106)
    cap = capsys.readouterr()
    out = cap.out + cap.err + caplog.text   # Actions 로그에는 오류 출력도 함께 남는다
    assert "RuntimeError" in cap.out
    assert MEMBER not in out and "005930" not in out and "m1" not in out


def test_member_quote_path_prints_are_muted(monkeypatch, capsys):
    """시세 길 안쪽 출력(yahoo_prev_bar_ok 「[quote] {종목} 기준 봉 …」)도 멤버 조회면 공개 로그에 안 나간다."""
    import check_alerts as ca
    from alerts_v2.context import Context
    now = dt.datetime.now(dt.timezone.utc)
    t_today, t_prev = int(now.timestamp()), int((now - dt.timedelta(days=9)).timestamp())
    chart = {"chart": {"result": [{"meta": {"regularMarketPrice": 101.0, "gmtoffset": 0},
                                   "timestamp": [t_prev - 86400, t_prev, t_today],
                                   "indicators": {"quote": [{"open": [1, 1, 1], "high": [1, 1, 1], "low": [1, 1, 1],
                                                             "close": [100.0, 100.0, 101.0], "volume": [1, 1, 1]}]}}]}}
    monkeypatch.setattr(ca, "_http_get_json", lambda url, mobile=False: chart)        # 전일 봉이 빠진 응답(네트워크 없음)
    ctx = Context(now=dt.datetime.now(KST), data={}, bundles={}, registry={}, mer={})
    ctx._snap("TSLA")
    cap = capsys.readouterr()
    assert "TSLA" in cap.out + cap.err                                        # 마스터 조회는 지금 그대로 — 출력 길이 살아 있다
    ctx = Context(now=dt.datetime.now(KST), data={}, bundles={}, registry={}, mer={})
    ctx.redact_codes = True
    assert ctx._snap("TSLA") is None
    cap = capsys.readouterr()
    assert "TSLA" not in cap.out + cap.err and "종목 시세 없음" in cap.out


def test_member_evaluation_prints_are_muted_in_pipeline(env, monkeypatch, capsys):
    """멤버 판정 중 어디서든 찍힌 줄(종목 · 값)은 숨기고 줄 수만 남긴다."""
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", value=105, target="005930")))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    hits = subscribe.user_hits

    def noisy(*a, **k):
        if k.get("key"):                                  # 멤버 판정(state_key 를 넘긴 호출)만 — 마스터 로그는 지금 그대로
            print("[quote] 005930 기준 봉 누락 의심")
            print("[quote] 005930 stderr", file=sys.stderr)
        return hits(*a, **k)
    monkeypatch.setattr(subscribe, "user_hits", noisy)
    capsys.readouterr()
    env(people, _at("2026-10-02", "10:00"), value=106)
    cap = capsys.readouterr()
    assert "005930" not in cap.out + cap.err and "줄 숨김" in cap.out
    assert len(env.rec.fired) == 1


def test_member_evaluation_runs_before_owner_send(env, monkeypatch):
    """멤버 판정(네트워크)은 마스터 발송 전에 — 마스터 카톡 뒤 · 원장 저장 전엔 큐 적재와 /fired 뿐."""
    people = [(OWNER, "owner", _prefs(_u("c1", value=100))), (MEMBER, "member", _prefs(_u("m1", value=105)))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    order = []
    wrap = lambda name, f: (lambda *a, **k: order.append(name(a, k)) or f(*a, **k))   # noqa: E731
    monkeypatch.setattr(subscribe, "user_hits", wrap(lambda a, k: "member-eval" if k.get("key") else "owner-eval",
                                                     subscribe.user_hits))
    monkeypatch.setattr(subscribe, "match", wrap(lambda a, k: f"{k.get('role')}-match", subscribe.match))
    monkeypatch.setattr(deliver, "send", wrap(lambda a, k: "owner-send", deliver.send))
    monkeypatch.setattr(deliver, "send_member", wrap(lambda a, k: "member-push", deliver.send_member))
    monkeypatch.setattr(deliver, "post_fired", wrap(lambda a, k: "member-fired", deliver.post_fired))
    env(people, _at("2026-10-02", "10:00"), value=106)
    assert order == ["owner-eval", "owner-match", "member-eval", "member-match", "owner-send", "member-push",
                     "member-fired"]


def test_member_eval_budget_skips_remaining_members(env, monkeypatch, capsys):
    people = [(OWNER, "owner", _prefs(_u("c1", value=100))), (MEMBER, "member", _prefs(_u("m1", value=105))),
              (MEMBER2, "member", _prefs(_u("x1", value=105)))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    t = [0.0]

    def clock():                                          # 부를 때마다 50초 — 첫 멤버 판정 뒤 상한(90초)을 넘긴다
        t[0] += 50
        return t[0]
    monkeypatch.setattr(run, "_clock", clock)
    monkeypatch.setattr(run, "MEMBER_FIRED_BUDGET_S", 10_000)
    capsys.readouterr()
    sides = env(people, _at("2026-10-02", "10:00"), value=106)
    assert [(u, c) for u, c, _k in env.rec.owner] == [(OWNER, "c1")]
    assert [u for u, _i in env.rec.fired] == [MEMBER] and [p["uid"] for p in env.rec.pushes] == [MEMBER]
    assert sides[_mk(MEMBER2, "x1")] == {"side": "d"}                         # 판정 안 함 — 다음 런이 그 교차를 본다
    out = capsys.readouterr().out
    assert "남은 멤버 1명" in out and MEMBER2 not in out


def test_member_fired_budget_skips_record_not_push(env, monkeypatch, capsys):
    people = [(OWNER, "owner", _prefs()), (MEMBER, "member", _prefs(_u("m1", value=105)))]
    env(people, _at("2026-10-02", "09:30"), value=99, sides={})
    t = [0.0]

    def clock():
        t[0] += 50
        return t[0]
    monkeypatch.setattr(run, "_clock", clock)
    monkeypatch.setattr(run, "MEMBER_EVAL_BUDGET_S", 10_000)
    at = _at("2026-10-02", "10:00")
    sides = env(people, at, value=106)
    assert env.rec.fired == [] and [p["uid"] for p in env.rec.pushes] == [MEMBER]   # 기록만 생략, 푸시는 나감
    assert sides[_mk(MEMBER, "m1")]["ts"] == int(at.timestamp())              # 울림 기록도 남는다(다시 안 울림)
    assert "기록 생략" in capsys.readouterr().out


def _brief_env(monkeypatch, tmp_path, now, ai=None):
    """브리핑 시험 판 — 네트워크 · 카드 · 카톡은 가짜. ai = slot_ai_line 대신(없으면 재료를 그대로 되풀이 = 재료가 새면 보인다)."""
    import copy

    import investor_flows
    import send_kakao_digest as k
    from alerts_v2 import briefing
    from alerts_v2.context import Context
    empty = lambda *a, **kw: ([], [], None, "")                                # noqa: E731
    monkeypatch.setattr(k, "_session_chain", empty)
    monkeypatch.setattr(k, "_intraday_chain", empty)
    monkeypatch.setattr(k, "_verified_investor", lambda market="KOSPI": None)
    monkeypatch.setattr(investor_flows, "week_sum", lambda *a, **kw: None)
    monkeypatch.setattr(k, "slot_ai_line", ai or (lambda d, lslot, title, blocks: " ".join(v for _l, v in blocks if v)))
    monkeypatch.setattr(briefing.cards, "brief_card_png", lambda spec: b"\x89PNG")
    monkeypatch.setattr(briefing.dc, "kr_closed", lambda *a, **kw: False)
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **kw: False)
    ctx = copy.copy(Context.load(now=now))
    ctx.now = now
    led = Ledger(day=now.date(), root=str(tmp_path / "events"))

    def run_slot(slot):
        q = tmp_path / f"q-{slot}.json"
        briefing.send(slot, ctx, led, {"briefings": {slot: True}, "briefPush": {"noon": True}}, log=lambda *a: None,
                      queue_path=str(q), uid=OWNER, members=[(MEMBER, {"briefPush": {"noon": True}})])
        if not q.exists():                                                     # 아침 아니면 큐에 아무것도 안 들어간다
            return {}
        return {i.get("uid"): i for i in json.loads(q.read_text(encoding="utf-8"))}
    return led, run_slot


SECRET = "삼성전자 70,000 · 내 조건 위로"


def _row(key, event, ts, title, level="alert", held=False, **kw):
    return dict({"key": key, "event": event, "target": "x", "dir": "up", "level": level, "value": None, "unit": "",
                 "asOf": ts[:10], "fresh": "live", "title": title, "why": "왜", "next": "", "url": "#/", "ts": ts,
                 "sent": {"push": 0 if held else 1, "kakao": False, "discord": False, "bundled": False, "held": held}},
                **kw)


def _no_secret(item):
    text = item["title"] + item["body"]
    return "삼성전자" not in text and "내 조건" not in text and "알림 3건 더" not in text and "보류된 시장" not in text


def test_member_briefing_has_no_owner_personal_rows(monkeypatch, tmp_path):
    """아침 AI 재료 「밤사이 알림」엔 마스터 보류 행(내 조건 포함) 제목이 실린다 — 멤버 푸시엔 시장 내용만."""
    now = dt.datetime(2026, 10, 6, 7, 30, tzinfo=KST)
    led, run_slot = _brief_env(monkeypatch, tmp_path, now)
    led.append(_row("U1:005930:up:abc123", "U1", "2026-10-06T01:00:00+09:00", SECRET, held=True, cond="c1"))
    items = run_slot("morning")
    assert items[OWNER]["title"].startswith("아침 브리핑")                    # 폰 알림 = 제목 사실 조각 한 줄(2026-11-06) — 재료는 카톡 · 원장에
    assert _no_secret(items[MEMBER])


def _owner_rows(led, day):
    led.append(_row(f"U1:005930:up:{day}", "U1", f"{day}T10:00:00+09:00", SECRET, cond="c1"))
    led.append(_row(f"BUNDLE:{day}:1010", "BUNDLE", f"{day}T10:10:00+09:00", "알림 3건 더 · 삼성전자"))
    led.append(_row(f"B1:000660:new:{day}", "B1", f"{day}T10:20:00+09:00", "삼성전자 신고가 · 내 조건", cond="c2"))


@pytest.mark.parametrize("ai", ["echo", "fail"])
def test_member_morning_briefing_has_no_owner_personal_rows_ai_fallback(monkeypatch, tmp_path, ai):
    """아침 — AI 가 재료를 되풀이해도 · AI 가 실패해 원장 행에서 문장을 골라도(마스터 보류 행 포함) 멤버엔 공개 시장 행만."""
    now = dt.datetime(2026, 10, 6, 7, 30, tzinfo=KST)
    fail = (lambda d, lslot, title, blocks: "") if ai == "fail" else None
    led, run_slot = _brief_env(monkeypatch, tmp_path, now, ai=fail)
    led.append(_row("A1:kospi:up:held", "A1", "2026-10-06T01:05:00+09:00", "보류된 시장 사건", held=True))   # 마스터 조용한 시간 보류
    _owner_rows(led, "2026-10-06")
    led.append(_row("A1:kospi:up:pub", "A1", "2026-10-06T06:00:00+09:00", "코스피 급등 공개 사건"))
    items = run_slot("morning")
    assert _no_secret(items[MEMBER]), items[MEMBER]


def test_weekly_push_goes_to_owner_and_members(monkeypatch, tmp_path):
    """주간도 폰 알림(2026-12-23 결정) — 멤버는 폰 알림만, 저녁 · 미국 개장은 그대로 폰 알림 없음."""
    now = dt.datetime(2026, 10, 10, 9, 0, tzinfo=KST)
    led, run_slot = _brief_env(monkeypatch, tmp_path, now)
    _owner_rows(led, "2026-10-10")
    led.save()
    items = run_slot("weekly")
    assert items and all(i["title"].startswith("주간") for i in (items.values() if isinstance(items, dict) else items)), items
    assert run_slot("evening") == {}


@pytest.mark.parametrize("slot,hm", [("noon", (12, 0)), ("close", (16, 30))])
def test_member_noon_close_push_has_no_owner_personal_rows(monkeypatch, tmp_path, slot, hm):
    """점심 · 마감도 폰 알림(설정 판 4, 2026-11-20) — 멤버 몫은 시장 내용만(마스터 내 조건 · 묶음 제목 없음)."""
    now = dt.datetime(2026, 10, 6, *hm, tzinfo=KST)
    led, run_slot = _brief_env(monkeypatch, tmp_path, now)
    _owner_rows(led, "2026-10-06")
    led.save()
    items = run_slot(slot)
    assert items[OWNER]["title"].startswith(("점심 브리핑", "마감 브리핑")), items[OWNER]
    assert _no_secret(items[MEMBER]), items[MEMBER]


def test_member_stock_lookup_logs_no_code(monkeypatch, capsys):
    import check_alerts as ca
    from alerts_v2.context import Context
    monkeypatch.setattr(ca, "get_snapshot", lambda *a, **k: None)
    ctx = Context(now=dt.datetime(2026, 10, 7, 10, 0, tzinfo=KST), data={}, bundles={}, registry={}, mer={})
    ctx.redact_codes = True
    assert ctx._snap("123450") is None
    out = capsys.readouterr().out
    assert "123450" not in out and "종목 시세 없음" in out
    ctx.redact_codes = False
    ctx._snap("654320")
    assert "654320" in capsys.readouterr().out                                # 마스터 로그는 지금 그대로


def test_push_item_carries_uid():
    row = {"key": "A1:kospi:up:2026-10-02", "title": "t", "why": "", "url": "#/i/kospi", "ts": "x"}
    assert "uid" not in deliver.push_item(Send(row=row, level="alert", push=True))
    assert deliver.push_item(Send(row=row, level="alert", push=True, uid=OWNER))["uid"] == OWNER


def test_post_fired_header_body_and_failures(monkeypatch):
    import prefs_client
    logs, calls = [], []
    item = {"id": "U1:usdkrw:up:abc", "event": "U1", "title": "제목", "ts": "2026-10-02T10:00:00+09:00"}

    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def open(self, req, timeout=None):
            calls.append(req)
            return Resp()
    monkeypatch.setattr(prefs_client, "_OPENER", Opener())
    monkeypatch.delenv("PUSH_WRITE_KEY", raising=False)
    assert deliver.post_fired(MEMBER, item, log=logs.append) is False and calls == []
    assert len(logs) == 1 and MEMBER not in logs[0]
    secret = "w" * 64
    monkeypatch.setenv("PUSH_WRITE_KEY", secret)
    assert deliver.post_fired(MEMBER, item, log=logs.append) is True
    req = calls[0]
    assert req.full_url.endswith("/fired") and req.get_method() == "POST"
    assert req.get_header("X-push-write-key") == secret
    assert json.loads(req.data.decode("utf-8")) == {"uid": MEMBER, "item": item}

    class Boom:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, "forbidden", {}, None)
    monkeypatch.setattr(prefs_client, "_OPENER", Boom())
    logs.clear()
    assert deliver.post_fired(MEMBER, item, log=logs.append) is False
    assert len(logs) == 1 and MEMBER not in logs[0] and secret not in logs[0]


def test_briefing_members_get_push_with_uid(monkeypatch, tmp_path):
    from alerts_v2 import briefing
    monkeypatch.setattr(briefing, "build", lambda *a, **k: {"title": "10/2(금) 아침", "lines": ["한 줄", "둘째", ""],
                                                             "items": [], "card_png": None, "caption": "한 줄",
                                                             "links": {}})
    monkeypatch.setattr(briefing.dc, "kr_closed", lambda *a, **k: False)
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **k: False)
    ctx = SimpleNamespace(now=dt.datetime(2026, 10, 2, 7, 30, tzinfo=KST), data={})
    q = tmp_path / "q.json"
    led = Ledger(day=ctx.now.date(), root=str(tmp_path / "events"))
    off = {"briefings": {"morning": False}}
    members = [(MEMBER, None), (MEMBER2, {"briefings": {"morning": False}})]   # mem2 는 아침 브리핑을 껐다
    res = briefing.send("morning", ctx, led, off, log=lambda *a: None, queue_path=str(q), uid=OWNER, members=members)
    items = json.loads(q.read_text(encoding="utf-8"))
    assert res == {"push": 0, "kakao": False, "memo": False, "members": 1}
    assert [i.get("uid") for i in items] == [MEMBER] and items[0]["id"] == "brief:morning:2026-10-02"
    assert led.rows == []                                                     # 멤버만 받은 브리핑은 공개 원장에 안 적는다
    q.unlink()
    res = briefing.send("morning", ctx, led, None, log=lambda *a: None, queue_path=str(q), uid=OWNER,
                        members=[(MEMBER, None)])
    items = json.loads(q.read_text(encoding="utf-8"))
    assert sorted(i.get("uid") for i in items) == sorted([OWNER, MEMBER]) and res["push"] == 1 and res["members"] == 1


def test_brief_marker_when_only_members_received(monkeypatch, tmp_path):
    import send_kakao_digest as kakao
    from alerts_v2 import briefing
    monkeypatch.setenv("ALERTS_V2", "1")
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ledger_mod, "EVENTS_DIR", str(tmp_path / "events"))
    now = dt.datetime(2026, 10, 2, 7, 30, tzinfo=KST)
    monkeypatch.setattr(run.Context, "load", lambda now=None: SimpleNamespace(now=now, data={}))
    monkeypatch.setattr(briefing, "roll_calendar", lambda *a, **k: None)
    monkeypatch.setattr(kakao, "apply_live_quotes", lambda d: None)
    monkeypatch.setattr(kakao, "load_mri", lambda d: None)
    monkeypatch.setattr(subscribe, "load_all_prefs", lambda log=print: [
        (OWNER, "owner", _prefs(briefings={"morning": False})), (MEMBER, "member", _prefs())])
    calls = []

    def fake_send(slot, ctx, ledger, settings=None, dry_run=False, log=print, queue_path=None, uid=None, members=None,
                  **kw):
        calls.append((settings, uid, members))
        return {"push": 0, "kakao": False, "memo": False, "members": len(members or [])}
    monkeypatch.setattr(briefing, "send", fake_send)
    assert run._brief("morning", now, dry_run=False) == 0
    settings, uid, members = calls[0]
    assert uid == OWNER and settings["briefings"]["morning"] is False
    assert [m[0] for m in members] == [MEMBER]
    for ch in ("push", "kakao"):                                              # 마스터 꺼짐 + 멤버가 받음 = 두 채널 다 끝
        assert os.path.exists(tmp_path / run.BRIEF_MARKERS[ch]), ch


def _brief_run(monkeypatch, tmp_path, slot, now, owner_settings, send_res, done=""):
    """run._brief 한 번 — briefing.send 를 가짜로 두고 넘긴 skip 과 남은 표식 파일을 돌려준다."""
    import send_kakao_digest as kakao
    from alerts_v2 import briefing
    monkeypatch.setenv("ALERTS_V2", "1")
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.setenv("BRIEF_DONE", done)
    monkeypatch.chdir(tmp_path)
    for f in run.BRIEF_MARKERS.values():
        if os.path.exists(tmp_path / f):
            os.remove(tmp_path / f)
    monkeypatch.setattr(ledger_mod, "EVENTS_DIR", str(tmp_path / "events"))
    monkeypatch.setattr(run.Context, "load", lambda now=None: SimpleNamespace(now=now, data={}))
    monkeypatch.setattr(briefing, "roll_calendar", lambda *a, **k: None)
    monkeypatch.setattr(kakao, "apply_live_quotes", lambda d: None)
    monkeypatch.setattr(kakao, "load_mri", lambda d: None)
    monkeypatch.setattr(subscribe, "load_all_prefs", lambda log=print: [
        (OWNER, "owner", _prefs(**owner_settings)), (MEMBER, "member", _prefs(briefings={"morning": False, "noon": False}))])
    seen = {}

    def fake_send(slot, ctx, ledger, settings=None, dry_run=False, log=print, queue_path=None, uid=None, members=None,
                  skip=frozenset(), on_sent=None):
        seen["skip"] = set(skip)
        return dict(send_res)
    monkeypatch.setattr(briefing, "send", fake_send)
    assert run._brief(slot, now, dry_run=False) == 0
    return seen["skip"], {ch for ch, f in run.BRIEF_MARKERS.items() if os.path.exists(tmp_path / f)}


def test_brief_memo_counts_as_kakao_so_weekly_marks_done(monkeypatch, tmp_path):
    """주간 카톡이 매주 2통 갔다 — 운영 수신이 「나와의 채팅」이라 성공이 늘 memo=True 인데 표식이 memo 를 안 세어
    두 번째 깨움(:01 dispatch)도 다시 보냈다(감사 es-alerts-04). memo 성공 = 카톡 성공, 주간 폰 알림(2026-12-23)도 나갔으면 둘 다 끝."""
    now = dt.datetime(2026, 12, 12, 9, 0, tzinfo=KST)
    skip, marks = _brief_run(monkeypatch, tmp_path, "weekly", now, {}, {"push": 1, "kakao": False, "memo": True, "members": 1})
    assert skip == set() and marks == {"push", "kakao"}


def test_brief_kakao_retried_when_only_push_went(monkeypatch, tmp_path):
    """12/11 점심 — 카톡 준비 실패(timed out) · push 1 로 표식이 저장되어 두 번째 깨움이 건너뛰었다(카톡 유실).
    이제 표식이 채널마다 하나 — push 만 끝나고, 두 번째 깨움은 카톡만 보낸다(멤버 · 마스터 폰 알림은 다시 넣지 않는다)."""
    now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=KST)
    skip, marks = _brief_run(monkeypatch, tmp_path, "noon", now, {}, {"push": 1, "kakao": False, "memo": False, "members": 0})
    assert skip == set() and marks == {"push"}
    skip, marks = _brief_run(monkeypatch, tmp_path, "noon", now, {}, {"push": 0, "kakao": False, "memo": True, "members": 0},
                             done="push")
    assert skip == {"push"} and marks == {"kakao"}                         # push 표식은 이미 캐시에 있다(다시 안 만듦)


def test_brief_marks_before_ledger_save(monkeypatch, tmp_path):
    """원장 저장이 실패해도 「보냄」 표식이 먼저 남는다 — 10분 뒤 재발송 깨움이 같은 카톡을 또 보내지 않게."""
    from alerts_v2 import briefing
    monkeypatch.setattr(briefing, "build", lambda *a, **k: {"title": "아침", "lines": ["가", "", ""], "items": [], "card_png": None,
                                                             "caption": "가", "links": {}})
    monkeypatch.setattr(deliver, "memo_mode", lambda log=print: True)
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **k: True)
    monkeypatch.setattr(Ledger, "save", lambda self: (_ for _ in ()).throw(OSError("저장 실패")))
    ctx = SimpleNamespace(now=dt.datetime(2026, 12, 11, 7, 30, tzinfo=KST), data={})
    got = []
    with pytest.raises(OSError):
        briefing.send("morning", ctx, Ledger(day=ctx.now.date(), root=str(tmp_path / "events")), None, log=lambda *a: None,
                      queue_path=str(tmp_path / "q.json"), uid=OWNER, members=[(MEMBER, None)], on_sent=lambda r: got.append(dict(r)))
    assert briefing.channels_done("morning", None, [(MEMBER, None)], got[0]) == {"push", "kakao"}


def test_brief_send_skips_done_channels(monkeypatch, tmp_path):
    """briefing.send(skip={"push"}) — 카톡만 보내고 마스터 · 멤버 폰 알림 큐는 건드리지 않는다. 원장 BRIEF 행은 하나, 카톡 성공을 더한다."""
    from alerts_v2 import briefing
    monkeypatch.setattr(briefing, "build", lambda *a, **k: {"title": "12/11(목) 점심", "lines": ["한 줄", "둘째", ""],
                                                             "items": [], "card_png": None, "caption": "한 줄",
                                                             "links": {}})
    monkeypatch.setattr(briefing.dc, "kr_closed", lambda *a, **k: False)
    monkeypatch.setattr(deliver, "memo_mode", lambda log=print: True)
    kak, on = [], {"briefPush": {"noon": True}}
    monkeypatch.setattr(briefing, "_kakao", lambda *a, **k: kak.append(a[1]) or len(kak) > 1)   # 첫 번째 카톡은 실패
    ctx = SimpleNamespace(now=dt.datetime(2026, 12, 11, 12, 0, tzinfo=KST), data={})
    q = tmp_path / "q.json"
    led = Ledger(day=ctx.now.date(), root=str(tmp_path / "events"))
    res = briefing.send("noon", ctx, led, on, log=lambda *a: None, queue_path=str(q), uid=OWNER, members=[(MEMBER, on)])
    assert res == {"push": 1, "kakao": False, "memo": False, "members": 1}
    assert briefing.channels_done("noon", on, [(MEMBER, on)], res) == {"push"}
    first = json.loads(q.read_text(encoding="utf-8"))
    led = Ledger(day=ctx.now.date(), root=str(tmp_path / "events"))
    res = briefing.send("noon", ctx, led, on, log=lambda *a: None, queue_path=str(q), uid=OWNER,
                        members=[(MEMBER, on)], skip={"push"})
    assert res == {"push": 0, "kakao": False, "memo": True, "members": 0} and kak == ["noon", "noon"]
    assert json.loads(q.read_text(encoding="utf-8")) == first                # 폰 알림 다시 안 넣음(멤버 포함)
    assert briefing.channels_done("noon", on, [(MEMBER, on)], res) == {"kakao"}
    rows = [r for r in Ledger(day=ctx.now.date(), root=str(tmp_path / "events")).rows if r["event"] == "BRIEF"]
    assert len(rows) == 1 and rows[0]["sent"]["push"] == 1 and rows[0]["sent"]["memo"] is True
    assert briefing.channels_done("evening", {"briefings": {"evening": True}}, [], {"push": 0, "kakao": False, "memo": True}) == {"push", "kakao"}
    assert briefing.channels_done("noon", {"briefings": {"noon": False}}, [], {"push": 0, "kakao": False,
                                                                              "memo": False}) == {"push", "kakao"}


def test_member_rung_counts_only_alert_and_bundle_once():
    """멤버 하루 최대 셈 = 마스터 schedule._ring_count_today 와 같은 규칙(2026-11-06): 경보는 안 세고, 묶음은 한 통."""
    from types import SimpleNamespace
    from alerts_v2 import run
    alarm = SimpleNamespace(kind="event", row={"level": "alarm"}, bundle=[])
    alert = SimpleNamespace(kind="event", row={"level": "alert"}, bundle=[])
    bundle = SimpleNamespace(kind="bundle", row={"level": "alert"}, bundle=[{"level": "alert"}] * 4)
    assert run._rung(alarm) == 0
    assert run._rung(alert) == 1
    assert run._rung(bundle) == 1


def test_briefing_workflow_caches_one_marker_per_channel():
    """briefing.yml 은 run.BRIEF_MARKERS 파일마다 캐시 하나를 두고, 이미 보낸 채널을 BRIEF_DONE 으로 넘긴다."""
    import yaml
    wf = os.path.join(os.path.dirname(__file__), "..", "..", ".github", "workflows", "briefing.yml")
    steps = yaml.safe_load(open(wf, encoding="utf-8"))["jobs"]["brief"]["steps"]
    def keys(kind):
        return {s["with"]["path"]: s["with"]["key"] for s in steps if str(s.get("uses", "")).startswith(f"actions/cache/{kind}@")
                and s["with"]["path"] in run.BRIEF_MARKERS.values()}
    assert keys("restore") == keys("save")
    assert {keys("save").get(f, "").rsplit("-", 1)[-1] for f in run.BRIEF_MARKERS.values()} == set(run.BRIEF_MARKERS)
    # 저장은 발송 바로 뒤, 실패할 수 있는 원장 push 앞 — 뒤에 두면 원장 push 실패가 두 번 발송으로 이어진다
    at = {str(s.get("name")): i for i, s in enumerate(steps)}
    saves = [i for i, s in enumerate(steps) if "표식 저장" in str(s.get("name"))]
    assert len(saves) == 2 and at["Briefing — 작성 · 발송"] < min(saves) and max(saves) < at["Commit events/ (사건 원장)"]
    assert all(str(steps[i]["if"]).startswith("always()") for i in saves)
    brief = next(s for s in steps if "run.py --mode brief" in str(s.get("run")))
    assert brief["env"]["BRIEF_DONE"] == "${{ inputs.kakao_only && 'push' || steps.marker.outputs.done }}"
    for name in ("Send web push", "Commit events/ (사건 원장)"):                # 카톡 시험은 폰 · 기록을 건드리지 않는다
        assert "!inputs.kakao_only" in steps[at[name]]["if"]
    assert "steps.marker.outputs.cache-hit != 'true'" in brief["if"]       # 두 채널 다 끝났을 때만 통째로 건너뜀
