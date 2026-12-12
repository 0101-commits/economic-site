"""한국 휴장일 목록(worker.js KR_HOLIDAYS = 단일 원천)과 그것을 읽는 파이썬 쪽이 2027 제헌절 대체공휴일을 아는지.

제헌절(07-17)은 2026 년부터 다시 공휴일이다(2026-07-17 금요일 KRX 휴장). 2027-07-17 은 토요일이라 07-19(월)가 대체공휴일.
Worker 의 node 자가 점검(test_offhours_tick.mjs)은 병합 전 시험에 안 걸리므로 여기서도 본다.
실행: python -m pytest scripts/tests/test_kr_holidays_2027.py
"""
import datetime as dt
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import market_dates as md  # noqa: E402
import watchdog as W  # noqa: E402


def test_constitution_day_substitute_2027_is_closed_everywhere():
    md._KR_HOLIDAYS = None                                  # 모듈 캐시를 비워 지금 worker.js 를 읽게
    assert "2027-07-19" in md.kr_holidays()
    assert "2027-07-19" in W._kr_holidays()
    assert dt.date(2027, 7, 19).weekday() == 0 and dt.date(2027, 7, 17).weekday() == 5


def test_kakao_gate_no_longer_treats_constitution_day_as_trading_day():
    with open(os.path.join(ROOT, ".github", "workflows", "kakao-daily.yml"), encoding="utf-8") as f:
        wf = f.read()
    code = "\n".join(ln for ln in wf.splitlines() if not ln.strip().startswith("#"))
    assert '!= "07-17"' not in code                         # 옛 Nager 예외(제헌절 = 거래일)는 이제 틀린 판정이다
