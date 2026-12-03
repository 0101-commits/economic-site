"""상장 종목 목록(코스피 · 코스닥) → bundles/stocks-kr.json — 판 2 과제 4(기획서 XX2jjMrMJLggiJ9zgGUGCn).

출처: KIND 상장법인목록 내려받기(공개, 로그인 없음 — kind.krx.co.kr/corpgeneral/corpList.do?method=download).
  EUC-KR HTML 표 한 장: 회사명 · 시장구분 · 종목코드 · 업종 · 주요제품 · 상장일 · 결산월 · 대표자명 · 홈페이지 · 지역.
  ETF · ETN 은 이 목록에 없다(화면은 묶음 행 · 미국 대형주 이름과 함께 찾는다).
일일 런에서 한 번(fetch-data.yml). 받지 못하거나 행이 너무 적으면(시장마다 하한) 있던 파일을 그대로 둔다 — 검색이 비지 않게.

묶음 모양: {asOf, count, markets: ["코스피", "코스닥"], sectors: [업종 이름 …], rows: [[코드, 이름, 시장 번호, 업종 번호], …]}
  업종은 길고 겹쳐서 번호로 싣는다(파일 크기 약 절반). 코드는 6자리(새 종목은 영문이 섞인다 — 0220W0).
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request

URL = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&marketType={}"
MARKETS = [("stockMkt", "코스피", 600), ("kosdaqMkt", "코스닥", 1200)]   # (KIND 이름, 화면 이름, 이보다 적으면 받기 실패로 본다)
UA = "Mozilla/5.0 (compatible; ecom-stock-list/1.0)"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bundles", "stocks-kr.json")
KST = dt.timezone(dt.timedelta(hours=9))
CODE = re.compile(r"^\d[0-9A-Z]{5}$")


def _get(url: str, timeout: float = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("euc-kr", "replace")


def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", cell))).strip()


def parse(page: str) -> list[tuple[str, str, str]]:
    """표 → [(코드, 이름, 업종)]. 머리줄 · 코드 모양이 아닌 줄은 뺀다."""
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = [_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(cells) < 4:
            continue
        name, code, sector = cells[0], cells[2].upper(), cells[3]
        if CODE.match(code) and name:
            out.append((code, name, sector))
    return out


def build(lists: dict[str, list[tuple[str, str, str]]], now: dt.datetime) -> dict:
    """시장별 목록 → 묶음. 같은 코드가 두 시장에 있으면 앞 시장(코스피) 것."""
    markets = [m for _, m, _ in MARKETS]
    sectors: list[str] = []
    sidx: dict[str, int] = {}
    rows, seen = [], set()
    for mi, m in enumerate(markets):
        for code, name, sector in lists.get(m, []):
            if code in seen:
                continue
            seen.add(code)
            if sector not in sidx:
                sidx[sector] = len(sectors)
                sectors.append(sector)
            rows.append([code, name, mi, sidx[sector]])
    rows.sort(key=lambda r: r[0])
    return {"asOf": now.isoformat(timespec="seconds"), "count": len(rows), "markets": markets, "sectors": sectors, "rows": rows}


def main(get=_get, out=OUT, now=None) -> int:
    now = now or dt.datetime.now(KST)
    lists: dict[str, list] = {}
    for kind, label, floor in MARKETS:
        try:
            got = parse(get(URL.format(kind)))
        except Exception as e:   # noqa: BLE001 — 받기 실패는 있던 파일을 두는 것으로 끝낸다
            print(f"[stock-list] {label} 받기 실패: {e} — 있던 파일을 둔다")
            return 0
        if len(got) < floor:
            print(f"[stock-list] {label} {len(got)}행 < {floor} — 목록이 깨졌다고 보고 있던 파일을 둔다")
            return 0
        lists[label] = got
    doc = build(lists, now)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, out)
    print(f"[stock-list] {doc['count']}종목(" + ", ".join(f"{m} {len(lists[m])}" for m in doc["markets"]) + f") → {out}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
