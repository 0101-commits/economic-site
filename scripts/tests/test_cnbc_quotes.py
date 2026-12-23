"""CNBC 원자재 둘째 원천 — 2026-12-23 실측 모양."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cnbc_quotes as c  # noqa: E402

NOW = datetime(2026, 12, 23, 22, 15, tzinfo=c.KST)


def _q(sym, last, prev, at="2026-12-23T08:10:47.000-0500"):
    return {"symbol": sym, "last": last, "previous_day_closing": prev, "last_time": at}


def _doc(*rows):
    return {"FormattedQuoteResult": {"FormattedQuote": list(rows)}}


def test_parse_values_and_time():
    got = c.parse(_doc(_q("@CC.1", "5,841.00", "5,752.00")), NOW)["Cocoa"]
    assert (got["price"], got["change"], got["base"]) == (5841.0, 1.55, 5752.0)
    assert got["srcAt"] == "2026-12-23T22:10:47+09:00"


def test_parse_drops_unusable():
    assert c.parse(_doc(_q("@RR.1", "19.77", "19.785", "2026-12-22"),                       # 날짜뿐
                        _q("@W.1", "548.5", "547.5", "2026-12-20T08:10:47.000-0500"),       # 묵음
                        _q("@S.1", "UNCH", "1266.5"), _q("@C.1", "443", "0"), _q("@CC.1", "NaN", "5752"), _q("@KC.1", "287", "inf"), _q("@XX.1", "1", "1")), NOW) == {}
    assert c.parse(None, NOW) == {} and c.parse({"FormattedQuoteResult": {}}, NOW) == {}


def test_pick_roll_mismatch_and_gap():
    ng = c.parse(_doc(_q("@NG.1", "3.554", "3.579")), NOW)["NatGas"]
    yahoo = {"price": 3.17, "change": -11.37, "base": 3.579, "baseDate": "2026-12-22"}
    got, why = c.pick(yahoo, ng)
    assert (got["price"], got["change"], got["baseDate"], why) == (3.55, -0.7, "2026-12-22", "월물 어긋남")
    same = {"price": 3.56, "change": -0.53, "base": 3.579}
    assert c.pick(same, ng) == (same, "")                                # 비슷하면 Yahoo 그대로
    other = {"price": 3.17, "change": -11.4, "base": 3.4}
    assert c.pick(other, ng) == (other, "")                              # 전일 종가가 다르면 견줄 수 없다
    assert c.pick(None, ng) == (ng, "Yahoo 빔")
    assert c.pick({"price": 5737, "change": None}, ng)[1] == "Yahoo 빔"
    assert c.pick(yahoo, None) == (yahoo, "")
