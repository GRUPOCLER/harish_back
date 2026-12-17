"""IPADE EVA Analytics data service: serves the dashboard JSON files and the CSV exports."""
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse

DATA = Path(__file__).parent / "data"
# Closed list: only files present in data/ at startup are served
JSON = {p.name: p for p in DATA.glob("*.json")}
CSV = {p.name: p for p in (DATA / "exports").glob("*.csv")}

app = FastAPI(title="IPADE EVA Analytics - data", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.get("/health")
def health():
    return {"status": "ok", "json": len(JSON), "csv": len(CSV)}


@app.get("/exports/{name}")
def export_file(name: str):
    if name not in CSV:
        raise HTTPException(404)
    return FileResponse(CSV[name], media_type="text/csv", headers={"Cache-Control": "no-cache"})


@app.get("/{name}")
def data_file(name: str):
    if name not in JSON:
        raise HTTPException(404)
    return FileResponse(JSON[name], media_type="application/json", headers={"Cache-Control": "no-cache"})
