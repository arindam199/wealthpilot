"""Database repository for seeding, client CRUD, simulation persistence, and analytics queries."""

from __future__ import annotations

import json
from typing import Any
import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from src.agents.orchestrator import OrchestrationOutcome
from src.compliance.policy import AssetMetadata, ClientProfile, InvestmentPolicyStatement
from src.compliance.trade_gate import TradeGateReport
from src.database.models import (
    AgentExecutionLogRow,
    AssetRow,
    ClientRow,
    ComplianceLogRow,
    ExecutedOrderRow,
    HoldingRow,
    InvestmentPolicyRow,
    MarketPriceRow,
    PortfolioPerformanceRow,
    PortfolioRow,
    ProposedOrderRow,
    SimulationRunRow,
    TransactionRow,
)
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


class WealthPilotRepository:
    """Thread-safe session-per-operation repository over SQLAlchemy ORM."""

    def __init__(self, session_factory: sessionmaker) -> None:
        self.session_factory = session_factory

    def seed_reference_data(
        self,
        *,
        clients: dict[str, ClientProfile],
        assets: dict[str, AssetMetadata],
        prices_df: pd.DataFrame | None = None,
        seed_prices: bool = True,
    ) -> None:
        with self.session_factory() as db:
            if db.scalar(select(func.count(AssetRow.asset_id))) == 0:
                db.add_all(
                    [
                        AssetRow(
                            asset_id=a.asset_id,
                            name=a.name,
                            asset_type=a.asset_type,
                            sector=a.sector,
                            tx_cost_bps=a.tx_cost_bps,
                            slippage_bps=a.slippage_bps,
                            liquidity_score=a.liquidity_score,
                        )
                        for a in assets.values()
                    ]
                )
                db.flush()

            if seed_prices and prices_df is not None and db.scalar(select(func.count(MarketPriceRow.id))) == 0:
                clean_df = prices_df.drop_duplicates(subset=["date", "asset_id"], keep="last")
                db.bulk_save_objects(
                    [
                        MarketPriceRow(
                            date=str(r["date"]),
                            asset_id=str(r["asset_id"]),
                            closing_price=float(r["closing_price"]),
                            daily_return=float(r.get("daily_return", 0.0) or 0.0),
                            volume=int(r.get("volume", 0) or 0),
                        )
                        for r in clean_df.to_dict(orient="records")
                        if pd.notna(r["closing_price"])
                    ]
                )

            if db.scalar(select(func.count(ClientRow.client_id))) == 0:
                for c in clients.values():
                    self._insert_client_records(db, c)

            db.commit()

    @staticmethod
    def _insert_client_records(db: Session, c: ClientProfile) -> None:
        db.add(
            ClientRow(
                client_id=c.client_id,
                name=c.name,
                initial_capital=c.initial_capital,
                current_value=c.initial_capital,
                risk_profile=c.risk_profile,
                investment_horizon_years=c.investment_horizon_years,
                objective=c.objective,
            )
        )
        ips = c.ips
        db.add(
            InvestmentPolicyRow(
                client_id=c.client_id,
                policy_version=ips.policy_version,
                max_equity_weight=ips.max_equity_weight,
                min_bond_weight=ips.min_bond_weight,
                min_cash_weight=ips.min_cash_weight,
                max_single_asset_weight=ips.max_single_asset_weight,
                max_sector_weight=ips.max_sector_weight,
                max_drawdown=ips.max_drawdown,
                max_volatility=ips.max_volatility,
                max_var_95=ips.max_var_95,
                risk_aversion_lambda=ips.risk_aversion_lambda,
                preferred_assets_csv=",".join(sorted(ips.preferred_assets)),
                restricted_sectors_csv=",".join(sorted(ips.restricted_sectors)),
                restricted_assets_csv=",".join(sorted(ips.restricted_assets)),
            )
        )
        db.add(
            PortfolioRow(
                client_id=c.client_id,
                cash_balance=c.initial_capital,
                peak_value=c.initial_capital,
                total_tx_costs=0.0,
                total_slippage_costs=0.0,
                target_weights_json="{}",
            )
        )

    def reset_simulation_state(self, clients: dict[str, ClientProfile]) -> None:
        """Clear simulation artifacts while keeping seeded/CRUD client profiles intact."""
        with self.session_factory() as db:
            db.execute(delete(PortfolioPerformanceRow))
            db.execute(delete(TransactionRow))
            db.execute(delete(ExecutedOrderRow))
            db.execute(delete(ProposedOrderRow))
            db.execute(delete(ComplianceLogRow))
            db.execute(delete(AgentExecutionLogRow))
            db.execute(delete(HoldingRow))
            db.execute(delete(SimulationRunRow))

            for c_row in db.scalars(select(ClientRow)).all():
                c_row.current_value = c_row.initial_capital
            for p_row in db.scalars(select(PortfolioRow)).all():
                c_row = db.get(ClientRow, p_row.client_id)
                init_cap = c_row.initial_capital if c_row else 1_000_000.0
                p_row.cash_balance = init_cap
                p_row.peak_value = init_cap
                p_row.total_tx_costs = 0.0
                p_row.total_slippage_costs = 0.0
                p_row.target_weights_json = "{}"
            db.commit()

    # --- Client CRUD ---
    def list_clients(self) -> list[dict[str, Any]]:
        with self.session_factory() as db:
            rows = db.execute(
                select(ClientRow, InvestmentPolicyRow, PortfolioRow)
                .join(InvestmentPolicyRow, ClientRow.client_id == InvestmentPolicyRow.client_id)
                .join(PortfolioRow, ClientRow.client_id == PortfolioRow.client_id)
                .order_by(ClientRow.client_id)
            ).all()
            return [self._serialize_client(c, ips, p) for c, ips, p in rows]

    def get_client_profile(self, client_id: str) -> ClientProfile | None:
        with self.session_factory() as db:
            c = db.get(ClientRow, client_id)
            ips_r = db.get(InvestmentPolicyRow, client_id)
            if c is None or ips_r is None:
                return None
            return self._row_to_client_profile(c, ips_r)

    def load_all_client_profiles(self) -> dict[str, ClientProfile]:
        with self.session_factory() as db:
            rows = db.execute(
                select(ClientRow, InvestmentPolicyRow).join(
                    InvestmentPolicyRow, ClientRow.client_id == InvestmentPolicyRow.client_id
                )
            ).all()
            return {c.client_id: self._row_to_client_profile(c, ips_r) for c, ips_r in rows}

    def create_client(self, profile: ClientProfile) -> dict[str, Any]:
        with self.session_factory() as db:
            if db.get(ClientRow, profile.client_id) is not None:
                raise ValueError(f"Client {profile.client_id} already exists")
            self._insert_client_records(db, profile)
            db.commit()
            c = db.get(ClientRow, profile.client_id)
            ips = db.get(InvestmentPolicyRow, profile.client_id)
            p = db.get(PortfolioRow, profile.client_id)
            return self._serialize_client(c, ips, p)

    def update_client(self, client_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        with self.session_factory() as db:
            c = db.get(ClientRow, client_id)
            ips = db.get(InvestmentPolicyRow, client_id)
            p = db.get(PortfolioRow, client_id)
            if c is None or ips is None or p is None:
                return None

            for field in ("name", "risk_profile", "investment_horizon_years", "objective"):
                if field in updates and updates[field] is not None:
                    setattr(c, field, updates[field])
            for field in (
                "max_equity_weight",
                "min_bond_weight",
                "min_cash_weight",
                "max_single_asset_weight",
                "max_sector_weight",
                "max_drawdown",
                "max_volatility",
                "max_var_95",
                "risk_aversion_lambda",
            ):
                if field in updates and updates[field] is not None:
                    setattr(ips, field, float(updates[field]))
            if "preferred_assets" in updates and updates["preferred_assets"] is not None:
                ips.preferred_assets_csv = ",".join(sorted(updates["preferred_assets"]))
            if "restricted_sectors" in updates and updates["restricted_sectors"] is not None:
                ips.restricted_sectors_csv = ",".join(sorted(updates["restricted_sectors"]))
            if "restricted_assets" in updates and updates["restricted_assets"] is not None:
                ips.restricted_assets_csv = ",".join(sorted(updates["restricted_assets"]))

            db.commit()
            return self._serialize_client(c, ips, p)

    def delete_client(self, client_id: str) -> bool:
        with self.session_factory() as db:
            c = db.get(ClientRow, client_id)
            if c is None:
                return False
            db.execute(delete(PortfolioPerformanceRow).where(PortfolioPerformanceRow.client_id == client_id))
            db.execute(delete(TransactionRow).where(TransactionRow.client_id == client_id))
            db.execute(delete(ExecutedOrderRow).where(ExecutedOrderRow.client_id == client_id))
            db.execute(delete(ProposedOrderRow).where(ProposedOrderRow.client_id == client_id))
            db.execute(delete(ComplianceLogRow).where(ComplianceLogRow.client_id == client_id))
            db.execute(delete(AgentExecutionLogRow).where(AgentExecutionLogRow.client_id == client_id))
            db.delete(c)
            db.commit()
            return True

    # --- Persistence of Simulation Steps & Manual Operations ---
    def save_simulation_day(
        self,
        *,
        run_state: dict[str, Any],
        portfolios: dict[str, PortfolioState],
        prices: dict[str, float],
        perf_records: list[dict[str, Any]],
        outcomes: list[OrchestrationOutcome],
        sync_holdings: bool,
    ) -> None:
        with self.session_factory() as db:
            # Upsert SimulationRunRow
            run_row = db.get(SimulationRunRow, run_state["run_id"])
            if run_row is None:
                run_row = SimulationRunRow(run_id=run_state["run_id"], status=run_state["status"])
                db.add(run_row)
            run_row.status = run_state["status"]
            run_row.current_day_idx = run_state["current_day_idx"]
            run_row.total_days = run_state["total_days"]
            run_row.current_date = run_state["current_date"]
            run_row.total_clients = run_state["total_clients"]
            run_row.approved_trades = run_state["approved_trades"]
            run_row.rejected_trades = run_state["rejected_trades"]
            run_row.compliance_breaches = run_state["compliance_breaches"]
            run_row.metrics_json = json.dumps(run_state.get("metrics", {}))

            # Daily performance rows
            if perf_records:
                db.bulk_save_objects([PortfolioPerformanceRow(**r) for r in perf_records])

            # Persist agent decisions, orders, compliance logs, and transactions in bulk
            agent_rows: list[AgentExecutionLogRow] = []
            proposed_rows: list[ProposedOrderRow] = []
            compliance_rows: list[ComplianceLogRow] = []
            exec_rows: list[ExecutedOrderRow] = []
            tx_rows: list[TransactionRow] = []

            for out in outcomes:
                for log in out.agent_logs:
                    agent_rows.append(
                        AgentExecutionLogRow(
                            date=log.date,
                            client_id=log.client_id,
                            agent_name=log.agent_name,
                            status=log.status,
                            error_message=log.error_message,
                            decision_json=json.dumps(log.decision),
                        )
                    )
                dec_by_id = {d.order_id: d for d in out.gate_report.decisions}
                for po in out.proposed_orders:
                    dec = dec_by_id.get(po.order_id)
                    status = "APPROVED" if (dec and dec.approved) else ("REJECTED" if dec else "PROPOSED")
                    proposed_rows.append(
                        ProposedOrderRow(
                            order_id=po.order_id,
                            client_id=po.client_id,
                            date=po.date,
                            asset_id=po.asset_id,
                            side=po.side,
                            units=po.units,
                            estimated_price=po.estimated_price,
                            estimated_notional=po.estimated_notional,
                            proposed_by=po.proposed_by,
                            rationale=po.rationale,
                            status=status,
                        )
                    )
                for d in out.gate_report.decisions:
                    compliance_rows.append(
                        ComplianceLogRow(
                            trade_id=d.order_id,
                            client_id=d.client_id,
                            validation_result=d.validation_result,
                            policy_version=d.policy_version,
                            reason=d.reason,
                            timestamp=d.timestamp,
                            evidence_json=json.dumps(d.evidence),
                        )
                    )
                for tx in out.gate_report.transactions:
                    exec_rows.append(
                        ExecutedOrderRow(
                            order_id=tx.order_id,
                            client_id=tx.client_id,
                            date=tx.date,
                            asset_id=tx.asset_id,
                            side=tx.side,
                            units=tx.units,
                            exec_price=tx.exec_price,
                            gross_notional=tx.gross_notional,
                            status="FILLED",
                            executed_at=tx.timestamp,
                        )
                    )
                    tx_rows.append(
                        TransactionRow(
                            tx_id=tx.tx_id,
                            order_id=tx.order_id,
                            client_id=tx.client_id,
                            date=tx.date,
                            asset_id=tx.asset_id,
                            side=tx.side,
                            units=tx.units,
                            market_price=tx.market_price,
                            exec_price=tx.exec_price,
                            gross_notional=tx.gross_notional,
                            tx_cost=tx.tx_cost,
                            slippage_cost=tx.slippage_cost,
                            cash_after=tx.cash_after,
                            compliance_decision_ts=tx.compliance_decision_ts,
                            timestamp=tx.timestamp,
                        )
                    )
                if out.target_weights:
                    p_row = db.get(PortfolioRow, out.client_id)
                    if p_row is not None:
                        p_row.target_weights_json = json.dumps(out.target_weights)

            if agent_rows:
                db.bulk_save_objects(agent_rows)
            if proposed_rows:
                db.bulk_save_objects(proposed_rows)
            if compliance_rows:
                db.bulk_save_objects(compliance_rows)
            if exec_rows:
                db.bulk_save_objects(exec_rows)
            if tx_rows:
                db.bulk_save_objects(tx_rows)

            # Sync client & portfolio valuations periodically / on rebalance / at completion
            if sync_holdings:
                db.execute(delete(HoldingRow))
                holding_rows: list[HoldingRow] = []
                for cid, state in portfolios.items():
                    val = state.market_value(prices)
                    c_row = db.get(ClientRow, cid)
                    if c_row is not None:
                        c_row.current_value = round(val, 2)
                    p_row = db.get(PortfolioRow, cid)
                    if p_row is not None:
                        p_row.cash_balance = round(state.cash, 2)
                        p_row.peak_value = round(state.peak_value, 2)
                        p_row.total_tx_costs = round(state.total_tx_costs, 2)
                        p_row.total_slippage_costs = round(state.total_slippage_costs, 2)

                    for aid, units in state.holdings.items():
                        if units > 1e-9 and aid in prices:
                            mv = units * prices[aid]
                            holding_rows.append(
                                HoldingRow(
                                    client_id=cid,
                                    asset_id=aid,
                                    units=round(units, 6),
                                    market_price=round(prices[aid], 4),
                                    market_value=round(mv, 2),
                                    weight=round(mv / val, 6) if val > 0 else 0.0,
                                )
                            )
                if holding_rows:
                    db.bulk_save_objects(holding_rows)

            db.commit()

    def persist_single_trade_batch(
        self,
        *,
        client_id: str,
        portfolio: PortfolioState,
        prices: dict[str, float],
        orders: list[ProposedOrder],
        gate_report: TradeGateReport,
        target_weights: dict[str, float] | None = None,
        agent_logs: list[Any] | None = None,
    ) -> None:
        with self.session_factory() as db:
            if agent_logs:
                for log in agent_logs:
                    db.add(
                        AgentExecutionLogRow(
                            date=log.date,
                            client_id=log.client_id,
                            agent_name=log.agent_name,
                            status=log.status,
                            error_message=log.error_message,
                            decision_json=json.dumps(log.decision),
                        )
                    )
            self._persist_orders_and_gate(db, orders, gate_report)

            val = portfolio.market_value(prices)
            c_row = db.get(ClientRow, client_id)
            if c_row is not None:
                c_row.current_value = round(val, 2)
            p_row = db.get(PortfolioRow, client_id)
            if p_row is not None:
                p_row.cash_balance = round(portfolio.cash, 2)
                p_row.peak_value = round(portfolio.peak_value, 2)
                p_row.total_tx_costs = round(portfolio.total_tx_costs, 2)
                p_row.total_slippage_costs = round(portfolio.total_slippage_costs, 2)
                if target_weights is not None:
                    p_row.target_weights_json = json.dumps(target_weights)

            db.execute(delete(HoldingRow).where(HoldingRow.client_id == client_id))
            for aid, units in portfolio.holdings.items():
                if units > 1e-9 and aid in prices:
                    mv = units * prices[aid]
                    db.add(
                        HoldingRow(
                            client_id=client_id,
                            asset_id=aid,
                            units=round(units, 6),
                            market_price=round(prices[aid], 4),
                            market_value=round(mv, 2),
                            weight=round(mv / val, 6) if val > 0 else 0.0,
                        )
                    )
            db.commit()

    @staticmethod
    def _persist_orders_and_gate(
        db: Session,
        proposed_orders: list[ProposedOrder],
        gate_report: TradeGateReport,
    ) -> None:
        dec_by_id = {d.order_id: d for d in gate_report.decisions}
        for po in proposed_orders:
            dec = dec_by_id.get(po.order_id)
            status = "APPROVED" if (dec and dec.approved) else ("REJECTED" if dec else "PROPOSED")
            if db.get(ProposedOrderRow, po.order_id) is None:
                db.add(
                    ProposedOrderRow(
                        order_id=po.order_id,
                        client_id=po.client_id,
                        date=po.date,
                        asset_id=po.asset_id,
                        side=po.side,
                        units=po.units,
                        estimated_price=po.estimated_price,
                        estimated_notional=po.estimated_notional,
                        proposed_by=po.proposed_by,
                        rationale=po.rationale,
                        status=status,
                    )
                )
        for d in gate_report.decisions:
            db.add(
                ComplianceLogRow(
                    trade_id=d.order_id,
                    client_id=d.client_id,
                    validation_result=d.validation_result,
                    policy_version=d.policy_version,
                    reason=d.reason,
                    timestamp=d.timestamp,
                    evidence_json=json.dumps(d.evidence),
                )
            )
        for tx in gate_report.transactions:
            if db.get(ExecutedOrderRow, tx.order_id) is None:
                db.add(
                    ExecutedOrderRow(
                        order_id=tx.order_id,
                        client_id=tx.client_id,
                        date=tx.date,
                        asset_id=tx.asset_id,
                        side=tx.side,
                        units=tx.units,
                        exec_price=tx.exec_price,
                        gross_notional=tx.gross_notional,
                        status="FILLED",
                        executed_at=tx.timestamp,
                    )
                )
            if db.get(TransactionRow, tx.tx_id) is None:
                db.add(
                    TransactionRow(
                        tx_id=tx.tx_id,
                        order_id=tx.order_id,
                        client_id=tx.client_id,
                        date=tx.date,
                        asset_id=tx.asset_id,
                        side=tx.side,
                        units=tx.units,
                        market_price=tx.market_price,
                        exec_price=tx.exec_price,
                        gross_notional=tx.gross_notional,
                        tx_cost=tx.tx_cost,
                        slippage_cost=tx.slippage_cost,
                        cash_after=tx.cash_after,
                        compliance_decision_ts=tx.compliance_decision_ts,
                        timestamp=tx.timestamp,
                    )
                )

    @staticmethod
    def _row_to_client_profile(c: ClientRow, ips_r: InvestmentPolicyRow) -> ClientProfile:
        return ClientProfile(
            client_id=c.client_id,
            name=c.name,
            initial_capital=c.initial_capital,
            risk_profile=c.risk_profile,
            investment_horizon_years=c.investment_horizon_years,
            objective=c.objective,
            ips=InvestmentPolicyStatement(
                client_id=c.client_id,
                policy_version=ips_r.policy_version,
                max_equity_weight=ips_r.max_equity_weight,
                min_bond_weight=ips_r.min_bond_weight,
                min_cash_weight=ips_r.min_cash_weight,
                max_single_asset_weight=ips_r.max_single_asset_weight,
                max_sector_weight=ips_r.max_sector_weight,
                max_drawdown=ips_r.max_drawdown,
                max_volatility=ips_r.max_volatility,
                max_var_95=ips_r.max_var_95,
                risk_aversion_lambda=ips_r.risk_aversion_lambda,
                preferred_assets=frozenset(x for x in ips_r.preferred_assets_csv.split(",") if x),
                restricted_sectors=frozenset(x for x in ips_r.restricted_sectors_csv.split(",") if x),
                restricted_assets=frozenset(x for x in ips_r.restricted_assets_csv.split(",") if x),
            ),
        )

    @staticmethod
    def _serialize_client(c: ClientRow, ips: InvestmentPolicyRow, p: PortfolioRow) -> dict[str, Any]:
        return {
            "client_id": c.client_id,
            "name": c.name,
            "initial_capital": round(c.initial_capital, 2),
            "current_value": round(c.current_value, 2),
            "return_pct": round(((c.current_value / c.initial_capital) - 1.0) * 100.0, 2)
            if c.initial_capital > 0
            else 0.0,
            "risk_profile": c.risk_profile,
            "investment_horizon_years": c.investment_horizon_years,
            "objective": c.objective,
            "cash_balance": round(p.cash_balance, 2),
            "policy": {
                "policy_version": ips.policy_version,
                "max_equity_weight": ips.max_equity_weight,
                "min_bond_weight": ips.min_bond_weight,
                "min_cash_weight": ips.min_cash_weight,
                "max_single_asset_weight": ips.max_single_asset_weight,
                "max_sector_weight": ips.max_sector_weight,
                "max_drawdown": ips.max_drawdown,
                "max_volatility": ips.max_volatility,
                "max_var_95": ips.max_var_95,
                "risk_aversion_lambda": ips.risk_aversion_lambda,
                "preferred_assets": [x for x in ips.preferred_assets_csv.split(",") if x],
                "restricted_sectors": [x for x in ips.restricted_sectors_csv.split(",") if x],
                "restricted_assets": [x for x in ips.restricted_assets_csv.split(",") if x],
            },
        }
