"""원천 정리 — 인증서 검사 끄기 없음, 시세 조회는 남의 공개 중계를 거치지 않음."""
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import check_alerts
import fetch_data
import send_kakao_digest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAYS = re.compile(r"allorigins|codetabs|corsproxy")


def test_no_request_turns_off_certificate_checks():
    for root, _dirs, files in os.walk(SCRIPTS):
        if os.path.basename(root) == "tests":
            continue
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    assert not re.search(r"verify\s*=\s*False|_create_unverified_context|CERT_NONE", f.read()), name


def test_quote_lookups_skip_third_party_relays():
    with open(os.path.join(SCRIPTS, "check_alerts.py"), encoding="utf-8") as f:
        assert not RELAYS.search(f.read())
    with open(os.path.join(SCRIPTS, "send_kakao_digest.py"), encoding="utf-8") as f:
        assert not re.search(r'f"https://(api\.allorigins|api\.codetabs|corsproxy)', f.read())
    assert 'f"https://api.allorigins' not in inspect.getsource(fetch_data._get_via_proxies)
