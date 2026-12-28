"""잠금 파일(*.txt) 새로 만들기 — 직접 쓰는 꾸러미(*.in)에서 딸린 꾸러미까지 판과 해시를 적는다.

    python scripts/requirements/lock.py            # uv 필요(https://docs.astral.sh/uv/)
    python scripts/requirements/lock.py 2026-12-20 # 이 날까지 올라온 판만 쓴다(기본 = 닷새 전)

워크플로는 이 파일들로만 설치한다. 갓 올라온 판은 며칠 묵힌 뒤 쓴다.
"""
import datetime as dt
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 앞 파일의 판을 뒤 파일이 따른다 — 같은 환경에 겹쳐 설치하는 파일끼리 판이 갈리지 않게.
ORDER = ("full-test", "alerts-test", "full", "alerts", "push", "master", "requests")
AGE_DAYS = 5


def main():
    until = sys.argv[1] if len(sys.argv) > 1 else (dt.date.today() - dt.timedelta(days=AGE_DAYS)).isoformat()
    done = []
    for name in ORDER:
        cmd = ["uv", "pip", "compile", f"{name}.in", "-o", f"{name}.txt", "--upgrade", "--generate-hashes", "--no-annotate",
               "--python-version", "3.11.18", "--python-platform", "x86_64-manylinux_2_28", "--only-binary", ":all:", "--emit-build-options",
               "--exclude-newer", until, "--custom-compile-command", "python scripts/requirements/lock.py", "-q"]
        for d in done:
            cmd += ["-c", f"{d}.txt"]
        subprocess.run(cmd, cwd=HERE, check=True)
        done.append(name)
        print(f"{name}.txt")


if __name__ == "__main__":
    main()
