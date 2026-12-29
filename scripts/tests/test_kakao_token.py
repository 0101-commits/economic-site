"""카카오 발송 토큰은 서버(/kakao/token)에서 받는다 — 못 받으면 카카오에 직접 묻는 앞 방식으로 간다."""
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
SECRETS = (KEY, REST, REFRESH, "ACCESS-S", "ACCESS-D")


@pytest.fixture
def box(monkeypatch):
    """server(answer) → (받은 토큰, 서버에 간 요청들, 카카오에 바로 간 요청들)."""
    monkeypatch.setenv("PUSH_WRITE_KEY", KEY)
    asked, direct = [], []

    def kakao(url, form, headers=None, what=""):
        direct.append((url, form))
        return 200, {"access_token": "ACCESS-D"}
    monkeypatch.setattr(K, "_http_post_retry", kakao)

    def server(answer):
        def open_(req, timeout=None):
            asked.append((req.get_method(), req.full_url, {k.lower(): v for k, v in req.header_items()}, json.loads(req.data), timeout))
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8"))
        monkeypatch.setattr(prefs_client, "_OPENER", type("O", (), {"open": staticmethod(open_)}))
        return K.refresh_access_token(REST, REFRESH), asked, direct
    return server


def http_error(code, body=b""):
    return urllib.error.HTTPError(K.KAKAO_TOKEN_URL, code, "x", {}, io.BytesIO(body))


def test_token_comes_from_the_server(box, capsys):
    token, asked, direct = box({"ok": True, "access_token": "ACCESS-S", "expires_in": 21599, "saved": True})
    assert token == "ACCESS-S" and direct == []
    (method, url, headers, body, timeout), = asked
    assert (method, url) == ("POST", "https://ecom-dashboard-proxy.e-hcg.workers.dev/kakao/token")
    assert headers["x-push-write-key"] == KEY and body == {"rest": REST, "refresh": REFRESH}
    assert 20 < timeout <= 30                                  # 서버가 카카오를 두 번(10초씩) 기다리는 것보다 길고, 발송 단계의 한도보다 짧게
    out = capsys.readouterr().out
    assert "서버에서 받음" in out and not any(s in out for s in SECRETS)


def test_unsaved_token_still_sends_but_is_told(box, capsys):
    token, _, direct = box({"ok": True, "access_token": "ACCESS-S", "saved": False})
    assert token == "ACCESS-S" and direct == [] and "::warning" in capsys.readouterr().out


def test_without_the_key_the_old_way_is_used(box, monkeypatch):
    monkeypatch.setenv("PUSH_WRITE_KEY", " ")
    token, asked, direct = box(RuntimeError("부르면 안 된다"))
    assert token == "ACCESS-D" and asked == []
    assert direct == [("https://kauth.kakao.com/oauth/token", {"grant_type": "refresh_token", "client_id": REST, "refresh_token": REFRESH})]


@pytest.mark.parametrize("answer,said", [
    (http_error(403, b'{"error":"forbidden"}'), "HTTP 403 forbidden"),
    (http_error(502, b'{"error":"kakao_refused","status":400,"error_code":"KOE322"}'), "HTTP 502 kakao_refused KOE322"),
    (http_error(302), "HTTP 302"),
    (http_error(500, b"<html>"), "HTTP 500"),
    (urllib.error.URLError("fake-write-key"), "URLError"),
    (TimeoutError(), "TimeoutError"),
    (b"<html>", "JSONDecodeError"),
    ([], ""), ({"ok": True}, ""), ({"access_token": ""}, ""), ({"access_token": 1}, ""),
])
def test_any_failure_falls_back_and_says_why(box, capsys, answer, said):
    token, asked, direct = box(answer)
    assert token == "ACCESS-D" and len(asked) == len(direct) == 1
    out = capsys.readouterr().out
    assert "서버에서 받지 못함" in out and said in out and not any(s in out for s in SECRETS)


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
    """카톡을 보내는 단계에는 서버에 물을 열쇠가 있다 — 빠지면 말없이 앞 방식으로 간다."""
    scripts, seen = _sources(), []
    assert {"run.py", "send_kakao_digest.py", "check_halts.py", "check_alerts.py", "check_swings.py", "check_releases.py"} <= scripts
    folder = os.path.join(ROOT, ".github", "workflows")
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            jobs = pytest.importorskip("yaml").safe_load(f)["jobs"]
        for job in jobs.values():
            for s in job.get("steps", []):
                env = s.get("env") or {}
                if "KAKAO_REFRESH_TOKEN" in env and any(re.search(rf"\b{re.escape(x)}\b", s.get("run", "")) for x in scripts):
                    seen.append((name, s["name"]))
                    assert env.get("PUSH_WRITE_KEY") == "${{ secrets.PUSH_WRITE_KEY }}", f"{name}: {s['name']}"
    assert len(seen) == 7, seen
