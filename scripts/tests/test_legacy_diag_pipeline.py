# -*- coding: utf-8 -*-
"""옛 화면 시스템 진단(js/app5.js) 「수집 파이프라인」 줄 — 부동산 통계 실패는 시도했다가 실패한 런만(감사 2026-12-12).

매시 풀 런은 월간 묶음을 일부러 건너뛰어(FETCH_MACRO=0, lane) diagnostics.realestate_kr 가
{rone_tried: false, rone_ok: false} 인데, 진단이 rone_ok === false 만 보고 「부동산 통계: 데이터 갱신 실패」라고 했다.
거시 화면의 같은 판정(js/app1.js reMissingHint)은 rone_tried && !rone_ok 다.
진짜 app5.js 를 node vm 에 가짜 전역으로 올려 runDiagnostics() 를 돌린다(망 · 브라우저 없음).
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
APP5 = os.path.join(ROOT, "js", "app5.js")

RUNNER = r"""
const fs = require('fs'), vm = require('vm');
const diag = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = { innerHTML: '' };
const ctx = {
  document: { getElementById: id => (id === 'diagResult' ? out : null), querySelectorAll: () => [] },
  fetch: async () => { throw new Error('offline'); },
  AbortSignal: { timeout: () => undefined },
  _latestDataForIndicators: { diagnostics: diag, history: {} },
  Date, Math, JSON, String, Array, Object, isFinite, Error,
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
ctx.window.runDiagnostics().then(() => {
  const row = out.innerHTML.split('<div class="diag-row">').find(r => r.includes('수집 파이프라인')) || '';
  process.stdout.write(JSON.stringify({ row }));
});
"""


def _pipeline_row(diagnostics):
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node 없음")
    r = subprocess.run([exe, "-e", RUNNER, APP5], input=json.dumps(diagnostics), capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    return json.loads(r.stdout)["row"]


def _re(tried, ok):
    return {"realestate_kr": {"rone_tried": tried, "rone_ok": ok, "ecos_tried": False, "ecos_ok": False,
                              "fred_tried": False, "fred_ok": False}}


def test_skipped_lane_run_is_not_a_failure():
    row = _pipeline_row(_re(False, False))
    assert "부동산" in row and "갱신 실패" not in row
    assert "diag-ic\">✅" in row


def test_tried_and_failed_is_reported():
    row = _pipeline_row(_re(True, False))
    assert "부동산 통계: 데이터 갱신 실패" in row
    assert "diag-ic\">⚠️" in row


def test_tried_and_ok_is_quiet():
    row = _pipeline_row(_re(True, True))
    assert "갱신 실패" not in row
