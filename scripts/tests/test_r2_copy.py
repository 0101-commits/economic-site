"""R2 사본 올리기와 서버의 예비 깨우기."""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import outside_watch as O  # noqa: E402
import r2_copy as R  # noqa: E402


def test_signature_matches_the_aws_published_example():
    """AWS 문서 「Signature Calculations for the Authorization Header」 의 GET Bucket Lifecycle 예제 값."""
    now = dt.datetime(2013, 5, 24, tzinfo=dt.timezone.utc)
    h = R.signed("GET", "examplebucket.s3.amazonaws.com", "/", b"", "AKIAIOSFODNN7" + "EXAMPLE",
                 "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY", now, "us-east-1", "lifecycle=")
    assert h["Authorization"].endswith("Signature=fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543")


def test_only_site_files_are_copied_and_nothing_without_secrets(monkeypatch, capsys):
    files = R.allowed()
    assert "data.json" in files and "bundles/home.json" in files
    assert not [f for f in files if f in ("alerts_config.json", "toss_snapshot.json") or not f.endswith(".json")]
    for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(R, "put", lambda *a: 1 / 0)
    assert R.main([]) == 0 and "건너뜀" in capsys.readouterr().out


def test_one_failed_file_does_not_stop_the_rest(monkeypatch, capsys):
    for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "x")
    sent = []

    def put(rel, *a):
        if rel == "data.json":
            raise OSError
        sent.append(rel)
    monkeypatch.setattr(R, "put", put)
    monkeypatch.setattr(R, "reserve", lambda n, env: True)
    assert R.main([]) == 1 and len(sent) == len(R.allowed()) - 1
    assert "data.json" in capsys.readouterr().out


def test_stalled_jobs_are_started_until_they_recover(monkeypatch):
    now, woke = dt.datetime(2026, 12, 23, 11, 0, tzinfo=O.KST), []
    monkeypatch.setattr(O, "CHECKS", {"site": (lambda n: (True, "멈춤"), "사이트"), "wake": (lambda n: (True, "응답 없음"), "깨움"),
                                      "judge": (lambda n: (False, ""), "판정")})
    state = O.run(now, {}, lambda t: True, woke.append)
    O.run(now, state, lambda t: True, woke.append)
    assert woke == ["site", "site"]


def test_wake_request_shape_and_failure():
    got = []

    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    assert O.wake("site", "t", lambda req, timeout: got.append(req) or Ok())
    assert got[0].full_url.endswith("/actions/workflows/fetch-data.yml/dispatches")
    assert json.loads(got[0].data) == {"ref": "main", "inputs": {"light": "true"}}

    def refuse(req, timeout):
        raise OSError
    assert O.wake("judge", "t", refuse) is False


def test_no_settings_means_no_action(monkeypatch):
    monkeypatch.delenv("GH_WAKE_TOKEN", raising=False)
    monkeypatch.delenv("DISCORD_WEBHOOK_SYSTEM", raising=False)
    monkeypatch.setattr(O, "run", lambda *a: 1 / 0)
    assert O.main() is None


def test_only_this_runs_commit_is_sent_and_from_the_commit(monkeypatch, tmp_path):
    import subprocess
    run = lambda *a, cwd: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", *a], cwd=cwd, check=True, capture_output=True)  # noqa: E731
    src, work = tmp_path / "src", tmp_path / "work"
    src.mkdir()
    run("init", "-q", "-b", "main", cwd=src)
    for v in ("1", "2"):
        (src / "data.json").write_text(v)
        run("add", "-A", cwd=src)
        run("commit", "-qm", v, cwd=src)
    run("clone", "-q", "--depth=1", src.as_uri(), str(work), cwd=tmp_path)
    monkeypatch.setattr(R, "ROOT", str(work))
    assert R.changed() == set()                      # 받은 그대로 — 올릴 것이 없다
    (work / "data.json").write_text("3")
    run("commit", "-qam", "3", cwd=work)
    assert R.changed() == {"data.json"}
    (work / "data.json").write_text("not committed")
    sent = []

    class Ok:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    R.put("data.json", "acct", "id", "secret", lambda req, timeout: sent.append(req) or Ok())
    assert sent[0].data == b"3" and sent[0].full_url == "https://acct.r2.cloudflarestorage.com/economic-site-data/data.json"


class _Store:
    """버킷 흉내. fail 이면 GET 이 그 번호로 실패한다."""

    def __init__(self, puts=None, fail=None):
        self.puts, self.fail, self.writes = puts, fail, []

    def __call__(self, method, name, body, *env):
        import urllib.error
        if method == "PUT":
            self.writes.append((name, json.loads(body)["puts"]))
            return True
        if self.fail or self.puts is None:
            raise urllib.error.HTTPError("u", self.fail or 404, "x", {}, None)
        return json.dumps({"puts": self.puts}).encode()


def test_month_count_is_written_before_upload_and_starts_over_each_month():
    now, env = dt.datetime(2026, 12, 23, tzinfo=dt.timezone.utc), ["a", "b", "c"]
    st = _Store()
    assert R.reserve(8, env, now, st) is True and st.writes == [("_usage-2026-12.json", 9)]
    st = _Store(100)
    assert R.reserve(8, env, dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc), st) and st.writes == [("_usage-2027-01.json", 109)]


def test_no_upload_at_the_cap_or_when_the_count_is_unknown():
    env = ["a", "b", "c"]
    for st in (_Store(R.MONTH_PUTS - 8), _Store(5, fail=403), _Store(5, fail=500), _Store("broken")):
        assert R.reserve(8, env, call=st) is False and st.writes == []
    assert R.MONTH_PUTS <= 300_000 and R.MAX_BYTES <= 1_000_000_000


def test_main_sends_nothing_when_not_allowed(monkeypatch):
    for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setattr(R, "put", lambda *a: 1 / 0)
    monkeypatch.setattr(R, "reserve", lambda n, env: False)
    assert R.main([]) == 0
    monkeypatch.setattr(R, "reserve", lambda n, env: True)
    monkeypatch.setattr(R, "MAX_BYTES", 1)
    assert R.main([]) == 0


def _listing(items, truncated="false"):
    rows = "".join(f"<Contents><Key>{k}</Key><ETag>&quot;{e}&quot;</ETag></Contents>" for k, e in items.items())
    return f"<ListBucketResult><IsTruncated>{truncated}</IsTruncated>{rows}</ListBucketResult>"


def test_full_run_uploads_only_files_whose_content_differs(monkeypatch, capsys):
    import hashlib
    for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "x")
    files, sent, counted = R.allowed()[:4], [], []
    body = {f: f.encode() for f in files}
    have = {files[0]: hashlib.md5(body[files[0]]).hexdigest(), files[1]: "0" * 32, files[2]: hashlib.md5(body[files[2]]).hexdigest()}
    monkeypatch.setattr(R, "allowed", lambda: files)
    monkeypatch.setattr(R, "_git", lambda *a: body[a[1].split(":", 1)[1]])
    listed, real = _listing(have), R.stored
    monkeypatch.setattr(R, "stored", lambda env: real(env, lambda q: listed))
    monkeypatch.setattr(R, "put", lambda rel, *a: sent.append(rel))
    monkeypatch.setattr(R, "reserve", lambda n, env: counted.append(n) or True)
    assert R.main([]) == 0 and sorted(sent) == sorted([files[1], files[3]]) and counted == [3]     # 다른 것 + 새 것, 목록 조회 1


def test_unreadable_or_cut_listing_means_upload_everything():
    assert R.stored(["a", "b", "c"], lambda q: _listing({"x": "0" * 32}, "true")) is None

    def down(q):
        raise OSError
    assert R.stored(["a", "b", "c"], down) is None


def test_differs_skips_uncommitted_file_and_keeps_going(monkeypatch):
    def git(*a):
        if a[1].endswith("없음.json"):
            raise R.subprocess.CalledProcessError(128, a)
        return b"new"
    monkeypatch.setattr(R, "_git", git)
    assert R.differs(["events/history/없음.json", "data.json"], {"data.json": "0" * 32}) == ["data.json"]
