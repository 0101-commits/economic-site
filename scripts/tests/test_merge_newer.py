import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import merge_newer as m

OLD = "2026-09-30T10:08:00+09:00"
NEW = "2026-09-30T10:26:00+09:00"


def base(ts, kospi, extra=None):
    d = {"lastUpdated": ts, "indices": {"KOSPI": {"price": kospi, "change": 0.1}},
         "fx": {}, "commodities": {},
         "history": {"indices": {"KOSPI": [{"date": "2026-09-29", "close": 1.0},
                                           {"date": "2026-09-30", "close": kospi}]}}}
    d.update(extra or {})
    return d


def run(tmp_path, r, o, raw_origin=None):
    rp, op, out = (tmp_path / n for n in ("r.json", "o.json", "out.json"))
    rp.write_text(json.dumps(r), encoding="utf-8")
    op.write_text(raw_origin if raw_origin is not None else json.dumps(o), encoding="utf-8")
    m.main(str(rp), str(op), str(out))
    return json.loads(out.read_text(encoding="utf-8"))


def test_origin_newer_wins(tmp_path):
    r = run(tmp_path, base(OLD, 100), base(NEW, 200))
    assert r["indices"]["KOSPI"]["price"] == 200
    assert r["history"]["indices"]["KOSPI"][-1]["close"] == 200
    assert r["lastUpdated"] == NEW
    meta = json.loads((tmp_path / "data_meta.json").read_text())
    assert meta["lastUpdated"] == NEW


def test_run_newer_wins(tmp_path):
    r = run(tmp_path, base(NEW, 100), base(OLD, 200))
    assert r["indices"]["KOSPI"]["price"] == 100 and r["lastUpdated"] == NEW


def test_missing_symbol_keeps_run(tmp_path):
    o = base(NEW, 200)
    o["indices"] = {}
    r = run(tmp_path, base(OLD, 100), o)
    assert r["indices"]["KOSPI"]["price"] == 100


def test_malformed_origin_unchanged(tmp_path):
    src = base(OLD, 100)
    r = run(tmp_path, src, None, raw_origin="{<<<<")
    assert r == src


def test_snapshot_block_newer_wins(tmp_path):
    r = run(tmp_path, base(NEW, 1, {"stockFlows": {"generatedAt": OLD, "items": [1]}}),
            base(OLD, 1, {"stockFlows": {"generatedAt": NEW, "items": [2]}}))
    assert r["stockFlows"]["items"] == [2]


def test_history_version_keeps_newer_side(tmp_path):
    # 일일 런(origin, history.json 09:07 로 다시 씀) 뒤 18초 만에 경량 런(run, 옛 data.json 으로 시작)이 재시도 병합하면
    # 옛 historyVersion 이 다시 올라가 validate 가 매 런 경고를 냈다(2026-10-05 실측) — 새 쪽을 남긴다.
    HV_OLD, HV_NEW = "2026-10-05T02:24:04+09:00", "2026-10-05T09:07:40+09:00"
    r = run(tmp_path, base(NEW, 100, {"historyVersion": HV_OLD}), base(OLD, 200, {"historyVersion": HV_NEW}))
    assert r["historyVersion"] == HV_NEW
    r = run(tmp_path, base(OLD, 100, {"historyVersion": HV_NEW}), base(NEW, 200, {"historyVersion": HV_OLD}))
    assert r["historyVersion"] == HV_NEW
    r = run(tmp_path, base(NEW, 100, {"historyVersion": HV_NEW}), base(OLD, 200))   # origin 에 없으면 run 것 유지
    assert r["historyVersion"] == HV_NEW


def test_ai_briefing_newer_origin_wins():
    """경량 런(옛 요약) 재시도 병합이 풀 런의 새 AI 요약을 되돌리지 않는다 — 「YYYY-MM-DD HH:MM KST」 꼴도 읽는다."""
    import merge_newer as mn
    run = {"lastUpdated": "2026-10-14T14:30:00+09:00", "aiBriefing": {"generatedAt": "2026-10-14 13:22 KST", "lines": ["옛"]}}
    origin = {"lastUpdated": "2026-10-14T14:25:00+09:00", "aiBriefing": {"generatedAt": "2026-10-14 14:22 KST", "lines": ["새"]}}
    assert mn.merge(run, origin)["aiBriefing"]["lines"] == ["새"]
    run2 = {"aiBriefing": {"generatedAt": "2026-10-14 15:22 KST", "lines": ["더 새"]}}
    assert mn.merge(run2, origin)["aiBriefing"]["lines"] == ["더 새"]


# ── releaseAt(발표 직후 풀 런 깨우기 시각) — 재시도 병합이 메타를 다시 쓸 때 지우지 않는다 ──
REL = ["2026-12-11T22:30:00+09:00", "2026-12-12T08:00:00+09:00"]


def _merge_with_meta(tmp_path, run_meta=None, origin_meta=None):
    rp, op, out = (tmp_path / n for n in ("r.json", "o.json", "out.json"))
    rp.write_text(json.dumps(base(NEW, 100)), encoding="utf-8")
    op.write_text(json.dumps(base(OLD, 200)), encoding="utf-8")
    if origin_meta is not None:        # reset --hard origin/main 뒤 자리에 놓인 원격 메타
        (tmp_path / "data_meta.json").write_text(json.dumps(origin_meta), encoding="utf-8")
    args = [str(rp), str(op), str(out)]
    if run_meta is not None:           # 이번 런 사본(/tmp/data_meta.json.run)
        rm = tmp_path / "data_meta.json.run"
        rm.write_text(json.dumps(run_meta), encoding="utf-8")
        args.append(str(rm))
    m.main(*args)
    return json.loads((tmp_path / "data_meta.json").read_text(encoding="utf-8"))


def test_release_at_from_run_meta_survives_merge(tmp_path):
    meta = _merge_with_meta(tmp_path, run_meta={"lastUpdated": NEW, "bytes": 1, "releaseAt": REL},
                            origin_meta={"lastUpdated": OLD, "bytes": 1, "releaseAt": ["2026-12-01T22:30:00+09:00"]})
    assert meta["releaseAt"] == REL                       # 이번 런 것이 먼저
    assert meta["lastUpdated"] == NEW


def test_release_at_falls_back_to_origin_meta(tmp_path):
    meta = _merge_with_meta(tmp_path, origin_meta={"lastUpdated": OLD, "bytes": 1, "releaseAt": REL})
    assert meta["releaseAt"] == REL


def test_release_at_absent_everywhere_is_not_invented(tmp_path):
    meta = _merge_with_meta(tmp_path)
    assert "releaseAt" not in meta and meta["lastUpdated"] == NEW
    meta = _merge_with_meta(tmp_path, run_meta={"lastUpdated": NEW, "bytes": 1})
    assert "releaseAt" not in meta


def test_empty_release_list_is_kept_as_is(tmp_path):
    """빈 목록도 그 런의 판단(앞으로 깨울 발표 없음)이다 — 원격의 옛 목록으로 되돌리지 않는다."""
    meta = _merge_with_meta(tmp_path, run_meta={"lastUpdated": NEW, "bytes": 1, "releaseAt": []},
                            origin_meta={"lastUpdated": OLD, "bytes": 1, "releaseAt": REL})
    assert meta["releaseAt"] == []


def test_retry_loop_passes_run_meta_to_merge():
    root = os.path.join(os.path.dirname(__file__), "..", "..")
    with open(os.path.join(root, ".github", "workflows", "fetch-data.yml"), encoding="utf-8") as f:
        wf = f.read()
    calls = [ln for ln in wf.splitlines() if "scripts/merge_newer.py" in ln and not ln.strip().startswith("#")]
    assert calls, "재시도 루프에 병합 호출이 없다"
    for ln in calls:
        assert "/tmp/data_meta.json.run" in ln, ln
