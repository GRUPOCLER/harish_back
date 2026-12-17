import json, sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
sys.path.insert(0, str(Path(__file__).parent.parent))
from main import DATA, app

c = TestClient(app)
load = lambda n: json.loads((DATA / n).read_text(encoding="utf-8"))


def test_serves_every_file_and_nothing_else():
    for p in DATA.rglob("*.*"):
        r = c.get("/" + p.relative_to(DATA).as_posix())
        assert r.status_code == 200 and r.content == p.read_bytes()
    for bad in ("/main.py", "/exports/missing.csv", "/exports/..%2Fdata.json", "/..%2Fmain.py"):
        assert c.get(bad).status_code == 404


def test_eva_recalculates():
    """EVA = (RONA - WACC) x average net assets, for reference and historical records."""
    rows = load("data.json")["results"] + [r["candidate_eva"] for r in load("historical.json")["records"]]
    assert len(rows) == 120
    for r in rows:
        wacc = r["weight_debt"] * r["kd_after_tax"] + (1 - r["weight_debt"]) * r["ke"]
        assert r["wacc"] == pytest.approx(wacc)
        assert r["eva"] == pytest.approx((r["rona"] - r["wacc"]) * r["net_assets"], rel=1e-6, abs=1)


def test_betas_recalculate():
    for b in load("faculty_review.json")["betas"]:
        if "beta" not in b:
            continue
        s, i = ([p[k] for p in b["prices"]] for k in ("stock", "benchmark"))
        y, x = ([q / p - 1 for p, q in zip(v, v[1:])] for v in (s, i))
        mx, my = sum(x) / len(x), sum(y) / len(y)
        beta = sum((a - mx) * (d - my) for a, d in zip(x, y)) / sum((a - mx) ** 2 for a in x)
        assert b["beta"] == pytest.approx(beta, abs=1e-6), b["ticker"]
