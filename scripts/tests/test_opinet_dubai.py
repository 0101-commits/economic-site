import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import opinet_dubai as o  # noqa: E402

FX = os.path.join(os.path.dirname(__file__), "fixtures", "opinet_glopc.html")
HTML = open(FX, encoding="utf-8").read()


class R:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


def test_parse_usd_ascending():
    p = o.parse_glopc(HTML)
    assert p["Dubai"][-1] == ("2026-12-03", 87.92)
    assert p["Dubai"][-2] == ("2026-12-02", 89.6)
    assert p["Brent"][-1][1] == 92.94 and p["WTI"][-1][1] == 84.36
    assert [d for d, _ in p["Dubai"]] == sorted(d for d, _ in p["Dubai"])


def test_fetch_ok():
    r = o.fetch_opinet_dubai(get=lambda *a, **k: R(HTML.encode()))
    assert r["price"] == 87.92 and r["date"] == "2026-12-03" and r["unofficial"] is True
    assert r["change"] == round((87.92 / 89.6 - 1) * 100, 2)
    assert r["history"][-1] == {"date": "2026-12-03", "close": 87.92}


def test_guards_and_failure():
    bad = HTML.replace("\n87.92\n", "\n60.00\n")  # Brent 92.94 와 15 초과 차이
    assert o.fetch_opinet_dubai(get=lambda *a, **k: R(bad.encode())) is None
    rng = HTML.replace("\n87.92\n", "\n9.00\n")
    assert o.fetch_opinet_dubai(get=lambda *a, **k: R(rng.encode())) is None
    assert o.fetch_opinet_dubai(get=lambda *a, **k: R(b"<html></html>")) is None

    def boom(*a, **k):
        raise RuntimeError("net")
    assert o.fetch_opinet_dubai(get=boom) is None
