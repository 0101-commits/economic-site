# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import health_report as H  # noqa: E402

ITEMS = [{"path": "a", "state": "ok"}, {"path": "b", "state": "ok"},
         {"path": "c", "state": "stale"}, {"path": "d", "state": "missing"},
         {"path": "e", "state": "preserved"}]
DATA = {"dataHealth": {"items": ITEMS}, "diagnostics": {
    "investorCrossChecked": 10, "investorCrossMismatch": 6,
    "fxTossCross": {"diffPct": -0.16},
    "sourceStatus": {"x.com": {"calls": 10, "fails": 5, "consecutiveFailRuns": 2},
                     "y.com": {"calls": 10, "fails": 0}}}}


def test_counts_and_text():
    cur = H.collect(DATA)
    assert cur["counts"] == {"정상": 2, "지연": 1, "보존": 1, "미확보": 1, "원천보다 늦음": 0, "두 기간 섞임": 0, "되돌아감": 0, "검증 필요": 0}
    assert cur["crossRate"] == 40.0
    t = H.build_text(cur, None, "2026-09")
    assert "정상 2" in t and "x.com : 5/10회 (50.0%)" in t and "y.com" not in t
    assert "40.0%" in t and "첫 보고" in t


def test_missing_source_status():
    cur = H.collect({"dataHealth": {"items": ITEMS}, "diagnostics": {}})
    assert "원천 집계 미수집" in H.build_text(cur, None, "2026-09")
    assert cur["crossRate"] is None


def test_diff():
    cur = H.collect(DATA)
    prev = {"month": "2026-08",
            "counts": {"정상": 4, "지연": 0, "보존": 0, "미확보": 1, "원천보다 늦음": 0, "두 기간 섞임": 0, "되돌아감": 0, "검증 필요": 0},
            "bad": [{"path": "d", "state": "missing"}, {"path": "z", "state": "stale"}]}
    dif = H.diff(cur, prev)
    assert dif["counts"]["정상"] == -2 and dif["new"] == ["c", "e"] and dif["recovered"] == ["z"]
    assert "정상 -2" in H.build_text(cur, dif, "2026-09")


def test_weekly_sections_gap_episodes_lane():
    d = {"dataHealth": {"items": ITEMS + [{"path": "g", "state": "ok", "gap": {"act": "2026-11", "read": "2026-10", "end": "2026-10"}}]},
         "diagnostics": {"macroLane": {"fetched": ["intl"], "carried": 40, "releaseWake": True},
                         "sourceStatus": {"h.com": {"calls": 3, "fails": 3, "consecutiveFailRuns": 12, "earlyAlertedAt": "t", "lastError": "HTTP 503"},
                                          "ok.com": {"calls": 3, "fails": 0, "consecutiveFailRuns": 0}}}}
    cur = H.collect(d)
    assert [g["path"] for g in cur["gaps"]] == ["g"] and [e["host"] for e in cur["episodes"]] == ["h.com"]
    t = H.build_text(cur, None, "2026-12-07")
    assert "발표 틈 1건" in t and "일정 2026-11 · 지표 2026-10" in t
    assert "h.com : 12번 이어 실패 · HTTP 503" in t and "받은 묶음 intl" in t and "발표 깨움 런" in t and "지난주" in t
    assert "기록 없음" in H.build_text(H.collect({"dataHealth": {"items": ITEMS}}), None, "2026-12-07")


# ── 맨 위 「먼저 볼 것」(2026-12-29) — 열 번 넘게 이어진 실패 · 7일 넘은 병합 요청 ───────
def _pr(repo, num, created, user="0101-commits"):
    return {"repository_url": f"https://api.github.com/repos/0101-commits/{repo}", "number": num, "created_at": created, "user": {"login": user}}


def test_first_things_come_first():
    d = {"dataHealth": {"items": ITEMS}, "diagnostics": {"sourceStatus": {
        "api.nasdaq.com": {"calls": 4, "fails": 4, "consecutiveFailRuns": 41, "lastOkAt": "2026-12-17T21:20:00+09:00", "lastError": "TimeoutError"},
        "a.com": {"calls": 4, "fails": 4, "consecutiveFailRuns": 12, "failSince": "2026-12-28T09:00:00+09:00", "lastOkAt": "2026-12-20T09:00:00+09:00"},
        "b.com": {"calls": 4, "fails": 4, "consecutiveFailRuns": 9}}}}
    t = H.build_text(H.collect(d), None, "2026-12-29", H.old_pulls([
        _pr("ecom-ios", 1, "2026-12-03T09:27:35Z"), _pr("ecom-ios", 2, "2026-12-11T12:56:00Z"), _pr("jjal", 3, "2026-12-24T09:45:15Z")], "2026-12-29"))
    top = t.split("\n\n")[0].splitlines()
    assert top[0] == "■ 먼저 볼 것"
    assert top[1] == "- 나스닥 경제 일정(컨센서스) : 41번 이어 실패, 마지막 성공 12-17 · TimeoutError"
    assert top[2] == "- a.com : 12번 이어 실패, 12-28부터"
    assert top[3] == "- 7일 넘은 병합 요청 2건 : ecom-ios 1(26일째), ecom-ios 2(18일째)"
    assert len(top) == 4 and t.count("41번") == 1                         # 아래에서 되풀이하지 않는다


def test_first_things_empty_and_unknown():
    cur = H.collect({"dataHealth": {"items": ITEMS}, "diagnostics": {"sourceStatus": {}}})
    assert H.build_text(cur, None, "2026-12-29", []).startswith("■ 먼저 볼 것\n- 없음\n")
    assert H.build_text(cur, None, "2026-12-29", None).startswith("■ 먼저 볼 것\n- 병합 요청은 이번에 확인하지 못함\n")


def test_old_pulls_ignores_other_people():
    """공개 저장소라 누구나 병합 요청을 열 수 있다 — 남이 연 것은 보고에 싣지 않는다."""
    assert H.old_pulls([_pr("ecom", 9, "2026-11-01T00:00:00Z", user="someone")], "2026-12-29") == []


def test_fetch_pulls_failure_is_unknown(monkeypatch):
    def down(*_a, **_k):
        raise OSError("timed out")
    monkeypatch.setattr(H.urllib.request, "urlopen", down)
    assert H.fetch_pulls() is None and H.old_pulls(None, "2026-12-29") is None


def test_same_day_report_is_sent_once(monkeypatch, tmp_path):
    """서버 깨움과 늦게 온 GitHub 예약이 같은 날 둘 다 돌아도 보고는 한 통 — 손으로 켠 것과 못 보낸 날의 다음 시도는 보낸다."""
    import json
    import notify_discord as N
    sent, state = [], tmp_path / "s.json"
    monkeypatch.setattr(H, "STATE", str(state))
    monkeypatch.setattr(H, "fetch_pulls", lambda: [])
    monkeypatch.setattr(H, "build_card", lambda *_a: None)
    ok = [False]
    monkeypatch.setattr(N, "send", lambda *_a, **_k: sent.append(1) or ok[0])
    def run(event):
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
        assert H.main([]) == 0
        return len(sent)
    assert run("repository_dispatch") == 1 and json.loads(state.read_text(encoding="utf-8"))["sent"] is False
    ok[0] = True
    assert run("schedule") == 2                                             # 앞 런이 못 보냈다 → 다시
    assert run("schedule") == 2 and run("repository_dispatch") == 2         # 이미 보냈다 → 건너뜀
    assert run("workflow_dispatch") == 3
