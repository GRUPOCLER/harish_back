"""CSV exports, generated from the database in the original column layout."""
import csv
import io
import json
import re

RESULTS = re.compile(r"^IPADE_EVA_Results_(\d{4})\.csv$")
FX_KEYS = ("fx_avg", "fx_close", "fx_open")
INCOME = {"ebit", "pretax_income", "income_tax", "interest_on_debt", "net_profit_parent"}
RESULT_COLS = ["ticker", "name", "market", "year", "period_end", "currency", "amount_unit", "status", "filing_currency", "fx_applied", "fx_open_mxn_per_usd",
               "fx_average_mxn_per_usd", "fx_close_mxn_per_usd", "fx_open_date", "fx_close_date", "fx_source", "fx_basis", "eva_millions", "market_cap_millions",
               "net_assets_millions", "nopat_millions", "balance_difference_millions", "previous_eva_millions", "rona", "wacc", "spread", "roe", "ke", "kd",
               "kd_after_tax", "tax_rate", "weight_debt", "filing", "exceptions", "review_decisions"]
AUDIT_COLS = ["ticker", "name", "year", "fiscal_close", "reporting_currency", "source_currency", "input_type", "line_item", "value", "unit",
              "original_value_full_units", "fx_rate_applied", "status", "source", "note", "comparatives_original_units", "comparative_resolution",
              "comparative_resolution_source", "result_status"]


def _csv(cols, rows) -> bytes:
    def safe(v):
        return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "@") else v   # never let a typed text run as a formula
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\r\n")
    w.writerow(cols)
    w.writerows([["" if r.get(c) is None else safe(r.get(c)) for c in cols] for r in rows])
    return ("\ufeff" + b.getvalue()).encode()


def _mill(v):
    return None if v is None else round(v / 1e6, 6)


def _result(r, calc, market, extra):
    fx, on = r["fx_policy"], r["fx_policy"]["converted"]
    g = lambda k: fx.get(k) if on else None
    return {"ticker": r["ticker"], "name": r["name"], "market": market, "year": r["year"], "period_end": r["period_end"], "currency": r["currency"],
            "amount_unit": r["currency"] + " millions", "status": r["status"], "filing_currency": fx["source_currency"], "fx_applied": "Yes" if on else "No",
            "fx_open_mxn_per_usd": g("opening"), "fx_average_mxn_per_usd": g("average"), "fx_close_mxn_per_usd": g("closing"), "fx_open_date": g("opening_date"),
            "fx_close_date": g("closing_date"), "fx_source": g("source"), "fx_basis": fx["basis"], "eva_millions": _mill(calc["eva"]),
            "market_cap_millions": _mill(calc["market_cap"]), "net_assets_millions": _mill(calc["net_assets"]), "nopat_millions": _mill(calc["nopat"]),
            "balance_difference_millions": _mill(calc["balance_difference"]),
            **{k: calc[k] for k in ("rona", "wacc", "spread", "roe", "ke", "kd", "kd_after_tax", "tax_rate", "weight_debt")}, **extra}


def results(refs, hist, year=None) -> bytes:
    rows = [_result(r, r["candidate_eva"], r["market_name"], {"previous_eva_millions": _mill(r.get("previous_eva")), "filing": r["filing"],
                    "exceptions": " | ".join(r["source_exceptions"]), "review_decisions": " | ".join(r["review_decisions"])}) for r in hist]
    rows += [_result(r, r, r["market"], {"filing": "Reference workbook; filing sources in input audit", "exceptions": "Workbook reference; Arca FY2025 corrected",
                     "review_decisions": "See faculty review when applicable"}) for r in refs]
    rows.sort(key=lambda r: (r["year"], r["ticker"]))
    return _csv(RESULT_COLS, [r for r in rows if year is None or r["year"] == year])


def _unit(kind, key, currency):
    if key in ("risk_free", "erp", "country_risk_premium"):
        return "decimal rate", 1
    if key == "apply_crp":
        return "0/1 flag", 1
    if key == "beta":
        return "ratio", 1
    if key in FX_KEYS:
        return "MXN per USD", 1
    return ("million shares" if "shares" in key else currency + " millions"), 1e6


def _audit(r, kind, key, x, source_currency, rate):
    unit, scale = _unit(kind, key, source_currency if kind == "supporting" else r["currency"])
    value = x["value"]
    return {"ticker": r["ticker"], "name": r["name"], "year": r["year"], "fiscal_close": r["period_end"], "reporting_currency": r["currency"],
            "source_currency": source_currency, "input_type": kind, "line_item": key, "value": value / scale if scale > 1 else value, "unit": unit,
            "original_value_full_units": value / rate if rate else value, "fx_rate_applied": rate, "status": x.get("status", "Workbook reference"),
            "source": x["source"], "note": x.get("note", x.get("detail")), "comparatives_original_units": json.dumps(x.get("comparatives", []), ensure_ascii=False),
            "comparative_resolution": x.get("comparative_resolution"), "comparative_resolution_source": x.get("comparative_resolution_source"),
            "result_status": r["status"]}


def _rate(r, key):
    fx = r["fx_policy"]
    if not fx["converted"]:
        return None
    return fx["average"] if key in INCOME else fx["opening"] if key.startswith("opening_") else fx["closing"]


def audit(refs, hist) -> bytes:
    rows = []
    # inputs keep their stored order; market inputs are already in the reporting currency
    for r in [*hist, *refs]:
        cur, i = r["fx_policy"]["source_currency"], r.get("inputs") or {"financial": r["financial"], "market": r["market_inputs"]}
        rows += [_audit(r, "financial", k, x, cur, _rate(r, k)) for k, x in i["financial"].items()]
        rows += [_audit(r, "market", k, x, r["currency"], None) for k, x in i["market"].items()]
        rows += [_audit(r, "supporting", k, x, cur, None) for k, x in r.get("raw", {}).items()]
    return _csv(AUDIT_COLS, rows)


def betas(review) -> bytes:
    cols = ["ticker", "workbook_beta", "fiscal_beta", "benchmark", "return_start", "return_end", "observations", "r_squared", "standard_error", "original_wacc",
            "original_eva_millions", "alternative_wacc", "alternative_eva_millions", "currency", "amount_unit"]
    rows = []
    for b in review["betas"]:
        a = b.get("alternative") or {}
        rows.append(dict(zip(cols, [b["ticker"], b["source_beta"], b.get("beta"), b["benchmark"], b.get("start"), b.get("end"), b.get("n"), b.get("r2"), b.get("stderr"),
                    b["reference"]["wacc"], b["reference"]["eva"] / 1e6, a.get("wacc"), a["eva"] / 1e6 if a else None, b["currency"], b["currency"] + " millions"])))
    return _csv(cols, rows)


def fx(schedule) -> bytes:
    cols = ["year", "opening", "opening_date", "average", "closing", "closing_date", "observations", "source", "applied"]
    w = schedule["workbook_2025"]
    last = {**w, "opening_date": "2024-12-31", "closing_date": "2025-12-31", "source": "Workbook Cemex and Gruma currency note", "applied": True}
    return _csv(cols, [*schedule["annual_rates"], last])


def build(name, refs, hist, review, schedule):
    """Returns the CSV bytes, or None when the file does not exist."""
    if name == "IPADE_EVA_Results_2021_2026.csv":
        return results(refs, hist)
    if (m := RESULTS.match(name)) and 2021 <= int(m[1]) <= 2026:
        return results(refs, hist, int(m[1]))
    if name == "IPADE_EVA_Historical_Filing_Audit_2021_2024.csv":
        return audit([], hist)
    if name == "IPADE_EVA_Source_Audit_2021_2026.csv":
        return audit(refs, hist)
    if name == "IPADE_EVA_Beta_Review.csv":
        return betas(review)
    if name == "IPADE_EVA_Fiscal_FX_Rates.csv":
        return fx(schedule)
    return None
