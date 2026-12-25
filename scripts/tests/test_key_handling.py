"""열쇠와 토큰을 다루는 자리 — 주소 · 로그 · 파일 · 넘겨진 요청에 싣지 않는다(오프라인, 가짜 응답)."""
import io
import json
import os
import stat
import sys
import tarfile
import types

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

FAKE = "k" + "0" * 11


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._body


def test_gemini_key_travels_in_a_header(monkeypatch):
    import mer_extract as X
    seen = {}

    def post(url, **kw):
        seen.update(kw, url=url)
        return Resp(body={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    monkeypatch.setattr(X, "GEMINI_KEY", FAKE)
    monkeypatch.setattr(X.requests, "post", post)
    assert X._gemini_once("m", "p") == "ok"
    assert FAKE not in seen["url"] and not seen.get("params")
    assert seen["headers"]["x-goog-api-key"] == FAKE


@pytest.mark.skipif(os.name == "nt", reason="윈도우는 폴더 권한을 따른다")
def test_toss_token_file_is_private(monkeypatch, tmp_path):
    import toss_api as T
    p = tmp_path / "toss_token_cache.json"
    p.write_text("{}")
    os.chmod(p, 0o644)                                         # 전에 만든 파일도 좁힌다
    monkeypatch.setattr(T, "_TOKEN_CACHE", str(p))
    monkeypatch.setattr(T, "CLIENT_ID", "c")
    T._token_cache_write("v", 9e12)
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert T._token_cache_read() == ("v", 9e12)
    with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
        assert "toss_token_cache.json" in f.read().split()


def test_kis_token_file_keeps_no_part_of_the_app_key(monkeypatch, tmp_path):
    import fetch_data as F
    key = "Ab" + "9x" * 17
    monkeypatch.setattr(F, "KIS_APP_KEY", key)
    monkeypatch.setattr(F, "KIS_TOKEN_FILE", str(tmp_path / "t.json"))
    F._save_kis_token_to_file("tok", 9e12)
    text = (tmp_path / "t.json").read_text(encoding="utf-8")
    assert key[:4] not in text and key[-4:] not in text
    assert F._load_kis_token_from_file()["token"] == "tok"
    monkeypatch.setattr(F, "KIS_APP_KEY", key + "z")
    assert F._load_kis_token_from_file() is None


@pytest.mark.parametrize("login,made", [("someone", 1), ("github-actions[bot]", 0)])
def test_token_notice_is_skipped_only_for_our_own_issue(monkeypatch, login, made):
    import notify_discord
    import send_kakao_digest as S
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(S, "_http_get", lambda *_a, **_k: (200, [{"title": "T", "user": {"login": login}}]))
    posted = []

    class R(io.BytesIO):
        status = 201
    monkeypatch.setattr(S.urllib.request, "urlopen", lambda req, timeout=0: posted.append(req) or R())
    monkeypatch.setattr(notify_discord, "system", lambda *_a, **_k: True)
    S._gh_issue_notify("T", "본문")
    assert len(posted) == made


def test_push_requests_do_not_follow_a_moved_address(monkeypatch, tmp_path, capsys):
    import send_push as sp
    seen = []

    def moved(url, **kw):
        seen.append(kw.get("allow_redirects"))
        return Resp(302, {"users": [], "subs": []})
    monkeypatch.setattr(sp.requests, "get", moved)
    assert sp._fetch_users("https://w.test", {"X-Push-Read-Key": "rk"}) == (None, None)
    assert seen == [False, False]


def test_snapshot_requests_do_not_follow_a_moved_address(monkeypatch):
    import requests

    import master_snapshot as M
    seen = []

    def moved(url, **kw):
        seen.append(kw.get("allow_redirects", True))
        return Resp(302)
    monkeypatch.setattr(requests, "get", moved)
    monkeypatch.setattr(requests, "put", moved)
    with pytest.raises(Exception):
        M.http_get_json("https://w.test/hold/owner", {"X-Push-Read-Key": "rk"})
    with pytest.raises(Exception):
        M.http_put_json("https://w.test/snaps/owner", {"X-Push-Write-Key": "wk"}, {})
    assert seen == [False, False]


def test_unpacking_stays_inside_the_folder(monkeypatch, tmp_path):
    import vendor_seed_css as V
    dest = tmp_path / "d"
    dest.mkdir()

    def pack(cmd, cwd, **_k):
        with tarfile.open(os.path.join(cwd, "p.tgz"), "w:gz") as tf:
            body = json.dumps({"version": V.VERSION}).encode()
            for name in ("package/package.json", "../outside.txt"):
                info = tarfile.TarInfo(name)
                info.size = len(body)
                tf.addfile(info, io.BytesIO(body))
        return types.SimpleNamespace(returncode=0)
    monkeypatch.setattr(V.shutil, "which", lambda _n: "npm")
    monkeypatch.setattr(V.subprocess, "run", pack)
    # 파이썬 3.14 부터는 기본값이 막는다 — 낮은 판에서도 막히는지 본다
    monkeypatch.setattr(tarfile.TarFile, "extraction_filter", staticmethod(tarfile.fully_trusted_filter), raising=False)
    with pytest.raises(tarfile.FilterError):
        V.npm_pack(str(dest))
    assert not (tmp_path / "outside.txt").exists()
