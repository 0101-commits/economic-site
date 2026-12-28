"""판정 흔적 — 매분 알림 평가가 판정을 끝낼 때마다 남기는 표시(Actions 산출물 judge-trace)를 읽어 끊김을 가린다.

산출물 목록은 공개 저장소라면 키 없이 읽힌다. 감시 두 곳(watchdog.py · outside_watch.py)이 이 판정을 같이 쓴다.
"""
import datetime as dt

import market_dates

KST = dt.timezone(dt.timedelta(hours=9))
NAME = "judge-trace"
LIMIT_MIN = 5
LIST_PATH = f"/actions/artifacts?name={NAME}&per_page=100"


def times(listing):
    """산출물 목록 응답 → 판정 끝 시각(오름차순). 한 건도 없으면 None = 알 수 없음(끊김으로 보지 않는다).
    이 저장소의 런이 올린 것만 센다."""
    out = []
    for a in (listing or {}).get("artifacts") or []:
        run = a.get("workflow_run") or {}
        if not run.get("repository_id") or run.get("head_repository_id") != run["repository_id"]:
            continue
        try:
            out.append(dt.datetime.fromisoformat(str(a["created_at"]).replace("Z", "+00:00")))
        except (KeyError, ValueError):
            continue
    return sorted(out) or None


def session_open(t):
    """t 가 국내 정규장(거래일 09:00~15:30) 안이면 그날 09:00, 아니면 None."""
    k = t.astimezone(KST)
    if not market_dates.is_open_day("KR", k.date()) or not 9 * 60 <= k.hour * 60 + k.minute < 15 * 60 + 30:
        return None
    return k.replace(hour=9, minute=0, second=0, microsecond=0)


def state(traces, t, limit=LIMIT_MIN):
    """(끊김인가, 기준 시각) — 기준 = 개장과 t 까지의 마지막 흔적 중 늦은 쪽."""
    start = session_open(t)
    if start is None or not traces:
        return False, None
    base = max([start] + [x for x in traces if x <= t])
    return (t - base).total_seconds() > limit * 60, base


def _hm(t):
    return t.astimezone(KST).strftime("%H:%M")


def decide(traces, now, prev):
    """직전 감시 시각(prev, 없으면 None)과 견줘 ("warn" | "recover" | None, 글). 한 번의 끊김에 경고 한 번 · 회복 한 번."""
    bad, base = state(traces, now)
    was, was_base = state(traces, prev) if prev else (False, None)
    if bad:
        if was and was_base == base:
            return None, ""
        return "warn", f"{_hm(base)} 뒤로 알림 판정이 끝난 흔적이 없다({int((now - base).total_seconds() // 60)}분째)"
    if was and traces and traces[-1] > was_base and prev.astimezone(KST).date() == now.astimezone(KST).date():
        back = next(x for x in traces if x > was_base)
        return "recover", f"{_hm(back)} 에 알림 판정이 다시 끝났다(멈춘 시각 {_hm(was_base)})"
    return None, ""
