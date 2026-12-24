"""npm 스크립트의 파이썬 실행: 맥에는 python 이 없고 python3 만 있다. Windows 는 종전대로 python."""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def test_no_npm_script_calls_python_directly():
    with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as f:
        scripts = json.load(f)["scripts"]
    assert [k for k, v in scripts.items() if v.startswith(("python ", "python3 "))] == []


@pytest.mark.skipif(os.name == "nt" or not shutil.which("node"), reason="sh 로 가짜 파이썬을 만드는 검사 · node 필요")
@pytest.mark.parametrize("platform,expected", [("darwin", "python3"), ("win32", "python")])
def test_runner_picks_python_by_platform(tmp_path, platform, expected):
    names = ["python3"] if platform == "darwin" else ["python", "python3"]
    for name in names:
        p = tmp_path / name
        p.write_text(f'#!/bin/sh\necho {name} "$@"\nexit 3\n', encoding="utf-8")
        p.chmod(0o755)
    if platform == "win32":                                    # cmd.exe /d /s /c "명령" 흉내 — 안 감싼 특수문자가 있으면 실패
        (tmp_path / "cmd.py").write_text(r"""import re, shlex, subprocess, sys
line = sys.argv[4][1:-1]
if re.search(r'[&|<>]', re.sub(r'\^.|"[^"]*"', '', line)):
    sys.exit("cmd 가 명령을 둘로 가른다: " + line)
sys.exit(subprocess.run(shlex.split(re.sub(r'\^(.)', r'\1', line))).returncode)
""", encoding="utf-8")
        p = tmp_path / "cmd.exe"
        p.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tmp_path}/cmd.py" "$@"\n', encoding="utf-8")
        p.chmod(0o755)
    patch = f'data:text/javascript,Object.defineProperty(process,"platform",{{value:"{platform}"}})'
    r = subprocess.run([shutil.which("node"), "--import", patch, os.path.join(ROOT, "scripts", "py.mjs"),
                        "scripts/check_seed_classes.py", "--root", "a b", "R&D"],
                       cwd=ROOT, env={**{k: v for k, v in os.environ.items() if k.lower() != "comspec"}, "PATH": str(tmp_path)}, capture_output=True, text=True)
    assert r.stdout.strip() == f"{expected} scripts/check_seed_classes.py --root a b R&D", r.stdout + r.stderr
    assert r.returncode == 3                                   # 실패 코드는 그대로 넘긴다
