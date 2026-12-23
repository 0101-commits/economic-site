"""휴장일 목록 — 12월에는 다음 해 목록까지 있어야 한다.

달력이 넘어가면 결과가 바뀌는 시험이라 live_data 로 둔다: PR 시험(tests.yml)에서는 떨어지지만 운영 워크플로의
발송 관문(-m "not live_data")은 건드리지 않는다.
"""
import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import market_dates


@pytest.mark.live_data
def test_korean_holiday_list_covers_next_year():
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    need = today.year + 1 if today.month == 12 else today.year
    days = [d for d in market_dates.kr_holidays() if d.startswith(str(need))]
    assert len(days) >= 8, f"{need}년 한국 휴장일 목록이 없다 — cloudflare-worker/worker.js KR_HOLIDAYS 에 넣는다"
