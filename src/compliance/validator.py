"""Deterministic fail-closed compliance validator enforcing each client's IPS."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Any

import numpy as np

from src.compliance.policy import (
    BOND_LIKE_TYPES,
    EQUITY_LIKE_TYPES,
    AssetMetadata,
    ClientProfile,
)
from src.market_data.processor import MarketSnapshot
from src.portfolio.allocation import PortfolioState
from src.portfolio.rebalancer import ProposedOrder


@dataclass(slots=True, frozen=True)
class ComplianceDecision:
    order_id: str
    client_id: str
    approved: bool
    validation_result: str  # "APPROVED" | "REJECTED" | "QUARANTINED"
    policy_version: str
    reason: str
    timestamp: str
    evidence: dict[str, Any]


class ComplianceValidator:
    """Evaluates every proposed order against full post-trade portfolio & IPS invariants."""

    def __init__(self, *, service_available: bool = True) -> None:
        self.service_available = service_available

    def validate(
        self,
        *,
        client: ClientProfile | None,
        portfolio: PortfolioState,
        order: ProposedOrder,
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> ComplianceDecision:
        ts = datetime.now(timezone.utc).isoformat()
        policy_ver = client.ips.policy_version if client is not None else "unavailable"

        def reject(reason: str, evidence: dict[str, Any], *, quarantine: bool = False) -> ComplianceDecision:
            return ComplianceDecision(
                order_id=order.order_id,
                client_id=order.client_id,
                approved=False,
                validation_result="QUARANTINED" if quarantine else "REJECTED",
                policy_version=policy_ver,
                reason=reason,
                timestamp=ts,
                evidence=evidence,
            )

        # 1. Fail-closed if compliance engine disabled or client IPS missing
        if not self.service_available or client is None:
            return reject(
                "COMPLIANCE_SERVICE_UNAVAILABLE: Fail-closed quarantine triggered",
                {"service_available": self.service_available, "client_present": client is not None},
                quarantine=True,
            )

        ips = client.ips

        # 2. Validate quantity, asset existence, and live non-missing market price
        if not math.isfinite(order.units) or order.units <= 0.0:
            return reject("INVALID_QUANTITY: Order units must be finite and > 0", {"units": order.units})

        meta = assets.get(order.asset_id)
        if meta is None:
            return reject("UNKNOWN_ASSET: Asset not in approved universe", {"asset_id": order.asset_id})

        if order.asset_id in snapshot.missing_assets or order.asset_id not in snapshot.prices:
            return reject(
                "MISSING_MARKET_DATA: Refusing blind execution on missing price",
                {"asset_id": order.asset_id, "date": snapshot.date},
                quarantine=True,
            )

        price = snapshot.prices[order.asset_id]
        if not math.isfinite(price) or price <= 0.0:
            return reject("INVALID_MARKET_PRICE: Non-positive or NaN price", {"price": price})

        # 3. Side-specific permissions & restrictions
        cur_units = portfolio.holdings.get(order.asset_id, 0.0)
        if order.side == "SELL":
            if order.units > cur_units + 1e-8:
                return reject(
                    "INSUFFICIENT_HOLDINGS: Sell units exceed owned position",
                    {"requested_units": order.units, "owned_units": cur_units},
                )
        elif order.side == "BUY":
            if not ips.is_asset_type_permitted(meta.asset_type):
                return reject(
                    f"PROHIBITED_ASSET_TYPE: '{meta.asset_type}' not in client preferred_assets",
                    {"asset_id": order.asset_id, "asset_type": meta.asset_type, "preferred": sorted(ips.preferred_assets)},
                )
            if ips.is_sector_restricted(meta.sector):
                return reject(
                    f"RESTRICTED_SECTOR: Sector '{meta.sector}' prohibited for client",
                    {"asset_id": order.asset_id, "sector": meta.sector, "restricted": sorted(ips.restricted_sectors)},
                )
            if ips.is_asset_restricted(order.asset_id):
                return reject(
                    f"RESTRICTED_ASSET: Asset '{order.asset_id}' explicitly restricted",
                    {"asset_id": order.asset_id, "restricted_assets": sorted(ips.restricted_assets)},
                )
        else:
            return reject("INVALID_SIDE: Must be BUY or SELL", {"side": order.side})

        # 4. Simulate full post-trade portfolio & cash (with tx cost + slippage)
        bps_total = (meta.tx_cost_bps + meta.slippage_bps) / 10_000.0
        if order.side == "BUY":
            exec_price = price * (1.0 + meta.slippage_bps / 10_000.0)
            gross = order.units * exec_price
            fee = gross * (meta.tx_cost_bps / 10_000.0)
            post_cash = portfolio.cash - (gross + fee)
            post_holdings = dict(portfolio.holdings)
            post_holdings[order.asset_id] = cur_units + order.units
        else:
            exec_price = price * (1.0 - meta.slippage_bps / 10_000.0)
            gross = order.units * exec_price
            fee = gross * (meta.tx_cost_bps / 10_000.0)
            post_cash = portfolio.cash + (gross - fee)
            post_holdings = dict(portfolio.holdings)
            rem = max(0.0, cur_units - order.units)
            if rem <= 1e-9:
                post_holdings.pop(order.asset_id, None)
            else:
                post_holdings[order.asset_id] = rem

        if post_cash < -1e-6:
            return reject(
                "INSUFFICIENT_CASH: Order would result in negative cash balance",
                {"cash_before": round(portfolio.cash, 2), "cash_after": round(post_cash, 2), "cost_bps": bps_total * 10_000},
            )

        # Evaluate pre-trade vs post-trade weights & risk limits
        pre_eq, pre_bond, pre_cash_w, _, _, pre_vol = self._portfolio_metrics(
            portfolio.cash, portfolio.holdings, snapshot, assets
        )
        post_eq, post_bond, post_cash_w, post_weights, post_sectors, post_vol = self._portfolio_metrics(
            max(0.0, post_cash), post_holdings, snapshot, assets
        )

        tol = 1e-3
        # Check single-asset cap on non-cash assets
        if order.side == "BUY" and meta.asset_type != "Cash":
            w_asset = post_weights.get(order.asset_id, 0.0)
            if w_asset > ips.max_single_asset_weight + tol:
                return reject(
                    f"SINGLE_ASSET_LIMIT_BREACH: {order.asset_id} weight {w_asset:.4f} > max {ips.max_single_asset_weight:.4f}",
                    {"asset_id": order.asset_id, "post_weight": round(w_asset, 4), "limit": ips.max_single_asset_weight},
                )
            w_sector = post_sectors.get(meta.sector, 0.0)
            if w_sector > ips.max_sector_weight + tol:
                return reject(
                    f"SECTOR_CONCENTRATION_BREACH: Sector '{meta.sector}' weight {w_sector:.4f} > max {ips.max_sector_weight:.4f}",
                    {"sector": meta.sector, "post_sector_weight": round(w_sector, 4), "limit": ips.max_sector_weight},
                )

        # Equity ceiling (reject if trade creates or worsens equity breach)
        if post_eq > ips.max_equity_weight + tol and post_eq > pre_eq + 1e-6:
            return reject(
                f"MAX_EQUITY_EXCEEDED: Equity allocation {post_eq:.4f} > max {ips.max_equity_weight:.4f}",
                {"pre_equity": round(pre_eq, 4), "post_equity": round(post_eq, 4), "limit": ips.max_equity_weight},
            )

        # Bond floor (reject if SELL or non-bond BUY pushes bond allocation below floor or worsens deficit)
        if post_bond < ips.min_bond_weight - tol and post_bond < pre_bond - 1e-6:
            return reject(
                f"MIN_BOND_FLOOR_BREACH: Bond allocation {post_bond:.4f} < min {ips.min_bond_weight:.4f}",
                {"pre_bond": round(pre_bond, 4), "post_bond": round(post_bond, 4), "limit": ips.min_bond_weight},
            )

        # Cash reserve floor (reject if BUY consumes required minimum cash buffer)
        if order.side == "BUY" and meta.asset_type != "Cash":
            if post_cash_w < ips.min_cash_weight - tol and post_cash_w < pre_cash_w - 1e-6:
                return reject(
                    f"MIN_CASH_RESERVE_BREACH: Cash reserve {post_cash_w:.4f} < min {ips.min_cash_weight:.4f}",
                    {"pre_cash_w": round(pre_cash_w, 4), "post_cash_w": round(post_cash_w, 4), "limit": ips.min_cash_weight},
                )

        # Portfolio volatility ceiling (reject if trade pushes volatility over IPS ceiling)
        if post_vol > ips.max_volatility + 2e-3 and post_vol > pre_vol + 1e-5:
            return reject(
                f"RISK_VOLATILITY_BREACH: Projected vol {post_vol:.4f} > limit {ips.max_volatility:.4f}",
                {"pre_vol": round(pre_vol, 4), "post_vol": round(post_vol, 4), "limit": ips.max_volatility},
            )

        return ComplianceDecision(
            order_id=order.order_id,
            client_id=order.client_id,
            approved=True,
            validation_result="APPROVED",
            policy_version=policy_ver,
            reason="All IPS, concentration, cash, and risk checks passed",
            timestamp=ts,
            evidence={
                "post_equity_w": round(post_eq, 4),
                "post_bond_w": round(post_bond, 4),
                "post_cash_w": round(post_cash_w, 4),
                "post_vol_ann": round(post_vol, 4),
                "cash_after": round(post_cash, 2),
            },
        )

    @staticmethod
    def _portfolio_metrics(
        cash: float,
        holdings: dict[str, float],
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> tuple[float, float, float, dict[str, float], dict[str, float], float]:
        vals: dict[str, float] = {}
        for aid, units in holdings.items():
            if units > 1e-12 and aid in snapshot.prices:
                vals[aid] = units * snapshot.prices[aid]
        total = cash + sum(vals.values())
        if total <= 0.0:
            return 0.0, 0.0, 1.0, {}, {}, 0.0

        weights = {aid: v / total for aid, v in vals.items()}
        eq_w = sum(w for aid, w in weights.items() if assets[aid].asset_type in EQUITY_LIKE_TYPES)
        bond_w = sum(w for aid, w in weights.items() if assets[aid].asset_type in BOND_LIKE_TYPES)
        cash_w = (cash / total) + sum(w for aid, w in weights.items() if assets[aid].asset_type == "Cash")

        sectors: dict[str, float] = defaultdict(float)
        for aid, w in weights.items():
            if assets[aid].asset_type != "Cash":
                sectors[assets[aid].sector] += w

        if weights:
            aids = [a for a in weights if a in snapshot.cov_index]
            if aids:
                idxs = [snapshot.cov_index[a] for a in aids]
                w_vec = np.array([weights[a] for a in aids], dtype=float)
                sub_cov = snapshot.cov_numpy[np.ix_(idxs, idxs)]
                vol_ann = float(np.sqrt(max(0.0, w_vec @ sub_cov @ w_vec)))
            else:
                vol_ann = 0.0
        else:
            vol_ann = 0.0

        return eq_w, bond_w, cash_w, weights, dict(sectors), vol_ann
