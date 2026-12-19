"""KRX 응답 없음 가드 — 같은 런에서 실패한 (엔드포인트, 날짜)를 다시 부르지 않고, 응답 없음이 이어지면 남은 호출을 끊는다(오프라인).

2026-12-12 KRX 장애(403 · 읽기 시간초과) 동안 풀 런 하나가 KRX 를 61번 20초씩 기다려 5분이던 풀 런이 24~31분이 됐다 —
실패는 런 캐시에 담지 않아 호출 지점마다 같은 표를 다시 불렀고, _HostBreaker 는 연결 시간초과만 세어 끊지 않았다.
실행: python -m pytest scripts/tests/test_krx_run_guard.py
"""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch_data as fd  # noqa: E402

LOGS = []


class _Resp:
    def __init__(self, payload=None, code=200):
        self.status_code, self._payload = code, payload

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise fd._requests.exceptions.HTTPError(str(self.status_code))


def _env(monkeypatch, plan):
    """plan(ep, dd) → 응답 또는 던질 예외. 부른 (ep, dd, timeout) 을 적는다."""
    calls = []

    def get(url, params=None, headers=None, timeout=None):
        ep = url.replace(fd.KRX_BASE, "")
        calls.append((ep, params["basDd"], timeout))
        out = plan(ep, params["basDd"])
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(fd, "KRX_API_KEY", "k" * 20)
    monkeypatch.setattr(fd, "_KRX_DENIED", set())
    monkeypatch.setattr(fd, "_KRX_ROWS", {})
    monkeypatch.setattr(fd, "requests", types.SimpleNamespace(get=get))
    monkeypatch.setattr(fd, "log", LOGS.append)
    return calls


def _timeout(*_):
    return fd._requests.exceptions.ReadTimeout("Read timed out. (read timeout=20)")


def test_failed_day_is_not_asked_again_in_the_same_run(monkeypatch):
    calls = _env(monkeypatch, _timeout)
    assert fd.fetch_krx("/gen/gold_bydd_trd", "20261211") is None
    assert fd.fetch_krx("/gen/gold_bydd_trd", "20261211") is None              # 금 이름을 바꿔 같은 표를 다시 읽는 길
    assert [c[:2] for c in calls] == [("/gen/gold_bydd_trd", "20261211")]


def test_consecutive_no_response_cuts_remaining_krx_calls(monkeypatch):
    calls = _env(monkeypatch, _timeout)
    LOGS.clear()
    rows, basd = fd.fetch_krx_latest("/idx/kospi_dd_trd")                     # 평일 되짚기 — 3번째 응답 없음에서 끊긴다
    assert rows is None and basd is None
    assert len(calls) == fd.KRX_TROUBLE_LIMIT == 3
    assert fd.fetch_krx("/gen/oil_bydd_trd", "20261211") is None               # 다른 표도 이 런엔 부르지 않는다
    assert len(calls) == 3
    assert sum("이번 런 남은 KRX 호출 건너뜀" in str(x) for x in LOGS) == 1
    assert "ReadTimeout" in fd._krx_fail_state()["cut"]


def test_403_and_5xx_count_as_no_response(monkeypatch):
    codes = iter((403, 503, 429))
    calls = _env(monkeypatch, lambda ep, dd: _Resp({}, next(codes)))
    for dd in ("20261209", "20261210", "20261211"):
        assert fd.fetch_krx("/sto/stk_bydd_trd", dd) is None
    assert fd._krx_fail_state()["cut"] and fd.fetch_krx("/sto/ksq_bydd_trd", "20261211") is None
    assert len(calls) == 3 and fd._KRX_DENIED == set()                         # 401 이 아니면 엔드포인트 거부로 적지 않는다


def test_success_resets_the_streak(monkeypatch):
    ok = {"OutBlock_1": [{"IDX_NM": "코스피", "CLSPRC_IDX": "4000", "FLUC_RT": "1.0"}]}
    seq = iter([_timeout(), _timeout(), _Resp(ok), _timeout(), _timeout(), _Resp(ok)])
    calls = _env(monkeypatch, lambda ep, dd: next(seq))
    for dd in ("20261204", "20261205", "20261208", "20261209", "20261210", "20261211"):
        fd.fetch_krx("/idx/kospi_dd_trd", dd)
    assert len(calls) == 6 and not fd._krx_fail_state()["cut"]


def test_format_errors_are_remembered_but_do_not_cut(monkeypatch):
    calls = _env(monkeypatch, lambda ep, dd: _Resp(ValueError("not json")) if ep.endswith("x") else _Resp({}, 404))
    for i in range(5):
        assert fd.fetch_krx(f"/sto/a{i}x", "20261211") is None
        assert fd.fetch_krx(f"/sto/b{i}", "20261211") is None
    assert len(calls) == 10 and not fd._krx_fail_state()["cut"]
    assert fd.fetch_krx("/sto/b0", "20261211") is None and len(calls) == 10     # 같은 날은 다시 안 묻는다


def test_new_run_cache_starts_a_fresh_failure_memory(monkeypatch):
    calls = _env(monkeypatch, _timeout)
    for dd in ("20261209", "20261210", "20261211"):
        fd.fetch_krx("/idx/kospi_dd_trd", dd)
    assert fd._krx_fail_state()["cut"]
    monkeypatch.setattr(fd, "_KRX_ROWS", {})                                   # 새 런(시험마다 새 캐시)
    assert not fd._krx_fail_state()["cut"]
    fd.fetch_krx("/idx/kospi_dd_trd", "20261211")
    assert len(calls) == 4


def test_timeout_splits_connect_and_read(monkeypatch):
    calls = _env(monkeypatch, lambda ep, dd: _Resp({"OutBlock_1": []}))
    fd.fetch_krx("/idx/kospi_dd_trd", "20261211")
    connect, read = calls[0][2]
    assert connect < read <= 20


def test_holiday_empty_response_is_cached_not_failed(monkeypatch):
    calls = _env(monkeypatch, lambda ep, dd: _Resp({"OutBlock_1": []}))
    assert fd.fetch_krx("/idx/kospi_dd_trd", "20261211") is None
    assert ("/idx/kospi_dd_trd", "20261211") in fd._KRX_ROWS                    # 휴장(빈 결과 칸)은 그대로 런 캐시
    assert ("/idx/kospi_dd_trd", "20261211") not in fd._krx_fail_state()["keys"]
    assert len(calls) == 1


@pytest.fixture(autouse=True)
def _clear_logs():
    LOGS.clear()
    yield
