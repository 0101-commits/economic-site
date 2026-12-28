#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""사이트 숫자 파일의 R2 사본 — 저장소에 올린 뒤 같은 파일을 R2 에도 올린다(GitHub 이 멈추거나 느릴 때 화면이 읽는다).

비밀 셋(R2_ACCOUNT_ID · R2_ACCESS_KEY_ID · R2_SECRET_ACCESS_KEY)이 모두 있을 때만 돈다. 올리는 파일 = 화면이 읽는
목록(cloudflare-pages/_worker.js 의 DATA_FILES · DATA_DIRS), 내용 = 커밋된 것(HEAD). 인자 --changed 면 이 런이 만든 커밋이
바꾼 것만 올린다 — 커밋이 없던 런은 옛 내용으로 새 사본을 덮지 않게 아무것도 안 올린다. 인자가 없으면(풀 런) 버킷 목록을 한 번
읽어 내용이 다른 파일만 올린다. 종전엔 157개를 다 올렸는데 바뀐 것은 14개쯤이었다(2026-12-28 실측). 목록을 못 읽으면 다 올린다.

요금이 나오지 않게(2026-12-23 사용자 지시): R2 무료 한도는 한 달 쓰기 100만 · 읽기 1,000만 · 저장 10GB 다. 이번 달 쓰기 수를
버킷의 _usage-YYYY-MM.json 에 먼저 적고 올리며, 상한(MONTH_PUTS)에 닿거나 수를 확인하지 못하면 올리지 않는다. 읽기는 사이트
앞단만 하는데, Workers 무료 요금제가 하루 10만 요청에서 막아 한 달에 많아야 620만(요청 하나에 최대 두 번)이다.
"""
import concurrent.futures
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.error
import urllib.request

import net_count

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUCKET = "economic-site-data"
MONTH_PUTS = 300_000              # 무료 한도의 30%
MAX_BYTES = 1_000_000_000         # 한 번에 올리는 합계. 무료 저장 한도의 10%


def allowed(root=ROOT):
    """화면이 읽는 숫자 파일(저장소 상대 경로)."""
    with open(os.path.join(root, "cloudflare-pages", "_worker.js"), encoding="utf-8") as f:
        js = f.read()
    pick = lambda n: re.findall(r"'([^']+)'", re.search(rf"const {n} = \[(.*?)\];", js, re.S).group(1))   # noqa: E731
    out = [p for p in pick("DATA_FILES") if os.path.isfile(os.path.join(root, p))]
    for d in pick("DATA_DIRS"):
        for base, _, names in os.walk(os.path.join(root, d)):
            out += [os.path.relpath(os.path.join(base, n), root).replace(os.sep, "/") for n in names if n.endswith(".json")]
    return sorted(out)


def signed(method, host, path, body, key_id, secret, now, region="auto", query=""):
    """AWS 서명 4판 머리(S3 호환). path 는 이미 안전한 글자만 쓴다(우리 파일 이름)."""
    stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    digest = hashlib.sha256(body).hexdigest()
    head = {"host": host, "x-amz-content-sha256": digest, "x-amz-date": stamp}
    names = ";".join(sorted(head))
    canon = "\n".join([method, path, query, *(f"{k}:{head[k]}" for k in sorted(head)), "", names, digest])
    scope = f"{day}/{region}/s3/aws4_request"
    text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canon.encode()).hexdigest()])
    k = ("AWS4" + secret).encode()
    for part in (day, region, "s3", "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, text.encode(), hashlib.sha256).hexdigest()
    head["Authorization"] = f"AWS4-HMAC-SHA256 Credential={key_id}/{scope}, SignedHeaders={names}, Signature={sig}"
    return head


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def changed():
    """이 런이 만든 커밋이 바꾼 파일. 얕은 복제의 끝 커밋(부모 없음 = 받은 그대로)이면 빈 집합."""
    try:
        _git("rev-parse", "--verify", "-q", "HEAD^")
    except subprocess.CalledProcessError:
        return set()
    return set(_git("-c", "core.quotepath=off", "diff", "--name-only", "HEAD^", "HEAD").decode().split())


def _call(method, rel, body, account, key_id, secret, opener=net_count.urlopen):
    host, path = f"{account}.r2.cloudflarestorage.com", f"/{BUCKET}/{urllib.parse.quote(rel)}"
    head = signed(method, host, path, body, key_id, secret, dt.datetime.now(dt.timezone.utc))
    if method == "PUT":
        head["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(f"https://{host}{path}", data=body if method == "PUT" else None, method=method, headers=head)
    with opener(req, timeout=20) as r:
        return r.read() if method == "GET" else True


def stored(env, call=None):
    """버킷에 있는 파일의 {이름: 내용 MD5}. 한 번에 올린 파일의 ETag 는 내용의 MD5 다. 못 읽으면 None(→ 다 올린다)."""
    account, key_id, secret = env
    host, query = f"{account}.r2.cloudflarestorage.com", "list-type=2&max-keys=1000"
    try:
        if call:
            text = call(query)
        else:
            head = signed("GET", host, f"/{BUCKET}", b"", key_id, secret, dt.datetime.now(dt.timezone.utc), query=query)
            with net_count.urlopen(urllib.request.Request(f"https://{host}/{BUCKET}?{query}", headers=head), timeout=20) as r:
                text = r.read().decode("utf-8")
        if "<IsTruncated>false</IsTruncated>" not in text:        # 천 개를 넘거나 다른 응답 — 빠진 파일을 「없음」으로 읽지 않는다
            return None
        out = {}
        for block in re.findall(r"<Contents>(.*?)</Contents>", text, re.S):
            k, e = re.search(r"<Key>(.*?)</Key>", block), re.search(r"<ETag>(?:&quot;|\")?([0-9a-f]{32})(?:&quot;|\")?</ETag>", block)
            if k and e:
                out[k.group(1)] = e.group(1)
        return out
    except Exception as e:                           # noqa: BLE001
        print(f"[r2] 목록을 못 읽어 모두 올린다: {type(e).__name__} {getattr(e, 'code', '')}")
        return None


def differs(files, have):
    """버킷 내용과 다른 파일만. 커밋에 없는 파일은 뺀다 — 하나 때문에 나머지까지 멈추지 않게(2026-12-28 16:15 풀 런이 통째로 멈춤)."""
    out, missing = [], []
    for f in files:
        try:
            body = _git("show", f"HEAD:{f}")
        except subprocess.CalledProcessError:
            missing.append(f)
            continue
        if have.get(f) != hashlib.md5(body, usedforsecurity=False).hexdigest():
            out.append(f)
    if missing:
        print(f"::warning::[r2] 커밋에 없어 건너뜀 {len(missing)}개: {missing[:3]}")
    return out


def put(rel, account, key_id, secret, opener=net_count.urlopen):
    return _call("PUT", rel, _git("show", f"HEAD:{rel}"), account, key_id, secret, opener)


def reserve(n, env, now=None, call=_call):
    """이번 달 쓰기 수에 n(+ 이 기록 1)을 먼저 더해 적는다 → 올려도 되면 True. 상한을 넘거나 수를 모르면 False(올리지 않는다)."""
    name = f"_usage-{(now or dt.datetime.now(dt.timezone.utc)):%Y-%m}.json"
    try:
        try:
            used = json.loads(call("GET", name, b"", *env))["puts"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            used = 0                                  # 이 달 첫 업로드
        total = int(used) + n + 1
        if total > MONTH_PUTS:
            print(f"::warning::[r2] 이번 달 쓰기 {used} — 무료 한도를 지키려고 다음 달까지 올리지 않는다")
            return False
        call("PUT", name, json.dumps({"puts": total}).encode(), *env)
    except Exception as e:                           # noqa: BLE001 — 수를 모르면 올리지 않는다
        print(f"::warning::[r2] 쓰기 수를 확인하지 못해 올리지 않는다: {type(e).__name__} {getattr(e, 'code', '')}")
        return False
    print(f"[r2] 이번 달 쓰기 {total}/{MONTH_PUTS}")
    return True


def main(argv=None):
    env = [os.environ.get(k, "").strip() for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")]
    if not all(env):
        print("[r2] 비밀이 없어 건너뜀")
        return 0
    files = allowed()
    if "--changed" in (sys.argv[1:] if argv is None else argv):
        mine = changed()
        files = [f for f in files if f in mine]
    else:
        have = stored(env)                           # 목록 조회도 쓰기로 세는 요청이라 reserve 의 여유(+1)와 함께 아래에서 센다
        if have is not None:
            total, files = len(files), differs(files, have)
            print(f"[r2] {total}개 가운데 내용이 다른 {len(files)}개")
    if not files:
        print("[r2] 바뀐 파일 없음")
        return 0
    size = sum(os.path.getsize(os.path.join(ROOT, f)) for f in files)
    if size > MAX_BYTES:
        print(f"::warning::[r2] 합계 {size}바이트 — 상한을 넘어 올리지 않는다")
        return 0
    if not reserve(len(files) + 1, env):              # +1 = 목록 조회
        return 0
    bad = {}

    def one(rel):
        try:
            put(rel, *env)
        except Exception as e:                       # noqa: BLE001 — 사본이 빠져도 저장소 본은 이미 올라갔다
            bad[rel] = f"{type(e).__name__} {getattr(e, 'code', '')}".strip()
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(one, files))
    print(f"[r2] {len(files) - len(bad)}/{len(files)} 올림" + (f" · 실패 {sorted(bad.items())[:3]}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
