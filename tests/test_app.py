import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mktemp(suffix=".db"))
os.environ.update(ADMIN_USERNAME="Adm", ADMIN_PASSWORD="test-password-1", COOKIE_SECURE="0")
sys.path.insert(0, str(ROOT))
import pytest
from fastapi.testclient import TestClient
import auth
import engine as calc
from main import app

ORIGINAL = {p.name: p for p in (ROOT / "tests/original/exports").glob("*.csv")}
load = lambda n: json.loads((ROOT / "data" / n).read_text(encoding="utf-8"))
FILES = ("data.json", "historical.json", "fx_rates.json", "faculty_review.json")


@pytest.fixture(scope="module")
def server():
    with TestClient(app):
        yield


def client(username=None, password="test-password-1"):
    c = TestClient(app)
    if username:
        r = c.post("/api/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
    return c


def test_engine_matches_every_original_record():
    d, h = load("data.json")["results"], load("historical.json")["records"]
    rows = [(x["inputs"]["financial"], x["inputs"]["market"], x["market"], x) for x in d] + [(x["financial"], x["market_inputs"], x["market_name"], x["candidate_eva"]) for x in h]
    assert len(rows) == 120
    for f, m, market, expected in rows:
        r = calc.calculate({k: v["value"] for k, v in f.items()}, {k: v["value"] for k, v in m.items()}, market)
        for k in ("eva", "rona", "wacc", "roe", "ke", "kd", "net_assets", "nopat", "tax_rate"):
            assert r[k] == pytest.approx(expected[k], rel=1e-9)


def test_everything_needs_a_session(server):
    c = client()
    for r in app.routes:
        for m in (r.methods or set()) - {"HEAD", "OPTIONS"}:
            if r.path not in ("/health", "/api/login"):
                p = r.path.replace("{ticker}", "AC").replace("{year}", "2025").replace("{user_id}", "1").replace("{name}", "x.csv")
                assert c.request(m, p).status_code == 401, (m, p)


def test_page_and_exports_equal_the_original(server):
    c = client("adm")
    for n in FILES:
        assert c.get("/" + n).json() == load(n)
        assert list(c.get("/" + n).json()) == list(load(n))
    assert len(ORIGINAL) == 11
    for n, p in ORIGINAL.items():
        assert c.get("/exports/" + n).content == p.read_bytes(), n
    assert c.get("/exports/other.csv").status_code == 404


def test_viewer_only_views(server):
    a = client("Adm")
    u = a.post("/api/users", json={"username": "Ana", "name": "Ana", "password": "viewer-pass-1"})
    assert u.status_code == 201 and u.json()["role"] == "viewer"
    assert a.post("/api/users", json={"username": "ana", "password": "viewer-pass-1"}).status_code == 409
    assert a.post("/api/users", json={"username": "b2", "password": "short"}).status_code == 422
    assert a.post("/api/users", json={"username": "b2", "password": "viewer-pass-1", "role": "admin"}).status_code == 422
    v, url = client("ana", "viewer-pass-1"), f"/api/users/{u.json()['id']}"
    assert v.get("/data.json").status_code == 200
    body = {"financial": {"ebit": 1}, "source": "x", "reason": "x"}
    for m, p, j in (("GET", "/api/users", None), ("POST", "/api/users", {"username": "zz", "password": "viewer-pass-1"}), ("PATCH", url, {"active": True}), ("DELETE", url, None),
                    ("GET", "/api/changes", None), ("PUT", "/api/records/AC/2025", body), ("POST", "/api/records/AC/2025/restore", None)):
        assert v.request(m, p, json=j).status_code == 403, p
    assert a.patch(url, json={"active": False}).status_code == 200
    assert v.get("/data.json").status_code == 401
    assert client().post("/api/login", json={"username": "ana", "password": "viewer-pass-1"}).status_code == 401
    a.patch(url, json={"active": True, "password": "viewer-pass-2"})
    v = client("ana", "viewer-pass-2")
    assert v.post("/api/password", json={"current": "bad", "new": "viewer-pass-3"}).status_code == 400
    assert v.post("/api/password", json={"current": "viewer-pass-2", "new": "viewer-pass-3"}).status_code == 200
    assert a.delete(url).status_code == 200 and v.get("/api/me").status_code == 401
    own = a.get("/api/me").json()["id"]
    assert a.delete(f"/api/users/{own}").status_code == 400
    assert a.post("/api/users", json={"username": "x9", "password": "viewer-pass-1"}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


@pytest.mark.parametrize("ticker,year,file", [("AC", 2025, "data.json"), ("CEMEX", 2022, "historical.json")])
def test_edit_recalculates_and_restores(server, ticker, year, file):
    a, url = client("Adm"), f"/api/records/{ticker}/{year}"
    def row():
        d = a.get("/" + file).json()
        return next(r for r in d.get("results", d.get("records")) if (r["ticker"], r["year"]) == (ticker, year))
    first = row()
    inputs = first["inputs"]["financial"] if "inputs" in first else first["financial"]
    ebit = inputs["ebit"]["value"] * 1.1
    edit = {"financial": {"ebit": ebit}, "market": {"beta": 0.9}, "source": "Audited report p.10", "reason": "Correction"}
    p = a.put(url, json={**edit, "preview": True}).json()
    assert row() == first and p["before"] != p["after"]
    assert a.put(url, json={**edit, "source": ""}).status_code == 400
    assert a.put(url, json={"market": {"apply_crp": 0.5}, "source": "x", "reason": "x"}).status_code == 400
    assert a.put(url, json={"financial": {"total_assets": 0, "book_equity": -9e15}, "source": "x", "reason": "x"}).status_code == 400
    assert a.put(url, json=edit).json()["after"] == p["after"]
    new = row()
    assert (new.get("candidate_eva") or new)["eva"] == p["after"] and "Edited" in new["status"]
    assert f"{p['after'] / 1e6:.3f}"[:-2] in a.get(f"/exports/IPADE_EVA_Results_{year}.csv").text
    log = a.get("/api/changes").json()
    assert {"ebit", "beta"} <= {x["field"] for x in log if x["subject"] == f"{ticker} {year}"}
    assert a.post(url + "/restore").status_code == 200 and row() == first


def test_sign_in_is_rate_limited(server):
    c = client()
    codes = [c.post("/api/login", json={"username": "nobody", "password": "x"}).status_code for _ in range(9)]
    assert codes == [401] * 8 + [429]
    auth._failures.clear()
