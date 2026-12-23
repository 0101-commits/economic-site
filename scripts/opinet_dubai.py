"""오피넷 국제원유가(두바이·브렌트·WTI, $/Bbl) 일별 — 키 없는 비공식 페이지.

POST https://www.opinet.co.kr/glopcoilSelect.do (TERM=D, STDDATE/ENDDATE=YYYYMMDD).
응답의 tbody#tbody1 = 원/배럴(숨김), tbody#tbody2 = 달러/배럴(화면 기본) → 후자만 쓴다.
"""
import re
from datetime import date, timedelta

import requests

URL = "https://www.opinet.co.kr/glopcoilSelect.do"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36",
      "Referer": URL}
SOURCE = "오피넷 국제유가(비공식 페이지)"
_NAMES = ("Dubai", "Brent", "WTI")


def parse_glopc(text):
    """HTML → {"Dubai":[(YYYY-MM-DD,float)..],"Brent":..,"WTI":..} 오름차순. 실패 시 ValueError."""
    m = re.search(r'<tbody[^>]*id="tbody2".*?</tbody>', text, re.S)
    if not m:
        raise ValueError("tbody2 없음")
    out = {n: [] for n in _NAMES}
    for row in re.findall(r"<tr>(.*?)</tr>", m.group(0), re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        d = re.match(r"(\d{2})년(\d{2})월(\d{2})일", cells[0]) if cells else None
        if not d or len(cells) < 4:
            continue
        iso = f"20{d.group(1)}-{d.group(2)}-{d.group(3)}"
        for n, v in zip(_NAMES, cells[1:4]):
            px = float(v.replace(",", "") or 0)
            if px > 0:                      # 그 시장이 쉰 날은 0.00 으로 온다(2026-11-09 등) — 값이 아니라 빈칸이다
                out[n].append((iso, px))
    if not out["Dubai"]:
        raise ValueError("행 없음")
    for n in _NAMES:
        out[n].sort()
    return out


def daily_series(new, prev_rows, monthly):
    """일별 시계열 — 이번 조회 + 앞서 모은 일별. 옛 파일은 월평균과 일별이 한 줄에 섞여 있어, 월평균 행(같은 날짜 · 값)은 뺀다."""
    month = {(r.get("date"), r.get("close")) for r in monthly or []}
    out = {r["date"]: r["close"] for r in prev_rows or []
           if isinstance(r, dict) and r.get("date") and (r.get("close") or 0) > 0 and (r["date"], r["close"]) not in month}
    out.update({r["date"]: r["close"] for r in new or []})
    return [{"date": d, "close": out[d]} for d in sorted(out)]


def fetch_opinet_dubai(get=requests.get, days=400):
    """최신 두바이유 {"price","change","date","history","source","unofficial"} 또는 None. 예외 없음."""
    try:
        end = date.today()
        start = end - timedelta(days=days)
        data = {"TERM": "D", "OILSRTCD1": "001", "OILSRTCD2": "002", "OILSRTCD3": "003",
                "STDDATE": start.strftime("%Y%m%d"), "ENDDATE": end.strftime("%Y%m%d"),
                "SEL_DIV": "div_dar", "STA_Y": str(start.year), "STA_M": f"{start.month:02d}",
                "STA_D": f"{start.day:02d}", "END_Y": str(end.year), "END_M": f"{end.month:02d}",
                "END_D": f"{end.day:02d}"}
        # 이 페이지는 POST 전용: 기본값이면 requests.post, 주입된 get 은 (url, data=, headers=, timeout=) 호출 훅.
        send = requests.post if get is requests.get else get
        resp = send(URL, data=data, headers=UA, timeout=30)
        resp.raise_for_status()
        p = parse_glopc(resp.content.decode("utf-8", "replace"))
        dub, bre = p["Dubai"], dict(p["Brent"])
        d, px = dub[-1]
        if not 20 <= px <= 250 or d not in bre or abs(px - bre[d]) > 15:
            return None
        change = round((px / dub[-2][1] - 1) * 100, 2) if len(dub) > 1 else None
        base = {"base": dub[-2][1], "baseDate": dub[-2][0]} if len(dub) > 1 else {}
        return {"price": px, "change": change, "date": d, **base,
                "history": [{"date": a, "close": b} for a, b in dub],
                "source": SOURCE, "unofficial": True}
    except Exception:
        return None
