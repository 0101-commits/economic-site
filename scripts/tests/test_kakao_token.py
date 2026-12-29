"""카카오 발송 토큰은 서버(/kakao/token)에서만 받는다 — 갱신 토큰을 GitHub 비밀값에 되쓰던 토큰(GH_SECRETS_PAT)은 없앴다."""
import io
import json
import os
import re
import sys
import urllib.error

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import prefs_client  # noqa: E402
import send_kakao_digest as K  # noqa: E402

KEY, REST, REFRESH = "fake-write-key", "fake-rest", "fake-refresh"
SECRETS = (KEY, REST, REFRESH, "ACCESS-S")
GOOD = {"ok": True, "access_token": "ACCESS-S", "expires_in": 21599, "saved": True}


class Answer(io.BytesIO):
    status = 200


@pytest.fixture
def box(monkeypatch):
    """serve(답, …) → 부른 결과. 답이 모자라면 마지막 것을 되풀이한다. box.asked = 서버에 간 요청, box.issues = 올린 이슈."""
    monkeypatch.setenv("PUSH_WRITE_KEY", KEY)
    monkeypatch.setattr(K.time, "sleep", lambda _s: None)

    def serve(*answers):
        left = list(answers)

        def open_(req, timeout=None):
            serve.asked.append((req.get_method(), req.full_url, {k.lower(): v for k, v in req.header_items()}, json.loads(req.data), timeout))
            a = left.pop(0) if len(left) > 1 else left[0]
            a = a() if callable(a) else a                       # 오류의 본문은 한 번만 읽히므로 부를 때마다 새로 만든다
            if isinstance(a, Exception):
                raise a
            return Answer(a if isinstance(a, bytes) else json.dumps(a).encode("utf-8"))
        monkeypatch.setattr(prefs_client, "_OPENER", type("O", (), {"open": staticmethod(open_)}))
        return K.refresh_access_token(REST, REFRESH)
    serve.asked, serve.issues = [], []
    monkeypatch.setattr(K, "_gh_issue_notify", lambda title, body: serve.issues.append(title + body))
    return serve


def http_error(code, body=b""):
    return urllib.error.HTTPError(K.KAKAO_TOKEN_URL, code, "x", {}, io.BytesIO(body))


def refused(code):
    return lambda: http_error(502, json.dumps({"error": "kakao_refused", "status": 400, "error_code": code}).encode())


def test_token_comes_from_the_server(box, capsys):
    assert box(GOOD) == "ACCESS-S"
    (method, url, headers, body, timeout), = box.asked
    assert (method, url) == ("POST", "https://ecom-dashboard-proxy.e-hcg.workers.dev/kakao/token")
    assert headers["x-push-write-key"] == KEY and body == {"rest": REST, "refresh": REFRESH}
    assert 20 < timeout <= 30                                  # 서버가 카카오를 두 번(10초씩) 기다리는 것보다 길고, 세 번 해도 발송 단계의 한도(170초)보다 짧게
    assert box.issues == [] and not any(s in capsys.readouterr().out for s in SECRETS)


def test_unsaved_token_still_sends_but_is_told(box, capsys):
    assert box({**GOOD, "saved": False}) == "ACCESS-S" and "::warning" in capsys.readouterr().out
    assert box.issues == []


def test_a_lost_new_token_calls_a_person(box):
    """카카오가 새 갱신 토큰을 줬는데 서버가 저장하지 못했다 — 이번 것은 나가지만 다음부터 멈출 수 있다."""
    assert box({**GOOD, "saved": False, "lost": True}) == "ACCESS-S"
    assert len(box.issues) == 1 and "KAKAO_SETUP" in box.issues[0] and "ACCESS-S" not in box.issues[0]


@pytest.mark.parametrize("hiccup", [http_error(503), urllib.error.URLError("x"), TimeoutError(), b"<html>"])
def test_a_short_hiccup_is_retried(box, hiccup):
    assert box(hiccup, GOOD) == "ACCESS-S" and len(box.asked) == 2


@pytest.mark.parametrize("answer,said,times", [
    (http_error(403, b'{"error":"forbidden"}'), "HTTP 403 forbidden", 1),
    (http_error(302), "HTTP 302", 1),
    (http_error(500, b"<html>"), "HTTP 500", 3),
    ([], "HTTP 200", 1), ({"ok": True}, "HTTP 200", 1), ({"access_token": ""}, "HTTP 200", 1), ({"access_token": 1}, "HTTP 200", 1),
])
def test_failure_stops_with_the_reason(box, capsys, answer, said, times):
    with pytest.raises(SystemExit) as e:
        box(answer)
    assert said in str(e.value) and len(box.asked) == times and box.issues == []
    assert not any(s in capsys.readouterr().out + str(e.value) for s in SECRETS)


def test_connection_errors_never_carry_their_text(box, capsys):
    """잘못된 머리글 값 같은 예외는 그 값을 글에 담는다 — 종류만 적는다."""
    with pytest.raises(Exception) as e:                        # noqa: PT011 — 부르는 쪽은 (SystemExit, Exception) 을 함께 받는다
        box(ValueError("Invalid header value b'fake-write-key'"))
    assert "ValueError" in str(e.value) and KEY not in capsys.readouterr().out + str(e.value)


@pytest.mark.parametrize("code,told", [("KOE320", True), ("KOE322", True), ("KOE010", False), ("", False)])
def test_dead_token_is_raised_as_an_issue(box, code, told):
    with pytest.raises(SystemExit) as e:
        box(refused(code))
    assert code in str(e.value) and bool(box.issues) == told
    if told:
        assert "KAKAO_SETUP" in box.issues[0] and "KAKAO_REFRESH_TOKEN" in box.issues[0]


def test_without_the_key_nothing_is_asked(box, monkeypatch):
    monkeypatch.setenv("PUSH_WRITE_KEY", " ")
    with pytest.raises(SystemExit) as e:
        box(GOOD)
    assert "PUSH_WRITE_KEY" in str(e.value) and box.asked == []


def test_no_job_can_rewrite_repository_secrets():
    folder = os.path.join(ROOT, ".github", "workflows")
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            assert "GH_SECRETS_PAT" not in f.read(), name


def _sources():
    """발송 토큰을 받는 스크립트 — 함수 이름으로 찾는다(새로 생기면 저절로 들어온다). deliver.py 는 run.py 가 부른다."""
    out = set()
    for base, _, files in os.walk(os.path.join(ROOT, "scripts")):
        for f in files:
            if f.endswith(".py") and "tests" not in base:
                with open(os.path.join(base, f), encoding="utf-8") as fh:
                    if "refresh_access_token(" in fh.read():
                        out.add("run.py" if f == "deliver.py" else f)
    return out


def test_every_step_that_sends_kakao_can_ask_the_server():
    """카톡을 보내는 단계에는 서버에 물을 열쇠가 있다 — 빠지면 카톡이 안 나간다."""
    scripts, seen = _sources(), []
    assert {"run.py", "send_kakao_digest.py", "check_halts.py", "check_alerts.py", "check_swings.py", "check_releases.py"} <= scripts
    folder = os.path.join(ROOT, ".github", "workflows")
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            jobs = pytest.importorskip("yaml").safe_load(f)["jobs"]
        for job in jobs.values():
            for s in job.get("steps", []):
                env = s.get("env") or {}
                if "KAKAO_REFRESH_TOKEN" not in env:
                    continue
                assert any(re.search(rf"\b{re.escape(x)}\b", s.get("run", "")) for x in scripts), f"{name}: {s['name']} — 값은 보내는 단계에만 준다"
                seen.append((name, s["name"]))
                assert env.get("PUSH_WRITE_KEY") == "${{ secrets.PUSH_WRITE_KEY }}", f"{name}: {s['name']}"
    assert len(seen) == 7, seen
