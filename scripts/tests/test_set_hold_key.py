# -*- coding: utf-8 -*-
"""scripts/set_hold_key.py — 새 앱키로 보유 열쇠를 만들어 GitHub 비밀값 MASTER_HOLD_KEY 에 넣는 도구."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import set_hold_key as H  # noqa: E402

KEY = "ECOM-7KQ3" "-PX9M-2HTA"   # 시험용 가짜 앱키(app/src/lib/personal/e2e.test.ts 와 같은 값)
# node -e 로 e2e.ts holdKeyOf 를 돌려 얻은 값 — 앱과 계산이 달라지면 여기서 걸린다
SAME_AS_APP = "".join(("d8cc7769", "6946c538", "820c7f59", "a604f098", "02272dc4", "e6455467", "82a24ae5", "03a0d100"))


@pytest.mark.parametrize("typed", [KEY, KEY.lower(), " " + KEY.lower().replace("-", " ") + " \n"])
def test_same_value_as_the_app(typed):
    assert H.hold_key(typed) == SAME_AS_APP


def test_own_key_is_only_trimmed():
    assert H.normalize("  my-sync-key-123\n") == "my-sync-key-123"
    assert H.normalize("ECOM-0000-1111-OOOO") == "ECOM-0000-1111-OOOO"      # 헷갈리는 글자가 든 것은 발급 앱키가 아니다


def test_invisible_characters_are_dropped():
    """옛 PowerShell 창의 Ctrl+V(0x16), 붙여 넣은 글 앞뒤의 BOM — 그대로 두면 틀린 값을 넣고도 성공으로 나온다."""
    assert H.normalize("\x16" + KEY) == KEY and H.normalize("\ufeff" + KEY + "\ufeff") == KEY


def test_sends_value_by_stdin_and_prints_neither(capsys):
    seen = {}

    def fake(cmd, **kw):
        seen.update(cmd=cmd, **kw)
        return subprocess.CompletedProcess(cmd, 0)
    assert H.main(ask=lambda _p: KEY, tty=True, run=fake) == 0
    out = capsys.readouterr()
    assert seen["cmd"] == ["gh", "secret", "set", "MASTER_HOLD_KEY", "-R", "0101-commits/economic-site"]
    assert seen["input"] == SAME_AS_APP.encode()                             # 명령줄이 아니라 표준 입력으로, BOM · 줄바꿈 없이
    assert KEY not in out.out + out.err and SAME_AS_APP not in out.out + out.err


@pytest.mark.parametrize("typed", ["", "   ", "short-key"])
def test_refuses_empty_or_short(typed, capsys):
    assert H.main(ask=lambda _p: typed, tty=True, run=lambda *a, **k: pytest.fail("보내면 안 된다")) == 1
    assert "short-key" not in capsys.readouterr().out


def test_asks_again_after_a_short_key():
    typed, sent = iter(["\x16", KEY]), []
    assert H.main(ask=lambda _p: next(typed), tty=True, run=lambda cmd, **k: sent.append(k["input"]) or subprocess.CompletedProcess(cmd, 0)) == 0
    assert sent == [SAME_AS_APP.encode()]


@pytest.mark.parametrize("enc", ["cp949", "utf-8"])
def test_message_is_readable_when_captured(enc):
    """Claude Code 처럼 입력 칸 없이 돌리고 출력을 받아 읽을 때 — 오류가 아니라 창을 열라는 안내가 나온다."""
    r = subprocess.run([sys.executable, H.__file__], stdin=subprocess.DEVNULL, capture_output=True, env={**os.environ, "PYTHONIOENCODING": enc})
    assert r.returncode == 1 and "PowerShell" in r.stdout.decode("utf-8") and not r.stderr


def test_refuses_without_a_window(capsys):
    """Claude Code 나 자동 작업이 돌리면 묻지 않고 멈춘다 — 앱키가 대화 기록에 남지 않게."""
    assert H.main(ask=lambda _p: pytest.fail("물으면 안 된다"), tty=False, run=lambda *a, **k: pytest.fail("보내면 안 된다")) == 1
    assert "PowerShell" in capsys.readouterr().out


def test_gh_failure_is_reported(capsys):
    assert H.main(ask=lambda _p: KEY, tty=True, run=lambda cmd, **k: subprocess.CompletedProcess(cmd, 1)) == 1
    assert "넣지 못했" in capsys.readouterr().out

    def missing(*_a, **_k):
        raise FileNotFoundError("gh")
    assert H.main(ask=lambda _p: KEY, tty=True, run=missing) == 1
