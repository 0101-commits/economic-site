"""check_secrets / install_hooks 검사. 실행: python scripts/tests/test_check_secrets.py"""
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import pytest

SCRIPTS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CHECK = os.path.join(SCRIPTS, "check_secrets.py")
INSTALL = os.path.join(SCRIPTS, "install_hooks.py")

# 가짜 값은 조각을 이어 붙여 만든다 (이 파일 자체가 스캔에 걸리지 않도록)
GH = "ghp" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
PEM = "-----BEGIN RSA " + "PRIVATE KEY-----"
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
HEX = "0123456789abcdef" * 2 + "0123"


def repo(files):
    d = tempfile.mkdtemp()
    run = lambda *a, **k: subprocess.run(a, cwd=d, capture_output=True, text=True, **k)
    run("git", "init", "-q")
    for name, body in files.items():
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(body)
    run("git", "add", "-A")
    return d


def check(d, *args):
    return subprocess.run([sys.executable, CHECK, *args], cwd=d, capture_output=True,
                          text=True, encoding="utf-8")


def t_github_token():
    r = check(repo({"a.py": f'T = "{GH}"\n'}))
    assert r.returncode == 1 and "a.py:1" in r.stdout and GH not in r.stdout, r.stdout


def t_pem():
    r = check(repo({"k.txt": f"x\n{PEM}\nabc\n"}))
    assert r.returncode == 1 and "k.txt:2" in r.stdout


def t_aws_and_hex_near_name():
    r = check(repo({"a.py": f'a="{AWS}"\napi_secret = "{HEX}"\n'}))
    assert r.returncode == 1 and "a.py:1" in r.stdout and "a.py:2" in r.stdout


def t_allow_comment():
    r = check(repo({"a.py": f'T = "{GH}"  # secret-ok\n'}))
    assert r.returncode == 0, r.stdout


def t_bot_files_skipped():
    r = check(repo({"data.json": f'{{"token": "{GH}"}}', "bundles/x.json": f'"{GH}"',
                    "node_modules/m/i.js": f'"{GH}"'}))
    assert r.returncode == 0, r.stdout


def t_filename_patterns():
    r = check(repo({"a.key": "x", "b.pem": "x", "동기화키.txt": "x", ".env": "A=1",
                    ".dev.vars": "A=1", ".env.example": "A=", "ok.py": "x=1\n"}))
    assert r.returncode == 1
    for n in ("a.key", "b.pem", "동기화키.txt", ".env", ".dev.vars"):
        assert n in r.stdout, (n, r.stdout)
    assert ".env.example" not in r.stdout and "ok.py" not in r.stdout
    assert check(repo({unicodedata.normalize("NFD", "동기화키.txt"): "x"})).returncode == 1  # 자모로 풀린 이름(맥)


def t_binary_and_clean():
    d = repo({"img.bin": "\0\0" + GH, "ok.py": "token = os.environ['T']\nBearer ${T}\n"})
    assert check(d).returncode == 0


def t_all_flag_and_staged_scope():
    d = repo({"a.py": "x=1\n"})
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"],
                   cwd=d, capture_output=True)
    with open(os.path.join(d, "b.py"), "w") as f:
        f.write(f'T="{GH}"\n')  # 스테이징 안 한 파일
    subprocess.run(["git", "add", "-N", "b.py"], cwd=d)
    assert check(d).returncode == 0  # 기본: 스테이징 대상 아님(-N 은 내용 없음)
    subprocess.run(["git", "add", "b.py"], cwd=d)
    assert check(d, "--all").returncode == 1


def t_renamed_file_is_checked():
    d = repo({"a.py": "x = 1\n" * 30})
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"],
                   cwd=d, capture_output=True)
    subprocess.run(["git", "mv", "a.py", "b.py"], cwd=d)
    with open(os.path.join(d, "b.py"), "a") as f:
        f.write(f'T = "{GH}"\n')
    subprocess.run(["git", "add", "-A"], cwd=d)
    r = check(d)
    assert r.returncode == 1 and "b.py:31" in r.stdout, r.stdout


def t_google_key_and_unquoted_values():
    google = "AIza" + "Sy" + "a1B2c3D4e5F" * 3
    r = check(repo({"a.txt": f"url?key={google}\n", "run.sh": f"export MY_API_KEY={HEX}\n", "c.yml": f"  db_password: {HEX[:24]}\n",
                    "d.sh": f"export TOKEN={HEX}\n", "e.txt": f"PASSWORD: {HEX[:24]}\n"}))
    assert r.returncode == 1 and all(x in r.stdout for x in ("a.txt:1", "run.sh:1", "c.yml:1", "d.sh:1", "e.txt:1")), r.stdout
    assert google not in r.stdout and HEX not in r.stdout
    fine = ("KEY: ${{ secrets.MY_API_KEY_2026_LONG_NAME }}\nTOKEN=$MY_TOKEN_2026_FROM_ENVIRONMENT\ntoken = os.environ.get('T2026')\n"
            "MY_API_KEY=\nkey: noto-sans-kr-static-v1\nkey = make_key_from_value_2026(x)\n")
    r = check(repo({"ok.txt": fine}))
    assert r.returncode == 0, r.stdout


def t_long_line_is_quick():
    import time
    sys.path.insert(0, SCRIPTS)
    import check_secrets
    t0 = time.monotonic()
    assert check_secrets.scan_text("a.js", "a_key=" + "x_key=" * 60000) == []
    assert time.monotonic() - t0 < 5


def t_alert_file_rules():
    """공개 조건 파일에 두지 않기로 한 것은 커밋 전에 막는다."""
    import json
    cfg = lambda **k: json.dumps({"alerts": [], "tracking": {"groups": [{"name": k.pop("name", "관심 ETF")}]}, **k}, ensure_ascii=False)
    assert check(repo({"alerts_config.json": cfg()})).returncode == 0
    for body in (cfg(name="내 보유 ETF"), cfg(encHoldings={"v": 1})):
        r = check(repo({"alerts_config.json": body}))
        assert r.returncode == 1 and "alerts_config.json" in r.stdout, r.stdout
        assert check(repo({"other.json": body})).returncode == 0


def t_install_idempotent_and_append():
    d = repo({"a.py": "x=1\n"})
    hook = os.path.join(d, ".git", "hooks", "pre-commit")
    os.makedirs(os.path.dirname(hook), exist_ok=True)
    with open(hook, "w") as f:
        f.write("#!/bin/sh\necho existing\n")
    for _ in range(2):
        subprocess.run([sys.executable, INSTALL], cwd=d, check=True, capture_output=True)
    body = open(hook, encoding="utf-8").read()
    assert "echo existing" in body and body.count("scripts/check_secrets.py") == 4  # 존재 확인 + python + py + python3 분기
    assert body.count("install_hooks.py 가 추가") == 3  # 검사 세 종류가 한 번씩만(두 번 설치해도)


def hook_run(pythons):
    """설치한 훅을 PATH 에 git · grep 과 pythons 만 두고 돌린다. pythons = {명령 이름: sh 본문}."""
    d = repo({n: f'print("RAN {n}")\n' for n in ("scripts/check_secrets.py", "scripts/check_terms.py",
                                                  "scripts/alerts_v2/check_copy.py")}
             | {"scripts/alerts_v2/compose.py": "x=1\n"})
    subprocess.run([sys.executable, INSTALL], cwd=d, check=True, capture_output=True)
    bin_dir = tempfile.mkdtemp()
    tools = {n: f'exec "{shutil.which(n)}" "$@"' for n in ("git", "grep")}
    for name, body in (tools | pythons).items():
        p = os.path.join(bin_dir, name)
        with open(p, "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(p, 0o755)
    return subprocess.run(["/bin/sh", os.path.join(d, ".git", "hooks", "pre-commit")], cwd=d,
                          env={**os.environ, "PATH": bin_dir}, capture_output=True, text=True, encoding="utf-8")


def t_hook_mac_only_python3():
    if os.name == "nt":
        return  # sh 와 PATH 를 흉내 내는 검사라 Windows 에선 건너뛴다
    r = hook_run({"python3": f'exec "{sys.executable}" "$@"'})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RAN scripts/check_secrets.py" in r.stdout and "RAN scripts/check_terms.py" in r.stdout, r.stdout
    assert "scripts/alerts_v2/check_copy.py" in r.stdout or "건너뜀" in r.stdout, r.stdout
    assert hook_run({"python3": "exit 1"}).returncode != 0  # 검사를 못 돌리면 막는다


def t_hook_windows_py_launcher():
    """python 이 없으면 종전대로 py -3 — python3 이 껍데기(Windows 스토어)든 다른 파이썬이든 쓰지 않는다."""
    if os.name == "nt":
        return
    for python3 in ("exit 49", "echo WRONG"):
        r = hook_run({"python3": python3, "py": f'shift\nexec "{sys.executable}" "$@"'})
        assert r.returncode == 0 and "RAN scripts/check_secrets.py" in r.stdout, r.stdout + r.stderr
        assert "WRONG" not in r.stdout, r.stdout


@pytest.mark.parametrize("name", [n for n in sorted(globals()) if n.startswith("t_")])
def test_all(name):
    globals()[name]()


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("t_"):
            try:
                fn()
                print("통과", name)
            except AssertionError as e:
                fails += 1
                print("실패", name, e)
    sys.exit(1 if fails else 0)
