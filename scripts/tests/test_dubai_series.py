"""두바이유 — 0 칸은 값이 아니다 · 일별과 월평균은 다른 칸 · 등락은 직전 고시일 대비."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import opinet_dubai as od  # noqa: E402


def _html(rows):
    tr = "".join(f"<tr><td>{d}</td>" + "".join(f"<td>{v}</td>" for v in vs) + "</tr>" for d, *vs in rows)
    return f'<tbody id="tbody2">{tr}</tbody>'


class _Resp:
    def __init__(self, text):
        self.content = text.encode("utf-8")

    def raise_for_status(self):
        pass


def test_zero_cell_is_a_gap_not_a_price():
    rows = [("26년11월06일", "80.00", "82.00", "78.00"), ("26년11월09일", "0.00", "83.00", "79.00"), ("26년11월10일", "84.00", "84.50", "80.00")]
    got = od.fetch_opinet_dubai(get=lambda *a, **k: _Resp(_html(rows)))
    assert [r["date"] for r in got["history"]] == ["2026-11-06", "2026-11-10"]
    assert (got["change"], got["base"], got["baseDate"]) == (5.0, 80.0, "2026-11-06")


def test_monthly_rows_leave_the_daily_series():
    monthly = [{"date": "2026-10-01", "close": 90.1}, {"date": "2026-11-01", "close": 91.4}]
    mixed = monthly + [{"date": "2026-11-09", "close": 0.0}, {"date": "2026-12-18", "close": 83.71}]
    got = od.daily_series([{"date": "2026-12-21", "close": 83.51}], mixed, monthly)
    assert got == [{"date": "2026-12-18", "close": 83.71}, {"date": "2026-12-21", "close": 83.51}]
