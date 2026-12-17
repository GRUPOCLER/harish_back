"""IPADE EVA Analytics API: sign-in, users, and the data that feeds the dashboard."""
import copy
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, select, text
import engine as calc
import exports
from auth import COOKIE, HOURS, MIN_PASSWORD, SECURE, admin, check_password, create_admin, current_user, digest, hash_password, session, sign_in
from db import Base, Change, Login, Record, Session, User, document, engine, now, records, seed


@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    with Session() as s:
        seed(s)
        create_admin(s)
        s.commit()
    yield


app = FastAPI(title="IPADE EVA Analytics", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)

Password = Annotated[str, StringConstraints(min_length=MIN_PASSWORD, max_length=200)]
Username = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._@-]{2,60}$")]
Text120 = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginIn(In):
    username: Annotated[str, StringConstraints(max_length=60)]
    password: Annotated[str, StringConstraints(max_length=200)]


class PasswordIn(In):
    current: Annotated[str, StringConstraints(max_length=200)]
    new: Password


class NewUser(In):
    username: Username
    name: Text120 = ""
    password: Password


class EditUser(In):
    name: Text120 | None = None
    active: bool | None = None
    password: Password | None = None


class EditRecord(In):
    financial: dict[Literal[calc.FINANCIAL], Annotated[float, Field(allow_inf_nan=False, ge=-1e16, le=1e16)]] = {}
    market: dict[Literal[calc.MARKET], Annotated[float, Field(allow_inf_nan=False, ge=-10, le=1e16)]] = {}
    source: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    preview: bool = False


def log(s, who, subject, field, before, after, reason=""):
    s.add(Change(username=who.username, subject=subject, field=field, before=None if before is None else str(before), after=None if after is None else str(after), reason=reason))


def public(u):
    return {"id": u.id, "username": u.username, "name": u.name, "role": u.role, "active": u.active, "last_login": u.last_login}


# ---- Session ----
@app.get("/health")
def health():
    with Session() as s:
        s.execute(text("select 1"))
    return {"status": "ok"}


@app.post("/api/login")
def login(b: LoginIn, request: Request, response: Response, s=Depends(session)):
    u, token = sign_in(s, b.username, b.password, request.headers.get("x-client-address", ""))
    response.set_cookie(COOKIE, token, max_age=HOURS * 3600, httponly=True, secure=SECURE, samesite="lax", path="/")
    return public(u)


@app.post("/api/logout")
def logout(response: Response, s=Depends(session), u: User = Depends(current_user), eva_session: str = Cookie()):
    s.execute(delete(Login).where(Login.token == digest(eva_session)))
    s.commit()
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=SECURE, samesite="lax")
    return {"ok": True}


@app.get("/api/me")
def me(u: User = Depends(current_user)):
    return public(u)


@app.post("/api/password")
def change_password(b: PasswordIn, s=Depends(session), u: User = Depends(current_user), eva_session: str = Cookie()):
    if not check_password(b.current, u.password):
        raise HTTPException(400, "The current password is not correct.")
    u.password = hash_password(b.new)
    s.execute(delete(Login).where(Login.user_id == u.id, Login.token != digest(eva_session)))
    s.commit()
    return {"ok": True}


# ---- Users (administrator only; everyone else is a viewer) ----
@app.get("/api/users")
def users(s=Depends(session), a: User = Depends(admin)):
    return [public(u) for u in s.scalars(select(User).order_by(User.role, User.key))]


@app.post("/api/users", status_code=201)
def add_user(b: NewUser, s=Depends(session), a: User = Depends(admin)):
    if s.scalar(select(User.id).where(User.key == b.username.lower())):
        raise HTTPException(409, "That username already exists.")
    u = User(username=b.username, key=b.username.lower(), name=b.name, password=hash_password(b.password), role="viewer", active=True)
    s.add(u)
    log(s, a, f"User {u.username}", "account", None, "created as viewer")
    s.commit()
    return public(u)


def _viewer(s, user_id) -> User:
    u = s.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found.")
    if u.role == "admin":
        raise HTTPException(400, "The administrator account cannot be changed here. Use Change password.")
    return u


@app.patch("/api/users/{user_id}")
def edit_user(user_id: int, b: EditUser, s=Depends(session), a: User = Depends(admin)):
    u = _viewer(s, user_id)
    if b.name is not None and b.name != u.name:
        log(s, a, f"User {u.username}", "name", u.name, b.name)
        u.name = b.name
    if b.active is not None and b.active != u.active:
        log(s, a, f"User {u.username}", "access", "active" if u.active else "blocked", "active" if b.active else "blocked")
        u.active = b.active
    if b.password:
        log(s, a, f"User {u.username}", "password", None, "reset by administrator")
        u.password = hash_password(b.password)
    if b.password or not u.active:
        s.execute(delete(Login).where(Login.user_id == u.id))
    s.commit()
    return public(u)


@app.delete("/api/users/{user_id}")
def remove_user(user_id: int, s=Depends(session), a: User = Depends(admin)):
    u = _viewer(s, user_id)
    log(s, a, f"User {u.username}", "account", "viewer", "deleted")
    s.execute(delete(Login).where(Login.user_id == u.id))
    s.delete(u)
    s.commit()
    return {"ok": True}


# ---- Editing (administrator only) ----
def recalculate(doc, kind):
    f, m = (doc["inputs"]["financial"], doc["inputs"]["market"]) if kind == "reference" else (doc["financial"], doc["market_inputs"])
    market = doc["market"] if kind == "reference" else doc["market_name"]
    try:
        r = calc.calculate({k: x["value"] for k, x in f.items()}, {k: x["value"] for k, x in m.items()}, market)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if kind == "reference":
        doc.update(r)
        doc["eva_usd"] = r["eva"] if doc["currency"] == "USD" else None
    else:
        doc["previous_eva"], doc["candidate_eva"] = doc["candidate_eva"]["eva"], r
        for c in (c for c in doc["checks"] if c["check"] == "Investment and funding net assets"):
            c["difference"], c["pass"] = r["balance_difference"], abs(r["balance_difference"]) <= 0.001 * r["net_assets"]
    return r


def _record(s, ticker, year) -> Record:
    r = s.scalar(select(Record).where(Record.ticker == ticker, Record.year == year).with_for_update())
    if not r:
        raise HTTPException(404, "That company-year does not exist.")
    return r


@app.put("/api/records/{ticker}/{year}")
def edit_record(ticker: str, year: int, b: EditRecord, s=Depends(session), a: User = Depends(admin)):
    r = _record(s, ticker, year)
    doc, subject = copy.deepcopy(r.doc), f"{ticker} {year}"
    if b.market.get("apply_crp") not in (None, 0, 1):
        raise HTTPException(400, "Apply country risk must be 0 or 1.")
    if not b.preview and (not b.source or not b.reason):
        raise HTTPException(400, "Enter the source and the reason for the change.")
    ref = r.kind == "reference"
    groups = ((doc["inputs"]["financial"], b.financial), (doc["inputs"]["market"], b.market)) if ref else ((doc["financial"], b.financial), (doc["market_inputs"], b.market))
    count = 0
    for stored, new in groups:
        for key, value in new.items():
            x = stored[key]
            if x["value"] == value:
                continue
            count += 1
            if not b.preview:
                log(s, a, subject, key, x["value"], value, f"{b.reason} | Source: {b.source}")
            x["value"], x["source"] = value, b.source
            x["detail" if ref else "note"] = b.reason
            if not ref:
                x["status"], x["comparatives"] = "Edited by administrator", []
    if not count:
        raise HTTPException(400, "There are no changes to save.")
    before = r.doc["eva"] if ref else r.doc["candidate_eva"]["eva"]
    result = recalculate(doc, r.kind)
    out = {"before": before, "after": result["eva"], "wacc": result["wacc"], "rona": result["rona"], "balance_difference": result["balance_difference"], "currency": doc["currency"]}
    if b.preview:
        s.rollback()
        return out
    doc["status"] = "Edited by administrator; pending review"
    if not ref:
        note = "One or more inputs were edited in the app; see change history."
        doc["source_exceptions"] = [*[e for e in doc["source_exceptions"] if e != note], note]
    r.doc = doc
    s.commit()
    return out


@app.post("/api/records/{ticker}/{year}/restore")
def restore_record(ticker: str, year: int, s=Depends(session), a: User = Depends(admin)):
    r = _record(s, ticker, year)
    if r.doc == r.original:
        raise HTTPException(400, "This record already has its original figures.")
    r.doc = copy.deepcopy(r.original)
    log(s, a, f"{ticker} {year}", "all inputs", "edited", "original figures restored")
    s.commit()
    return {"ok": True}


@app.get("/api/changes")
def changes(s=Depends(session), a: User = Depends(admin)):
    return [{c: getattr(x, c) for c in ("at", "username", "subject", "field", "before", "after", "reason")} for x in s.scalars(select(Change).order_by(Change.id.desc()).limit(500))]


# ---- Data that feeds the page ----
@app.get("/data.json")
def data(s=Depends(session), u: User = Depends(current_user)):
    return {"results": records(s, "reference"), "coverage": document(s, "coverage"), "issues": document(s, "issues")}


@app.get("/historical.json")
def historical(s=Depends(session), u: User = Depends(current_user)):
    return {"records": records(s, "historical"), "opening_support": document(s, "opening_support")}


@app.get("/fx_rates.json")
def fx_rates(s=Depends(session), u: User = Depends(current_user)):
    return document(s, "fx_rates")


@app.get("/faculty_review.json")
def faculty_review(s=Depends(session), u: User = Depends(current_user)):
    return document(s, "faculty_review")


@app.get("/exports/{name}")
def export(name: str, s=Depends(session), u: User = Depends(current_user)):
    body = exports.build(name, records(s, "reference"), records(s, "historical"), document(s, "faculty_review"), document(s, "fx_rates"))
    if body is None:
        raise HTTPException(404)
    return Response(body, media_type="text/csv")
