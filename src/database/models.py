"""SQLAlchemy 2.0 ORM schema with 13 normalized tables for PostgreSQL and SQLite."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class ClientRow(Base):
    __tablename__ = "clients"

    client_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    initial_capital: Mapped[float] = mapped_column(Float, nullable=False)
    current_value: Mapped[float] = mapped_column(Float, nullable=False)
    risk_profile: Mapped[str] = mapped_column(String(32), nullable=False)
    investment_horizon_years: Mapped[int] = mapped_column(Integer, nullable=False)
    objective: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class InvestmentPolicyRow(Base):
    __tablename__ = "investment_policies"

    client_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("clients.client_id", ondelete="CASCADE"), primary_key=True
    )
    policy_version: Mapped[str] = mapped_column(String(32), default="ips-v1.0")
    max_equity_weight: Mapped[float] = mapped_column(Float, nullable=False)
    min_bond_weight: Mapped[float] = mapped_column(Float, nullable=False)
    min_cash_weight: Mapped[float] = mapped_column(Float, nullable=False)
    max_single_asset_weight: Mapped[float] = mapped_column(Float, nullable=False)
    max_sector_weight: Mapped[float] = mapped_column(Float, nullable=False)
    max_drawdown: Mapped[float] = mapped_column(Float, nullable=False)
    max_volatility: Mapped[float] = mapped_column(Float, nullable=False)
    max_var_95: Mapped[float] = mapped_column(Float, nullable=False)
    risk_aversion_lambda: Mapped[float] = mapped_column(Float, nullable=False)
    preferred_assets_csv: Mapped[str] = mapped_column(Text, nullable=False)
    restricted_sectors_csv: Mapped[str] = mapped_column(Text, default="")
    restricted_assets_csv: Mapped[str] = mapped_column(Text, default="")


class AssetRow(Base):
    __tablename__ = "assets"

    asset_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sector: Mapped[str] = mapped_column(String(64), nullable=False)
    tx_cost_bps: Mapped[float] = mapped_column(Float, default=5.0)
    slippage_bps: Mapped[float] = mapped_column(Float, default=5.0)
    liquidity_score: Mapped[float] = mapped_column(Float, default=0.95)


class MarketPriceRow(Base):
    __tablename__ = "market_prices"
    __table_args__ = (UniqueConstraint("date", "asset_id", name="uq_market_date_asset"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    asset_id: Mapped[str] = mapped_column(String(32), ForeignKey("assets.asset_id"), index=True, nullable=False)
    closing_price: Mapped[float] = mapped_column(Float, nullable=False)
    daily_return: Mapped[float] = mapped_column(Float, default=0.0)
    volume: Mapped[int] = mapped_column(Integer, default=0)


class PortfolioRow(Base):
    __tablename__ = "portfolios"

    client_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("clients.client_id", ondelete="CASCADE"), primary_key=True
    )
    cash_balance: Mapped[float] = mapped_column(Float, nullable=False)
    peak_value: Mapped[float] = mapped_column(Float, nullable=False)
    total_tx_costs: Mapped[float] = mapped_column(Float, default=0.0)
    total_slippage_costs: Mapped[float] = mapped_column(Float, default=0.0)
    target_weights_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class HoldingRow(Base):
    __tablename__ = "holdings"
    __table_args__ = (UniqueConstraint("client_id", "asset_id", name="uq_holding_client_asset"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("clients.client_id", ondelete="CASCADE"), index=True, nullable=False
    )
    asset_id: Mapped[str] = mapped_column(String(32), ForeignKey("assets.asset_id"), nullable=False)
    units: Mapped[float] = mapped_column(Float, nullable=False)
    market_price: Mapped[float] = mapped_column(Float, default=0.0)
    market_value: Mapped[float] = mapped_column(Float, default=0.0)
    weight: Mapped[float] = mapped_column(Float, default=0.0)


class ProposedOrderRow(Base):
    __tablename__ = "proposed_orders"

    order_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    units: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_price: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_notional: Mapped[float] = mapped_column(Float, nullable=False)
    proposed_by: Mapped[str] = mapped_column(String(120), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="PROPOSED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ExecutedOrderRow(Base):
    __tablename__ = "executed_orders"

    order_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    units: Mapped[float] = mapped_column(Float, nullable=False)
    exec_price: Mapped[float] = mapped_column(Float, nullable=False)
    gross_notional: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="FILLED")
    executed_at: Mapped[str] = mapped_column(String(48), nullable=False)


class TransactionRow(Base):
    __tablename__ = "transactions"

    tx_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    client_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    asset_id: Mapped[str] = mapped_column(String(32), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    units: Mapped[float] = mapped_column(Float, nullable=False)
    market_price: Mapped[float] = mapped_column(Float, nullable=False)
    exec_price: Mapped[float] = mapped_column(Float, nullable=False)
    gross_notional: Mapped[float] = mapped_column(Float, nullable=False)
    tx_cost: Mapped[float] = mapped_column(Float, nullable=False)
    slippage_cost: Mapped[float] = mapped_column(Float, nullable=False)
    cash_after: Mapped[float] = mapped_column(Float, nullable=False)
    compliance_decision_ts: Mapped[str] = mapped_column(String(48), nullable=False)
    timestamp: Mapped[str] = mapped_column(String(48), nullable=False)


class ComplianceLogRow(Base):
    __tablename__ = "compliance_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_id: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    client_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    validation_result: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[str] = mapped_column(String(48), nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")


class AgentExecutionLogRow(Base):
    __tablename__ = "agent_execution_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    client_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), index=True, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, default="")
    decision_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class PortfolioPerformanceRow(Base):
    __tablename__ = "portfolio_performance"
    __table_args__ = (UniqueConstraint("date", "client_id", name="uq_perf_date_client"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    date: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    client_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    portfolio_value: Mapped[float] = mapped_column(Float, nullable=False)
    cash_balance: Mapped[float] = mapped_column(Float, nullable=False)
    daily_return: Mapped[float] = mapped_column(Float, default=0.0)
    drawdown: Mapped[float] = mapped_column(Float, default=0.0)
    volatility_ann: Mapped[float] = mapped_column(Float, default=0.0)
    var_95: Mapped[float] = mapped_column(Float, default=0.0)


class SimulationRunRow(Base):
    __tablename__ = "simulation_runs"

    run_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    current_day_idx: Mapped[int] = mapped_column(Integer, default=0)
    total_days: Mapped[int] = mapped_column(Integer, default=504)
    current_date: Mapped[str] = mapped_column(String(16), default="")
    total_clients: Mapped[int] = mapped_column(Integer, default=50)
    approved_trades: Mapped[int] = mapped_column(Integer, default=0)
    rejected_trades: Mapped[int] = mapped_column(Integer, default=0)
    compliance_breaches: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}")


def create_db_engine(database_url: str | None = None) -> Any:
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./wealthpilot.db")
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args, future=True)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn: Any, _record: Any) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()
    return engine


def init_database(database_url: str | None = None) -> tuple[Any, sessionmaker]:
    engine = create_db_engine(database_url)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, SessionLocal
