# -*- coding: utf-8 -*-
"""미국 주요 지표의 공식 발표일(연간 표) — FRED 발표 달력에 아직 없는 달을 채우고, 있으면 서로 견준다.

왜(2026-12-29): FRED 발표 달력(release/dates)이 200 으로 답하면서 이듬해 1월 날짜를 비워 보냈다. 일정에서 미국 고용과 물가가
통째로 사라졌는데 기록도 알림도 없었다. 미국 예산관리국(OMB)은 해마다 가을에 이듬해 열두 달의 발표일을 한 장으로 공표한다.
그 표를 그대로 옮겨 둔 것이다(노동부 사이트는 자동 접속을 막아 바로 받을 수 없다).

해마다 할 일: 10월쯤 「Schedule of Release Dates for Principal Federal Economic Indicators」의 이듬해 판을 찾아 TABLE 에 한 해를 더한다.
GDP 와 PCE 는 상무부 목록(apps.bea.gov/API/signup/release_dates.json), 산업생산은 연준 G.17 일정과 한 번 더 견준다.
표도 FRED 도 비면 fetch_data 가 #시스템 채널로 한 번 알린다(diagnostics.calendarUs.missing).
정부가 문을 닫으면 날짜가 밀린다 — FRED 에 날짜가 있으면 언제나 FRED 를 먼저 쓴다.
"""
SOURCE = "미국 예산관리국(OMB) 발표 일정표"
URL = {2027: "https://www.whitehouse.gov/wp-content/uploads/2026/10/FY2027-PFEI.pdf"}   # 2026-12-29 받음

# 연도 → FRED release_id → 1월 ~ 12월의 발표일(미국 날짜). 열쇠는 fetch_data.FRED_KEY_RELEASES 와 같다.
TABLE = {
    2027: {
        50: (8, 5, 5, 2, 7, 4, 2, 6, 3, 8, 5, 3),                  # The Employment Situation
        10: (13, 11, 10, 13, 12, 10, 14, 11, 14, 14, 10, 10),      # Consumer Price Index
        46: (14, 12, 12, 14, 13, 11, 15, 10, 10, 15, 12, 15),      # Producer Price Indexes
        9: (15, 17, 16, 16, 14, 16, 16, 16, 16, 15, 16, 15),       # Advance Monthly Sales for Retail and Food Services
        27: (20, 18, 17, 20, 18, 17, 20, 17, 21, 19, 17, 16),      # New Residential Construction
        13: (15, 17, 15, 15, 17, 16, 16, 17, 16, 18, 17, 16),      # Industrial Production and Capacity Utilization
        53: (28, 25, 31, 29, 27, 25, 29, 25, 30, 28, 24, 22),      # Gross Domestic Product
        54: (28, 25, 31, 29, 27, 25, 29, 25, 30, 28, 24, 22),      # Personal Income and Outlays
    },
}


def between(rid, lo, hi):
    """lo ~ hi(둘 다 포함, 'YYYY-MM-DD') 사이의 공식 발표일. 표에 없는 해와 지표는 빈 목록."""
    out = []
    for year in sorted(TABLE):
        for month, day in enumerate(TABLE[year].get(int(rid), ()), 1):
            d = f"{year}-{month:02d}-{day:02d}"
            if lo <= d <= hi:
                out.append(d)
    return out
