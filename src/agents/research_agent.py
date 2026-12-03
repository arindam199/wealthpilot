"""Research Agent: quantitative return, volatility, momentum, and risk classification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from src.compliance.policy import AssetMetadata
from src.market_data.processor import MarketSnapshot


@dataclass(slots=True, frozen=True)
class AssetResearch:
    asset_id: str
    expected_return: float
    volatility: float
    momentum_21d: float
    risk_level: Literal["Low", "Moderate", "High"]
    trend: Literal["Bullish", "Neutral", "Defensive"]
    available: bool


class ResearchAgent:
    """Computes point-in-time quantitative asset research from cleaned market data."""

    def analyze(
        self,
        snapshot: MarketSnapshot,
        assets: dict[str, AssetMetadata],
    ) -> dict[str, AssetResearch]:
        research: dict[str, AssetResearch] = {}
        hist = snapshot.historical_returns
        recent_21 = hist.tail(21) if len(hist) >= 21 else hist

        for aid, meta in assets.items():
            available = aid not in snapshot.missing_assets and aid in snapshot.prices
            raw_ret = snapshot.expected_returns_ann.get(aid, 0.0)
            # Shrink noisy short-term sample returns toward asset-class prior to avoid excess turnover
            prior = 0.062 if meta.asset_type == "Cash" else (0.075 if "Bond" in meta.asset_type else 0.125)
            exp_ret = 0.25 * raw_ret + 0.75 * prior
            vol = snapshot.volatility_ann.get(aid, 0.12)

            if aid in recent_21.columns and len(recent_21) > 0:
                mom = float((1.0 + recent_21[aid]).prod() - 1.0)
            else:
                mom = 0.0

            if vol < 0.07:
                risk_level: Literal["Low", "Moderate", "High"] = "Low"
            elif vol < 0.17:
                risk_level = "Moderate"
            else:
                risk_level = "High"

            if mom > 0.015:
                trend: Literal["Bullish", "Neutral", "Defensive"] = "Bullish"
            elif mom < -0.025:
                trend = "Defensive"
            else:
                trend = "Neutral"

            research[aid] = AssetResearch(
                asset_id=aid,
                expected_return=round(exp_ret, 6),
                volatility=round(vol, 6),
                momentum_21d=round(mom, 6),
                risk_level=risk_level,
                trend=trend,
                available=available,
            )
        return research
