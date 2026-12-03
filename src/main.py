"""FastAPI backend, REST API endpoints, SPA static hosting, and CLI runner for WealthPilot."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import sys
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, select

from src.compliance.policy import ClientProfile, InvestmentPolicyStatement
from src.database.models import (
    AgentExecutionLogRow,
    ClientRow,
    ComplianceLogRow,
    ExecutedOrderRow,
    HoldingRow,
    PortfolioPerformanceRow,
    PortfolioRow,
    ProposedOrderRow,
    TransactionRow,
    init_database,
)
from src.database.repository import WealthPilotRepository
from src.market_data.loader import load_asset_metadata, load_clients, load_market_prices_df
from src.market_data.processor import MarketDataProcessor
from src.market_data.seed_generator import ensure_seed_data
from src.monitoring.metrics import StateCache
from src.portfolio.allocation import PortfolioState
from src.portfolio.performance import compute_performance_summary
from src.portfolio.rebalancer import ProposedOrder
from src.simulation_engine import WealthPilotEngine


load_dotenv()


# --- Pydantic Request / Response Models ---
class ClientCreateRequest(BaseModel):
    client_id: str = Field(..., min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(..., min_length=2, max_length=120)
    initial_capital: float = Field(..., gt=10_000.0)
    risk_profile: Literal["Conservative", "Moderate", "Aggressive"]
    investment_horizon_years: int = Field(..., ge=1, le=50)
    objective: str = Field(..., min_length=2, max_length=120)
    max_equity_weight: float = Field(..., ge=0.0, le=1.0)
    min_bond_weight: float = Field(..., ge=0.0, le=1.0)
    min_cash_weight: float = Field(0.05, ge=0.0, le=1.0)
    max_single_asset_weight: float = Field(0.20, gt=0.0, le=1.0)
    max_sector_weight: float = Field(0.40, gt=0.0, le=1.0)
    max_drawdown: float = Field(0.15, gt=0.0, le=0.80)
    max_volatility: float = Field(0.18, gt=0.0, le=1.0)
    max_var_95: float = Field(0.03, gt=0.0, le=0.50)
    risk_aversion_lambda: float = Field(3.0, gt=0.0, le=20.0)
    preferred_assets: list[str] = Field(..., min_length=1)
    restricted_sectors: list[str] = Field(default_factory=list)
    restricted_assets: list[str] = Field(default_factory=list)


class ClientUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    risk_profile: Literal["Conservative", "Moderate", "Aggressive"] | None = None
    investment_horizon_years: int | None = Field(None, ge=1, le=50)
    objective: str | None = Field(None, min_length=2, max_length=120)
    max_equity_weight: float | None = Field(None, ge=0.0, le=1.0)
    min_bond_weight: float | None = Field(None, ge=0.0, le=1.0)
    min_cash_weight: float | None = Field(None, ge=0.0, le=1.0)
    max_single_asset_weight: float | None = Field(None, gt=0.0, le=1.0)
    max_sector_weight: float | None = Field(None, gt=0.0, le=1.0)
    max_drawdown: float | None = Field(None, gt=0.0, le=0.80)
    max_volatility: float | None = Field(None, gt=0.0, le=1.0)
    max_var_95: float | None = Field(None, gt=0.0, le=0.50)
    risk_aversion_lambda: float | None = Field(None, gt=0.0, le=20.0)
    preferred_assets: list[str] | None = None
    restricted_sectors: list[str] | None = None
    restricted_assets: list[str] | None = None


class ManualTradeRequest(BaseModel):
    client_id: str = Field(..., min_length=2)
    asset_id: str = Field(..., min_length=2)
    side: Literal["BUY", "SELL"]
    units: float = Field(..., gt=0.0)
    order_id: str | None = None
    rationale: str = Field("Manual trade submission", max_length=240)


class SimulationStartRequest(BaseModel):
    max_days: int | None = Field(None, ge=5, le=504)
    rebalance_interval: int = Field(21, ge=5, le=63)


def create_app(
    *,
    database_url: str | None = None,
    data_dir: str | Path = "data",
    dashboard_dist_dir: str | Path = "dashboard/dist",
) -> FastAPI:
    ensure_seed_data(data_dir)
    data_root = Path(data_dir)
    clients_seed = load_clients(data_root / "clients.csv")
    assets = load_asset_metadata(data_root / "asset_metadata.csv")
    prices_df = load_market_prices_df(data_root / "market_prices.csv")
    processor = MarketDataProcessor(prices_df)

    engine_db, SessionLocal = init_database(database_url)
    repo = WealthPilotRepository(SessionLocal)
    repo.seed_reference_data(clients=clients_seed, assets=assets, prices_df=prices_df, seed_prices=True)

    cache = StateCache()
    wp_engine = WealthPilotEngine(repo=repo, processor=processor, assets=assets, cache=cache)

    app = FastAPI(
        title="WealthPilot – Multi-Agent Autonomous Portfolio Management API",
        version="1.0.0",
        description="50-client autonomous asset management, MVO optimization, risk, fail-closed compliance & 24-month simulation API.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.repo = repo
    app.state.engine = wp_engine
    app.state.db_engine = engine_db

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "database": str(engine_db.url).split("://")[0],
            "cache": cache.backend,
            "market_days": len(processor.dates),
            "assets": len(assets),
        }

    # --- Client CRUD ---
    @app.get("/api/clients")
    def list_clients() -> list[dict[str, Any]]:
        return repo.list_clients()

    @app.post("/api/clients", status_code=status.HTTP_201_CREATED)
    def create_client(req: ClientCreateRequest) -> dict[str, Any]:
        profile = ClientProfile(
            client_id=req.client_id,
            name=req.name,
            initial_capital=req.initial_capital,
            risk_profile=req.risk_profile,
            investment_horizon_years=req.investment_horizon_years,
            objective=req.objective,
            ips=InvestmentPolicyStatement(
                client_id=req.client_id,
                policy_version="ips-v1.0",
                max_equity_weight=req.max_equity_weight,
                min_bond_weight=req.min_bond_weight,
                min_cash_weight=req.min_cash_weight,
                max_single_asset_weight=req.max_single_asset_weight,
                max_sector_weight=req.max_sector_weight,
                max_drawdown=req.max_drawdown,
                max_volatility=req.max_volatility,
                max_var_95=req.max_var_95,
                risk_aversion_lambda=req.risk_aversion_lambda,
                preferred_assets=frozenset(req.preferred_assets),
                restricted_sectors=frozenset(req.restricted_sectors),
                restricted_assets=frozenset(req.restricted_assets),
            ),
        )
        try:
            created = repo.create_client(profile)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        wp_engine.portfolios[req.client_id] = PortfolioState(
            client_id=req.client_id,
            cash=req.initial_capital,
            peak_value=req.initial_capital,
        )
        return created

    @app.put("/api/clients/{client_id}")
    def update_client(client_id: str, req: ClientUpdateRequest) -> dict[str, Any]:
        updated = repo.update_client(client_id, req.model_dump(exclude_unset=True))
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{client_id}' not found")
        return updated

    @app.delete("/api/clients/{client_id}")
    def delete_client(client_id: str) -> dict[str, Any]:
        ok = repo.delete_client(client_id)
        if not ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{client_id}' not found")
        wp_engine.portfolios.pop(client_id, None)
        return {"deleted": True, "client_id": client_id}

    # --- Portfolios, Optimization & Rebalance ---
    @app.get("/api/portfolios/{client_id}")
    def get_portfolio(client_id: str) -> dict[str, Any]:
        client = repo.get_client_profile(client_id)
        if client is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{client_id}' not found")

        with repo.session_factory() as db:
            p_row = db.get(PortfolioRow, client_id)
            h_rows = db.scalars(select(HoldingRow).where(HoldingRow.client_id == client_id)).all()
            perf_rows = db.scalars(
                select(PortfolioPerformanceRow)
                .where(PortfolioPerformanceRow.client_id == client_id)
                .order_by(PortfolioPerformanceRow.date)
            ).all()

        target_w = json.loads(p_row.target_weights_json) if p_row and p_row.target_weights_json else {}
        holdings = [
            {
                "asset_id": h.asset_id,
                "name": assets[h.asset_id].name if h.asset_id in assets else h.asset_id,
                "asset_type": assets[h.asset_id].asset_type if h.asset_id in assets else "",
                "sector": assets[h.asset_id].sector if h.asset_id in assets else "",
                "units": round(h.units, 6),
                "market_price": round(h.market_price, 4),
                "market_value": round(h.market_value, 2),
                "weight": round(h.weight, 4),
                "target_weight": round(float(target_w.get(h.asset_id, 0.0)), 4),
            }
            for h in h_rows
            if h.units > 1e-9
        ]
        cash_bal = round(p_row.cash_balance, 2) if p_row else client.initial_capital
        total_val = round(cash_bal + sum(h["market_value"] for h in holdings), 2)
        curve = [
            {"date": r.date, "value": r.portfolio_value, "drawdown": round(r.drawdown * 100.0, 2)}
            for r in perf_rows
        ]
        metrics = compute_performance_summary([r.portfolio_value for r in perf_rows]) if len(perf_rows) >= 2 else {}

        return {
            "client_id": client_id,
            "name": client.name,
            "risk_profile": client.risk_profile,
            "objective": client.objective,
            "initial_capital": client.initial_capital,
            "cash_balance": cash_bal,
            "total_value": total_val,
            "peak_value": round(p_row.peak_value, 2) if p_row else total_val,
            "total_tx_costs": round(p_row.total_tx_costs, 2) if p_row else 0.0,
            "total_slippage_costs": round(p_row.total_slippage_costs, 2) if p_row else 0.0,
            "holdings": holdings,
            "target_weights": target_w,
            "performance_summary": metrics,
            "history": curve,
            "policy": {
                "max_equity_weight": client.ips.max_equity_weight,
                "min_bond_weight": client.ips.min_bond_weight,
                "min_cash_weight": client.ips.min_cash_weight,
                "max_single_asset_weight": client.ips.max_single_asset_weight,
                "max_sector_weight": client.ips.max_sector_weight,
                "max_drawdown": client.ips.max_drawdown,
                "max_volatility": client.ips.max_volatility,
                "max_var_95": client.ips.max_var_95,
                "preferred_assets": sorted(client.ips.preferred_assets),
                "restricted_sectors": sorted(client.ips.restricted_sectors),
                "restricted_assets": sorted(client.ips.restricted_assets),
            },
        }

    @app.post("/api/portfolios/{client_id}/optimize")
    def optimize_portfolio(client_id: str) -> dict[str, Any]:
        client = repo.get_client_profile(client_id)
        if client is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{client_id}' not found")
        state = wp_engine.portfolios.get(client_id)
        if state is None:
            state = PortfolioState(client_id=client_id, cash=client.initial_capital, peak_value=client.initial_capital)
            wp_engine.portfolios[client_id] = state

        date_str = wp_engine.current_date_str()
        snap = processor.get_snapshot(date_str)
        research = wp_engine.orchestrator.run_market_research(snap, assets)
        mandate = wp_engine.orchestrator.portfolio_agent.assess(
            client=client, portfolio=state, prices=snap.prices, assets=assets, is_rebalance_day=True
        )
        opt = wp_engine.orchestrator.optimization_agent.optimize(
            client=client, mandate=mandate, snapshot=snap, research=research, assets=assets
        )
        risk = wp_engine.orchestrator.risk_agent.evaluate(
            client=client,
            proposed_weights=opt.target_weights,
            current_drawdown=mandate.current_drawdown,
            snapshot=snap,
            assets=assets,
        )
        final_weights = risk.adjusted_weights if risk.approved and risk.adjusted_weights else opt.target_weights
        with repo.session_factory() as db:
            p_row = db.get(PortfolioRow, client_id)
            if p_row is not None:
                p_row.target_weights_json = json.dumps(final_weights)
                db.commit()

        return {
            "client_id": client_id,
            "date": date_str,
            "solver": opt.solver_used,
            "expected_return_ann": opt.expected_return_ann,
            "expected_volatility_ann": risk.projected_volatility_ann,
            "projected_var_95": risk.projected_var_95_daily,
            "risk_approved": risk.approved,
            "risk_reason": risk.reason,
            "target_weights": final_weights,
        }

    @app.post("/api/portfolios/{client_id}/rebalance")
    def rebalance_portfolio(client_id: str) -> dict[str, Any]:
        client = repo.get_client_profile(client_id)
        if client is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{client_id}' not found")
        state = wp_engine.portfolios.get(client_id)
        if state is None:
            state = PortfolioState(client_id=client_id, cash=client.initial_capital, peak_value=client.initial_capital)
            wp_engine.portfolios[client_id] = state

        date_str = wp_engine.current_date_str()
        snap = processor.get_snapshot(date_str)
        research = wp_engine.orchestrator.run_market_research(snap, assets)
        outcome = wp_engine.orchestrator.process_client(
            client=client,
            portfolio=state,
            snapshot=snap,
            research=research,
            assets=assets,
            is_rebalance_day=True,
            force_optimize=True,
        )
        if outcome is None:
            return {"client_id": client_id, "date": date_str, "orders_proposed": 0, "approved": 0, "rejected": 0}

        repo.persist_single_trade_batch(
            client_id=client_id,
            portfolio=state,
            prices=snap.prices,
            orders=outcome.proposed_orders,
            gate_report=outcome.gate_report,
            target_weights=outcome.target_weights,
            agent_logs=outcome.agent_logs,
        )
        return {
            "client_id": client_id,
            "date": date_str,
            "failed": outcome.failed,
            "orders_proposed": len(outcome.proposed_orders),
            "approved": outcome.gate_report.approved_count,
            "rejected": outcome.gate_report.rejected_count,
            "target_weights": outcome.target_weights,
        }

    # --- Risk ---
    @app.get("/api/risk/{client_id}")
    def get_risk(client_id: str) -> dict[str, Any]:
        client = repo.get_client_profile(client_id)
        if client is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{client_id}' not found")
        state = wp_engine.portfolios.get(client_id)
        if state is None:
            state = PortfolioState(client_id=client_id, cash=client.initial_capital, peak_value=client.initial_capital)

        date_str = wp_engine.current_date_str()
        snap = processor.get_snapshot(date_str)
        eq_w, bond_w, cash_w, weights, sectors, vol_ann = wp_engine.validator._portfolio_metrics(
            state.cash, state.holdings, snap, assets
        )
        val = state.market_value(snap.prices)
        peak = max(state.peak_value, val)
        cur_dd = max(0.0, (peak - val) / peak) if peak > 0 else 0.0
        hist = wp_engine.equity_history.get(client_id, [])
        perf = compute_performance_summary(hist) if len(hist) >= 2 else {}
        max_dd = max(cur_dd, perf.get("max_drawdown_pct", 0.0) / 100.0)
        param_var_95 = 1.645 * (vol_ann / (252.0**0.5))
        hhi = sum(w * w for w in weights.values()) if weights else 0.0
        non_cash_weights = [w for aid, w in weights.items() if assets[aid].asset_type != "Cash"]

        alerts: list[str] = []
        if cur_dd >= client.ips.max_drawdown * 0.70:
            alerts.append(f"Drawdown {cur_dd*100:.2f}% nearing threshold {client.ips.max_drawdown*100:.1f}%")
        if vol_ann > client.ips.max_volatility:
            alerts.append(f"Volatility {vol_ann*100:.2f}% exceeds limit {client.ips.max_volatility*100:.1f}%")

        return {
            "client_id": client_id,
            "name": client.name,
            "date": date_str,
            "portfolio_value": round(val, 2),
            "volatility_ann_pct": round(vol_ann * 100.0, 2),
            "max_volatility_pct": round(client.ips.max_volatility * 100.0, 2),
            "current_drawdown_pct": round(cur_dd * 100.0, 2),
            "max_drawdown_observed_pct": round(max_dd * 100.0, 2),
            "max_drawdown_limit_pct": round(client.ips.max_drawdown * 100.0, 2),
            "var_95_daily_pct": round(param_var_95 * 100.0, 3),
            "var_assumption": "Parametric normal 95% 1-day VaR using Ledoit-Wolf 63-day covariance (z=1.645)",
            "hhi_concentration": round(hhi, 4),
            "max_single_asset_observed_pct": round((max(non_cash_weights) if non_cash_weights else 0.0) * 100.0, 2),
            "equity_weight_pct": round(eq_w * 100.0, 2),
            "bond_weight_pct": round(bond_w * 100.0, 2),
            "cash_weight_pct": round(cash_w * 100.0, 2),
            "sector_exposure": {k: round(v * 100.0, 2) for k, v in sorted(sectors.items(), key=lambda x: -x[1])},
            "alerts": alerts,
        }

    # --- Trades & Manual Gate Testing ---
    @app.post("/api/trades")
    def submit_manual_trade(req: ManualTradeRequest) -> dict[str, Any]:
        client = repo.get_client_profile(req.client_id)
        if client is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Client '{req.client_id}' not found")
        state = wp_engine.portfolios.get(req.client_id)
        if state is None:
            state = PortfolioState(client_id=req.client_id, cash=client.initial_capital, peak_value=client.initial_capital)
            wp_engine.portfolios[req.client_id] = state

        date_str = wp_engine.current_date_str()
        snap = processor.get_snapshot(date_str)
        est_price = snap.prices.get(req.asset_id, 0.0)
        oid = req.order_id or f"MANUAL-{req.client_id}-{date_str}-{req.asset_id}-{req.side}-{int(req.units * 100)}"
        order = ProposedOrder(
            order_id=oid,
            client_id=req.client_id,
            date=date_str,
            asset_id=req.asset_id,
            side=req.side,
            units=req.units,
            estimated_price=est_price,
            estimated_notional=round(req.units * est_price, 2),
            proposed_by="ManualAPI",
            rationale=req.rationale,
        )
        gate_res = wp_engine.trade_gate.submit_orders(
            client=client,
            portfolio=state,
            orders=[order],
            snapshot=snap,
            assets=assets,
        )
        repo.persist_single_trade_batch(
            client_id=req.client_id,
            portfolio=state,
            prices=snap.prices,
            orders=[order],
            gate_report=gate_res,
        )
        dec = gate_res.decisions[0]
        tx = gate_res.transactions[0] if gate_res.transactions else None
        return {
            "order_id": dec.order_id,
            "client_id": dec.client_id,
            "approved": dec.approved,
            "validation_result": dec.validation_result,
            "policy_version": dec.policy_version,
            "reason": dec.reason,
            "evidence": dec.evidence,
            "transaction_id": tx.tx_id if tx else None,
            "cash_after": round(state.cash, 2),
        }

    @app.get("/api/trades")
    def list_trades(
        client_id: str | None = Query(None),
        limit: int = Query(200, ge=1, le=2000),
    ) -> dict[str, Any]:
        with repo.session_factory() as db:
            po_q = select(ProposedOrderRow).order_by(desc(ProposedOrderRow.created_at)).limit(limit)
            tx_q = select(TransactionRow).order_by(desc(TransactionRow.date), desc(TransactionRow.tx_id)).limit(limit)
            ex_q = select(ExecutedOrderRow).order_by(desc(ExecutedOrderRow.date)).limit(limit)
            if client_id:
                po_q = po_q.where(ProposedOrderRow.client_id == client_id)
                tx_q = tx_q.where(TransactionRow.client_id == client_id)
                ex_q = ex_q.where(ExecutedOrderRow.client_id == client_id)

            proposed = [
                {
                    "order_id": r.order_id,
                    "client_id": r.client_id,
                    "date": r.date,
                    "asset_id": r.asset_id,
                    "side": r.side,
                    "units": r.units,
                    "estimated_price": r.estimated_price,
                    "estimated_notional": r.estimated_notional,
                    "proposed_by": r.proposed_by,
                    "rationale": r.rationale,
                    "status": r.status,
                }
                for r in db.scalars(po_q).all()
            ]
            transactions = [
                {
                    "tx_id": r.tx_id,
                    "order_id": r.order_id,
                    "client_id": r.client_id,
                    "date": r.date,
                    "asset_id": r.asset_id,
                    "side": r.side,
                    "units": r.units,
                    "market_price": r.market_price,
                    "exec_price": r.exec_price,
                    "gross_notional": r.gross_notional,
                    "tx_cost": r.tx_cost,
                    "slippage_cost": r.slippage_cost,
                    "cash_after": r.cash_after,
                }
                for r in db.scalars(tx_q).all()
            ]
            executed = [
                {
                    "order_id": r.order_id,
                    "client_id": r.client_id,
                    "date": r.date,
                    "asset_id": r.asset_id,
                    "side": r.side,
                    "units": r.units,
                    "exec_price": r.exec_price,
                    "gross_notional": r.gross_notional,
                    "status": r.status,
                }
                for r in db.scalars(ex_q).all()
            ]
        return {"proposed": proposed, "executed": executed, "transactions": transactions}

    # --- Compliance & Agent Logs ---
    @app.get("/api/compliance/logs")
    def get_compliance_logs(
        client_id: str | None = Query(None),
        result: str | None = Query(None),
        limit: int = Query(250, ge=1, le=2000),
    ) -> dict[str, Any]:
        with repo.session_factory() as db:
            q = select(ComplianceLogRow).order_by(desc(ComplianceLogRow.id)).limit(limit)
            if client_id:
                q = q.where(ComplianceLogRow.client_id == client_id)
            if result:
                q = q.where(ComplianceLogRow.validation_result == result.upper())
            rows = db.scalars(q).all()
            approved_cnt = db.scalar(
                select(func.count(ComplianceLogRow.id)).where(ComplianceLogRow.validation_result == "APPROVED")
            ) or 0
            rejected_cnt = db.scalar(
                select(func.count(ComplianceLogRow.id)).where(ComplianceLogRow.validation_result != "APPROVED")
            ) or 0

        return {
            "summary": {
                "approved": int(approved_cnt),
                "rejected_or_quarantined": int(rejected_cnt),
                "compliance_breaches": wp_engine.control.compliance_breaches,
            },
            "logs": [
                {
                    "id": r.id,
                    "trade_id": r.trade_id,
                    "client_id": r.client_id,
                    "validation_result": r.validation_result,
                    "policy_version": r.policy_version,
                    "reason": r.reason,
                    "timestamp": r.timestamp,
                    "evidence": json.loads(r.evidence_json) if r.evidence_json else {},
                }
                for r in rows
            ],
        }

    @app.get("/api/agents/logs")
    def get_agent_logs(
        client_id: str | None = Query(None),
        status_filter: str | None = Query(None, alias="status"),
        limit: int = Query(250, ge=1, le=2000),
    ) -> dict[str, Any]:
        with repo.session_factory() as db:
            q = select(AgentExecutionLogRow).order_by(desc(AgentExecutionLogRow.id)).limit(limit)
            if client_id:
                q = q.where(AgentExecutionLogRow.client_id == client_id)
            if status_filter:
                q = q.where(AgentExecutionLogRow.status == status_filter.upper())
            rows = db.scalars(q).all()
            success_cnt = db.scalar(
                select(func.count(AgentExecutionLogRow.id)).where(AgentExecutionLogRow.status == "SUCCESS")
            ) or 0
            failed_cnt = db.scalar(
                select(func.count(AgentExecutionLogRow.id)).where(AgentExecutionLogRow.status == "FAILED")
            ) or 0

        return {
            "summary": {"success": int(success_cnt), "failed": int(failed_cnt)},
            "logs": [
                {
                    "id": r.id,
                    "date": r.date,
                    "client_id": r.client_id,
                    "agent_name": r.agent_name,
                    "status": r.status,
                    "error_message": r.error_message,
                    "decision": json.loads(r.decision_json) if r.decision_json else {},
                }
                for r in rows
            ],
        }

    @app.get("/api/assets")
    def list_assets() -> list[dict[str, Any]]:
        date_str = wp_engine.current_date_str()
        snap = processor.get_snapshot(date_str)
        research = wp_engine.orchestrator.run_market_research(snap, assets)
        return [
            {
                "asset_id": a.asset_id,
                "name": a.name,
                "asset_type": a.asset_type,
                "sector": a.sector,
                "price": round(snap.prices.get(a.asset_id, 0.0), 4),
                "expected_return_pct": round(research[a.asset_id].expected_return * 100.0, 2),
                "volatility_pct": round(research[a.asset_id].volatility * 100.0, 2),
                "momentum_21d_pct": round(research[a.asset_id].momentum_21d * 100.0, 2),
                "risk_level": research[a.asset_id].risk_level,
                "trend": research[a.asset_id].trend,
            }
            for a in assets.values()
        ]

    # --- Simulation Controls ---
    @app.post("/api/simulation/start")
    def start_simulation(req: SimulationStartRequest | None = None) -> dict[str, Any]:
        max_days = req.max_days if req else None
        rebal = req.rebalance_interval if req else 21
        return wp_engine.start_background(max_days=max_days, rebalance_interval=rebal)

    @app.post("/api/simulation/pause")
    def pause_simulation() -> dict[str, Any]:
        return wp_engine.pause()

    @app.post("/api/simulation/resume")
    def resume_simulation() -> dict[str, Any]:
        return wp_engine.resume()

    @app.post("/api/simulation/reset")
    def reset_simulation() -> dict[str, Any]:
        return wp_engine.reset()

    @app.get("/api/simulation/status")
    def simulation_status() -> dict[str, Any]:
        return wp_engine.get_status()

    # --- Aggregate Overview Analytics ---
    @app.get("/api/analytics/overview")
    def analytics_overview() -> dict[str, Any]:
        with repo.session_factory() as db:
            client_rows = db.scalars(select(ClientRow)).all()
            total_aum = sum(c.current_value for c in client_rows)
            total_init = sum(c.initial_capital for c in client_rows)
            active_clients = len(client_rows)
            executed_trades = db.scalar(select(func.count(ExecutedOrderRow.order_id))) or 0
            approved_trades = db.scalar(
                select(func.count(ComplianceLogRow.id)).where(ComplianceLogRow.validation_result == "APPROVED")
            ) or 0
            rejected_trades = db.scalar(
                select(func.count(ComplianceLogRow.id)).where(ComplianceLogRow.validation_result != "APPROVED")
            ) or 0

            # Aggregate daily AUM series from portfolio_performance table
            daily_rows = db.execute(
                select(
                    PortfolioPerformanceRow.date,
                    func.sum(PortfolioPerformanceRow.portfolio_value),
                    func.avg(PortfolioPerformanceRow.drawdown),
                )
                .group_by(PortfolioPerformanceRow.date)
                .order_by(PortfolioPerformanceRow.date)
            ).all()

            by_profile: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "aum": 0.0, "init": 0.0})
            for c in client_rows:
                by_profile[c.risk_profile]["count"] += 1
                by_profile[c.risk_profile]["aum"] += c.current_value
                by_profile[c.risk_profile]["init"] += c.initial_capital

        curve = [
            {
                "date": d,
                "total_aum": round(float(val), 2),
                "avg_drawdown_pct": round(float(dd) * 100.0, 2),
            }
            for d, val, dd in daily_rows
        ]
        perf_summary = compute_performance_summary([pt["total_aum"] for pt in curve]) if len(curve) >= 2 else {}

        return {
            "active_clients": active_clients,
            "total_aum": round(total_aum, 2),
            "initial_total_capital": round(total_init, 2),
            "aggregate_return_pct": round(((total_aum / total_init) - 1.0) * 100.0, 2) if total_init > 0 else 0.0,
            "executed_trades": int(executed_trades),
            "approved_trades": int(approved_trades),
            "rejected_trades": int(rejected_trades),
            "compliance_breaches": wp_engine.control.compliance_breaches,
            "simulation": wp_engine.get_status(),
            "performance_summary": perf_summary,
            "profile_breakdown": [
                {
                    "risk_profile": k,
                    "clients": int(v["count"]),
                    "aum": round(v["aum"], 2),
                    "return_pct": round(((v["aum"] / v["init"]) - 1.0) * 100.0, 2) if v["init"] > 0 else 0.0,
                }
                for k, v in sorted(by_profile.items())
            ],
            "aum_curve": curve,
        }

    # --- Serve Built React + Vite SPA if present ---
    dist_path = Path(dashboard_dist_dir)
    if (dist_path / "index.html").exists():
        assets_dir = dist_path / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API route not found")
            candidate = dist_path / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist_path / "index.html")

    return app


app = create_app()


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wealthpilot", description="WealthPilot Simulation & Server CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sim_cmd = sub.add_parser("simulate", help="Run full 50-client x 24-month simulation end-to-end.")
    sim_cmd.add_argument("--days", type=int, default=504)
    sim_cmd.add_argument("--out", type=Path, default=Path("output/simulation_report.json"))

    srv_cmd = sub.add_parser("serve", help="Start FastAPI + React UI server.")
    srv_cmd.add_argument("--host", default="127.0.0.1")
    srv_cmd.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    if args.cmd == "simulate":
        res = app.state.engine.run_to_completion(max_days=args.days)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2), encoding="utf-8")
        print(json.dumps(res, indent=2))
        return 0 if res["compliance_breaches"] == 0 else 2

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(cli_main())
