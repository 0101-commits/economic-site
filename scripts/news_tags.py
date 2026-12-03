"""뉴스 제목 → 종목 · 지표 칩과 키워드 묶음 — 판 2 과제 5(기획서 XX2jjMrMJLggiJ9zgGUGCn). build_bundles.news_bundle 이 부른다.

기사 본문은 모으지 않는다 — 제목에서만 찾는다(화면은 결과만 읽는다, 기획 규칙 「묶기 규칙은 수집기에서」).
- 종목: 상장 종목 목록(bundles/stocks-kr.json) 이름이 제목에 든 것. 이름 앞은 낱말 경계(한글 · 영문 · 숫자가 아님)여야 하고,
  같은 자리에선 긴 이름이 이긴다(「동양생명」 안의 「동양」을 따로 세지 않는다). 두 글자 이름은 뒤도 경계(빈칸 · 문장부호 · 조사 한 글자)여야
  하고 흔한 낱말과 같은 이름(STOP_NAMES)은 뺀다 — 「대상으로」 「국보급」 같은 말에 걸리지 않게.
  STOCK_ALIASES(「하이닉스」 → SK하이닉스)는 그 종목이 목록에 있을 때만 쓴다.
- 지표: 지표 사전 이름(세 글자 이상이거나 영문이 든 것 — 「수출」 같은 두 글자 낱말은 뺀다)과 ALIASES(「금값」 → 금).
- 키워드: 제목 낱말(조사를 한 번 떼고 두 글자 이상) 가운데 서로 다른 기사 둘 이상에 나온 것, 많은 순 KW_MAX 개. 늘 나오는 말(STOP_WORDS)은 뺀다.
"""
from __future__ import annotations

import re

KW_MAX = 6
TAG_MAX = 3
# 흔한 낱말과 같은 두 글자 종목 이름 — 제목에서 종목으로 읽지 않는다(2026-12-03 제목 80건 대조로 정함)
STOP_NAMES = {"대상", "국보", "동양", "미래", "백광", "한국", "전방", "보라", "선진", "유성", "신성", "삼일", "대원", "세방", "우진",
              "경방", "태양", "동방", "조선", "일신", "서원", "제일", "남선", "대한", "신원", "정상", "상신", "성문", "진도", "한일",
              "상보",   # 「(상보)」 = 기사 꼬리표
              # 그룹 이름과 같은 지주사 — 제목의 「삼성·LG」 「SK 그룹」은 대개 그룹을 말한다(틀린 칩보다 없는 칩이 낫다)
              "SK", "LG", "GS", "CJ", "LS", "한화", "두산", "효성"}
# 지표 별칭(사전 이름 말고 제목에 흔히 쓰는 말)
ALIASES = {
    "gold": ["금값", "금 시세", "금시세", "국제 금", "금 가격", "금가격"],
    "silver": ["은값", "은 시세"],
    "usdkrw": ["원·달러", "원/달러", "원-달러", "달러·원"],   # 「환율」은 엔화 · 위안 기사에도 쓰여 뺀다
    "wti": ["국제유가", "WTI"],
    "brent": ["브렌트"],
    "kospi": ["코스피"], "kosdaq": ["코스닥"], "nasdaq": ["나스닥"], "sp500": ["S&P500", "S&P 500"],
    "sox": ["필라델피아 반도체"], "nikkei": ["닛케이"], "btc": ["비트코인"], "copper": ["구리"],
    "us10y": ["미 국채 10년", "미국채 10년"],
}
_ALIAS_NAMES = {a for v in ALIASES.values() for a in v}
# 종목 별칭(제목에 흔히 줄여 쓰는 이름) — 그 코드가 상장 목록에 있을 때만 쓴다
STOCK_ALIASES = {"하이닉스": "000660", "삼전": "005930", "KT&G": "033780", "KT": "030200"}   # KIND 이름은 「케이티앤지」 「케이티」
STOP_WORDS = {"특징주", "오늘의", "오늘", "속보", "종합", "단독", "포토", "영상", "시황", "개장시황", "마감시황", "장중시황", "증시", "뉴스",
              "브리핑", "이슈", "현장", "르포", "인터뷰", "분석", "전망", "마감", "개장", "장중", "출발", "기자", "칼럼", "사설", "그래픽",
              "주요", "관련", "이번", "하루", "올해", "지난해", "최근", "이후", "가운데", "속", "만에", "확대", "강세", "약세", "상승", "하락",
              "급등", "급락", "기록", "돌파", "발표", "예상", "우려", "기대", "영향", "때문", "위해", "대해", "통해", "따른", "없는", "있는",
              "내년", "기관", "외국인", "외인", "매수", "매도", "순매수", "순매도", "연속", "거래일", "동반", "가격", "시장", "투자", "경제",
              "정부", "국내", "글로벌", "세계", "얼마"}
_JOSA = sorted(["으로는", "에서는", "에게는", "으로", "에서", "에게", "까지", "부터", "보다", "처럼", "이다", "에도", "에는", "과의", "와의",
                "은", "는", "이", "가", "을", "를", "에", "의", "도", "만", "로", "와", "과"], key=len, reverse=True)
_PARTICLE1 = set("은는이가을를의도와과로에만")
_WORD = re.compile(r"[가-힣A-Za-z0-9&]+")


def _word_char(c: str) -> bool:
    return bool(c) and (("가" <= c <= "힣") or c.isalnum())


def _strip_josa(w: str) -> str:
    for j in _JOSA:
        if w.endswith(j) and len(w) - len(j) >= 2:
            return w[: -len(j)]
    return w


def tokens(title: str) -> list[str]:
    """제목 → 키워드 후보(조사 한 번 떼기, 두 글자 이상, 숫자만 · 늘 나오는 말 뺌). 한 제목에서 한 번씩."""
    out = []
    for w in _WORD.findall(title or ""):
        w = _strip_josa(w)
        if len(w) < 2 or w.isdigit() or re.fullmatch(r"[0-9.,%]+[가-힣]?", w) or w in STOP_WORDS:
            continue
        if w not in out:
            out.append(w)
    return out


class Matcher:
    """이름 → id 찾기. names = [(이름, id)] (종목), inds = [(이름, id)] (지표, 별칭 포함)."""

    def __init__(self, names, inds):
        pairs = []
        for name, code in names:
            n = (name or "").strip()
            if len(n) < 2 or n in STOP_NAMES:
                continue
            pairs.append((n, code, "stock"))
        codes = {c for _, c in names}
        pairs += [(a, c, "stock") for a, c in STOCK_ALIASES.items() if c in codes]
        for name, iid in inds:   # 사전 이름은 세 글자 이상 · 영문이 든 것만(별칭은 부르는 쪽이 alias=True 로 넘긴다)
            n = (name or "").strip()
            if len(n) >= 3 or re.search(r"[A-Za-z]", n) or n in _ALIAS_NAMES:
                pairs.append((n, iid, "ind"))
        self.pairs = sorted(pairs, key=lambda p: -len(p[0]))   # 긴 이름 먼저 — 같은 자리를 짧은 이름이 다시 갖지 않게

    def find(self, title: str, n: int = TAG_MAX) -> list[str]:
        t = title or ""
        taken: list[tuple[int, int]] = []
        hits: list[tuple[int, str]] = []
        for name, iid, kind in self.pairs:
            start = t.find(name)
            while start >= 0:
                end = start + len(name)
                ok = not _word_char(t[start - 1] if start else "")
                nxt = t[end] if end < len(t) else ""
                if ok and len(name) == 2:   # 두 글자 이름은 뒤도 경계(조사 한 글자는 된다) — 「구리시」 · 「대상으로」
                    ok = not _word_char(nxt) or (nxt in _PARTICLE1 and not _word_char(t[end + 1] if end + 1 < len(t) else ""))
                elif ok and name[-1].isascii() and name[-1].isalnum():   # 영문 · 숫자로 끝나면 뒤에 영문 · 숫자가 오면 안 된다 — 「NEWS」 안의 NEW
                    ok = not (nxt.isascii() and nxt.isalnum())
                if ok and not any(s < end and start < e for s, e in taken):
                    taken.append((start, end))
                    if iid not in [h[1] for h in hits]:
                        hits.append((start, iid))
                    break
                start = t.find(name, start + 1)
        return [iid for _, iid in sorted(hits)][:n]


def keywords(titles: list[str], k: int = KW_MAX) -> list[dict]:
    """서로 다른 제목 둘 이상에 나온 낱말, 많은 순 k 개 → [{w, n}]. 같으면 먼저 나온 것."""
    cnt: dict[str, int] = {}
    first: dict[str, int] = {}
    for i, t in enumerate(titles):
        for w in tokens(t):
            cnt[w] = cnt.get(w, 0) + 1
            first.setdefault(w, i)
    top = sorted((w for w, c in cnt.items() if c >= 2), key=lambda w: (-cnt[w], first[w]))[:k]
    return [{"w": w, "n": cnt[w]} for w in top]
