"""Strongly typed Client Profile, Asset Metadata, and Investment Policy Statement (IPS)."""

from __future__ import annotations

from dataclasses import dataclass


EQUITY_LIKE_TYPES = frozenset({"Equity", "ETF"})
BOND_LIKE_TYPES = frozenset({"GovBond", "CorpBond"})


@dataclass(slots=True, frozen=True)
class InvestmentPolicyStatement:
    client_id: str
    policy_version: str
    max_equity_weight: float
    min_bond_weight: float
    min_cash_weight: float
    max_single_asset_weight: float
    max_sector_weight: float
    max_drawdown: float
    max_volatility: float
    max_var_95: float
    risk_aversion_lambda: float
    preferred_assets: frozenset[str]
    restricted_sectors: frozenset[str]
    restricted_assets: frozenset[str]

    def is_asset_type_permitted(self, asset_type: str) -> bool:
        return asset_type in self.preferred_assets

    def is_sector_restricted(self, sector: str) -> bool:
        return sector in self.restricted_sectors

    def is_asset_restricted(self, asset_id: str) -> bool:
        return asset_id in self.restricted_assets


@dataclass(slots=True, frozen=True)
class ClientProfile:
    client_id: str
    name: str
    initial_capital: float
    risk_profile: str
    investment_horizon_years: int
    objective: str
    ips: InvestmentPolicyStatement


@dataclass(slots=True, frozen=True)
class AssetMetadata:
    asset_id: str
    name: str
    asset_type: str
    sector: str
    tx_cost_bps: float
    slippage_bps: float
    liquidity_score: float
