"""서버에 저장한 관심종목을 공개 파일에 옮기는 작업(pull_alerts_config.py) — 못 받으면 지금 파일을 그대로 둔다."""
import io
import json
import os
import re
import sys
import urllib.error

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import prefs_client  # noqa: E402
import pull_alerts_config as P  # noqa: E402

OLD = {"version": 1, "updatedAt": "2026-09-29T07:26:07.087Z", "settings": {"enabled": True, "defaultLimit": "daily"}, "alerts": [],
       "tracking": {"groups": [{"id": "g_default", "name": "관심 ETF"}], "items": [{"symbol": "360750", "market": "KR", "name": "TIGER 미국S&P500"}]}}
NEW = {**OLD, "updatedAt": "2026-12-29T09:00:00.000Z", "tracking": {**OLD["tracking"], "items": [{"symbol": "005930", "market": "KR", "name": "삼성전자"}]}}


@pytest.fixture
def box(monkeypatch, tmp_path):
    path = tmp_path / "alerts_config.json"
    path.write_text(json.dumps(OLD, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setattr(P, "PATH", str(path))
    monkeypatch.setenv("PUSH_READ_KEY", "fake-read-key")
    seen = []

    def serve(answer):
        def open_(req, timeout=None):
            seen.append((req.full_url, dict(req.header_items())))
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8"))
        monkeypatch.setattr(prefs_client, "_OPENER", type("O", (), {"open": staticmethod(open_)}))
        return P.main()
    return path, seen, serve


def test_saved_list_is_copied(box):
    path, seen, serve = box
    assert serve({"ok": True, "config": NEW}) == 0
    assert json.loads(path.read_text(encoding="utf-8")) == NEW
    assert path.read_text(encoding="utf-8").startswith('{\n  "version": 1,') and "삼성전자" in path.read_text(encoding="utf-8")   # 사람이 읽는 모양 그대로
    url, head = seen[0]
    assert url.endswith("/portfolio") and head["X-push-read-key"] == "fake-read-key"


@pytest.mark.parametrize("answer", [
    {"ok": True, "config": None},                                             # 아직 저장한 적 없음
    {"error": "x"}, [], b"<html>", {"ok": True, "config": "x"}, {"ok": True, "config": {}},
    {"ok": True, "config": {**NEW, "tracking": None}},                        # 관심종목이 빠진 답으로 지우지 않는다
    {"ok": True, "config": {**NEW, "encHoldings": {"iv": "x"}}},              # 보유 정보는 공개 파일에 두지 않는다
    {"ok": True, "config": {**NEW, "alerts": [{"symbol": "005930", "value": 1}]}},   # 알림 조건도 두지 않는다
    urllib.error.HTTPError("u", 503, "x", None, None), OSError("끊김"),
])
def test_anything_else_keeps_the_file(box, answer):
    path, _seen, serve = box
    before = path.read_bytes()
    assert serve(answer) == 0 and path.read_bytes() == before


def test_same_list_is_not_rewritten(box):
    path, _seen, serve = box
    path.write_text(json.dumps(NEW), encoding="utf-8")                         # 값은 같고 모양만 다름
    before = path.read_bytes()
    assert serve({"ok": True, "config": NEW}) == 0 and path.read_bytes() == before


def test_without_key_nothing_is_asked(box, monkeypatch):
    path, seen, serve = box
    monkeypatch.delenv("PUSH_READ_KEY")
    before = path.read_bytes()
    assert serve({"ok": True, "config": NEW}) == 0 and seen == [] and path.read_bytes() == before


def test_hourly_job_pulls_before_reading_and_commits():
    with open(os.path.join(ROOT, ".github", "workflows", "fetch-data.yml"), encoding="utf-8") as f:
        t = f.read()
    step = re.search(r"\n      - name: [^\n]*\n(?:(?!\n      - ).)*pull_alerts_config\.py", t, re.S).group(0)
    assert "env.FETCH_LIGHT != '1'" in step and "continue-on-error: true" in step
    assert re.findall(r"secrets\.(\w+)", step) == ["PUSH_READ_KEY"]
    assert t.index("pull_alerts_config.py") < t.index("run: python scripts/fetch_data.py")
    for name in ("WATCH", "ARTIFACTS"):
        assert "alerts_config.json" in re.search(rf'\n\s+{name}="([^"]+)"', t).group(1).split(), name
