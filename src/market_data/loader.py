"""CSV loaders for 50 client IPS profiles, asset metadata, and market prices."""

from __future__ import annotations

from pathlib import Path
import pandas as pd

from src.compliance.policy import (
    AssetMetadata,
    ClientProfile,
    InvestmentPolicyStatement,
)


def _split_csv_list(val: object) -> frozenset[str]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return frozenset()
    return frozenset(x.strip() for x in str(val).split(",") if x.strip() and x.strip().lower() != "nan")


def load_clients(csv_path: str | Path) -> dict[str, ClientProfile]:
    df = pd.read_csv(csv_path)
    clients: dict[str, ClientProfile] = {}
    for row in df.to_dict(orient="records"):
        cid = str(row["client_id"]).strip()
        ips = InvestmentPolicyStatement(
            client_id=cid,
            policy_version="ips-v1.0",
            max_equity_weight=float(row["max_equity_weight"]),
            min_bond_weight=float(row["min_bond_weight"]),
            min_cash_weight=float(row["min_cash_weight"]),
            max_single_asset_weight=float(row["max_single_asset_weight"]),
            max_sector_weight=float(row["max_sector_weight"]),
            max_drawdown=float(row["max_drawdown"]),
            max_volatility=float(row["max_volatility"]),
            max_var_95=float(row["max_var_95"]),
            risk_aversion_lambda=float(row["risk_aversion_lambda"]),
            preferred_assets=_split_csv_list(row.get("preferred_assets")),
            restricted_sectors=_split_csv_list(row.get("restricted_sectors")),
            restricted_assets=_split_csv_list(row.get("restricted_assets")),
        )
        clients[cid] = ClientProfile(
            client_id=cid,
            name=str(row.get("name") or cid).strip(),
            initial_capital=float(row["initial_capital"]),
            risk_profile=str(row["risk_profile"]).strip(),
            investment_horizon_years=int(row["investment_horizon_years"]),
            objective=str(row["objective"]).strip(),
            ips=ips,
        )
    return clients


def load_asset_metadata(csv_path: str | Path) -> dict[str, AssetMetadata]:
    df = pd.read_csv(csv_path)
    assets: dict[str, AssetMetadata] = {}
    for row in df.to_dict(orient="records"):
        aid = str(row["asset_id"]).strip()
        assets[aid] = AssetMetadata(
            asset_id=aid,
            name=str(row["name"]).strip(),
            asset_type=str(row["asset_type"]).strip(),
            sector=str(row["sector"]).strip(),
            tx_cost_bps=float(row["tx_cost_bps"]),
            slippage_bps=float(row["slippage_bps"]),
            liquidity_score=float(row["liquidity_score"]),
        )
    return assets


def load_market_prices_df(csv_path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    return df
