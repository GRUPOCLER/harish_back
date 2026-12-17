# IPADE EVA Analytics - data

Serves the original demo's data: four JSON files (`data/`) and the CSV exports (`data/exports/`), copied unchanged.
This is a fixed snapshot. The connectors that extract the financial filings run in the owner's separate Python platform and are not included.

## Railway
Create a service from this repo and generate its domain. No variables or database are needed.

## Local and tests
```
pip install -r requirements-dev.txt
python serve.py   # http://localhost:8000
pytest            # recalculates EVA, WACC and betas from the data
```
