import json
import os
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text, create_engine, select
from sqlalchemy.orm import declarative_base, sessionmaker

URL = os.getenv("DATABASE_URL", "")
for prefix in ("postgresql://", "postgres://"):
    if URL.startswith(prefix):
        URL = URL.replace(prefix, "postgresql+psycopg://", 1)
if not URL:
    raise RuntimeError("DATABASE_URL is empty. In Railway set it to ${{Postgres.DATABASE_URL}}.")

engine = create_engine(URL, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)
Base = declarative_base()
DATA = Path(__file__).parent / "data"


def now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(60), nullable=False)
    key = Column(String(60), unique=True, nullable=False)      # lowercase username, so sign-in ignores case
    name = Column(String(120), nullable=False, default="")
    password = Column(String(200), nullable=False)
    role = Column(String(10), nullable=False, default="viewer")  # admin | viewer
    active = Column(Boolean, nullable=False, default=True)
    last_login = Column(DateTime(timezone=True))


class Login(Base):
    __tablename__ = "sessions"
    token = Column(String(64), primary_key=True)               # SHA-256 of the cookie, never the cookie itself
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    expires = Column(DateTime(timezone=True), nullable=False)


class Record(Base):
    """One company-year. JSON (not JSONB) keeps the key order that the page and the exports rely on."""
    __tablename__ = "records"
    ticker = Column(String(12), primary_key=True)
    year = Column(Integer, primary_key=True)
    kind = Column(String(10), nullable=False)                  # reference | historical
    position = Column(Integer, nullable=False)
    doc = Column(JSON, nullable=False)
    original = Column(JSON, nullable=False)                    # as first loaded, to restore it


class Document(Base):
    """Supporting content: coverage, issues, opening_support, faculty_review, fx_rates."""
    __tablename__ = "documents"
    name = Column(String(40), primary_key=True)
    doc = Column(JSON, nullable=False)


class Change(Base):
    __tablename__ = "changes"
    id = Column(Integer, primary_key=True)
    at = Column(DateTime(timezone=True), nullable=False, default=now)
    username = Column(String(60), nullable=False)
    subject = Column(String(80), nullable=False)               # "AC 2025" or "User ana"
    field = Column(String(60), nullable=False)
    before = Column(Text)
    after = Column(Text)
    reason = Column(Text, default="")


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def seed(s):
    """First start only: copies the original files into the empty database."""
    if s.scalar(select(Record.ticker).limit(1)):
        return
    data, hist = load("data.json"), load("historical.json")
    for kind, rows in (("reference", data["results"]), ("historical", hist["records"])):
        s.add_all([Record(ticker=r["ticker"], year=r["year"], kind=kind, position=i, doc=r, original=r) for i, r in enumerate(rows)])
    for name, doc in (("coverage", data["coverage"]), ("issues", data["issues"]), ("opening_support", hist["opening_support"]),
                      ("faculty_review", load("faculty_review.json")), ("fx_rates", load("fx_rates.json"))):
        s.add(Document(name=name, doc=doc))


def records(s, kind):
    return list(s.scalars(select(Record.doc).where(Record.kind == kind).order_by(Record.position)))


def document(s, name):
    return s.get(Document, name).doc
