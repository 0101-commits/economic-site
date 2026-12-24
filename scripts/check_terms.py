#!/usr/bin/env python3
"""화면 금지어 검사 — 용어 정제(2026-10-30, 기획서 EiKJcHkR 판 2)에서 바꾼 말이 화면 글자로 되돌아오지 않게 막는다.

화면에 보이는 글자만 본다: 태그 사이 글자와 한글이 든 따옴표 문자열. 주석 · console.* 줄은 뺀다.
어쩔 수 없이 남겨야 하는 줄은 줄 끝에 `term-ok` 를 적는다(이유를 같은 줄 주석에).

실행: python scripts/check_terms.py        (위반이 있으면 exit 1)
      python scripts/check_terms.py --list (위반 줄 전부)
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["index.html"] + [f"js/app{n}.js" for n in range(0, 8)]


def _app_files():
    """새 화면(app/src)의 시험 아닌 .ts · .tsx — 옛 화면과 같은 금지어 사전을 건다(용어 정제 4단계, 2026-12-04)."""
    out = []
    for r, _, fs in os.walk(os.path.join(ROOT, "app", "src")):
        out += [os.path.relpath(os.path.join(r, f), ROOT) for f in fs if re.search(r"\.tsx?$", f) and not f.endswith(".test.ts")]
    return sorted(out)

# 금지어 → 쓸 말. 정규식이다(같은 말이 다른 뜻으로 쓰이는 낱말은 앞뒤 문맥까지 적었다).
BANNED = {
    r"프록시 미설정": "알림 서버 연결 안 됨",
    r"폴백": "다른 자료 대체",
    r"쿨다운": "「30초에 한 번」 · 「일시 중지」",
    r"레이트\s?리밋": "요청 과다",
    r"파싱": "읽지 못함",
    r"IndexedDB|localStorage": "빼기(「본 브라우저」)",
    r"data\.json": "빼기",
    r"pykrx": "거래소 자료",
    r"정적 스냅샷": "자동 갱신 불가한 저장값",
    r"전년동기비|전년동월비|전년비(?!교)": "전년 대비",   # 「전년비교」(비교 단추)는 다른 말
    r"전월비": "전월 대비",
    r"전기비": "전기 대비",
    r"(?<![A-Za-z])(YoY|MoM)(?![A-Za-z])": "전년 대비 · 전월 대비",
    r"예측값": "컨센서스",
    r"이전값": "직전",
    r"실제값": "발표값",
    r"매크로 서프라이즈": "「컨센서스보다 0.2%p 높음」",
    r"호재|악재": "사실만(높음 · 낮음)",
    r"트리거 (래더|레벨|모니터)": "경보 단계",
    r"위젯": "필드",
    r"(코드|또는|미국)\s*/?\s*티커": "종목 코드",
    r"클릭하여": "빼기",
    r"참고용 대표 데이터": "빼기",
    # 2026-12-11 제미나이 검수 뒤 통일한 말(자료/서비스문구검수_261211/ecom_공통용어.md)
    r"전일비|전일대비": "전일 대비",
    r"경제 캘린더": "경제 일정",
    r"재시도": "다시 시도",
    r"카카오톡 알람|카카오 알림": "카카오톡 알림",
    r"그만두기": "취소",
    r"닿지 못했": "연결하지 못했",
    r"원/달러|달러-원|달러/원|한미환율": "원·달러",   # 「원달러」는 뉴스 검색어(데이터)라 뺌
    r"(?<![가-힣])래더": "경보 단계",
    r"첫 날 = 100|시작\s?=\s?100": "첫날 = 100",
    r"관심목록|관심 목록": "관심 종목",
    r"임계선": "기준선",
    r"원글\s?↗": "원문 ↗",
    r"미연결": "연결 안 됨",
    r"로딩": "불러오는 중",
}
# 2026-12-24 제미나이와 함께 정한 말(3차) — 새 화면(app/src)에만 건다. 옛 화면(index.html · js)은 닫아서 문구를 더 고치지 않는다.
BANNED_APP = {
    r"시장 폭": "등락 종목 수",
    r"총평가(?!액)": "총평가액",
    r"환차(?!손|익)": "환손익",
    r"주담대": "주택담보대출",
    r"저절로": "자동으로",
    r"앱키로 (다시 |먼저 |한 번 더 )?들어(와|오|온|왔|가)|이 기기에서 나(가|갔|간)": "로그인 · 로그아웃",
    r"알림 허락|허락 창|허락하세요": "허용",
    r"오름과 내림|오름 빨강|오름 초록|▲ 오름|▼ 내림": "상승 · 하락",
    r"장 닫힘|장 뒤": "장 마감 · 장 후",
    r"미수집": "자료 없음",
}
_BAN = [(re.compile(k), v) for k, v in BANNED.items()]
_BAN_APP = _BAN + [(re.compile(k), v) for k, v in BANNED_APP.items()]
_TEXT = re.compile(r">([^<>{}]*[가-힣][^<>{}]*)<|(['\"`])((?:(?!\2)[^\\\n]|\\.)*?[가-힣](?:(?!\2)[^\\\n]|\\.)*?)\2")
_LINE_COMMENT = re.compile(r"(^|[^:'\"`\\])//.*$")
_CONSOLE = re.compile(r"console\.(log|warn|error|info|debug)\(")
_ALIASES = re.compile(r'"aliases": \[[^\]]*\]')   # 생성물(app0)의 옛 이름 — ECON_IND.find('옛 이름') 용이라 화면 글자가 아니다


def _strip_block_comments(src):
    """주석 블록을 같은 줄 수의 빈 줄로 바꾼다(줄 번호 유지)."""
    blank = lambda m: "\n" * m.group(0).count("\n")   # noqa: E731
    return re.sub(r"<!--[\s\S]*?-->", blank, re.sub(r"/\*[\s\S]*?\*/", blank, src))


def scan(path, ban=_BAN):
    src = _strip_block_comments(open(path, encoding="utf-8").read())
    out = []
    for no, line in enumerate(src.split("\n"), 1):
        if "term-ok" in line or _CONSOLE.search(line):
            continue
        line = _ALIASES.sub("", _LINE_COMMENT.sub(r"\1", line))
        for m in _TEXT.finditer(line):
            # 객체 열쇠('미국 CPI (전월비)': …)는 화면 글자가 아니다 — 줄 머리 · { · , 뒤에 오고 : 가 따라온다
            if m.group(3) is not None and re.match(r"\s*:(?!:)", line[m.end():]) \
                    and re.search(r"(^|[{,])\s*$", line[:m.start()]):
                continue
            t = (m.group(1) or m.group(3) or "").strip()
            for rx, repl in ban:
                hit = rx.search(t)
                if hit:
                    out.append((no, hit.group(0), repl, t[:80]))
    return out


def main():
    # pre-commit 훅은 윈도 콘솔(cp949)에서 돈다 — 한글 · 기호 출력이 막히면 검사 대신 인코딩 오류로 멈춘다
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    show_all = "--list" in sys.argv
    total = 0
    app = _app_files()
    for f in FILES + app:
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            continue
        hits = scan(p, _BAN_APP if f in app else _BAN)
        total += len(hits)
        for no, word, repl, text in hits if show_all else hits[:5]:
            print(f"{f}:{no}: 「{word}」 → {repl}  |  {text}")
        if hits and not show_all and len(hits) > 5:
            print(f"{f}: … 외 {len(hits) - 5}줄 (--list 로 전부)")
    print(f"화면 금지어 {total}건" + ("" if total else ". 통과"))
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
