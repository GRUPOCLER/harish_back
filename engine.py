"""EVA engine. Reproduces the original calculations from the stored inputs."""

FINANCIAL = ("total_assets", "suppliers", "other_current_liabilities", "deferred_tax_other_noncurrent", "short_term_debt", "long_term_debt",
             "finance_lease", "operating_lease", "book_equity", "minority_interest", "ebit", "pretax_income", "income_tax", "interest_on_debt",
             "net_profit_parent", "opening_net_assets", "opening_debt_kd", "opening_equity_parent")
MARKET = ("risk_free", "beta", "erp", "country_risk_premium", "apply_crp", "market_cap")
STATUTORY_TAX = {"MX": 0.30, "US": 0.21}


def calculate(financial: dict, market_inputs: dict, market: str) -> dict:
    """Inputs are {key: number}. Raises ValueError when a figure makes the result meaningless."""
    missing = [k for k in FINANCIAL if financial.get(k) is None] + [k for k in MARKET if market_inputs.get(k) is None]
    if missing:
        raise ValueError("Missing inputs: " + ", ".join(missing))
    f, m = financial, market_inputs
    debt = f["short_term_debt"] + f["long_term_debt"] + f["finance_lease"] + f["operating_lease"]
    funding = debt + f["book_equity"] + f["minority_interest"]
    investment = f["total_assets"] - f["suppliers"] - f["other_current_liabilities"] - f["deferred_tax_other_noncurrent"]
    net_assets = (f["opening_net_assets"] + funding) / 2
    # US filers report operating lease cost in operating expenses, so that debt carries no interest here
    interest_debt = debt - f["operating_lease"] if market == "US" else debt
    average_debt, average_equity = (f["opening_debt_kd"] + interest_debt) / 2, (f["opening_equity_parent"] + f["book_equity"]) / 2
    if net_assets <= 0:
        raise ValueError("Average net assets must be positive.")
    if average_debt <= 0 and f["interest_on_debt"]:
        raise ValueError("There is interest on debt but no debt.")
    if average_equity == 0 or debt + m["market_cap"] <= 0:
        raise ValueError("Equity and market capitalization cannot be zero.")
    tax = f["income_tax"] / f["pretax_income"] if f["pretax_income"] > 0 else STATUTORY_TAX[market]
    nopat = f["ebit"] * (1 - tax)
    kd = f["interest_on_debt"] / average_debt if average_debt > 0 else 0.0
    ke = m["risk_free"] + m["beta"] * (m["erp"] + m["country_risk_premium"] * m["apply_crp"])
    weight = debt / (debt + m["market_cap"])
    wacc = weight * kd * (1 - tax) + (1 - weight) * ke
    rona, roe = nopat / net_assets, f["net_profit_parent"] / average_equity
    return {"tax_rate": tax, "nopat": nopat, "net_assets": net_assets, "net_assets_close_funding": funding, "net_assets_close_investment": investment,
            "balance_difference": investment - funding, "rona": rona, "kd": kd, "kd_after_tax": kd * (1 - tax), "ke": ke, "weight_debt": weight,
            "debt": debt, "market_cap": m["market_cap"], "wacc": wacc, "spread": rona - wacc, "eva": (rona - wacc) * net_assets, "roe": roe,
            "roe_minus_ke": roe - ke, "engine_version": "2.0.0-ipade"}
