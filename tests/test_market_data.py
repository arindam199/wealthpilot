"""Market data validation, dedup, missing-price gating, and return math tests."""

import math
import pandas as pd

from src.compliance.validator import ComplianceValidator
from src.market_data.loader import load_asset_metadata, load_clients, load_market_prices_df
from src.market_data.processor import MarketDataProcessor
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


def test_market_processor_deduplication_returns_and_missing_gating() -> None:
    raw = load_market_prices_df("data/market_prices.csv")
    # Inject a duplicate row and a missing (NaN) price row on last date
    dup = raw.iloc[[0]].copy()
    modified = pd.concat([raw, dup], ignore_index=True)
    last_date = modified["date"].max()
    modified.loc[(modified["date"] == last_date) & (modified["asset_id"] == "EQ_HDFC_BNK"), "closing_price"] = float("nan")

    proc = MarketDataProcessor(modified)
    assert proc.duplicate_count == 1
    assert proc.missing_count >= 1

    snap = proc.get_snapshot(last_date)
    assert "EQ_HDFC_BNK" in snap.missing_assets
    assert "EQ_HDFC_BNK" not in snap.prices

    # Check exact daily return formula on clean series
    p0 = float(proc.raw_price_matrix.loc[proc.dates[0], "GBOND_10Y"])
    p1 = float(proc.raw_price_matrix.loc[proc.dates[1], "GBOND_10Y"])
    r1 = float(proc.returns_matrix.loc[proc.dates[1], "GBOND_10Y"])
    assert math.isclose(r1, (p1 - p0) / p0, rel_tol=1e-7)

    # Compliance MUST NOT blindly execute when market data is missing
    clients = load_clients("data/clients.csv")
    assets = load_asset_metadata("data/asset_metadata.csv")
    c2 = clients["C002"]
    pf = PortfolioState(client_id="C002", cash=c2.initial_capital)
    order = ProposedOrder("ORD-MISS-1", "C002", last_date, "EQ_HDFC_BNK", "BUY", 10.0, 1500.0, 15000.0, "test", "missing test")
    dec = ComplianceValidator().validate(client=c2, portfolio=pf, order=order, snapshot=snap, assets=assets)
    assert not dec.approved
    assert dec.validation_result == "QUARANTINED"
    assert "MISSING_MARKET_DATA" in dec.reason
