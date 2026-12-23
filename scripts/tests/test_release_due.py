"""월간 지표 지연 판정 — 다음 발표 예정일이 지났을 때만 지연."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import data_sla  # noqa: E402


def _state(path, asof, today):
    top, grp, leaf = path.split(".")
    pts = {f"2026-{m:02d}-01": 1.0 + m for m in range(1, int(asof[5:7]) + 1)}
    data = {top: {grp: {leaf: {"value": 1, "as_of": asof, "history": pts}}}}
    h = data_sla.build_health(data, today=today, sources={}, cal_map={}, probe={}, prev_items={})
    return next(i for i in h["items"] if i["path"] == path)["state"]


@pytest.mark.parametrize("path,asof", [("economicIndicators.kr.retail_kr", "2026-10-01"),
                                       ("economicIndicators.us.pce_us", "2026-10-01"),
                                       ("realestate.us.case_shiller_20city", "2026-09-01")])
def test_waiting_for_next_release_is_not_stale(path, asof):
    assert _state(path, asof, date(2026, 12, 23)) == "ok"
    assert _state(path, asof, date(2027, 1, 20)) == "stale"      # 11월분(케이스-실러 10월분)이 나왔어야 할 때


def test_other_monthly_keeps_day_limit():
    assert _state("economicIndicators.us.cpi_us", "2026-10-01", date(2026, 12, 23)) == "stale"
