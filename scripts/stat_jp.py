"""일본 총무성 통계국(stat.go.jp) 공식 파일 — CPI·완전실업률 (무인증, 키 불필요).

- CPI: https://www.stat.go.jp/data/cpi/ 의 전국 월별 지수 CSV(zmi2025aa=2025 기준, zmi2020aa=2020 기준, cp932).
  전년동월비는 같은 기준 파일 안에서 '같은 달 전년' 지수로 계산한다(기준이 다른 지수를 섞어 나누지 않는다).
  2025 기준 파일은 2025년 1월부터라 2026년 값은 새 기준, 2025년 이전은 2020 기준 파일로 채운다(겹치면 새 기준 우선).
  품목 코드 0001=총합(전체 품목), 0161=신선식품 제외 총합(핵심 CPI), 0178=신선식품·에너지 제외.
- 완전실업률: 노동력조사 장기 시계열 표 1-a-1(계절조정값, 전국, 남녀계). e-Stat 파일 목록 페이지에서
  파일 번호(statInfId)를 찾아 xlsx 를 받는다 — API 키 없이 열리는 공개 다운로드다. 번호는 매달 바뀐다.
실패는 모두 None (예외를 밖으로 내지 않는다).
"""
import csv
import html
import io
import re
import zipfile

import requests

CPI_URLS = [  # 오래된 기준 먼저 — 겹치는 달은 뒤(새 기준)가 덮는다
    "https://www.stat.go.jp/data/cpi/2020/csv/zmi2020aa.csv",
    "https://www.stat.go.jp/data/cpi/2025/csv/zmi2025aa.csv",
]
TOKYO_CPI_URL = "https://www.stat.go.jp/data/cpi/2025/csv/tmi2025aa.csv"   # 도쿄 23구, 2025 기준 — 전국보다 약 3주 먼저
CODE_ALL, CODE_CORE = "0001", "0161"
LFS_LIST_URL = "https://www.e-stat.go.jp/stat-search/files?tclass=000001226526&cycle=0"
LFS_DL_URL = "https://www.e-stat.go.jp/stat-search/file-download?statInfId={}&fileKind=0"
UA = {"User-Agent": "Mozilla/5.0 (economic-site fetch)"}
SRC_CPI = "일본 총무성 통계국 소비자물가지수(전국, 무인증 CSV)"
SRC_LFS = "일본 총무성 통계국 노동력조사(계절조정, 15세 이상)"


# ---------------- 순수 파서 ----------------
def parse_cpi_csv(text, code):
    """통계국 월별 지수 CSV 텍스트 → {YYYY-MM-01: 지수}. code 는 3번째 줄(품목 부호)에서 찾는다."""
    rows = list(csv.reader(io.StringIO(text)))
    col = next((r.index(code) for r in rows[:5] if code in r), None)
    if col is None:
        return {}
    out = {}
    for r in rows:
        if len(r) > col and re.fullmatch(r"\d{6}", r[0].strip()):
            try:
                out[f"{r[0][:4]}-{r[0][4:6]}-01"] = float(r[col])
            except ValueError:
                pass
    return out


def yoy_from_index(idx):
    """{YYYY-MM-01: 지수} → {YYYY-MM-01: 전년동월비 %(소수 1자리)}. 같은 달 전년 키로 찾는다."""
    out = {}
    for k in sorted(idx):
        base = idx.get(f"{int(k[:4]) - 1:04d}{k[4:]}")
        if base:
            out[k] = round((idx[k] / base - 1) * 100, 1)
    return out


def _node(hist, desc, source):
    if not hist:
        return None
    last = max(hist)
    return {"value": hist[last], "period": last, "desc": desc, "source": source, "history": dict(sorted(hist.items()))}


def build_cpi_nodes(texts):
    """texts: 오래된 기준 → 새 기준 순 CSV 텍스트 리스트 → {"all": node, "core": node} (없으면 None)."""
    res = {}
    for key, code, desc in (("all", CODE_ALL, "일본 CPI 상승률 (전년동월비 %, 전체 품목, 총무성)"),
                            ("core", CODE_CORE, "일본 근원 CPI 상승률 (신선식품 제외, 전년동월비 %, 총무성)")):
        hist = {}
        for t in texts:
            hist.update(yoy_from_index(parse_cpi_csv(t, code)))
        res[key] = _node(hist, desc, SRC_CPI)
    return res


def build_tokyo_node(text):
    """도쿄 23구 CPI CSV → 참고 줄 노드(전년동월비). 2025 기준 파일이 2025-01 부터라 전년동월비는 2026-01 부터 생긴다."""
    hist = yoy_from_index(parse_cpi_csv(text, CODE_ALL))
    node = _node(hist, "도쿄 23구 CPI 상승률 (전년동월비 %, 전국보다 3주 먼저 나오는 참고 값)", "일본 총무성 통계국 소비자물가지수(도쿄 23구)")
    if node:
        node["kind"] = "참고"
        node["official"] = False   # 참고 줄 — 알림 문턱에 쓰지 않는다(alerts_v2.context.provisional)
    return node


def fetch_cpi_tokyo(log=print):
    try:
        node = build_tokyo_node(_get(TOKYO_CPI_URL).content.decode("cp932"))
        if node:
            log(f"[stat.go.jp] cpi_tokyo_jp: {node['value']}% ({node['period']})")
        return node
    except Exception as e:
        log(f"[stat.go.jp] cpi_tokyo_jp 실패: {e}")
        return None


def find_lfs_stat_inf_id(html):
    """e-Stat 파일 목록 HTML 에서 표 1-a-1(주요 항목) 의 statInfId. 없으면 None."""
    m = re.search(r"1-a-1(?!\d)(.*?)file-download\?statInfId=(\d+)", html, re.S)
    return m.group(2) if m else None


def _xlsx_first_sheet_rows(data):
    """xlsx 바이트 → 첫 시트의 [{열문자: 값}] (표준 라이브러리만)."""
    z = zipfile.ZipFile(io.BytesIO(data))
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), re.S):
            ss.append(html.unescape("".join(re.findall(r"<t[^>]*>([^<]*)</t>", si))))
    sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    rows = []
    for body in re.findall(r"<row\b[^>]*?(?<!/)>(.*?)</row>", sheet, re.S):
        cells = {}
        for col, attr, inner in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', body, re.S):
            v = re.search(r"<v>([^<]*)</v>", inner)
            if v:
                cells[col] = ss[int(v.group(1))] if 't="s"' in attr else v.group(1)
            else:
                t = re.search(r"<t[^>]*>([^<]*)</t>", inner)
                if t:
                    cells[col] = html.unescape(t.group(1))
        rows.append(cells)
    return rows


_ERA = {"昭和": 1925, "平成": 1988, "令和": 2018}


def parse_lfs_unemployment(data):
    """표 1-a-1 xlsx 바이트 → {YYYY-MM-01: 완전실업률 %}. 값이 빈 달(미공표)은 뺀다.
    연도 칸: 1월 행엔 '令和 8年', 2월 행엔 서기 숫자가 온다 — 둘 다 읽는다."""
    rows = _xlsx_first_sheet_rows(data)
    col = next((c for r in rows[:15] for c, v in r.items() if v.startswith("完全失業率")), None)
    if col is None:
        return {}
    out, year = {}, None
    for r in rows:
        a = r.get("A", "").strip()
        if re.fullmatch(r"\d{4}(\.0)?", a):
            year = int(float(a))
        else:
            m = re.match(r"(昭和|平成|令和)\s*(\d+|元)年", a)
            if m:
                year = _ERA[m.group(1)] + (1 if m.group(2) == "元" else int(m.group(2)))
        mm = re.match(r"(\d{1,2})月", r.get("B", ""))
        if not mm or year is None or col not in r:
            continue
        try:
            out[f"{year:04d}-{int(mm.group(1)):02d}-01"] = float(r[col])
        except ValueError:
            pass
    return out


# ---------------- 네트워크 ----------------
def _get(url):
    r = requests.get(url, timeout=40, headers=UA)
    r.raise_for_status()
    return r


def fetch_cpi_jp(log=print):
    """{"all": node, "core": node} 또는 None. 노드는 intl_sources 와 같은 모양."""
    try:
        texts = [_get(u).content.decode("cp932") for u in CPI_URLS]
        res = build_cpi_nodes(texts)
        if not res["all"]:
            return None
        log(f"[stat.go.jp] cpi_jp: {res['all']['value']}% ({res['all']['period']}) "
            f"core {(res['core'] or {}).get('value')}%")
        return res
    except Exception as e:
        log(f"[stat.go.jp] cpi_jp 실패: {e}")
        return None


def fetch_unemployment_jp(log=print):
    """노드 또는 None."""
    try:
        sid = find_lfs_stat_inf_id(_get(LFS_LIST_URL).text)
        if not sid:
            return None
        node = _node(parse_lfs_unemployment(_get(LFS_DL_URL.format(sid)).content), "일본 완전실업률 (%, 계절조정, 총무성)", SRC_LFS)
        if node:
            log(f"[stat.go.jp] unemployment_jp: {node['value']}% ({node['period']})")
        return node
    except Exception as e:
        log(f"[stat.go.jp] unemployment_jp 실패: {e}")
        return None
