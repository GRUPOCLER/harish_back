# IPADE EVA Analytics - API and database

FastAPI + PostgreSQL. Stores users, sessions, the figures that feed the dashboard, and the change history.

On first start it creates the tables, loads the original files from `data/`, and creates the administrator. Later starts never overwrite the database.

## Roles
- **Administrator** (one): edits figures, restores originals, manages users.
- **Viewer**: sees every page and downloads the CSV files.

## Railway
1. Add a PostgreSQL service to the project.
2. Set the variables in `.env.example`. Set `ADMIN_PASSWORD` in Railway, never in this repository.
3. Keep this service private: `harish_front` reaches it through the private network.

Forgotten administrator password: set a new `ADMIN_PASSWORD` and `ADMIN_RESET=1`, deploy, then remove `ADMIN_RESET`.

## Calculations
`engine.py` reproduces the 120 original records. `exports.py` builds the CSV files from the database; with the original data they are byte-identical to the original files. Faculty review, validation issues and the FX schedule are stored documents and are not recalculated.

## Local and tests
```
pip install -r requirements-dev.txt
DATABASE_URL=postgresql://... ADMIN_PASSWORD=... COOKIE_SECURE=0 python serve.py
pytest
```
