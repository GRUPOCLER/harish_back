import hashlib
import hmac
import os
import secrets
import time
from datetime import timedelta
from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy import delete, select
from db import Login, Session, User, now

COOKIE, HOURS, MIN_PASSWORD = "eva_session", 12, 10
SECURE = os.getenv("COOKIE_SECURE", "1") != "0"
WINDOW, PER_ADDRESS, PER_USER = 600, 8, 60
_failures: dict = {}


def session():
    with Session() as s:
        yield s


def _scrypt(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${_scrypt(password, salt)}"


def check_password(password, stored):
    salt, digest = stored.split("$")
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), digest)


_DUMMY = hash_password(secrets.token_hex(8))


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def sign_in(s, username, password, address):
    key, t = username.strip().lower(), time.time()
    for k in [k for k, v in _failures.items() if t - v[-1] > WINDOW]:
        _failures.pop(k, None)
    buckets = ((("a", key, address), PER_ADDRESS), (("u", key), PER_USER))
    if any(len([x for x in _failures.get(b, []) if t - x < WINDOW]) >= limit for b, limit in buckets):
        raise HTTPException(429, "Too many attempts. Wait 10 minutes and try again.")
    u = s.scalar(select(User).where(User.key == key))
    ok = check_password(password, u.password if u else _DUMMY)
    if not (ok and u and u.active):
        for b, _ in buckets:
            _failures.setdefault(b, []).append(t)
        raise HTTPException(401, "Incorrect username or password.")
    _failures.pop(buckets[0][0], None)
    token = secrets.token_urlsafe(32)
    s.execute(delete(Login).where(Login.expires < now()))
    s.add(Login(token=digest(token), user_id=u.id, expires=now() + timedelta(hours=HOURS)))
    u.last_login = now()
    s.commit()
    return u, token


def current_user(request: Request, s=Depends(session), eva_session: str | None = Cookie(None)) -> User:
    if request.method not in ("GET", "HEAD") and request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        raise HTTPException(403, "Request from another site.")
    u = None
    if eva_session:
        u = s.scalar(select(User).join(Login, Login.user_id == User.id).where(Login.token == digest(eva_session), Login.expires > now(), User.active))
    if not u:
        raise HTTPException(401, "Sign in to continue.")
    return u


def admin(u: User = Depends(current_user)) -> User:
    if u.role != "admin":
        raise HTTPException(403, "Only the administrator can do this.")
    return u


def create_admin(s):
    """Creates the administrator from ADMIN_USERNAME and ADMIN_PASSWORD. ADMIN_RESET=1 replaces a forgotten password."""
    name, password = os.getenv("ADMIN_USERNAME", "Adm").strip(), os.getenv("ADMIN_PASSWORD", "")
    u = s.scalar(select(User).where(User.key == name.lower()))
    if not password:
        if not u:
            print("WARNING: no administrator yet. Set ADMIN_PASSWORD and redeploy.", flush=True)
        return
    if not u:
        s.add(User(username=name, key=name.lower(), name="Administrator", password=hash_password(password), role="admin"))
    elif os.getenv("ADMIN_RESET") == "1":
        u.password, u.role, u.active = hash_password(password), "admin", True
        s.execute(delete(Login).where(Login.user_id == u.id))
