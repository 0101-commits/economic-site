"""금융위원회 시세정보 4종(공공데이터포털) → KRX OpenAPI 와 같은 행 모양.

KRX OpenAPI 는 2027-01-29 에 끝난다(2026-12-14 공지). 이 저장소의 KRX 호출은 모두 fetch_data.fetch_krx(표, 날짜) 한 곳을
지나므로, 여기서 금융위 응답의 칸 이름만 KRX 이름으로 바꿔 주면 순위 · 52주 · 등락 종목 수 · 업종 · VKOSPI · 금이 그대로 이어진다.

원천 성질: 기준일 다음 영업일 13시 뒤에 올라온다 — 그 전에는 그날 행이 0건이다(휴장과 구분되지 않으므로 state 로 알린다).
KRX 와 다른 점: 주식 표에 소속부(관리종목 · SPAC)가 없고, 석유는 등락이 없다. 지어내지 않고 비워 둔다.
명세: data.go.kr 15094808 · 15094807 · 15094806 · 15094805 (모두 V3, 이용허락 1유형 = 출처 표시).
"""
BASE = "https://apis.data.go.kr/1160100"
HOST = "apis.data.go.kr"
SOURCE = "금융위원회 시세정보(공공데이터포털)"
PAGE = 1000
MAX_PAGES = 6            # 주식 한 날 약 2,900행 — 여섯 쪽을 넘으면 명세가 바뀐 것이다
SETTLE_DAYS = 5          # 이보다 오래된 평일이 0건이면 휴장으로 본다(그 전에는 아직 안 올라온 날일 수 있다)

_STOCK = {"ISU_NM": "itmsNm", "ISU_CD": "srtnCd", "TDD_CLSPRC": "clpr", "CMPPREVDD_PRC": "vs", "FLUC_RT": "fltRt",
          "TDD_OPNPRC": "mkp", "TDD_HGPRC": "hipr", "TDD_LWPRC": "lopr", "ACC_TRDVOL": "trqu", "ACC_TRDVAL": "trPrc",
          "LIST_SHRS": "lstgStCnt", "MKTCAP": "mrktTotAmt"}
_INDEX = {"IDX_CLSS": "idxCsf", "IDX_NM": "idxNm", "CLSPRC_IDX": "clpr", "CMPPREVDD_IDX": "vs", "FLUC_RT": "fltRt",
          "OPNPRC_IDX": "mkp", "HGPRC_IDX": "hipr", "LWPRC_IDX": "lopr", "ACC_TRDVOL": "trqu", "ACC_TRDVAL": "trPrc"}
_ETF = {**{k: v for k, v in _STOCK.items() if k != "LIST_SHRS"}, "NAV": "nav"}
_GOLD = {k: v for k, v in _STOCK.items() if k not in ("LIST_SHRS", "MKTCAP")}
_OIL = {"ISU_NM": "oilCtg", "TDD_CLSPRC": "wtAvgPrcCptn", "ACC_TRDVOL": "trqu", "ACC_TRDVAL": "trPrc"}

_S, _I = "/GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3", "/GetMarketIndexInfoService_V3"
# KRX 표 → (금융위 경로, 칸 짝, 거르는 칸, 그 칸에 들어 있어야 할 글자)
TABLES = {
    "/sto/stk_bydd_trd": (_S, _STOCK, "mrktCtg", "KOSPI"),
    "/sto/ksq_bydd_trd": (_S, _STOCK, "mrktCtg", "KOSDAQ"),
    "/idx/kospi_dd_trd": (_I + "/getStockMarketIndex_V3", _INDEX, "idxCsf", "KOSPI"),
    "/idx/kosdaq_dd_trd": (_I + "/getStockMarketIndex_V3", _INDEX, "idxCsf", "KOSDAQ"),
    "/idx/drvprod_dd_trd": (_I + "/getDerivationProductMarketIndex_V3", _INDEX, None, None),
    "/etp/etf_bydd_trd": ("/GetSecuritiesProductInfoService_V3/getETFPriceInfo_V3", _ETF, None, None),
    "/gen/gold_bydd_trd": ("/GetGeneralProductInfoService_V3/getGoldPriceInfo_V3", _GOLD, None, None),
    "/gen/oil_bydd_trd": ("/GetGeneralProductInfoService_V3/getOilPriceInfo_V3", _OIL, None, None),
}


class FscError(Exception):
    """받지 못함. denied = 활용신청이나 인증키 문제(같은 런에 다시 물어도 같다)."""

    def __init__(self, why, denied=False):
        super().__init__(why)
        self.denied = denied


def _body(resp):
    """응답 → (행 목록, 전체 수). 200 이어도 내용이 오류면 FscError — 인증 오류는 XML 로 오기도 한다."""
    if resp.status_code in (401, 403):
        raise FscError(f"HTTP {resp.status_code}", denied=True)
    if resp.status_code != 200:
        raise FscError(f"HTTP {resp.status_code}")
    try:
        top = resp.json()
        top = top.get("response", top)
        head, body = top["header"], top.get("body") or {}
    except (ValueError, KeyError, AttributeError, TypeError):
        text = str(getattr(resp, "text", ""))
        denied = any(x in text for x in ("SERVICE_KEY", "SERVICE KEY", "ACCESS_DENIED", "ACCESS DENIED", "NOT_REGISTERED"))
        raise FscError("인증키 오류 응답" if denied else "형식이 다른 응답", denied=denied)
    code = str(head.get("resultCode"))
    if code not in ("00", "0"):
        raise FscError(f"결과 코드 {code}", denied=code in ("20", "30", "31", "32"))
    items = body.get("items") or {}
    rows = items.get("item") if isinstance(items, dict) else items
    rows = [rows] if isinstance(rows, dict) else list(rows or [])
    return rows, int(body.get("totalCount") or 0)


def fetch_day(path, bas_dd, get):
    """한 표의 한 날 전체 행(원래 칸 이름). get(url, params) = 인증키를 붙여 묻는 함수."""
    out = []
    for page in range(1, MAX_PAGES + 1):
        rows, total = _body(get(BASE + path, {"resultType": "json", "numOfRows": PAGE, "pageNo": page, "basDt": bas_dd}))
        if any(str(r.get("basDt")) != bas_dd for r in rows):
            raise FscError("요청한 기준일과 다른 행")
        out += rows
        if len(out) >= total:
            return out
        if not rows:
            break
    raise FscError(f"행이 모자람({len(out)}/{total})")     # 일부만 받은 목록으로 순위를 만들지 않는다


def to_krx(endpoint, rows):
    """금융위 행 → KRX 칸 이름의 행. 없는 칸은 만들지 않는다."""
    _, cols, by, want = TABLES[endpoint]
    out = []
    for r in rows:
        if by and want not in str(r.get(by) or "").upper():
            continue
        row = {"BAS_DD": str(r.get("basDt") or "")}
        row.update({k: r[v] for k, v in cols.items() if r.get(v) not in (None, "")})
        if row.get("ISU_CD"):
            row["ISU_CD"] = str(row["ISU_CD"]).strip().lstrip("A")
        out.append(row)
    return out


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def compare(endpoint, krx_rows, fsc_rows):
    """같은 날 KRX 행과 금융위(KRX 이름으로 바꾼) 행의 대조 → 요약. 이전 전에 칸 뜻과 이름이 같은지 확인하는 근거."""
    index = endpoint.startswith("/idx/")
    key, price = ("IDX_NM", "CLSPRC_IDX") if index else ("ISU_CD", "TDD_CLSPRC")
    if endpoint == "/gen/oil_bydd_trd":
        key = "ISU_NM"
        price = "WT_DIS_AVG_PRC" if not any(r.get(price) for r in krx_rows) else price
    a = {str(r.get(key) or "").strip(): r for r in krx_rows}
    b = {str(r.get(key) or "").strip(): r for r in fsc_rows}
    both = [k for k in a if k in b]
    diff = []
    for k in both:
        x, y = _num(a[k].get(price)), _num(b[k].get("CLSPRC_IDX" if index else "TDD_CLSPRC"))
        if x and (y is None or abs(y - x) > abs(x) * 0.0005):
            diff.append(k)
    return {"krx": len(a), "fsc": len(b), "both": len(both), "priceDiff": len(diff),
            "onlyKrx": sorted(k for k in a if k not in b)[:8], "onlyFsc": sorted(k for k in b if k not in a)[:8],
            "diffKeys": diff[:5]}
