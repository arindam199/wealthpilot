"""Deterministic generator for 50 client IPS profiles, asset universe, and 24-month market prices."""

from __future__ import annotations

import csv
from datetime import date, timedelta
import math
from pathlib import Path
import random


ASSETS_SPEC = [
    ("EQ_HDFC_BNK", "HDFC Banking Equity", "Equity", "Banking", 0.135, 0.21, 1620.0, 0.98),
    ("EQ_TCS_TECH", "TCS IT Services Equity", "Equity", "Technology", 0.145, 0.23, 3780.0, 0.97),
    ("EQ_SUN_HLTH", "Sun Pharma Healthcare", "Equity", "Healthcare", 0.125, 0.19, 1280.0, 0.95),
    ("EQ_INFRA_CON", "Titan Consumer & Infra", "Equity", "Consumer", 0.130, 0.20, 3450.0, 0.94),
    ("EQ_ITC_TOBC", "ITC Tobacco Conglomerate", "Equity", "Tobacco", 0.140, 0.20, 460.0, 0.96),
    ("EQ_DELTA_GAM", "Delta Gaming & Casino", "Equity", "Gambling", 0.165, 0.34, 148.0, 0.85),
    ("EQ_UBL_ALCO", "United Breweries Alcohol", "Equity", "Alcohol", 0.138, 0.24, 1790.0, 0.90),
    ("EQ_OIL_FOSS", "Coal & Fossil Energy", "Equity", "FossilFuel", 0.120, 0.25, 385.0, 0.93),
    ("EQ_HAL_WEAP", "Defence & Weapons Corp", "Equity", "Weapons", 0.160, 0.29, 2890.0, 0.91),
    ("ETF_NIFTY50", "Nifty 50 Index ETF", "ETF", "BroadIndex", 0.128, 0.16, 235.0, 0.99),
    ("ETF_TECH_IND", "India Digital Tech ETF", "ETF", "Technology", 0.150, 0.22, 412.0, 0.96),
    ("GBOND_10Y", "GOI 10Y Benchmark G-Sec", "GovBond", "Sovereign", 0.072, 0.045, 102.5, 0.99),
    ("GBOND_5Y", "GOI 5Y Short Gilt Bond", "GovBond", "Sovereign", 0.069, 0.028, 101.2, 0.99),
    ("GBOND_2Y", "GOI 2Y Treasury Note", "GovBond", "Sovereign", 0.066, 0.016, 100.5, 0.99),
    ("CBOND_AAA", "AAA Institutional Corp Bond", "CorpBond", "FixedIncomeCorp", 0.081, 0.038, 1004.0, 0.95),
    ("CBOND_PSU", "AAA PSU Infra Bond", "CorpBond", "FixedIncomeCorp", 0.078, 0.032, 1010.0, 0.96),
    ("CBOND_AA", "AA Yield Corp Bond", "CorpBond", "FixedIncomeCorp", 0.089, 0.055, 998.0, 0.91),
    ("GOLD_SOV", "Sovereign Gold ETF", "Gold", "PreciousMetals", 0.095, 0.135, 6280.0, 0.97),
    ("CASH_LIQUID", "Liquid Overnight Treasury", "Cash", "MoneyMarket", 0.062, 0.004, 1000.0, 1.00),
]

_FIRST_NAMES = [
    "Aarav", "Ananya", "Vikram", "Priya", "Rohan", "Meera", "Siddharth", "Kavya", "Aditya", "Neha",
    "Arjun", "Divya", "Karthik", "Ishita", "Nikhil", "Rhea", "Pranav", "Shreya", "Varun", "Aditi",
    "Harsh", "Pooja", "Manish", "Tanvi", "Suresh", "Lakshmi", "Deepak", "Nandini", "Rahul", "Sonia",
    "Kunal", "Swati", "Rajesh", "Pallavi", "Gaurav", "Aishwarya", "Vivek", "Ritika", "Akash", "Sneha",
    "Tarun", "Bhavna", "Dev", "Shruti", "Mohit", "Kriti", "Nitin", "Anjali", "Sanjay", "Mira",
]

_LAST_NAMES = [
    "Sharma", "Patel", "Iyer", "Nair", "Mehta", "Kapoor", "Reddy", "Kulkarni", "Bhat", "Verma",
    "Desai", "Joshi", "Rao", "Malhotra", "Sinha", "Menon", "Choudhary", "Agarwal", "Banerjee", "Bose",
]

_SECTOR_RESTRICTIONS_POOL = [
    "Tobacco,Gambling",
    "Tobacco,Gambling,Alcohol",
    "Weapons,FossilFuel",
    "Gambling,Weapons",
    "Tobacco,Alcohol",
    "FossilFuel,Tobacco",
    "Tobacco,Gambling,Weapons",
    "Alcohol,Gambling",
]

_ASSET_RESTRICTIONS_POOL = [
    "",
    "EQ_DELTA_GAM",
    "EQ_HAL_WEAP",
    "EQ_ITC_TOBC,EQ_UBL_ALCO",
    "CBOND_AA",
]


def _trading_days(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def generate_clients_csv(output_path: str | Path, num_clients: int = 50, seed: int = 42) -> Path:
    """Create 50 realistic, distinct client profiles and Investment Policy Statements."""
    rng = random.Random(seed)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    seed_rows = [
        ("C001", "Aarav Sharma", 1_000_000, "Conservative", 5, "Capital preservation", "GovBond,CorpBond,Gold,Cash", "Tobacco,Gambling", "EQ_DELTA_GAM", 0.30, 0.50, 0.10, 0.15, 0.35, 0.10, 0.10, 0.015, 6.0),
        ("C002", "Ananya Patel", 2_500_000, "Moderate", 7, "Balanced growth", "Equity,GovBond,CorpBond,ETF,Gold,Cash", "Tobacco,Weapons", "", 0.60, 0.25, 0.05, 0.18, 0.35, 0.16, 0.16, 0.025, 3.0),
        ("C003", "Vikram Iyer", 5_000_000, "Aggressive", 10, "Long-term growth", "Equity,ETF,CorpBond,Gold,Cash", "FossilFuel,Tobacco", "", 0.80, 0.10, 0.05, 0.20, 0.40, 0.25, 0.24, 0.038, 1.2),
        ("C004", "Priya Nair", 1_500_000, "Conservative", 4, "Income generation", "GovBond,CorpBond,Cash,Gold", "Alcohol,Gambling,Weapons", "CBOND_AA", 0.25, 0.55, 0.10, 0.20, 0.45, 0.09, 0.09, 0.014, 6.5),
        ("C005", "Rohan Mehta", 4_000_000, "Moderate", 8, "Wealth creation", "Equity,ETF,GovBond,CorpBond,Gold,Cash", "Gambling,Alcohol", "", 0.65, 0.20, 0.05, 0.18, 0.35, 0.18, 0.17, 0.028, 2.8),
    ]

    profiles_cycle = ["Conservative", "Moderate", "Aggressive"]
    objectives_by_profile = {
        "Conservative": ["Capital preservation", "Income generation"],
        "Moderate": ["Balanced growth", "Wealth creation"],
        "Aggressive": ["Long-term growth", "Wealth creation"],
    }

    rows = list(seed_rows)
    for i in range(6, num_clients + 1):
        cid = f"C{i:03d}"
        name = f"{_FIRST_NAMES[(i - 1) % len(_FIRST_NAMES)]} {_LAST_NAMES[(i * 3) % len(_LAST_NAMES)]}"
        prof = profiles_cycle[(i - 1) % 3]
        obj = rng.choice(objectives_by_profile[prof])
        restricted = rng.choice(_SECTOR_RESTRICTIONS_POOL)
        rest_assets = rng.choice(_ASSET_RESTRICTIONS_POOL)

        if prof == "Conservative":
            cap = rng.choice([800_000, 1_000_000, 1_200_000, 1_800_000, 2_200_000])
            horizon = rng.randint(2, 6)
            pref = rng.choice(["GovBond,CorpBond,Gold,Cash", "Equity,GovBond,CorpBond,Gold,Cash"])
            max_eq = round(rng.uniform(0.25, 0.35), 2)
            min_bond = round(rng.uniform(0.45, 0.55), 2)
            min_cash = 0.10
            max_single = 0.18
            max_sector = 0.40
            max_dd = round(rng.uniform(0.08, 0.12), 2)
            max_vol = round(rng.uniform(0.08, 0.11), 2)
            max_var = 0.015
            lam = round(rng.uniform(5.0, 7.0), 2)
        elif prof == "Moderate":
            cap = rng.choice([2_000_000, 2_500_000, 3_500_000, 4_500_000, 6_000_000])
            horizon = rng.randint(5, 10)
            pref = "Equity,ETF,GovBond,CorpBond,Gold,Cash"
            max_eq = round(rng.uniform(0.55, 0.65), 2)
            min_bond = round(rng.uniform(0.20, 0.30), 2)
            min_cash = 0.05
            max_single = 0.20
            max_sector = 0.35
            max_dd = round(rng.uniform(0.14, 0.19), 2)
            max_vol = round(rng.uniform(0.14, 0.18), 2)
            max_var = 0.026
            lam = round(rng.uniform(2.5, 3.8), 2)
        else:
            cap = rng.choice([3_500_000, 5_000_000, 7_500_000, 10_000_000, 15_000_000])
            horizon = rng.randint(7, 15)
            pref = rng.choice(["Equity,ETF,CorpBond,Gold,Cash", "Equity,ETF,GovBond,CorpBond,Gold,Cash"])
            max_eq = round(rng.uniform(0.75, 0.85), 2)
            min_bond = round(rng.uniform(0.08, 0.15), 2)
            min_cash = 0.05
            max_single = 0.22
            max_sector = 0.40
            max_dd = round(rng.uniform(0.22, 0.28), 2)
            max_vol = round(rng.uniform(0.20, 0.26), 2)
            max_var = 0.040
            lam = round(rng.uniform(1.0, 1.8), 2)

        rows.append(
            (
                cid,
                name,
                cap,
                prof,
                horizon,
                obj,
                pref,
                restricted,
                rest_assets,
                max_eq,
                min_bond,
                min_cash,
                max_single,
                max_sector,
                max_dd,
                max_vol,
                max_var,
                lam,
            )
        )

    header = [
        "client_id",
        "name",
        "initial_capital",
        "risk_profile",
        "investment_horizon_years",
        "objective",
        "preferred_assets",
        "restricted_sectors",
        "restricted_assets",
        "max_equity_weight",
        "min_bond_weight",
        "min_cash_weight",
        "max_single_asset_weight",
        "max_sector_weight",
        "max_drawdown",
        "max_volatility",
        "max_var_95",
        "risk_aversion_lambda",
    ]
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    return out


def generate_asset_metadata_csv(output_path: str | Path) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    header = [
        "asset_id",
        "name",
        "asset_type",
        "sector",
        "tx_cost_bps",
        "slippage_bps",
        "liquidity_score",
    ]
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        for asset_id, name, asset_type, sector, *_rest, liq in ASSETS_SPEC:
            if asset_type in ("Equity", "ETF"):
                tx_bps, slip_bps = 5.0, 5.0
            elif asset_type in ("GovBond", "CorpBond", "Gold"):
                tx_bps, slip_bps = 2.0, 2.5
            else:
                tx_bps, slip_bps = 0.0, 0.0
            writer.writerow([asset_id, name, asset_type, sector, tx_bps, slip_bps, liq])
    return out


def generate_market_prices_csv(
    output_path: str | Path,
    *,
    num_days: int = 504,
    seed: int = 42,
) -> Path:
    """Generate 24-month (504 trading days) correlated multi-regime synthetic market prices."""
    rng = random.Random(seed)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    dates = _trading_days(date(2024, 1, 2), num_days)
    dt = 1.0 / 252.0
    sqrt_dt = math.sqrt(dt)

    prices = {spec[0]: spec[6] for spec in ASSETS_SPEC}
    rows: list[list[object]] = []

    for day_idx, d in enumerate(dates):
        if day_idx < 126:
            eq_regime_shift, eq_vol_mult, bond_shift, gold_shift = 0.04, 0.9, 0.01, 0.00
        elif day_idx < 210:
            eq_regime_shift, eq_vol_mult, bond_shift, gold_shift = -0.28, 1.45, -0.02, 0.14
        elif day_idx < 336:
            eq_regime_shift, eq_vol_mult, bond_shift, gold_shift = 0.12, 1.10, 0.03, 0.04
        else:
            eq_regime_shift, eq_vol_mult, bond_shift, gold_shift = 0.06, 0.95, 0.02, 0.02

        z_eq = rng.gauss(0.0, 1.0)
        z_rates = rng.gauss(0.0, 1.0)
        z_gold = -0.25 * z_eq + math.sqrt(1 - 0.25**2) * rng.gauss(0.0, 1.0)

        for asset_id, _name, asset_type, _sector, drift, ann_vol, _init_p, _liq in ASSETS_SPEC:
            if day_idx == 0:
                ret = 0.0
            else:
                z_idio = rng.gauss(0.0, 1.0)
                if asset_type in ("Equity", "ETF"):
                    eff_drift = drift + eq_regime_shift
                    eff_vol = ann_vol * eq_vol_mult
                    z = 0.65 * z_eq + math.sqrt(1 - 0.65**2) * z_idio
                elif asset_type in ("GovBond", "CorpBond"):
                    eff_drift = drift + bond_shift
                    eff_vol = ann_vol
                    z = 0.70 * z_rates + math.sqrt(1 - 0.70**2) * z_idio
                elif asset_type == "Gold":
                    eff_drift = drift + gold_shift
                    eff_vol = ann_vol
                    z = 0.75 * z_gold + math.sqrt(1 - 0.75**2) * z_idio
                else:
                    eff_drift = drift
                    eff_vol = ann_vol
                    z = z_idio

                ret = max(-0.08, min(0.08, eff_drift * dt + eff_vol * sqrt_dt * z))
                prices[asset_id] = round(max(1.0, prices[asset_id] * (1.0 + ret)), 4)

            base_vol = 250_000 if asset_type in ("Equity", "ETF") else 80_000
            volume = int(base_vol * rng.uniform(0.75, 1.45))
            rows.append([d.isoformat(), asset_id, asset_type, prices[asset_id], round(ret, 6), volume])

    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["date", "asset_id", "asset_type", "closing_price", "daily_return", "volume"])
        writer.writerows(rows)
    return out


def ensure_seed_data(data_dir: str | Path = "data") -> None:
    root = Path(data_dir)
    if not (root / "clients.csv").exists():
        generate_clients_csv(root / "clients.csv")
    if not (root / "asset_metadata.csv").exists():
        generate_asset_metadata_csv(root / "asset_metadata.csv")
    if not (root / "market_prices.csv").exists():
        generate_market_prices_csv(root / "market_prices.csv")
