"""urllib 호출 창구 — 수집 하위 모듈의 외부 호출을 자료원 집계(diagnostics.sourceStatus)에 센다.

fetch_data 가 set_sink 로 집계 함수를 끼운다. 끼우지 않은 실행(단독 스크립트 · 알림 런)에서는 urllib 그대로다.
"""
import urllib.parse
import urllib.request

_sink = None


def set_sink(fn):
    """fn(host, ok, err, again) — again=True 는 이미 센 호출이 본문을 읽다 실패한 것."""
    global _sink
    _sink = fn


def _note(host, ok, err=None, again=False):
    if _sink is not None:
        _sink(host, ok, err, again)


def urlopen(req, *args, **kwargs):
    host = urllib.parse.urlsplit(str(getattr(req, "full_url", req))).hostname or ""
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
