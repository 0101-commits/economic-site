#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""뉴스 제목 → 종목 · 지표 칩 · 키워드(판 2 과제 5) — 2026-12-03 제목 77건 대조에서 나온 오탐을 막는다.
실행: python -m pytest scripts/tests/test_news_tags.py -q
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import build_bundles as bb  # noqa: E402
import news_tags as nt  # noqa: E402

NAMES = [("삼성전자", "005930"), ("삼성전기", "009150"), ("SK하이닉스", "000660"), ("풍산", "103140"), ("LG", "003550"),
         ("대상", "001680"), ("NEW", "160550"), ("YTN", "040300"), ("케이티앤지", "033780"), ("케이티", "030200"), ("상보", "027970"), ("동양", "001520"), ("동양생명", "082640"), ("심텍", "222800")]
INDS = [("코스피", "kospi"), ("한국 수출", "exports_kr"), ("수출", "exports_kr"), ("WTI 원유", "wti")] + \
       [(a, i) for i, al in nt.ALIASES.items() for a in al]


def m():
    return nt.Matcher(NAMES, INDS)


def test_stock_names_need_word_boundaries():
    f = m().find
    assert f("삼성전자, AI 기대에 7% 급등") == ["005930"]
    assert f("이수페타시스·삼성전기·심텍 폭풍랠리") == ["009150", "222800"]
    assert f("동양생명 실적 발표") == ["082640"]             # 긴 이름이 이긴다 — 안의 「동양」을 따로 세지 않는다
    assert f("노인 대상으로 한 정책") == []                   # 흔한 낱말과 같은 두 글자 이름
    assert f("日 서비스업 PMI 하락(상보)") == []               # 기사 꼬리표
    assert f("메모리 이어 LCD까지…삼성·LG, 원가부담") == []                # 그룹 이름 = 지주사 이름
    assert f("[NEWS] 오늘 시황 · YTN 단독") == ["040300"]                    # 영문 이름은 뒤도 영문 경계
    assert f("KT&G 배당 · KT 실적") == ["033780", "030200"]                  # KIND 이름(케이티앤지)과 다른 표기는 별칭
    assert f("SK하이닉스 5% 강세") == ["000660"]
    assert f("5500선까지 오른 코스피, 하이닉스는 5%대 강세") == ["kospi", "000660"]   # 줄인 이름(별칭)


def test_indicator_aliases_are_specific():
    f = m().find
    assert f("글로벌 달러 강세에도 원·달러 보합") == ["usdkrw"]
    assert f("엔화 161엔대로 추락...日, 세 번째 환율 개입 나서나") == []   # 「환율」만으로는 원·달러가 아니다
    assert f("수출 두 배 늘었는데 코스피는 6% 급락") == ["kospi"]          # 두 글자 사전 이름(수출)은 안 쓴다
    assert f("[금시세] 국제 금값 3일 얼마?") == ["gold"]
    assert f("AI 데이터센터가 끌어올린 구리 수요…풍산") == ["copper", "103140"]
    assert f("구리시 아파트 분양") == []                                  # 두 글자 별칭도 뒤 경계가 있어야


def test_keywords_repeat_and_skip_common_words():
    titles = ["AI 반도체 강세", "AI 데이터센터 수요", "기관 매수에 코스피 상승", "기관 매도", "반도체 수요 회복"]
    got = nt.keywords(titles)
    assert [k["w"] for k in got] == ["AI", "반도체", "수요"]
    assert all(k["n"] >= 2 for k in got)


def _data():
    now = "2026-12-03T15:00:00+09:00"
    arts = lambda *ts: [{"title": t, "url": "https://n.example/%d" % hash(t), "pubDate": now, "source": "x"} for t in ts]
    return {"news": {"lastFetched": now,
                     "kr": arts("삼성전자, AI 기대에 7% 급등", "AI 반도체 강세에 코스피 상승"),
                     "us": arts("AI 데이터센터 투자 확대", "엔화 약세에 환율 개입")},
            "stockNews": {"asOf": now, "items": {"005930": [
                {"title": "삼성전자 신고가", "url": "https://n.example/a", "src": "n.example", "at": now},
                {"title": "삼성전자 신고가", "url": "https://n.example/a", "src": "n.example", "at": now},
                {"title": "x", "url": "javascript:alert(1)", "src": "n", "at": now}]}}}


def test_news_bundle_tags_keywords_bycode_names():
    out = bb.news_bundle(_data(), listed=NAMES, inds=INDS)
    kr = out["topics"]["kr"]
    by_title = {it["title"]: it for t in out["topics"].values() for it in t}
    assert by_title["삼성전자, AI 기대에 7% 급등"]["tags"] == ["005930"]
    assert by_title["AI 반도체 강세에 코스피 상승"]["tags"] == ["kospi"]
    assert "tags" not in by_title["엔화 약세에 환율 개입"]
    assert out["keywords"] == [{"w": "AI", "n": 3}]
    assert all("AI" in it.get("kw", []) for it in kr)
    assert out["byCode"] == {"005930": [{"title": "삼성전자 신고가", "source": "n.example", "url": "https://n.example/a",
                                         "at": "2026-12-03T15:00:00+09:00"}]}   # 같은 주소 · http(s) 아닌 주소는 뺀다
    assert out["names"] == {"005930": "삼성전자"}


def test_news_bundle_without_lists_keeps_old_shape():
    out = bb.news_bundle(_data())
    assert "keywords" not in out and "names" not in out
    assert all("tags" not in it for t in out["topics"].values() for it in t)
