"""기준가 규칙(scripts/quote_base.py) — 공용 사례. 같은 파일을 Worker · 앱 시험도 읽는다."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import quote_base as qb  # noqa: E402

with open(os.path.join(HERE, "fixtures", "quote_base_cases.json"), encoding="utf-8") as f:
    CASES = json.load(f)


@pytest.mark.parametrize("c", CASES, ids=[c["name"] for c in CASES])
def test_shared_case(c):
    got = qb.from_chart(c["symbol"], c["chart"], c["range"] == "1d")
    assert got["baseDate"] == c["baseDate"]
    if c["base"] is None:
        assert got["base"] is None and got["change"] is None      # 0.0 을 지어내지 않는다
    else:
        assert got["base"] == pytest.approx(c["base"], rel=1e-5)
        assert got["change"] == pytest.approx((got["price"] / c["base"] - 1) * 100, abs=1e-3)
