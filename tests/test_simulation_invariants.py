"""End-to-end 24-month 50-client simulation invariants & Hypothesis property proofs."""

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from src.compliance.validator import ComplianceValidator
from src.database.models import ComplianceLogRow, ExecutedOrderRow, HoldingRow, PortfolioRow, init_database
from src.database.repository import WealthPilotRepository
from src.market_data.loader import load_asset_metadata, load_clients, load_market_prices_df
from src.market_data.processor import MarketDataProcessor
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder
from src.simulation_engine import WealthPilotEngine


_CLIENTS = load_clients("data/clients.csv")
_ASSETS = load_asset_metadata("data/asset_metadata.csv")
_PRICES_DF = load_market_prices_df("data/market_prices.csv")
_PROC = MarketDataProcessor(_PRICES_DF)
_DATE_30 = _PROC.dates[30]
_SNAP_30 = _PROC.get_snapshot(_DATE_30)


def test_full_50_client_24_month_simulation_zero_breaches(tmp_path: Path) -> None:
    eng, SessionLocal = init_database(f"sqlite:///{tmp_path / 'sim_full.db'}")
    repo = WealthPilotRepository(SessionLocal)
    repo.seed_reference_data(clients=_CLIENTS, assets=_ASSETS, prices_df=_PRICES_DF, seed_prices=False)

    wp = WealthPilotEngine(repo=repo, processor=_PROC, assets=_ASSETS)
    status = wp.run_to_completion(max_days=504, rebalance_interval=21)

    assert status["status"] == "COMPLETED"
    assert status["current_day_idx"] == 504
    assert status["total_clients"] == 50
    assert status["compliance_breaches"] == 0
    assert status["approved_trades"] > 0

    # Verify DB invariants across all 50 portfolios & executed orders
    with SessionLocal() as db:
        portfolios = db.scalars(select(PortfolioRow)).all()
        assert len(portfolios) == 50
        for p in portfolios:
            assert p.cash_balance >= 0.0

        holdings = db.scalars(select(HoldingRow)).all()
        for h in holdings:
            client = _CLIENTS[h.client_id]
            meta = _ASSETS[h.asset_id]
            assert client.ips.is_asset_type_permitted(meta.asset_type)
            assert not client.ips.is_sector_restricted(meta.sector)
            assert not client.ips.is_asset_restricted(h.asset_id)

        approved_ids = {
            r.trade_id
            for r in db.scalars(
                select(ComplianceLogRow).where(ComplianceLogRow.validation_result == "APPROVED")
            ).all()
        }
        exec_orders = db.scalars(select(ExecutedOrderRow)).all()
        assert len(exec_orders) == status["approved_trades"]
        for eo in exec_orders:
            assert eo.order_id in approved_ids
    eng.dispose()


@given(
    units=st.floats(min_value=0.01, max_value=100_000.0, allow_nan=False, allow_infinity=False),
    asset_id=st.sampled_from(["EQ_ITC_TOBC", "EQ_DELTA_GAM", "EQ_HDFC_BNK", "GBOND_10Y", "CASH_LIQUID"]),
)
@settings(max_examples=80)
def test_property_compliance_never_permits_restricted_or_overdraft_buys(units: float, asset_id: str) -> None:
    c1 = _CLIENTS["C001"]  # Conservative, restricts Tobacco/Gambling & EQ_DELTA_GAM, no Equity
    pf = PortfolioState("C001", cash=50_000.0)
    order = ProposedOrder(
        "PROP-1",
        "C001",
        _DATE_30,
        asset_id,
        "BUY",
        units,
        _SNAP_30.prices[asset_id],
        units * _SNAP_30.prices[asset_id],
        "prop",
        "prop",
    )

    dec = ComplianceValidator().validate(client=c1, portfolio=pf, order=order, snapshot=_SNAP_30, assets=_ASSETS)
    if dec.approved:
        meta = _ASSETS[asset_id]
        assert c1.ips.is_asset_type_permitted(meta.asset_type)
        assert not c1.ips.is_sector_restricted(meta.sector)
        assert not c1.ips.is_asset_restricted(asset_id)
        assert dec.evidence["cash_after"] >= 0.0
