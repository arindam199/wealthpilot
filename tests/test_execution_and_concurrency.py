"""Tests for duplicate-order prevention, thread concurrency safety, and FastAPI CRUD/APIs."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from src.compliance.trade_gate import TradeGate
from src.compliance.validator import ComplianceValidator
from src.execution.simulator import ExecutionSimulator, OrderManager
from src.main import create_app
from src.market_data.loader import load_asset_metadata, load_clients, load_market_prices_df
from src.market_data.processor import MarketDataProcessor
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


def test_duplicate_order_and_concurrent_conflicting_orders() -> None:
    clients = load_clients("data/clients.csv")
    assets = load_asset_metadata("data/asset_metadata.csv")
    proc = MarketDataProcessor(load_market_prices_df("data/market_prices.csv"))
    d = proc.dates[40]
    snap = proc.get_snapshot(d)

    c2 = clients["C002"]
    pf = PortfolioState("C002", cash=300_000.0)
    gate = TradeGate(ComplianceValidator(), ExecutionSimulator(), OrderManager())

    # Duplicate order ID submitted twice
    dup_order = ProposedOrder("ORD-DUP-99", "C002", d, "GBOND_10Y", "BUY", 100.0, snap.prices["GBOND_10Y"], 10000.0, "test", "dup")
    res_dup = gate.submit_orders(client=c2, portfolio=pf, orders=[dup_order, dup_order], snapshot=snap, assets=assets)
    assert res_dup.approved_count == 1
    assert res_dup.rejected_count == 1
    assert "DUPLICATE_ORDER_ID" in res_dup.decisions[1].reason

    # Concurrent agents trying to spend the same remaining cash simultaneously
    # Keep total portfolio around ~2M so single-asset cap (18% = 360k) allows 150k per order,
    # ensuring the concurrency test isolates the cash race lock strictly.
    pf_race = PortfolioState(
        "C002",
        cash=200_000.0,
        holdings={
            "ETF_NIFTY50": 300_000.0 / snap.prices["ETF_NIFTY50"],
            "EQ_HDFC_BNK": 300_000.0 / snap.prices["EQ_HDFC_BNK"],
            "GOLD_SOV": 300_000.0 / snap.prices["GOLD_SOV"],
            "CBOND_AAA": 300_000.0 / snap.prices["CBOND_AAA"],
            "CASH_LIQUID": 600_000.0 / snap.prices["CASH_LIQUID"],
        },
    )
    race_gate = TradeGate(ComplianceValidator(), ExecutionSimulator(), OrderManager())
    gb_price = snap.prices["GBOND_10Y"]
    units_150k = 150_000.0 / gb_price

    def submit(idx: int):
        o = ProposedOrder(f"RACE-{idx}", "C002", d, "GBOND_10Y", "BUY", units_150k, gb_price, 150000.0, f"agent-{idx}", "race")
        return race_gate.submit_orders(client=c2, portfolio=pf_race, orders=[o], snapshot=snap, assets=assets)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, range(4)))

    total_approved = sum(r.approved_count for r in results)
    assert total_approved == 1  # Only one 150k order fits inside 200k cash!
    assert pf_race.cash >= 0.0


def test_fastapi_crud_manual_trade_and_simulation_controls(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'api_test.db'}"
    app = create_app(database_url=db_url, data_dir="data", dashboard_dist_dir="dashboard/dist")
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert len(client.get("/api/clients").json()) == 50

    # Create C099, edit, check portfolio, delete
    create_resp = client.post(
        "/api/clients",
        json={
            "client_id": "C099",
            "name": "Test Investor",
            "initial_capital": 1500000,
            "risk_profile": "Conservative",
            "investment_horizon_years": 5,
            "objective": "Income",
            "max_equity_weight": 0.25,
            "min_bond_weight": 0.50,
            "min_cash_weight": 0.10,
            "max_single_asset_weight": 0.20,
            "max_sector_weight": 0.40,
            "max_drawdown": 0.10,
            "max_volatility": 0.10,
            "max_var_95": 0.015,
            "risk_aversion_lambda": 5.5,
            "preferred_assets": ["GovBond", "CorpBond", "Gold", "Cash"],
            "restricted_sectors": ["Tobacco"],
            "restricted_assets": [],
        },
    )
    assert create_resp.status_code == 201
    assert client.put("/api/clients/C099", json={"objective": "Capital preservation"}).status_code == 200

    # Manual prohibited trade via API -> rejected & logged
    bad_trade = client.post(
        "/api/trades",
        json={"client_id": "C099", "asset_id": "EQ_ITC_TOBC", "side": "BUY", "units": 10},
    )
    assert bad_trade.status_code == 200
    assert bad_trade.json()["approved"] is False

    # Rebalance & Risk endpoints
    assert client.post("/api/portfolios/C099/optimize").status_code == 200
    assert client.post("/api/portfolios/C099/rebalance").status_code == 200
    assert client.get("/api/risk/C099").status_code == 200
    assert client.delete("/api/clients/C099").status_code == 200
    assert client.get("/api/portfolios/C099").status_code == 404
