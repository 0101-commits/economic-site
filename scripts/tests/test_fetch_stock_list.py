"""상장 종목 목록 수집기(scripts/fetch_stock_list.py) — 판 2 과제 4 검색의 원천.

실측 표(KIND 상장법인목록 내려받기, 2026-12-03): 코스피 828 · 코스닥 1,835, 새 종목은 영문이 섞인 6자리(0220W0).
실행: python -m pytest scripts/tests/test_fetch_stock_list.py -q
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch_stock_list as fsl  # noqa: E402

NOW = dt.datetime(2026, 12, 3, 9, 5, tzinfo=fsl.KST)
HEAD = ('<table><tr><th>회사명</th><th>시장구분</th><th>종목코드</th><th>업종</th><th>주요제품</th></tr>')


def page(rows):
    body = "".join(
        f'<tr><td>{n}</td><td>{m}</td><td style="mso-number-format:\'@\';">{c}</td><td>{s}</td><td>제품</td></tr>'
        for n, m, c, s in rows)
    return HEAD + body + "</table>"


def kospi(n=700):
    return [("삼성전자", "유가", "005930", "통신 및 방송 장비 제조업")] + \
        [(f"코스피{i}", "유가", f"9{i:05d}", "기타 금융업") for i in range(n - 1)]


def kosdaq(n=1300):
    return [("에코프로비엠", "코스닥", "247540", "일차전지 및 축전지 제조업"), ("덕양에너젠", "코스닥", "0001a0", "기타 금융업")] + \
        [(f"코스닥{i}", "코스닥", f"8{i:05d}", "소프트웨어 개발 및 공급업") for i in range(n - 2)]


def fake_get(pages):
    return lambda url: pages["stockMkt" if "stockMkt" in url else "kosdaqMkt"]


def test_parse_reads_code_name_sector_and_skips_header():
    got = fsl.parse(page([("삼성전자", "유가", "005930", "통신 및 방송 장비 제조업"),
                          ("엔비알&amp;모션", "코스닥", "0004V0", "특수 목적용 기계 제조업"),
                          ("이상한 줄", "코스닥", "12345", "x")]))
    assert got == [("005930", "삼성전자", "통신 및 방송 장비 제조업"), ("0004V0", "엔비알&모션", "특수 목적용 기계 제조업")]


def test_main_writes_bundle_with_sector_index(tmp_path):
    out = tmp_path / "stocks-kr.json"
    fsl.main(get=fake_get({"stockMkt": page(kospi()), "kosdaqMkt": page(kosdaq())}), out=str(out), now=NOW)
    d = json.loads(out.read_text(encoding="utf-8"))
    assert d["count"] == 2000 and d["markets"] == ["코스피", "코스닥"]
    rows = {r[0]: r for r in d["rows"]}
    sam, eco, new = rows["005930"], rows["247540"], rows["0001A0"]   # 코드는 대문자로 맞춘다
    assert (sam[1], d["markets"][sam[2]], d["sectors"][sam[3]]) == ("삼성전자", "코스피", "통신 및 방송 장비 제조업")
    assert (eco[1], d["markets"][eco[2]]) == ("에코프로비엠", "코스닥")
    assert new[1] == "덕양에너젠"
    assert [r[0] for r in d["rows"]] == sorted(rows)                  # 코드 순
    assert len(d["sectors"]) == len(set(d["sectors"]))                # 업종은 한 번씩만
    assert d["asOf"].startswith("2026-12-03T09:05")


def test_keeps_previous_file_when_list_is_short_or_fetch_fails(tmp_path):
    out = tmp_path / "stocks-kr.json"
    out.write_text('{"keep": 1}', encoding="utf-8")
    # 코스닥이 반쯤만 왔다 — 깨진 목록으로 검색을 비우지 않는다
    fsl.main(get=fake_get({"stockMkt": page(kospi()), "kosdaqMkt": page(kosdaq(300))}), out=str(out), now=NOW)
    assert json.loads(out.read_text(encoding="utf-8")) == {"keep": 1}

    def boom(url):
        raise OSError("timeout")
    assert fsl.main(get=boom, out=str(out), now=NOW) == 0             # 실패해도 런을 멈추지 않는다
    assert json.loads(out.read_text(encoding="utf-8")) == {"keep": 1}
