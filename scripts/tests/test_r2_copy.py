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
