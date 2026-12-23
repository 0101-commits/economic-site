"""요청 창구 하나 — 하위 모듈의 호출도 sourceStatus 에 세고, 읽기 시간초과와 200 오류 응답을 실패로 본다."""
import os
import re
import sys
import urllib.error

import pytest
import requests as _rq

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fetch_data as F
import net_count

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URLLIB_MODULES = ["intl_sources", "consensus", "kind_notices", "investor_flows", "fetch_climate", "naver_realtime", "toss_api"]


class R:
    def __init__(self, code=200, content=b"[]"):
        self.status_code, self.content = code, content


@pytest.mark.parametrize("name", URLLIB_MODULES)
def test_urllib_modules_go_through_the_window(name):
    with open(os.path.join(SCRIPTS, name + ".py"), encoding="utf-8") as f:
        src = f.read()
    assert "urllib.request.urlopen(" not in src
    assert re.search(r"^import net_count$", src, re.M)


def test_requests_modules_share_the_breaker():
    assert F.stat_jp.requests is F.requests and F.twelvedata.requests is F.requests is F.release_schedule.requests


def test_urllib_calls_are_counted(monkeypatch):
    b = F._HostBreaker()
    monkeypatch.setattr(net_count, "_sink", b.note)

    def boom(*a, **k):
        raise urllib.error.URLError("down")
    monkeypatch.setattr(net_count.urllib.request, "urlopen", boom)
    with pytest.raises(urllib.error.URLError):
        net_count.urlopen("https://ex.test/a?apikey=SECRET", timeout=1)
    st = b.status_snapshot()["ex.test"]
    assert (st["calls"], st["fails"]) == (1, 1) and st["lastCallAt"] and "SECRET" not in st["lastError"]


def test_body_read_failure_does_not_add_a_call(monkeypatch):
    b = F._HostBreaker()
    monkeypatch.setattr(net_count, "_sink", b.note)

    class Resp:
        def read(self):
            raise TimeoutError("slow")
    monkeypatch.setattr(net_count.urllib.request, "urlopen", lambda *a, **k: Resp())
    r = net_count.urlopen("https://ex.test/a", timeout=1)
    with pytest.raises(TimeoutError):
        r.read()
    assert (b.stats["ex.test"]["calls"], b.stats["ex.test"]["fails"]) == (1, 1)


def test_read_timeouts_cut_the_host():
    b = F._HostBreaker()

    def slow(url, **kw):
        raise _rq.exceptions.ReadTimeout("read timed out")
    for _ in range(b.CONNECT_LIMIT):
        with pytest.raises(_rq.exceptions.ReadTimeout):
            b._call(slow, "https://ex.test/x")
    assert "ex.test" in b.dead


@pytest.mark.parametrize("url,body,failed", [
    ("https://oapi.koreaexim.go.kr/x", b'[{"result":3}]', True),
    ("https://oapi.koreaexim.go.kr/x", b'[{"result":1,"cur_unit":"USD"}]', False),
    ("https://ecos.bok.or.kr/x", b'{"RESULT":{"CODE":"ERROR-301","MESSAGE":"x"}}', True),
    ("https://ecos.bok.or.kr/x", b'{"RESULT":{"CODE":"INFO-200","MESSAGE":"x"}}', False),
    ("https://kosis.kr/x", b'{"err":"11","errMsg":"x"}', True),
    ("https://kosis.kr/x", b'{"err":"30","errMsg":"x"}', False),
    ("https://apis.data.go.kr/x", b"<returnReasonCode>30</returnReasonCode>", True),
    ("https://example.com/x", b'[{"result":3}]', False),
])
def test_error_content_with_200_is_a_failure(url, body, failed):
    b = F._HostBreaker()
    b._call(lambda u, **kw: R(200, body), url)
    st = b.status_snapshot()[_rq.utils.urlparse(url).hostname]
    assert st["fails"] == int(failed) and bool(st["lastOkAt"]) != failed


def test_session_calls_are_counted(monkeypatch):
    b = F._HostBreaker()

    class S:
        def request(self, method, url, **kw):
            return R()

        def get(self, url, **kw):
            return self.request("GET", url, **kw)
    monkeypatch.setattr(F._requests, "Session", S)
    b.Session().get("https://ex.test/x")
    assert b.stats["ex.test"]["calls"] == 1


def test_last_call_time_survives_the_record():
    out = F._source_status({"ex.test": {"calls": 1, "fails": 0, "lastCallAt": "T", "lastOkAt": "T"}}, None)
    assert out["ex.test"]["lastCallAt"] == "T"
