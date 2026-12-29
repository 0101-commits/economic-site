"""urllib 호출 창구 — 수집 하위 모듈의 외부 호출을 자료원 집계(diagnostics.sourceStatus)에 센다.

fetch_data 가 set_sink 로 집계 함수를 끼운다. 끼우지 않은 실행(단독 스크립트 · 알림 런)에서는 urllib 그대로다.
"""
import urllib.parse
import urllib.request

_sink = None
_gate = None


def set_sink(fn):
    """fn(host, ok, err, again) — again=True 는 이미 센 호출이 본문을 읽다 실패한 것."""
    global _sink
    _sink = fn


def set_gate(fn):
    """fn(host) → 이번 런에 쉬는 출처인가(열 번 넘게 이어 실패해 오늘 이미 물었다 — fetch_data._resting_hosts)."""
    global _gate
    _gate = fn


def resting(host):
    return bool(_gate and _gate(host))


def _note(host, ok, err=None, again=False):
    if _sink is not None:
        _sink(host, ok, err, again)


def urlopen(req, *args, **kwargs):
    host = urllib.parse.urlsplit(str(getattr(req, "full_url", req))).hostname or ""
    if resting(host):                         # 부르지 않았으니 세지도 않는다 — 직전 기록이 그대로 남는다
        raise OSError(f"{host} 쉬는 중 — 오래 답이 없어 하루 한 번만 묻는다")
    try:
        r = urllib.request.urlopen(req, *args, **kwargs)
    except Exception as e:
        _note(host, False, e)
        raise
    _note(host, True)
    read = getattr(r, "read", None)
    if _sink is not None and read is not None:
        def counted(*a):
            try:
                return read(*a)
            except Exception as e:
                _note(host, False, e, True)
                raise
        r.read = counted
    return r
