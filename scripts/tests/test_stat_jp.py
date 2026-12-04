"""stat_jp 파서 시험 (오프라인 — 저장해 둔 작은 견본만 쓴다)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import stat_jp as sj  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _txt(n):
    with open(os.path.join(FIX, n), encoding="utf-8") as f:
        return f.read()


def test_parse_cpi_by_code():
    idx = sj.parse_cpi_csv(_txt("stat_jp_zmi2025_trim.csv"), "0001")
    assert idx["2026-10-01"] == 103.052 and idx["2025-10-01"] == 100.708
    assert sj.parse_cpi_csv(_txt("stat_jp_zmi2025_trim.csv"), "9999") == {}


def test_build_cpi_nodes_all_and_core():
    n = sj.build_cpi_nodes([_txt("stat_jp_zmi2020_trim.csv"), _txt("stat_jp_zmi2025_trim.csv")])
    assert n["all"]["value"] == 2.3 and n["all"]["period"] == "2026-10-01"
    assert n["core"]["value"] == 2.2
    assert set(n["all"]) == {"value", "period", "desc", "source", "history"}
    assert n["all"]["history"]["2026-10-01"] == 2.3


def test_yoy_uses_same_month_prior_year():
    assert sj.yoy_from_index({"2025-03-01": 100.0, "2026-03-01": 102.0, "2026-05-01": 5.0}) == {"2026-03-01": 2.0}


def test_find_lfs_id():
    assert sj.find_lfs_stat_inf_id(_txt("stat_jp_estat_list.html")) == "000031831358"
    assert sj.find_lfs_stat_inf_id("<html></html>") is None


def test_parse_lfs_xlsx():
    with open(os.path.join(FIX, "stat_jp_lt01_a10_trim.xlsx"), "rb") as f:
        h = sj.parse_lfs_unemployment(f.read())
    assert h["2025-01-01"] == 2.5 and h["2026-01-01"] == 2.7 and h["2026-10-01"] == 2.4
    assert "2026-11-01" not in h


def test_fetch_never_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("net")
    monkeypatch.setattr(sj.requests, "get", boom)
    assert sj.fetch_cpi_jp(log=lambda *_: None) is None
    assert sj.fetch_unemployment_jp(log=lambda *_: None) is None
