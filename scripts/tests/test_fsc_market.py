"""KRX OpenAPI(2027-01-29 종료) 뒤를 잇는 금융위 시세정보 — 칸 짝, 쪽 넘김, 오류 응답, 이어받기(오프라인).

응답 모양은 공공데이터포털 V3 명세(15094805~15094808)의 칸 이름을 따른다.
"""
import os
import sys
from datetime import date, datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch_data as fd  # noqa: E402
import fsc_market as fm  # noqa: E402

DAY = "20261221"


class R:
    def __init__(self, payload=None, code=200, text=""):
        self.payload, self.status_code, self.text = payload, code, text

    def json(self):
        if self.payload is None:
            raise ValueError("not json")
        return self.payload


def ok(rows, total=None):
    return R({"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
                           "body": {"totalCount": len(rows) if total is None else total, "items": {"item": rows}}}})


def stock(name, code, mk, clpr, vs, rt, **kw):
    return {"basDt": DAY, "itmsNm": name, "srtnCd": code, "mrktCtg": mk, "clpr": str(clpr), "vs": str(vs), "fltRt": str(rt),
            "mkp": str(clpr), "hipr": str(clpr), "lopr": str(clpr), "trqu": "1000", "trPrc": "9", "lstgStCnt": "10",
            "mrktTotAmt": str(clpr * 10), **kw}


STOCKS = [stock("가나전자", "000010", "KOSPI", 11000, 1000, "10.00"), stock("다라화학", "000020", "KOSPI", 9000, -1000, "-10.00"),
          stock("마바바이오", "000030", "KOSDAQ", 5000, 0, "0"), stock("코넥스사", "000040", "KONEX", 100, 0, "0")]
INDEX = [{"basDt": DAY, "idxCsf": "KOSPI시리즈", "idxNm": "코스피 200", "clpr": "700.1", "vs": "1", "fltRt": ".14"},
         {"basDt": DAY, "idxCsf": "KOSPI시리즈", "idxNm": "코스피", "clpr": "5290.34", "vs": "139.86", "fltRt": "2.72"}]
DERIV = [{"basDt": DAY, "idxNm": "코스피 200 변동성 추세 추종 지수", "clpr": "55.5", "vs": "0", "fltRt": "0"},
         {"basDt": DAY, "idxNm": "코스피 200 변동성지수", "clpr": "31.2", "vs": "-1", "fltRt": "-3.1"}]


@pytest.fixture
def env(monkeypatch):
    calls = []
    plan = {"getStockPriceInfo_V3": lambda p: ok(STOCKS), "getStockMarketIndex_V3": lambda p: ok(INDEX),
            "getDerivationProductMarketIndex_V3": lambda p: ok(DERIV)}

    def get(url, params, timeout=None):
        op = url.rsplit("/", 1)[1]
        calls.append((op, params["basDt"], params["pageNo"]))
        return plan[op](params) if params["basDt"] == DAY else ok([])

    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 14, 0, tzinfo=tz)

    monkeypatch.setattr(fd, "datetime", Now)
    monkeypatch.setattr(fd, "KRX_API_KEY", "")
    monkeypatch.setattr(fd, "DATA_GO_KR_API_KEY", "p" * 20)
    monkeypatch.setattr(fd, "_KRX_ROWS", {})
    monkeypatch.setattr(fd, "_KRX_DENIED", set())
    monkeypatch.setattr(fd, "_KR_FLOOR", {})
    monkeypatch.setattr(fd, "_data_go_kr_get", get)
    monkeypatch.setattr(fd, "log", lambda *_: None)
    import kind_notices
    monkeypatch.setattr(kind_notices, "admin_names", lambda: frozenset({"다라화학"}))
    return plan, calls


def test_one_answer_fills_both_markets_with_krx_names(env):
    _, calls = env
    rows, day = fd.fetch_krx_latest("/sto/stk_bydd_trd")
    assert day == "2026-12-21" and [r["ISU_NM"] for r in rows] == ["가나전자", "다라화학"]
    kq, _ = fd.fetch_krx_latest("/sto/ksq_bydd_trd")
    assert [r["ISU_CD"] for r in kq] == ["000030"]
    assert [c for c in calls if c[1] == DAY] == [("getStockPriceInfo_V3", DAY, 1)]        # 같은 날을 두 번 묻지 않는다
    p = fd._krx_stock_rows(rows, day, "KOSPI")
    assert p[0]["base"] == 10000 and p[1]["base"] == 10000 and p[0]["mktcap"] == 110000
    assert fd._kr_src("/sto/stk_bydd_trd", day) == fm.SOURCE


def test_admin_issues_stay_out_of_rankings(env):
    rows, day = fd.fetch_krx_latest("/sto/stk_bydd_trd")
    up, down = fd._krx_movers(fd._krx_stock_rows(rows, day, "KOSPI"))
    assert [r["name"] for r in down] == ["가나전자"]


def test_index_picks_the_exact_name_whatever_the_row_order(env):
    assert fd.krx_index("/idx/kospi_dd_trd", "코스피") == {"price": 5290.34, "change": 2.72, "as_of": "2026-12-21"}
    assert fd._vkospi_row_value(fd.fetch_krx("/idx/drvprod_dd_trd", DAY)) == 31.2


def test_oil_has_no_change_and_none_is_made_up(env):
    plan, _ = env
    plan["getOilPriceInfo_V3"] = lambda p: ok([{"basDt": DAY, "oilCtg": "휘발유", "wtAvgPrcCptn": "1650.5"}])
    got = fd.krx_commodity("/gen/oil_bydd_trd", "휘발유")
    assert got["price"] == 1650.5 and got["change"] is None


def test_pages_until_total_and_partial_list_is_refused():
    pages = {1: STOCKS[:2], 2: STOCKS[2:]}
    assert len(fm.fetch_day("/x", DAY, lambda u, p: ok(pages.get(p["pageNo"], []), total=4))) == 4
    with pytest.raises(fm.FscError, match="모자람"):
        fm.fetch_day("/x", DAY, lambda u, p: ok(pages.get(p["pageNo"], []), total=5))


def test_other_day_rows_are_refused():
    with pytest.raises(fm.FscError, match="기준일"):
        fm.fetch_day("/x", "20261218", lambda u, p: ok(STOCKS))


@pytest.mark.parametrize("resp,denied", [
    (R(code=403), True), (R(code=500), False),
    (R(text="<cmmMsgHeader><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"), True),
    (R({"response": {"header": {"resultCode": "30"}, "body": {}}}), True),
    (R({"response": {"header": {"resultCode": "99"}, "body": {}}}), False)])
def test_error_answers(resp, denied):
    with pytest.raises(fm.FscError) as e:
        fm.fetch_day("/x", DAY, lambda u, p: resp)
    assert e.value.denied is denied


def test_denied_table_is_asked_once_per_run(env):
    plan, calls = env
    plan["getStockPriceInfo_V3"] = lambda p: R(code=403)
    assert fd.fetch_krx("/sto/stk_bydd_trd", DAY) is None
    assert fd.fetch_krx("/sto/ksq_bydd_trd", DAY) is None
    assert len(calls) == 1


def test_empty_day_is_holiday_only_when_known(env):
    assert fd.fetch_krx("/sto/stk_bydd_trd", "20261222") is None           # 아직 안 올라온 오늘 — 휴장으로 적지 않는다
    assert ("/sto/stk_bydd_trd", "20261222") not in fd._KRX_ROWS
    assert fd.fetch_krx("/sto/stk_bydd_trd", "20261009") is None           # 한글날
    assert fd._KRX_ROWS[("/sto/stk_bydd_trd", "20261009")] is None


def test_krx_answers_first_and_is_not_called_after_the_end(env, monkeypatch):
    seen = []

    class Q:
        @staticmethod
        def get(url, **kw):
            seen.append(url)
            r = R({"OutBlock_1": [{"ISU_NM": "KRX행"}]})
            r.raise_for_status = lambda: None
            return r

    monkeypatch.setattr(fd, "requests", Q)
    monkeypatch.setattr(fd, "KRX_API_KEY", "k" * 20)
    assert fd.fetch_krx("/sto/stk_bydd_trd", DAY) == [{"ISU_NM": "KRX행"}]
    assert fd._kr_src("/sto/stk_bydd_trd", DAY) == "KRX OpenAPI"
    monkeypatch.setattr(fd, "_KRX_ROWS", {})
    monkeypatch.setattr(fd, "KRX_API_END", date(2026, 12, 21))
    assert fd.fetch_krx("/sto/stk_bydd_trd", DAY)[0]["ISU_NM"] == "가나전자" and len(seen) == 1
    # 종료 전 시험 스위치 — 날짜와 상관없이 KRX 를 부르지 않는다
    monkeypatch.setattr(fd, "_KRX_ROWS", {})
    monkeypatch.setattr(fd, "KRX_API_END", date(2027, 1, 29))
    monkeypatch.setattr(fd, "KRX_API_OFF", True)
    assert fd.fetch_krx("/sto/stk_bydd_trd", DAY)[0]["ISU_NM"] == "가나전자" and len(seen) == 1


def test_daily_check_records_denied_and_matches(env, monkeypatch):
    plan, _ = env
    plan["getStockPriceInfo_V3"] = lambda p: R(code=403)
    now = datetime(2026, 12, 24, 7, 0, tzinfo=fd.KST)
    monkeypatch.setattr(fd, "_krx_api", lambda ep, dd: [{"IDX_NM": "코스피", "CLSPRC_IDX": "5,290.34"},
                                                        {"IDX_NM": "코스피 200", "CLSPRC_IDX": "701.9"}] if "kospi" in ep else None)
    got = fd._fsc_check({}, now)
    assert got["day"] == "2026-12-21" and got["tables"]["/sto/stk_bydd_trd"] == {"error": "HTTP 403"}
    k = got["tables"]["/idx/kospi_dd_trd"]
    assert (k["both"], k["priceDiff"], k["diffKeys"]) == (2, 1, ["코스피 200"])
    assert len(got["denied"]) == 1
    done = {**got, "denied": []}
    assert fd._fsc_check({"diagnostics": {"fscCheck": done}}, now) is done                  # 하루 한 번


def test_admin_list_parser():
    import kind_notices as kn
    page = ("<td class=\"first\"><img alt='코스닥'> 광진실업</a> <img alt='관리종목'/></td>"
            "<td class=\"first\"><img alt='코스닥'> 멀쩡한사</a></td>")
    assert kn.parse_admin(page) == {"광진실업"}
    with pytest.raises(kn.ReadError):
        kn.parse_admin("<html></html>")


def test_older_day_never_replaces_what_the_last_build_had(env):
    today = date(2026, 12, 22)
    fd._kr_floor_set({"marketBreadth": {"kospi": {"as_of": "2026-12-22"}, "kosdaq": {"as_of": "2026-12-21"}}}, today)
    assert fd.fetch_krx_latest("/sto/stk_bydd_trd") == (None, None)            # 직전 빌드가 하루 더 새것 — 보존하게 비운다
    assert fd.fetch_krx_latest("/sto/ksq_bydd_trd")[1] == "2026-12-21"
    fd._kr_floor_set({"marketBreadth": {"kospi": {"as_of": "2027-12-22"}}}, today)
    assert fd._KR_FLOOR == {}                                                 # 앞날 날짜에 묶이지 않는다


def test_blank_change_of_the_exact_index_is_not_replaced_by_another(env):
    plan, _ = env
    plan["getStockMarketIndex_V3"] = lambda p: ok([INDEX[0], {**INDEX[1], "fltRt": ""}])
    assert fd.krx_index("/idx/kospi_dd_trd", "코스피") is None


def test_label_names_the_source_that_answered(env):
    assert fd._kr_label("/idx/kospi_dd_trd") == "KRX OpenAPI"
    fd.fetch_krx_latest("/idx/kospi_dd_trd")
    assert fd._kr_label("/idx/kospi_dd_trd", "/idx/kosdaq_dd_trd") == fm.SOURCE


def test_unpublished_day_is_checked_again(env, monkeypatch):
    monkeypatch.setattr(fd, "_krx_api", lambda ep, dd: None)
    got = fd._fsc_check({}, datetime(2026, 12, 21, 9, 0, tzinfo=fd.KST))       # 월요일 오전 — 금요일 자료가 아직 없다
    assert got["day"] == "2026-12-18" and got["pending"]


def _flaky(monkeypatch, errors):
    """처음 몇 번은 errors 를 차례로 내고 그 뒤로는 답하는 포털. 쉰 초를 돌려준다."""
    waits, left, real = [], list(errors), fd._data_go_kr_get

    def get(url, params, timeout=None):
        if left:
            raise left.pop(0)
        return real(url, params, timeout=timeout)

    monkeypatch.setattr(fd, "_data_go_kr_get", get)
    monkeypatch.setattr(fd._time, "sleep", waits.append)
    return waits


def test_dropped_connection_waits_and_asks_again(env, monkeypatch):
    waits = _flaky(monkeypatch, [fd._requests.exceptions.ConnectionError("dropped")] * 2)
    assert fd._fsc_rows("/idx/kospi_dd_trd", DAY)
    assert waits == [fd.FSC_RETRY_WAIT] * 2


def test_read_timeout_waits_and_asks_again(env, monkeypatch):
    waits = _flaky(monkeypatch, [fd._requests.exceptions.ReadTimeout("no answer"), fd._requests.exceptions.ConnectionError("dropped")])
    assert fd._fsc_rows("/idx/kospi_dd_trd", DAY)                      # 그날 표를 건너뛰지 않는다
    assert waits == [fd.FSC_RETRY_WAIT] * 2


def test_connect_timeout_is_not_waited_for(env, monkeypatch):
    waits = _flaky(monkeypatch, [fd._requests.exceptions.ConnectTimeout("no route")])
    assert fd._fsc_rows("/idx/kospi_dd_trd", DAY) is None
    assert waits == []


def test_waiting_has_a_limit_per_run(env, monkeypatch):
    waits = _flaky(monkeypatch, [fd._requests.exceptions.ConnectionError("dropped")] * 99)
    for _ in range(20):
        with pytest.raises(fd._requests.exceptions.ConnectionError):
            fd._fsc_get("https://apis.data.go.kr/x/getStockMarketIndex_V3", {"basDt": DAY, "pageNo": 1})
    assert len(waits) == fd.FSC_RETRY_MAX
