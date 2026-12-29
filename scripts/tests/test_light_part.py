"""경량 런 몫 파일(parts/light.json) — 뽑아서 다시 얹으면 같은 본이고, 저장이 겹쳐도 서로의 값을 지우지 않는다."""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import merge_newer as M  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")


@pytest.fixture(scope="module")
def real():
    with open(os.path.join(ROOT, "data.json"), encoding="utf-8") as f:
        return json.load(f)


def _light_run(base, at="2099-01-01T10:00:00+09:00"):
    """경량 런이 쓰는 칸만 바꾼 본."""
    d = copy.deepcopy(base)
    for cat, syms in M.LIGHT_OWNED.items():
        for s in syms:
            if s in d.get(cat, {}):
                d[cat][s] = dict(d[cat][s], change=7.77, srcAt=at, as_of="2099-01-01")
    for k in ("stockMovers", "etfMovers", "marketHalts"):
        d[k] = {"new": k}
    d["stockFlows"] = dict(d["stockFlows"], generatedAt=at)
    d["rankingsKr"] = dict(d["rankingsKr"], as_of="2099-01-01")
    d["sources"]["stockMovers"] = "toss new"
    d["lastUpdated"] = at
    return d


def test_part_put_back_on_the_base_is_the_same_document(real):
    light = _light_run(real)
    assert M.with_light(real, M.light_part(light)) == light
    assert len(json.dumps(M.light_part(light), ensure_ascii=False).encode()) < 300_000


def test_light_retry_keeps_what_the_full_run_saved_meanwhile(real):
    light, full = _light_run(real), copy.deepcopy(real)
    light["news"].pop("by", None)          # 저장소의 data.json 이 장중 것(경량 런이 받은 뉴스)이어도 같은 시험이 되게
    full["news"], full["economicIndicators"]["new"] = {"n": 1}, {"x": 1}
    full["indices"]["NIKKEI"] = {"price": 1.0}
    out = M.merge_parts(copy.deepcopy(light), copy.deepcopy(full), M.light_part(light), "light")
    assert out["news"] == {"n": 1} and out["economicIndicators"]["new"] == {"x": 1} and out["indices"]["NIKKEI"] == {"price": 1.0}
    assert out["indices"]["KOSPI"]["change"] == 7.77 and out["stockMovers"] == {"new": "stockMovers"}


def test_full_retry_takes_light_values_even_if_the_merged_file_lost_them(real):
    light, full = _light_run(real), copy.deepcopy(real)
    out = M.merge_parts(copy.deepcopy(full), copy.deepcopy(real), M.light_part(light), "full")     # 원격 합본에는 경량 값이 없다
    assert out["indices"]["SP500"]["change"] == 7.77 and out["stockFlows"]["generatedAt"].startswith("2099")
    assert out["news"] == full["news"]


@pytest.mark.parametrize("this_run", ["light", "full"])
def test_without_a_matching_part_the_old_merge_is_used(real, this_run):
    run, origin = _light_run(real), copy.deepcopy(real)
    part = None if this_run == "full" else dict(M.light_part(real), at="2000-01-01T00:00:00+09:00")
    want = M.merge(copy.deepcopy(run), copy.deepcopy(origin), this_run)
    assert M.merge_parts(copy.deepcopy(run), copy.deepcopy(origin), part, this_run) == want


def test_broken_or_missing_part_file_is_ignored(tmp_path):
    assert M._read_part(str(tmp_path)) is None
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "light.json").write_text("{", encoding="utf-8")
    assert M._read_part(str(tmp_path)) is None


def test_older_light_run_saving_late_does_not_bring_back_old_lists(real):
    old, new = _light_run(real, "2099-01-01T10:00:00+09:00"), _light_run(real, "2099-01-01T10:05:00+09:00")
    new["stockMovers"], new["marketHalts"], new["sources"]["stockMovers"] = {"newer": 1}, {"newer": 2}, "newer"
    out = M.merge_parts(copy.deepcopy(old), copy.deepcopy(new), M.light_part(old), "light")
    assert out["stockMovers"] == {"newer": 1} and out["marketHalts"] == {"newer": 2} and out["sources"]["stockMovers"] == "newer"
