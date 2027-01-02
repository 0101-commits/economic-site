"""워크플로의 패키지 설치 · 비밀값 자리 — 글자 검사(오프라인, 줄 단위. 알림 단계가 받는 자격과 checkout 은 PyYAML 로 읽는다).

설치는 딸린 꾸러미까지 판과 해시를 잠근 파일(scripts/requirements/*.txt)로만, 비밀값이 없는 단계에서 한다.
카카오 · 저장소 비밀값은 그것을 쓰는 단계에만 둔다. 잠금 파일 갱신: python scripts/requirements/lock.py
"""
import glob
import json
import os
import re

import pytest

from test_workflows_have_pytest import WORKFLOWS_DIR, _field, split_steps

ROOT = os.path.join(WORKFLOWS_DIR, "..", "..")
REQ = os.path.join(ROOT, "scripts", "requirements")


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


def test_server_deploy_tool_is_locked():
    """서버는 main 에 병합하면 `npx wrangler deploy` 로 곧바로 올라간다. 저장소에 정해 둔 것이 없으면 npx 가 그날의 새 판을 받아 배포 열쇠를 맡긴다."""
    want = json.loads(_text(os.path.join(ROOT, "package.json")))["devDependencies"]["wrangler"]
    pkgs = json.loads(_text(os.path.join(ROOT, "package-lock.json")))["packages"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", want), want
    assert pkgs["node_modules/wrangler"]["version"] == want
    assert [k for k, v in pkgs.items() if k and not v.get("integrity")] == []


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


# 알림 단계가 받지 않아야 할 값을 내주는 식: 저장소 자격, 카카오 값과 그 갱신 토큰, github 나 secrets 를 통째로 쓰거나 [ ] 로 고르는 꼴.
GRANT = re.compile(r"(?i)(?<![\w.-])(?:(?:github|secrets)(?!\.\w)|github\.token|secrets\.(?:github_token|gh_secrets_pat|kakao_))")


def _grants(node):
    """값 안의 ${{ }} 식 가운데 GRANT 에 걸리는 것. 식에서 빈칸과 대소문자는 뜻이 없고, '…' 안은 글자일 뿐이다."""
    if isinstance(node, dict):
        return [e for x in node.values() for e in _grants(x)]
    exprs = re.findall(r"\$\{\{(?:'[^']*'|[^'])*?\}\}", str(node))
    return [e for e in exprs if GRANT.search(re.sub(r"'[^']*'|\s", "", e))]


RUN = re.compile(r"\brun\.py")   # dry_run.py 같은 이름은 세지 않는다


def _cmd(step):
    """단계가 돌리는 명령 — 셸 주석 줄은 뺀다."""
    return "\n".join(x for x in str(step.get("run")).splitlines() if not x.lstrip().startswith("#"))


def _rest(node, key):
    return {k: v for k, v in node.items() if k != key}


def grant_problems(text):
    """알림 단계(run.py)가 그 값을 받게 되는 자리들(없으면 []).

    워크플로와 작업에 적은 값(env, defaults, container 등)과 $GITHUB_ENV 에 적은 값은 모든 단계에 들어가므로 함께 본다. 다른 작업과 단계(커밋 등)가 쓰는 자격은 괜찮다."""
    wf = pytest.importorskip("yaml").safe_load(text)
    seen, v2 = [("워크플로 설정", _rest(wf, "jobs"))], []
    for job_id, job in wf["jobs"].items():
        steps = job.get("steps", [])
        v2 += [_cmd(s) for s in steps if str(s.get("name")).startswith("Alerts v2 —")]
        if any(RUN.search(_cmd(s)) for s in steps):
            seen.append((f"작업 {job_id} 의 설정", _rest(job, "steps")))
            seen += [(f"단계 「{s.get('name', '이름 없음')}」", s) for s in steps if RUN.search(_cmd(s)) or re.search(r"(?i)github[_.]env", _cmd(s))]
    out = [f"{where}: {e}" for where, node in seen for e in _grants(node)]
    if len(v2) != 1 or "run.py --mode" not in v2[0]:
        out.append(f"run.py --mode 를 돌리는 「Alerts v2 —」 단계가 하나가 아니다: {v2}")
    return out


@pytest.mark.parametrize("name", ["stock-alerts.yml", "alerts-v2.yml", "fetch-data.yml"])
def test_event_alerts_step_has_no_kakao_values(name):
    """사건 알림은 폰 알림만 보낸다 — 카카오 값과 그 갱신 토큰은 briefing.yml 과 옛 발송 단계(ALERTS_V2 가 1이 아닐 때)만."""
    steps = [(n, "\n".join(ls)) for n, ls in split_steps(_wf(name))]
    for n, b in steps:
        if "secrets.KAKAO_REFRESH_TOKEN" in b:
            assert "vars.ALERTS_V2 != '1'" in b, f"{name}: {n}"
    # 저장소 자격도 넘기지 않는다 — 커밋은 커밋 단계가 올리고, 이슈는 카톡 발송 단계(갱신 실패 알림)만 쓴다.
    found = grant_problems(_wf(name))
    assert not found, f"{name}: " + " / ".join(found)


def checkout_problems(text):
    out = []
    for job in pytest.importorskip("yaml").safe_load(text)["jobs"].values():
        for s in job.get("steps", []):
            kept = (s.get("with") or {}).get("persist-credentials", "없음")
            if str(s.get("uses")).lower().startswith("actions/checkout@") and str(kept).lower() != "false":
                out.append(f"단계 「{s.get('name') or s['uses']}」 의 persist-credentials: {kept}")
    return out


def test_checkout_leaves_no_push_key_on_disk():
    """checkout 은 그냥 두면 올리는 자격을 .git/config 에 남긴다 — 그러면 뒤의 모든 단계가 읽는다."""
    for name, text in _all().items():
        found = checkout_problems(text)
        assert not found, f"{name}: " + " / ".join(found)


# 검사기 자체 — 아무것도 못 잡거나 멀쩡한 고침까지 막지 않는지 지어낸 워크플로로 본다. 해 없는 것(앞선 작업과 커밋 단계의 자격,
# 보통 값을 넘기는 GITHUB_ENV, 주석)은 여기 다 들어 있다.
ALERT = """\
env: {A: 1}
jobs:
  other:
    env: {T: "${{ github.token }}"}
    steps:
      - run: echo
  j:
    steps:
      - run: echo "DAY=1" >> "$GITHUB_ENV"
      - run: python scripts/dry_run.py
        env: {T: "${{ github.token }}"}
      - id: v2
        name: Alerts v2 — x
        env:   # ${{ github.token }} 는 넘기지 않는다
          C: ${{ toJSON(github.event) }}
        run: python run.py --mode light
      - name: Commit
        env:
          T: ${{ github.token }}
        run: |
          # run.py 가 쓴 것만 올린다. $GITHUB_ENV 는 쓰지 않는다
          git push
    env: {B: 1}
"""


def test_grant_checker_accepts_harmless_places():
    assert grant_problems(ALERT) == []


@pytest.mark.parametrize("a,b", [
    ("{A: 1}", '{A: "${{ github.token }}"}'),
    ("{B: 1}", '{B: "${{ secrets.KAKAO_REFRESH_TOKEN }}"}'),
    ("env: {A: 1}", 'defaults: {run: {shell: "env T=${{ github.token }} bash {0}"}}'),
    ("env: {B: 1}", 'container: {image: x, env: {T: "${{ github.token }}"}}'),
    ("python run.py", "T=${{ github.token }} python run.py"),
    ("DAY=1", "T=${{ github.token }}"),
    ('DAY=1" >> "$GITHUB_ENV"', 'T=${{ github.token }}" >> ${{ GitHub.Env }}'),
    ("git push", "python run.py --mode full"),             # 자격이 있는 단계가 run.py 를 돌린다
    ("Alerts v2 —", "Alerts —"),
    ("run.py --mode light", "run.py"),
])
def test_grant_checker_flags_each_place(a, b):
    assert ALERT.count(a) == 1
    assert grant_problems(ALERT.replace(a, b))


@pytest.mark.parametrize("expr,bad", [
    ("GitHub . Token", True), ("github['token']", True), ("toJSON( github )", True), ("format('}}{0}', github.token)", True),
    ("secrets.github_token", True), ("secrets[format('GITHUB_{0}', 'TOKEN')]", True), ("join(secrets.*)", True),
    ("secrets.gh_secrets_pat", True), ("secrets.KAKAO_REST_API_KEY", True), ("github.event_name }}-${{ github.token", True),
    ("github . event_name", False), ("steps.x.outputs.github", False), ("vars.x || 'github.token'", False), ("secrets.PUSH_READ_KEY", False),
])
def test_grant_checker_reads_every_spelling(expr, bad):
    assert bool(grant_problems(ALERT.replace("toJSON(github.event)", expr))) == bad


@pytest.mark.parametrize("step,bad", [
    ('uses: "actions/checkout@v5"', True),
    ("uses: Actions/Checkout@v5\n        with: {persist-credentials: 'true'}", True),
    ("uses: actions/checkout@v5\n        with: {persist-credentials: 'False'}", False),
    ("uses: actions/cache@v5   # uses: actions/checkout@v5", False),
])
def test_checkout_checker(step, bad):
    assert bool(checkout_problems(f"jobs:\n  a:\n    uses: ./b.yml\n  c:\n    steps:\n      - run: echo\n      - {step}\n")) == bad


def test_old_kakao_steps_keep_their_values():
    """되돌리기(ALERTS_V2=0)를 하면 옛 발송 단계가 다시 카톡을 보낸다 — 값이 남아 있어야 한다."""
    steps = {n: "\n".join(ls) for n, ls in split_steps(_wf("stock-alerts.yml"))}
    for n in ("Check alerts & send KakaoTalk", "Check market halts & send KakaoTalk (라이브 감지)",
              "Check market swings & send KakaoTalk (급변 속보)"):
        assert "secrets.KAKAO_REFRESH_TOKEN" in steps[n] and "secrets.PUSH_WRITE_KEY" in steps[n], n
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
