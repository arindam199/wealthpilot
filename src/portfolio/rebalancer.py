"""Order proposal generation from target allocation weights (sells before buys)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from src.portfolio.allocation import PortfolioState


@dataclass(slots=True, frozen=True)
class ProposedOrder:
    order_id: str
    client_id: str
    date: str
    asset_id: str
    side: Literal["BUY", "SELL"]
    units: float
    estimated_price: float
    estimated_notional: float
    proposed_by: str
    rationale: str


def build_rebalance_orders(
    *,
    client_id: str,
    date: str,
    portfolio: PortfolioState,
    target_weights: dict[str, float],
    prices: dict[str, float],
    assets: dict[str, object] | None = None,
    min_trade_notional: float = 2_000.0,
    proposed_by: str = "PortfolioAgent",
    rationale: str = "Scheduled IPS rebalance",
) -> list[ProposedOrder]:
    """Compute sell-first then priority-ordered buy orders toward target weights.

    Sizes buys with a 25 bps fee/slippage cushion and executes Bond buys before Equity buys
    so transaction fees never exhaust cash prior to satisfying bond floors.
    """
    total_val = portfolio.market_value(prices)
    if total_val <= 0.0:
        return []

    sells: list[ProposedOrder] = []
    buys: list[ProposedOrder] = []
    seq = 0
    # Leave 0.25% buffer for transaction fees & market slippage; skip tiny noise trades (<1.25% drift)
    investable_val = total_val * 0.9975
    trade_threshold = max(min_trade_notional, total_val * 0.0125) if portfolio.holdings else min_trade_notional

    def _buy_priority(aid: str) -> tuple[int, str]:
        if assets and aid in assets:
            at = getattr(assets[aid], "asset_type", "")
            if at in ("GovBond", "CorpBond"):
                return (0, aid)
            if at in ("Gold", "ETF", "Equity"):
                return (1, aid)
            return (2, aid)
        if "BOND" in aid:
            return (0, aid)
        if "CASH" in aid:
            return (2, aid)
        return (1, aid)

    all_assets = sorted(set(portfolio.holdings.keys()) | set(target_weights.keys()), key=_buy_priority)
    for aid in all_assets:
        if aid not in prices or prices[aid] <= 0.0:
            continue
        price = prices[aid]
        cur_units = portfolio.holdings.get(aid, 0.0)
        cur_val = cur_units * price
        tgt_val = target_weights.get(aid, 0.0) * investable_val
        diff = tgt_val - cur_val

        if abs(diff) < trade_threshold:
            # Always trim overweight sells when drift is within deadband only if > min_trade_notional
            if not (diff < 0.0 and abs(diff) >= min_trade_notional and cur_val / total_val > 0.14):
                continue

        seq += 1
        if diff < 0.0:
            sell_units = min(cur_units, abs(diff) / price)
            if sell_units * price >= min_trade_notional:
                sells.append(
                    ProposedOrder(
                        order_id=f"{client_id}-{date}-{seq:03d}-{aid}-S",
                        client_id=client_id,
                        date=date,
                        asset_id=aid,
                        side="SELL",
                        units=round(sell_units, 6),
                        estimated_price=price,
                        estimated_notional=round(sell_units * price, 2),
                        proposed_by=proposed_by,
                        rationale=rationale,
                    )
                )
        else:
            buy_units = diff / price
            buys.append(
                ProposedOrder(
                    order_id=f"{client_id}-{date}-{seq:03d}-{aid}-B",
                    client_id=client_id,
                    date=date,
                    asset_id=aid,
                    side="BUY",
                    units=round(buy_units, 6),
                    estimated_price=price,
                    estimated_notional=round(buy_units * price, 2),
                    proposed_by=proposed_by,
                    rationale=rationale,
                )
            )

    return sells + buys
