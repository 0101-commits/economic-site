"""영국 분기 GDP — ONS 직접(S5, 2026-12-03). FRED 보다 한 분기 빠른 데이터셋을 고른다."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import intl_sources as I  # noqa: E402


def _j(*pairs):
    return {"quarters": [{"date": d, "label": d, "value": str(v)} for d, v in pairs]}


def test_parse_quarters_uses_quarter_start_month():
    assert I.parse_ons_quarters(_j(("2026 Q2", 100), ("2026 Q3", 101), ("2026 JUN", 5), ("2026 Q4", "x"))) == \
        [("2026-04", 100.0), ("2026-07", 101.0)]


def test_picks_dataset_with_newest_quarter():
    data = {"pn2": _j(("2026 Q2", 1), ("2026 Q3", 2)), "qna": _j(("2026 Q2", 1)), "ukea": _j(("2026 Q2", 1))}
    got = I.fetch_ons_gdp(get=lambda url: data[url.split("/abmi/")[1].split("/")[0]])
    assert got[-1] == ("2026-07", 2.0)


def test_failed_dataset_is_skipped_and_all_failed_is_empty():
    def get(url):
        if "/pn2/" in url:
            raise RuntimeError("down")
        return _j(("2026 Q2", 7))
    assert I.fetch_ons_gdp(get=get) == [("2026-04", 7.0)]
    def dead(url):
        raise RuntimeError("down")
    assert I.fetch_ons_gdp(get=dead) == []


def test_yoy_from_levels():
    obs = [("2025-07", 100.0), ("2025-10", 101.0), ("2026-01", 102.0), ("2026-04", 103.0), ("2026-07", 105.0)]
    assert I.ons_gdp_yoy(obs) == [("2026-07", 5.0)]
