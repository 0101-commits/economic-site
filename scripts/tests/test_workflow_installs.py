"""워크플로의 패키지 설치 · 비밀값 자리 — 글자 검사(오프라인, PyYAML 없이 줄 단위).

설치는 딸린 꾸러미까지 판과 해시를 잠근 파일(scripts/requirements/*.txt)로만, 비밀값이 없는 단계에서 한다.
카카오 · 저장소 비밀값은 그것을 쓰는 단계에만 둔다. 잠금 파일 갱신: python scripts/requirements/lock.py
"""
import glob
import os
import re

import pytest

from test_workflows_have_pytest import WORKFLOWS_DIR, _field, split_steps

REQ = os.path.join(WORKFLOWS_DIR, "..", "..", "scripts", "requirements")


def _text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _wf(name):
    return _text(os.path.join(WORKFLOWS_DIR, name))


def _all():
    return {os.path.basename(p): _text(p) for p in sorted(glob.glob(os.path.join(WORKFLOWS_DIR, "*.yml")))}


def _pins(name):
    return dict(re.findall(r"^([a-z0-9][\w.-]*)==(\S+)", _text(os.path.join(REQ, f"{name}.txt")), re.M))


def _names():
    return sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(REQ, "*.in")))


def test_workflow_files_are_valid_yaml():
    yaml = pytest.importorskip("yaml")
    for name, text in _all().items():
        assert "jobs" in yaml.safe_load(text), name


def test_every_install_uses_a_lock_file():
    seen = 0
    for name, text in _all().items():
        for line in text.splitlines():
            if line.lstrip().startswith("#") or not re.search(r"\bpip\"? install\b", line):
                continue
            seen += 1
            m = re.search(r"--require-hashes -r \"?scripts/requirements/([\w$-]+)\.txt", line)
            assert m, f"{name}: 잠금 파일 밖의 설치 — {line.strip()}"
            assert m.group(1) == "$f" or m.group(1) in _names(), f"{name}: 없는 잠금 파일 {m.group(1)}"
    assert seen >= 15


def test_no_install_next_to_secrets():
    for name, text in _all().items():
        steps = re.split(r"^      - ", text, flags=re.M)[1:]
        for step in steps:
            body = "\n".join(x for x in step.splitlines() if not x.lstrip().startswith("#"))
            assert not (re.search(r"\bpip\"? install\b", body) and "secrets." in body), f"{name}: {step.splitlines()[0]}"


@pytest.mark.parametrize("name", ["stock-alerts.yml", "alerts-v2.yml", "briefing.yml", "fetch-data.yml"])
def test_web_push_waits_for_its_install(name):
    steps = split_steps(_wf(name))
    names = [n for n, _ in steps]
    a, b = names.index("Install web push deps"), names.index("Send web push")
    assert a < b and _field(steps[a][1], "continue-on-error") == "true"
    assert _field(steps[b][1], "if") == _field(steps[a][1], "if") + " && steps.pushdeps.outcome == 'success'"


def test_locks_cover_the_direct_list_with_hashes():
    for name in _names():
        text, pins = _text(os.path.join(REQ, f"{name}.txt")), _pins(name)
        for pkg, ver in re.findall(r"^([\w.-]+)==(\S+)$", _text(os.path.join(REQ, f"{name}.in")), re.M):
            assert pins.get(pkg.lower()) == ver, f"{name}: {pkg}=={ver} 가 잠금 파일과 다르다(lock.py 를 다시 돌릴 것)"
        assert re.search(r"^--only-binary :all:$", text, re.M), f"{name}: 소스 꾸러미를 막는 줄이 없다"
        blocks = re.split(r"^(?=[a-z0-9])", re.sub(r"^(#|--only).*\n", "", text, flags=re.M), flags=re.M)
        assert all("--hash=sha256:" in b for b in blocks if b.strip()), name


def test_locks_agree_on_versions():
    """한 환경에 겹쳐 까는 파일끼리 판이 갈리면 뒤 설치가 앞 판을 바꾼다."""
    seen = {}
    for name in _names():
        for pkg, ver in _pins(name).items():
            assert seen.setdefault(pkg, ver) == ver, f"{pkg}: {seen[pkg]} · {ver}({name})"


def test_lock_python_is_the_full_version():
    """「3.11」만 적으면 3.11.0 으로 읽는다 — 3.11.5 부터 되는 새 판(soupsieve 3.0.2 이후)을 건너뛰고 옛 판을 고른다."""
    lock = re.search(r'"--python-version", "([\d.]+)"', _text(os.path.join(REQ, "lock.py"))).group(1)
    used = {v for t in _all().values() for v in re.findall(r"python-version:\s*'([\d.]+)'", t)}
    assert lock.count(".") == 2 and used == {lock.rsplit(".", 1)[0]}, (lock, used)


@pytest.mark.parametrize("name", ["stock-alerts.yml", "alerts-v2.yml", "fetch-data.yml"])
def test_event_alerts_step_has_no_kakao_values(name):
    """사건 알림은 폰 알림만 보낸다 — 카카오 값과 그 갱신 토큰은 briefing.yml 과 옛 발송 단계(ALERTS_V2 가 1이 아닐 때)만."""
    steps = [(n, "\n".join(ls)) for n, ls in split_steps(_wf(name))]
    v2 = [b for n, b in steps if n.startswith("Alerts v2 —")]
    assert len(v2) == 1 and "run.py --mode" in v2[0]
    for key in ("KAKAO_REST_API_KEY", "KAKAO_REFRESH_TOKEN", "GH_SECRETS_PAT"):
        assert f"secrets.{key}" not in v2[0], key
    for n, b in steps:
        if "secrets.KAKAO_REFRESH_TOKEN" in b:
            assert "vars.ALERTS_V2 != '1'" in b, f"{name}: {n}"


def test_old_kakao_steps_keep_their_values():
    """되돌리기(ALERTS_V2=0)를 하면 옛 발송 단계가 다시 카톡을 보낸다 — 값이 남아 있어야 한다."""
    steps = {n: "\n".join(ls) for n, ls in split_steps(_wf("stock-alerts.yml"))}
    for n in ("Check alerts & send KakaoTalk", "Check market halts & send KakaoTalk (라이브 감지)",
              "Check market swings & send KakaoTalk (급변 속보)"):
        assert "secrets.KAKAO_REFRESH_TOKEN" in steps[n] and "secrets.GH_SECRETS_PAT" in steps[n], n
    assert "secrets.KAKAO_REFRESH_TOKEN" in _wf("briefing.yml")


def test_fonts_are_pinned_and_checked():
    for name, text in _all().items():
        for m in re.finditer(r"raw\.githubusercontent\.com/notofonts/noto-cjk/([^/]+)/", text):
            assert re.fullmatch(r"[0-9a-f]{40}", m.group(1)), name
            assert "sha256sum -c" in text[m.start():m.start() + 700], name


def test_no_token_file_in_the_shared_cache():
    """Actions 캐시는 PR 작업도 읽는다 — 증권사 토큰 파일을 두지 않는다."""
    for name, text in _all().items():
        assert not re.search(r"^\s*path:.*token", text, re.M), name
