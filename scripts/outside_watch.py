#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""바깥 감시 — GitHub 밖의 서버(토스 수집기)에서 15분마다 사이트 · 깨움 · 알림 판정을 본다.

키 없는 공개 주소만 읽는다. DISCORD_WEBHOOK_SYSTEM(알리기)도 GH_WAKE_TOKEN(깨우기)도 없으면 아무것도 하지 않는다.
GH_WAKE_TOKEN = 이 저장소의 Actions 쓰기 권한만 있는 토큰 — 장중에 자료나 판정이 멈췄으면 그 작업을 직접 시작한다. 한 번의 이상에 경고 한 번,
풀리면 회복 한 번 — 알린 상태는 저장소 밖 파일(ECOM_WATCH_STATE, 기본 ~/.ecom_watch.json)에 둔다.
표준 라이브러리만 쓴다(설치 없는 서버).
"""
import datetime as dt
import json
import os
import urllib.request

import app_url
import judge_trace
import notify_discord

KST = judge_trace.KST
REPO_API = "https://api.github.com/repos/0101-commits/economic-site"
WORKER = "https://ecom-dashboard-proxy.e-hcg.workers.dev/"
SITE_AGE_MIN = 45        # 장중 화면 자료가 이보다 오래면
JUDGE_MIN = 20           # GitHub 안의 감시(5분 잣대)까지 멈췄을 때를 보는 뒷받침이라 넉넉히
DISPATCH_FAIL_MIN = 30


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ecom-outside-watch"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def check_site(now, get=_get):
    """(이상인가, 글) — 지금 판단할 수 없으면 (None, "")."""
    start = judge_trace.session_open(now)
    if start is None:
        return None, ""
    try:
        at = dt.datetime.fromisoformat(get(app_url.APP_URL + "data_meta.json")["lastUpdated"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        return True, f"사이트 자료 시각을 읽지 못한다({type(e).__name__})"
    age = (now - max(at, start)).total_seconds() / 60
    return age > SITE_AGE_MIN, f"장중인데 사이트 자료가 {at.astimezone(KST):%H:%M} 에 멈춰 있다"


def check_wake(now, get=_get):
    try:
        h = get(WORKER)
    except (OSError, ValueError) as e:
        return True, f"깨움 담당(Worker)이 답하지 않는다({type(e).__name__})"
    if h.get("ghTokenValid") is False:
        return True, "깨움 담당의 GitHub 토큰이 거부된다"
    fail = h.get("lastDispatchFail") or {}
    if fail.get("t") and now.timestamp() - fail["t"] / 1000 < DISPATCH_FAIL_MIN * 60:
        return True, f"깨움 요청이 실패했다({fail.get('event')})"
    return False, ""


def check_judge(now, get=_get):
    if judge_trace.session_open(now) is None:
        return None, ""
    try:
        traces = judge_trace.times(get(REPO_API + judge_trace.LIST_PATH))
    except (OSError, ValueError):
        return None, ""
    if traces is None:
        return None, ""
    bad, base = judge_trace.state(traces, now, JUDGE_MIN)
    return bad, f"알림 판정이 {base.astimezone(KST):%H:%M} 뒤로 끝나지 않았다" if bad else ""


WAKE = {"site": ("fetch-data.yml", {"light": "true"}), "judge": ("stock-alerts.yml", {})}


def wake(key, token, opener=urllib.request.urlopen):
    """멈춘 작업을 시작한다 → 시작 요청이 받아들여졌는가. 겹쳐도 워크플로의 동시 실행 규칙이 하나만 돌린다."""
    name, inputs = WAKE[key]
    req = urllib.request.Request(
        f"{REPO_API}/actions/workflows/{name}/dispatches", method="POST",
        data=json.dumps({"ref": "main", "inputs": inputs}).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "ecom-outside-watch"})
    try:
        with opener(req, timeout=15):
            print(f"[outside-watch] {name} 시작 요청")
            return True
    except (OSError, ValueError) as e:
        print(f"[outside-watch] {name} 시작 요청 실패: {type(e).__name__} {getattr(e, 'code', '')}")
        return False


CHECKS = {"site": (check_site, "사이트 자료"), "wake": (check_wake, "깨움"), "judge": (check_judge, "알림 판정")}


def run(now, state, send, waker=None):
    """점검마다 이상이 시작될 때 · 풀릴 때 한 번 보낸다. 보내기에 성공했을 때만 상태를 바꾼다 → 새 상태."""
    for key, (check, label) in CHECKS.items():
        try:
            bad, text = check(now)
        except Exception as e:                       # noqa: BLE001 — 점검 하나가 탈 나도 나머지와 상태 저장은 잇는다
            print(f"[outside-watch] {key} 점검 실패: {type(e).__name__}")
            continue
        if bad and waker and key in WAKE:
            waker(key)                               # 풀릴 때까지 15분마다 다시 깨운다
        if bad and key not in state:
            if send(f"바깥 감시: {text}"):
                state[key] = now.isoformat(timespec="seconds")
        elif bad is False and key in state:
            if send(f"바깥 감시: ✅ {label} 회복"):
                del state[key]
    return state


def main():
    token = os.environ.get("GH_WAKE_TOKEN", "").strip()
    if not token and not os.environ.get("DISCORD_WEBHOOK_SYSTEM", "").strip():
        return
    path = os.environ.get("ECOM_WATCH_STATE") or os.path.join(os.path.expanduser("~"), ".ecom_watch.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    state = run(dt.datetime.now(KST), state, notify_discord.system, (lambda key: wake(key, token)) if token else None)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f)


if __name__ == "__main__":
    main()
