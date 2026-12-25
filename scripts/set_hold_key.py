#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""마스터가 앱키를 바꾼 다음 한 번 — 새 앱키로 보유 열쇠를 만들어 GitHub 비밀값 MASTER_HOLD_KEY 에 넣는다.

하지 않으면 매일 도는 「Master Daily Snapshot」 이 보유를 풀지 못해 멈춘다(cloudflare-worker/README.md 「동기화 키」).
직접 연 PowerShell(맥은 터미널) 창에서만 묻는다 — 앱키가 Claude 대화 기록에 남지 않게. 앱키도 만든 값도 화면에 찍지 않는다.
쓰는 법: python scripts/set_hold_key.py    (gh 로그인 필요)
"""
import getpass
import hashlib
import re
import subprocess
import sys

try:                                    # 한글 윈도에서 Claude Code 가 받아 읽을 때(cp949) 안내가 오류로 끝나지 않게
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

REPO = "0101-commits/economic-site"
ENTRY_RE = re.compile(r"ECOM[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{12}")


def normalize(raw):
    """app/src/lib/personal/entryKey.ts normalizeEntryKey 와 같은 규칙."""
    raw = re.sub(r"[\x00-\x08\x0e-\x1f\x7f\ufeff]", "", raw)   # 옛 PowerShell 창의 Ctrl+V 는 붙여넣기가 아니라 안 보이는 글자로 들어온다
    s = re.sub(r"[\s-]+", "", raw).upper()
    return f"ECOM-{s[4:8]}-{s[8:12]}-{s[12:]}" if ENTRY_RE.fullmatch(s) else raw.strip()


def hold_key(raw):
    """app/src/lib/personal/e2e.ts holdKeyOf 와 같은 값."""
    return hashlib.pbkdf2_hmac("sha256", normalize(raw).encode("utf-8"), b"ecom-holdings-v1", 600_000).hex()


def main(ask=getpass.getpass, tty=None, run=subprocess.run):
    if not (sys.stdin.isatty() and sys.stdout.isatty() if tty is None else tty):   # 출력도 본다 — 윈도에서는 입력이 NUL 이어도 isatty 가 참이다
        print("PowerShell(맥은 터미널) 창을 직접 열어 실행한다 — 앱키를 묻는 칸이 필요하다")
        return 1
    for _ in range(3):   # 바로 끝나면 다시 붙여 넣은 앱키가 PowerShell 명령 기록에 남는다
        key = normalize(ask("새 앱키(화면에 보이지 않음, 붙여넣기는 마우스 오른쪽 버튼): "))
        if len(key) >= 16:
            break
        print("앱키가 아니다(16자보다 짧다)")
    else:
        print("아무것도 바꾸지 않았다")
        return 1
    try:
        done = run(["gh", "secret", "set", "MASTER_HOLD_KEY", "-R", REPO], input=hold_key(key).encode()).returncode == 0
    except FileNotFoundError:
        done = False
    if not done:
        print("넣지 못했다 — gh 가 깔려 있고 로그인돼 있는지 본다(gh auth status)")
        return 1
    print("넣었다 — Actions 의 「Master Daily Snapshot」 을 한 번 돌려 초록인지 본다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
