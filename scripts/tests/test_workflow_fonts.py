"""시험 관문이 도는 런에는 한글 폰트가 있다 — 워크플로 글자 검사(오프라인, PyYAML 없이 줄 단위).

카드 시험(test_v2_brief_wide 등)은 한글 폰트가 없으면 cards._plt 가 RuntimeError 를 낸다. fetch-data 경량 런은 폰트 단계를
`if: env.FETCH_LIGHT != '1'` 로 건너뛰면서 「Run tests」 는 그대로 돌려, 코드가 바뀐 뒤 첫 시험을 경량 런이 맡으면 그 런의
수집이 통째로 빠졌다(2026-12-11 13:00·13:10·14:15Z). 여기서는 「Run tests」 가 도는 조건이면 폰트 단계도 도는지를
조건식을 직접 풀어 본다. 반대로 시험을 건너뛰는 평소 경량 런(통과 마커 적중)은 폰트를 받지 않는지도 본다(경량 런 비용).
실행: python -m pytest scripts/tests/test_workflow_fonts.py
"""
import ast
import os
import re

import pytest

from test_workflows_have_pytest import WORKFLOWS_DIR, _field, split_steps

# 시험 관문(-m "not live_data")을 도는 운영 워크플로
GATED = ("fetch-data.yml", "stock-alerts.yml", "kakao-daily.yml", "briefing.yml", "alerts-v2.yml")


def _eval(cond, env, outputs):
    """GitHub Actions 조건식(이 저장소가 쓰는 꼴: ==, !=, &&, ||, 괄호)을 값으로 푼다. 빈 조건 = 늘 참."""
    if not cond:
        return True
    cond = re.sub(r"^\$\{\{\s*(.*?)\s*\}\}$", r"\1", cond.strip())
    expr = re.sub(r"\benv\.(\w+)", lambda m: repr(env.get(m.group(1), "")), cond)
    expr = re.sub(r"\bsteps\.([\w-]+)\.outputs\.([\w-]+)",
                  lambda m: repr(outputs.get((m.group(1), m.group(2)), "")), expr)
    expr = expr.replace("&&", " and ").replace("||", " or ")
    return bool(_walk(ast.parse(expr, mode="eval").body, cond))


def _walk(node, cond):
    """문자열 비교 · and · or 만 푼다 — 그 밖의 꼴(함수 호출 always() 등)은 이 검사가 모르는 조건이라 실패시킨다."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BoolOp):
        vals = [_walk(v, cond) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
        a, b = _walk(node.left, cond), _walk(node.comparators[0], cond)
        return (a == b) if isinstance(node.ops[0], ast.Eq) else (a != b)
    raise AssertionError(f"풀 수 없는 조건식: {cond}")


def _steps(name):
    with open(os.path.join(WORKFLOWS_DIR, name), encoding="utf-8") as f:
        return split_steps(f.read())


def _outputs(tests_ok_hit, fonts_hit=False):
    """「Run tests」 가 돌 수 있는 상태 — 발송 창 열림 · 중복 발송 마커 없음 · 통과 마커는 인자대로."""
    return {("gate", "proceed"): "true", ("marker", "cache-hit"): "false",
            ("tests-ok", "cache-hit"): "true" if tests_ok_hit else "false",
            ("kofonts", "cache-hit"): "true" if fonts_hit else "false"}


@pytest.mark.parametrize("name", GATED)
@pytest.mark.parametrize("light", ("1", ""))
def test_fonts_are_present_whenever_tests_run(name, light):
    steps = _steps(name)
    env = {"FETCH_LIGHT": light}
    t = next(i for i, (n, _) in enumerate(steps) if n == "Run tests")
    assert _eval(_field(steps[t][1], "if"), env, _outputs(False)), f"{name}: 이 상태에서 Run tests 가 안 돈다 — 검사가 낡았다"
    fonts = [(i, n, ls) for i, (n, ls) in enumerate(steps) if "Korean fonts" in n]
    assert fonts, f"{name}: 한글 폰트 단계가 없다"
    first = fonts[0]
    assert first[0] < t, f"{name}: 첫 한글 폰트 단계(「{first[1]}」)가 Run tests 뒤다"
    assert _eval(_field(first[2], "if"), env, _outputs(False)), (
        f"{name}: FETCH_LIGHT={light!r} 로 시험이 도는 런에 「{first[1]}」 가 안 돈다 — 카드 시험이 한글 폰트 없음으로 실패한다")
    for i, n, ls in fonts[1:]:
        if "download" in n and i < t:           # 캐시가 빗나가면 내려받기 단계가 돈다
            assert _eval(_field(ls, "if"), env, _outputs(False, fonts_hit=False)), f"{name}: 「{n}」 가 캐시 빗나감에 안 돈다"


def test_light_fetch_skips_fonts_when_tests_are_skipped():
    """평소 경량 런(통과 마커 적중 = 시험 건너뜀)은 폰트 캐시를 받지 않는다 — 5분마다 도는 런을 가볍게 둔다."""
    steps = _steps("fetch-data.yml")
    fonts = [ls for n, ls in steps if "Korean fonts" in n]
    assert not any(_eval(_field(ls, "if"), {"FETCH_LIGHT": "1"}, _outputs(True)) for ls in fonts)
    assert all(_eval(_field(fonts[0], "if"), {"FETCH_LIGHT": ""}, _outputs(hit)) for hit in (True, False))   # 풀 런은 늘


def test_marker_restore_precedes_fonts_in_fetch_data():
    """폰트 조건이 통과 마커 출력을 보므로 마커 복원이 폰트 단계보다 앞이어야 한다(뒤면 출력이 비어 늘 「빗나감」으로 읽힌다)."""
    steps = _steps("fetch-data.yml")
    marker = next(i for i, (_n, ls) in enumerate(steps) if _field(ls, "id") == "tests-ok")
    font = next(i for i, (n, _) in enumerate(steps) if "Korean fonts" in n)
    assert marker < font


def test_evaluator_itself():
    assert _eval("env.FETCH_LIGHT != '1'", {"FETCH_LIGHT": "1"}, {}) is False
    assert _eval("env.FETCH_LIGHT != '1' || steps.tests-ok.outputs.cache-hit != 'true'", {"FETCH_LIGHT": "1"},
                 {("tests-ok", "cache-hit"): "false"}) is True
    assert _eval("(env.A != '1' || steps.x.outputs.y == 'true') && steps.k.outputs.cache-hit != 'true'", {"A": "1"},
                 {("x", "y"): "true", ("k", "cache-hit"): "true"}) is False
    assert _eval("", {}, {}) is True
