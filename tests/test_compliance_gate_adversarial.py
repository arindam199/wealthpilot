"""Adversarial compliance gate tests covering every IPS rejection & fail-closed path."""

from src.compliance.validator import ComplianceValidator
from src.market_data.loader import load_asset_metadata, load_clients, load_market_prices_df
from src.market_data.processor import MarketDataProcessor
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


def _setup():
    clients = load_clients("data/clients.csv")
    assets = load_asset_metadata("data/asset_metadata.csv")
    proc = MarketDataProcessor(load_market_prices_df("data/market_prices.csv"))
    date_str = proc.dates[80]
    snap = proc.get_snapshot(date_str)
    return clients, assets, snap, date_str


def test_compliance_rejects_prohibited_asset_restricted_sector_and_restricted_asset() -> None:
    clients, assets, snap, d = _setup()
    val = ComplianceValidator()

    # C001 is Conservative (Equity NOT in preferred_assets; Tobacco restricted; EQ_DELTA_GAM restricted)
    c1 = clients["C001"]
    pf1 = PortfolioState("C001", cash=c1.initial_capital)

    # Prohibited asset type (Equity)
    o_eq = ProposedOrder("O1", "C001", d, "EQ_HDFC_BNK", "BUY", 20.0, snap.prices["EQ_HDFC_BNK"], 30000.0, "test", "test")
    d_eq = val.validate(client=c1, portfolio=pf1, order=o_eq, snapshot=snap, assets=assets)
    assert not d_eq.approved and "PROHIBITED_ASSET_TYPE" in d_eq.reason

    # Restricted sector (Tobacco) for C002 (Moderate, allows Equity but restricts Tobacco)
    c2 = clients["C002"]
    pf2 = PortfolioState("C002", cash=c2.initial_capital)
    o_tob = ProposedOrder("O2", "C002", d, "EQ_ITC_TOBC", "BUY", 50.0, snap.prices["EQ_ITC_TOBC"], 23000.0, "test", "test")
    d_tob = val.validate(client=c2, portfolio=pf2, order=o_tob, snapshot=snap, assets=assets)
    assert not d_tob.approved and "RESTRICTED_SECTOR" in d_tob.reason

    # Restricted individual asset (CBOND_AA for C004, even though CorpBond is permitted!)
    c4 = clients["C004"]
    pf4 = PortfolioState("C004", cash=c4.initial_capital)
    o_res = ProposedOrder("O3", "C004", d, "CBOND_AA", "BUY", 50.0, snap.prices["CBOND_AA"], 50000.0, "test", "test")
    d_res = val.validate(client=c4, portfolio=pf4, order=o_res, snapshot=snap, assets=assets)
    assert not d_res.approved and "RESTRICTED_ASSET" in d_res.reason


def test_compliance_rejects_single_asset_limit_excessive_equity_insufficient_cash_and_outage() -> None:
    clients, assets, snap, d = _setup()
    val = ComplianceValidator()
    c2 = clients["C002"]  # 25L capital, max_single=18%, max_eq=60%

    # Single-asset limit breach (buy 25% into one stock)
    pf_single = PortfolioState("C002", cash=c2.initial_capital)
    units_25pct = (c2.initial_capital * 0.25) / snap.prices["EQ_HDFC_BNK"]
    o_single = ProposedOrder("O4", "C002", d, "EQ_HDFC_BNK", "BUY", units_25pct, snap.prices["EQ_HDFC_BNK"], 625000.0, "test", "test")
    d_single = val.validate(client=c2, portfolio=pf_single, order=o_single, snapshot=snap, assets=assets)
    assert not d_single.approved and "SINGLE_ASSET_LIMIT_BREACH" in d_single.reason

    # Excessive equity exposure (>60%) across multiple stocks
    pf_eq = PortfolioState(
        "C002",
        cash=1_000_000.0,
        holdings={
            "EQ_HDFC_BNK": (400_000.0 / snap.prices["EQ_HDFC_BNK"]),
            "EQ_TCS_TECH": (400_000.0 / snap.prices["EQ_TCS_TECH"]),
            "EQ_SUN_HLTH": (400_000.0 / snap.prices["EQ_SUN_HLTH"]),
            "ETF_NIFTY50": (300_000.0 / snap.prices["ETF_NIFTY50"]),
        },
    )
    units_extra = 200_000.0 / snap.prices["EQ_INFRA_CON"]
    o_eq_cap = ProposedOrder("O5", "C002", d, "EQ_INFRA_CON", "BUY", units_extra, snap.prices["EQ_INFRA_CON"], 200000.0, "test", "test")
    d_eq_cap = val.validate(client=c2, portfolio=pf_eq, order=o_eq_cap, snapshot=snap, assets=assets)
    assert not d_eq_cap.approved and "MAX_EQUITY_EXCEEDED" in d_eq_cap.reason

    # Insufficient cash
    pf_low_cash = PortfolioState("C002", cash=1_000.0)
    o_cash = ProposedOrder("O6", "C002", d, "GBOND_10Y", "BUY", 100.0, snap.prices["GBOND_10Y"], 10000.0, "test", "test")
    d_cash = val.validate(client=c2, portfolio=pf_low_cash, order=o_cash, snapshot=snap, assets=assets)
    assert not d_cash.approved and "INSUFFICIENT_CASH" in d_cash.reason

    # Compliance service unavailable -> fail closed
    down_val = ComplianceValidator(service_available=False)
    o_ok = ProposedOrder("O7", "C002", d, "GBOND_10Y", "BUY", 10.0, snap.prices["GBOND_10Y"], 1000.0, "test", "test")
    d_down = down_val.validate(client=c2, portfolio=pf_single, order=o_ok, snapshot=snap, assets=assets)
    assert not d_down.approved and d_down.validation_result == "QUARANTINED"
